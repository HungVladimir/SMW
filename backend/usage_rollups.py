"""Chốt thống kê hoạt động theo site/ngày và giữ phép đếm online chính xác cho cả kỳ."""

import asyncio
from collections import defaultdict
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
import logging

from postgres_store import StorageDatabaseUnavailable

logger = logging.getLogger("uvicorn.error")
COMPACTION_BATCH_SIZE = 10000
COMPACTION_BATCHES_PER_RUN = 12
COMPACTION_INTERVAL_SECONDS = 300
VISIT_RECEIPT_DAYS = 7


# Đóng gói vị trí tài khoản thành số nguyên để gộp nhiều bitmap khác độ dài mà không đếm trùng.
def bitmap_from_slots(slots):
    if not slots:
        return 0
    packed = bytearray((max(slots) + 7) // 8)
    for slot in slots:
        offset = slot - 1
        packed[offset // 8] |= 1 << (offset % 8)
    return int.from_bytes(packed, "little")


# Lưu bitmap theo số byte cần dùng, không đệm các vị trí tài khoản chưa được cấp.
def bitmap_bytes(bitmap):
    return bitmap.to_bytes((bitmap.bit_length() + 7) // 8, "little")


@dataclass
class UsageTotals:
    """Số lượt cộng dồn và tập tài khoản online của một ngày hoặc một khoảng ngày."""

    web_visits: int = 0
    android_logins: int = 0
    online: int = 0
    web_online: int = 0
    unmapped_online: set = field(default_factory=set)
    unmapped_web: set = field(default_factory=set)

    # Cộng lượt và hợp tập người online. Mã chưa chốt vẫn được khử trùng theo tài khoản.
    def add_row(self, row):
        self.web_visits += row["web_visits"]
        self.android_logins += row["android_logins"]
        self.online |= int.from_bytes(row["online_bitmap"], "little") | bitmap_from_slots(row["online_slots"])
        self.web_online |= int.from_bytes(row["web_bitmap"], "little") | bitmap_from_slots(row["web_slots"])
        self.unmapped_online.update(row["unmapped_online"] or ())
        self.unmapped_web.update(row["unmapped_web"] or ())

    # Giữ cấu trúc cũ của báo cáo ngày và dòng tổng kỳ cho các caller hiện có.
    def as_row(self, day):
        return {
            "date": day,
            "web_visits": self.web_visits,
            "android_logins": self.android_logins,
            "users_online": self.online.bit_count() + len(self.unmapped_online),
            "web_online": self.web_online.bit_count() + len(self.unmapped_web),
        }


# Dùng chung quy tắc nhận diện cũ khi đọc và khi chốt để nâng cấp không làm mất số liệu Web lịch sử.
def _legacy_accounts_sql(schema):
    return f"""SELECT encode(sha256(convert_to(identity, 'UTF8')), 'hex') AS actor_hash,
                     encode(sha256(convert_to(email, 'UTF8')), 'hex') AS account_hash
              FROM {schema}.user_site_assignments
              WHERE email <> ''"""


# Lưu mẫu mới nhất mỗi ngày/site, giữ nguyên các bộ đếm và bitmap nếu đã có hoạt động.
async def save_account_totals(pg, event_day, sampled_at, counts):
    await pg.execute(
        f"""INSERT INTO {pg.schema}.usage_daily AS saved (
            event_date, site_key, web_visits, android_logins, online_bitmap, web_bitmap,
            total_accounts, accounts_sampled_at
        )
        SELECT $1, site_key, 0, 0, ''::bytea, ''::bytea, total_accounts, $2
        FROM unnest($3::text[], $4::bigint[]) AS totals(site_key, total_accounts)
        ON CONFLICT (event_date, site_key) DO UPDATE SET
            total_accounts = EXCLUDED.total_accounts,
            accounts_sampled_at = EXCLUDED.accounts_sampled_at
        WHERE saved.accounts_sampled_at IS NULL OR saved.accounts_sampled_at < EXCLUDED.accounts_sampled_at""",
        event_day, sampled_at, list(counts), list(counts.values()),
    )


# Chỉ trả tổng khi tất cả site được chọn đã có mẫu, tránh cộng thiếu thành một số có vẻ hợp lệ.
async def read_account_totals(pg, start_day, end_day, site_keys):
    rows = await pg.fetch(
        f"""SELECT event_date, SUM(total_accounts)::bigint AS total_accounts
        FROM {pg.schema}.usage_daily
        WHERE event_date BETWEEN $1 AND $2 AND site_key = ANY($3::text[])
          AND total_accounts IS NOT NULL
        GROUP BY event_date
        HAVING COUNT(*) = cardinality($3::text[])""",
        start_day, end_day, site_keys,
    )
    return {row["event_date"]: row["total_accounts"] for row in rows}


# Đọc cả dữ liệu chưa chốt và đã chốt trong cùng một ảnh chụp PostgreSQL, tránh hụt hoặc đếm đôi khi chốt.
async def read_usage_range(pg, start_day, end_day, site_keys):
    schema = pg.schema
    rows = await pg.fetch(
        f"""WITH legacy_web_accounts AS ({_legacy_accounts_sql(schema)}), activity AS (
            SELECT events.event_date, events.event_kind, events.platform, events.web_seen,
                   COALESCE(events.account_hash, legacy.account_hash, events.actor_hash) AS account_key
            FROM {schema}.web_usage_events AS events
            LEFT JOIN legacy_web_accounts AS legacy
              ON events.platform = 'web' AND events.event_kind = 'online'
             AND events.account_hash IS NULL AND events.actor_hash = legacy.actor_hash
            WHERE events.event_date BETWEEN $1 AND $2 AND events.site_key = ANY($3::text[])
        )
        SELECT event_date, web_visits, android_logins, online_bitmap, web_bitmap,
               NULL::integer[] AS online_slots, NULL::integer[] AS web_slots,
               NULL::text[] AS unmapped_online, NULL::text[] AS unmapped_web
        FROM {schema}.usage_daily
        WHERE event_date BETWEEN $1 AND $2 AND site_key = ANY($3::text[])
        UNION ALL
        SELECT event_date,
               COUNT(*) FILTER (WHERE platform = 'web' AND event_kind = 'visit'),
               COUNT(*) FILTER (WHERE platform = 'android' AND event_kind = 'visit'),
               ''::bytea, ''::bytea,
               ARRAY_AGG(DISTINCT slot) FILTER (WHERE event_kind = 'online' AND slot IS NOT NULL),
               ARRAY_AGG(DISTINCT slot) FILTER (
                   WHERE event_kind = 'online' AND (platform = 'web' OR web_seen) AND slot IS NOT NULL),
               ARRAY_AGG(DISTINCT activity.account_key) FILTER (WHERE event_kind = 'online' AND slot IS NULL),
               ARRAY_AGG(DISTINCT activity.account_key) FILTER (
                   WHERE event_kind = 'online' AND (platform = 'web' OR web_seen) AND slot IS NULL)
        FROM activity
        LEFT JOIN {schema}.usage_account_slots AS slots ON slots.account_key = activity.account_key
        GROUP BY event_date""",
        start_day, end_day, site_keys,
    )
    days = defaultdict(UsageTotals)
    total = UsageTotals()
    for row in rows:
        days[row["event_date"]].add_row(row)
        total.add_row(row)
    return [daily.as_row(day) for day, daily in days.items()] + [total.as_row(None)]


# Chốt một lô của ngày đã qua; chi tiết chỉ biến mất khi cùng giao dịch đã lưu được số tổng và bitmap.
async def compact_usage_batch(pg):
    schema = pg.schema
    async with pg.transaction() as conn:
        # Chỉ một worker cấp vị trí bitmap và cộng sổ cùng lúc trong schema này.
        lock = await conn.fetchrow("SELECT pg_try_advisory_xact_lock(hashtext($1), 91461) AS locked", schema)
        if not lock["locked"]:
            return False
        day = await conn.fetchrow(
            f"""SELECT event_date, site_key
            FROM {schema}.web_usage_events
            WHERE event_date < (CURRENT_TIMESTAMP AT TIME ZONE 'Asia/Ho_Chi_Minh')::date
            ORDER BY event_date, site_key
            LIMIT 1""",
        )
        if not day:
            await conn.execute(
                f"""DELETE FROM {schema}.usage_web_visit_receipts
                WHERE event_date < (CURRENT_TIMESTAMP AT TIME ZONE 'Asia/Ho_Chi_Minh')::date - $1::integer""",
                VISIT_RECEIPT_DAYS,
            )
            return False

        event_date, site_key = day["event_date"], day["site_key"]
        batch = await conn.fetchrow(
            f"""WITH batch AS (
                SELECT ctid
                FROM {schema}.web_usage_events
                WHERE event_date = $1 AND site_key = $2
                LIMIT $3
            ), consumed AS (
                DELETE FROM {schema}.web_usage_events AS events
                USING batch
                WHERE events.ctid = batch.ctid
                RETURNING events.*
            ), receipts AS (
                INSERT INTO {schema}.usage_web_visit_receipts (visit_key, event_date)
                SELECT sha256(convert_to(site_key || ':' || actor_hash || ':' || visit_id, 'UTF8')), event_date
                FROM consumed
                WHERE platform = 'web' AND event_kind = 'visit'
                  AND event_date >= (CURRENT_TIMESTAMP AT TIME ZONE 'Asia/Ho_Chi_Minh')::date - $4::integer
                ON CONFLICT DO NOTHING
            ), legacy_web_accounts AS ({_legacy_accounts_sql(schema)}), activity AS (
                SELECT consumed.event_kind, consumed.platform, consumed.web_seen,
                       COALESCE(consumed.account_hash, legacy.account_hash, consumed.actor_hash) AS account_key
                FROM consumed
                LEFT JOIN legacy_web_accounts AS legacy
                  ON consumed.platform = 'web' AND consumed.event_kind = 'online'
                 AND consumed.account_hash IS NULL AND consumed.actor_hash = legacy.actor_hash
            )
            SELECT COUNT(*) AS consumed_count,
                   COUNT(*) FILTER (WHERE platform = 'web' AND event_kind = 'visit') AS web_visits,
                   COUNT(*) FILTER (WHERE platform = 'android' AND event_kind = 'visit') AS android_logins,
                   ARRAY_AGG(DISTINCT account_key) FILTER (WHERE event_kind = 'online') AS online_accounts,
                   ARRAY_AGG(DISTINCT account_key) FILTER (
                       WHERE event_kind = 'online' AND (platform = 'web' OR web_seen)) AS web_accounts
            FROM activity""",
            event_date, site_key, COMPACTION_BATCH_SIZE, VISIT_RECEIPT_DAYS,
        )
        if batch["consumed_count"]:
            await _save_daily_totals(conn, schema, event_date, site_key, batch)
        return True


# Cấp vị trí chỉ cho tài khoản chưa có, rồi gộp bitmap của lô mới vào dòng tổng đã lưu trước đó.
async def _save_daily_totals(conn, schema, event_date, site_key, batch):
    online_accounts = batch["online_accounts"] or []
    await conn.execute(
        f"""INSERT INTO {schema}.usage_account_slots (account_key)
        SELECT incoming.account_key
        FROM unnest($1::text[]) AS incoming(account_key)
        WHERE NOT EXISTS (
            SELECT 1 FROM {schema}.usage_account_slots AS known WHERE known.account_key = incoming.account_key
        )""",
        online_accounts,
    )
    slots = await conn.fetch(
        f"SELECT account_key, slot FROM {schema}.usage_account_slots WHERE account_key = ANY($1::text[])",
        online_accounts,
    )
    web_accounts = set(batch["web_accounts"] or ())
    online = bitmap_from_slots([row["slot"] for row in slots])
    web_online = bitmap_from_slots([row["slot"] for row in slots if row["account_key"] in web_accounts])
    existing = await conn.fetchrow(
        f"SELECT online_bitmap, web_bitmap FROM {schema}.usage_daily WHERE event_date = $1 AND site_key = $2",
        event_date, site_key,
    )
    if existing:
        online |= int.from_bytes(existing["online_bitmap"], "little")
        web_online |= int.from_bytes(existing["web_bitmap"], "little")
    await conn.execute(
        f"""INSERT INTO {schema}.usage_daily AS saved (
            event_date, site_key, web_visits, android_logins, online_bitmap, web_bitmap
        ) VALUES ($1, $2, $3, $4, $5, $6)
        ON CONFLICT (event_date, site_key) DO UPDATE SET
            web_visits = saved.web_visits + EXCLUDED.web_visits,
            android_logins = saved.android_logins + EXCLUDED.android_logins,
            online_bitmap = EXCLUDED.online_bitmap,
            web_bitmap = EXCLUDED.web_bitmap""",
        event_date, site_key, batch["web_visits"], batch["android_logins"],
        bitmap_bytes(online), bitmap_bytes(web_online),
    )


# Chạy nền, giới hạn mỗi đợt để không giành pool liên tục với đăng nhập và danh bạ.
async def _run_usage_compaction(pg):
    while True:
        # Chờ lượt đầu để backend sẵn sàng phục vụ đăng nhập trước khi bắt đầu dồn lịch sử.
        await asyncio.sleep(COMPACTION_INTERVAL_SECONDS)
        try:
            for _ in range(COMPACTION_BATCHES_PER_RUN):
                if not await compact_usage_batch(pg):
                    break
        except StorageDatabaseUnavailable as error:
            logger.warning("Chưa chốt được thống kê theo ngày (%s).", type(error).__name__)


# Tháo tác vụ trước khi đóng pool để giao dịch đang ghi được rollback an toàn nếu cần.
@asynccontextmanager
async def usage_compaction_worker(pg):
    task = asyncio.create_task(_run_usage_compaction(pg), name="usage-compaction")
    try:
        yield
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
