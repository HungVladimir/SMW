"""Redis giữ phiên ngắn hạn; PostgreSQL lưu liên kết danh tính và dữ liệu bền vững, không lưu mật khẩu."""
import asyncio
from contextlib import asynccontextmanager
from datetime import datetime, timezone
import hashlib
import json
import secrets
import threading
import time
from uuid import uuid4

from redis.asyncio import Redis

from postgres_store import (
    PostgresAppDB,
    StorageConflictError,
    StorageDatabaseUnavailable,
    affected_rows,
    clean_pg_text,
    normalize_pg_identity,
    split_identity,
)
from usage_rollups import read_account_totals, read_usage_range, save_account_totals

ADMIN_HISTORY_PAGE_SIZE = 20


# Trả số trang và đưa yêu cầu vượt trang cuối về trang còn dữ liệu sau khi số bản ghi thay đổi.
def _admin_history_paging(total, page):
    pages = max(1, (total + ADMIN_HISTORY_PAGE_SIZE - 1) // ADMIN_HISTORY_PAGE_SIZE)
    return {"history_total": total, "history_page": min(page, pages), "history_pages": pages}


# Chuẩn hóa email về chữ thường không khoảng trắng để làm khóa tra cứu thống nhất.
def _normalize_email(email) -> str:
    return clean_pg_text(email).strip().casefold()


# Dùng email đã xác thực làm mã tài khoản thống kê chung cho các nguồn.
def usage_account_hash(email):
    normalized_email = _normalize_email(email)
    return hashlib.sha256(normalized_email.encode()).hexdigest() if normalized_email else None


# Chuẩn hóa bản ghi liên kết danh tính từ PostgreSQL/pool giả lập về dict thuần Python.
def _serialize_identity_row(row):
    if row is None:
        return None
    record = dict(row)
    record["managed"] = bool(record.get("managed"))
    return record


# Chuẩn hóa bản ghi phê duyệt đăng ký Single ID với cờ approved kiểu bool.
def _serialize_approval_row(row):
    if row is None:
        return None
    record = dict(row)
    record["approved"] = bool(record.get("approved"))
    return record


# Chuyển bản ghi asyncpg/pool giả lập sang dict thuần Python hoặc None khi không có dữ liệu.
def _serialize_row_dict(row):
    if row is None:
        return None
    return dict(row)


_RELEASE_SEQ_LOCK = threading.Lock()
_LAST_RELEASE_US = 0


# Sinh cặp (id, created_at) đơn điệu tăng để các lần phát hành sát nhau vẫn giữ đúng thứ tự mới nhất.
def _next_release_id_and_timestamp() -> tuple[str, str]:
    global _LAST_RELEASE_US
    now_us = time.time_ns() // 1000
    with _RELEASE_SEQ_LOCK:
        # Đảm bảo mốc microsecond luôn tăng ngay cả khi hai lệnh tạo chạy trong cùng tick đồng hồ hệ thống.
        next_us = now_us if now_us > _LAST_RELEASE_US else _LAST_RELEASE_US + 1
        _LAST_RELEASE_US = next_us
    dt = datetime.fromtimestamp(next_us / 1_000_000, tz=timezone.utc)
    created_at = dt.strftime("%Y-%m-%dT%H:%M:%S.") + f"{next_us % 1_000_000:06d}Z"
    release_id = f"{next_us // 1000:013d}-{secrets.token_hex(4)}"
    return release_id, created_at


# Chuẩn hóa bản ghi phát hành APK từ PostgreSQL về dict với đúng kiểu int và bool.
def _serialize_app_release_row(row):
    if row is None:
        return None
    record = dict(row)
    record["version_code"] = int(record.get("version_code") or 0)
    record["file_size"] = int(record.get("file_size") or 0)
    record["force_update"] = bool(record.get("force_update"))
    return record


# Chuẩn hóa tập giá trị lọc chuỗi (từ str hoặc sequence/set) thành danh sách khử trùng giữ thứ tự.
def _normalize_filter_values(values, *, split_comma: bool = False) -> list[str]:
    if isinstance(values, str):
        cleaned = clean_pg_text(values).strip()
        if not cleaned:
            return []
        if split_comma and "," in cleaned:
            return list(dict.fromkeys(part.strip() for part in cleaned.split(",") if part.strip()))
        return [cleaned]
    return list(dict.fromkeys(clean_pg_text(item).strip() for item in values if clean_pg_text(item).strip()))


class AdminManagementForbidden(Exception):
    """Quyền super_admin đã thay đổi trước khi thao tác ghi bắt đầu."""


class AdminSelfDeleteError(Exception):
    """Ngăn quản trị viên tự xóa chính tài khoản đang đăng nhập."""


class AdminLastSuperAdminError(Exception):
    """Ngăn xóa tài khoản super_admin cuối cùng khỏi hệ thống."""


class Store:
    """Đóng gói dữ liệu phiên Redis và mapping bền vững PostgreSQL theo issuer/sub/tenant."""

    # Khởi tạo client Redis và pool PostgreSQL nghiệp vụ; chưa mở kết nối mạng khi import module.
    def __init__(self, settings, *, pg_db=None, pg_pool_factory=None):
        self.settings = settings
        self.redis = Redis.from_url(
            settings.redis_url,
            decode_responses=True,
            socket_timeout=5,
            socket_connect_timeout=5,
        )
        self.pg = pg_db or PostgresAppDB(settings, pool_factory=pg_pool_factory)
        self._incident_pruned_at = None
        self._incident_schema_ready = False
        self._incident_schema_lock = asyncio.Lock()
        self._incident_schema_retry_at = 0.0

    # Mở pool PostgreSQL và đảm bảo các bảng nghiệp vụ sẵn sàng khi khởi động.
    async def start(self) -> None:
        await self.pg.start()

    # Đóng pool PostgreSQL trước rồi đóng client Redis khi tắt ứng dụng hoặc kết thúc CLI.
    async def close(self) -> None:
        try:
            await self.pg.close()
        finally:
            await self.redis.aclose()

    # Tạo khóa Redis theo namespace ứng dụng, nhóm dữ liệu và mã bản ghi.
    def key(self, resource, identifier):
        return f"{self.settings.redis_prefix}:{resource}:{identifier}"

    # Đọc JSON; giao dịch OIDC được lấy và xóa nguyên tử để chống replay.
    async def get(self, resource, identifier, consume=False):
        if not identifier:
            return None
        key = self.key(resource, identifier)
        # Giao dịch xác thực chỉ được dùng một lần, kể cả khi hai request đến đồng thời.
        if consume:
            stored_json = await self.redis.getdel(key)
        else:
            stored_json = await self.redis.get(key)
        if not stored_json:
            return None
        return json.loads(stored_json)

    # Mọi dữ liệu phiên đều có thời hạn; không tạo key sống vô hạn.
    async def put(self, resource, identifier, value, ttl):
        await self.redis.set(self.key(resource, identifier), json.dumps(value), ex=max(1, int(ttl)))

    # Giữ dấu payload đã dùng giữa các worker, trước khi gọi bất kỳ thao tác ghi nào lên tổng đài.
    async def consume_mobile_nonce(self, nonce_hash, ttl):
        return bool(await self.redis.set(self.key("mobile_nonce", nonce_hash), "1", nx=True, ex=ttl))

    # Gộp cảnh báo từ cùng phiên và cùng loại trong một phút để tránh một thiết bị tạo nhiều dòng trùng.
    async def allow_client_incident(self, identity_hash, code):
        key = self.key("client_incident", f"{identity_hash}:{code}")
        return bool(await self.redis.set(key, "1", nx=True, ex=60))

    # Ghi một lượt mở tài liệu và cờ online theo ngày Việt Nam; retry không tạo thêm bản ghi.
    async def record_web_usage(self, site_key, actor_hash, visit_id, online, account_hash):
        await self.pg.execute(
            f"""WITH receipt AS (
                INSERT INTO {self.pg.schema}.usage_web_visit_receipts (visit_key, event_date)
                SELECT sha256(convert_to($1::text || ':' || $2::text || ':' || $3::text, 'UTF8')),
                       (CURRENT_TIMESTAMP AT TIME ZONE 'Asia/Ho_Chi_Minh')::date
                WHERE $3 <> '' AND NOT EXISTS (
                    SELECT 1 FROM {self.pg.schema}.web_usage_events
                    WHERE site_key = $1 AND actor_hash = $2 AND visit_id = $3 AND event_kind = 'visit'
                )
                ON CONFLICT DO NOTHING
                RETURNING event_date
            ), visit AS (
                INSERT INTO {self.pg.schema}.web_usage_events (
                    event_date, site_key, actor_hash, event_kind, visit_id, account_hash
                )
                SELECT event_date, $1, $2, 'visit', $3, $5::text
                FROM receipt
                ON CONFLICT DO NOTHING
            )
            INSERT INTO {self.pg.schema}.web_usage_events AS saved (
                event_date, site_key, actor_hash, event_kind, visit_id, account_hash, web_seen
            )
            SELECT (CURRENT_TIMESTAMP AT TIME ZONE 'Asia/Ho_Chi_Minh')::date,
                   $1, 'online:' || COALESCE($5, $2), 'online', '', COALESCE($5, $2), TRUE
            WHERE $4::boolean
            ON CONFLICT (event_date, site_key, actor_hash, event_kind, visit_id)
            DO UPDATE SET web_seen = TRUE
            WHERE NOT saved.web_seen""",
            site_key, actor_hash, visit_id, online, account_hash,
        )

    # Ghi một lần cấp phiên Android theo mã giao dịch đã xác minh, chưa tính đăng ký thoại.
    async def record_android_login(self, site_key, actor_hash, login_id, account_hash):
        await self.pg.execute(
            f"""INSERT INTO {self.pg.schema}.web_usage_events (
                event_date, site_key, actor_hash, event_kind, visit_id, platform, account_hash
            ) VALUES ((CURRENT_TIMESTAMP AT TIME ZONE 'Asia/Ho_Chi_Minh')::date, $1, $2, 'visit', $3, 'android', $4)
            ON CONFLICT DO NOTHING""",
            site_key, actor_hash, login_id, account_hash,
        )

    # Ghi theo lô các tài khoản tổng đài đã online; khóa chính khử trùng khi chạy nhiều worker.
    async def record_pbx_online(self, site_key, event_date, account_hashes):
        await self.pg.execute(
            f"""INSERT INTO {self.pg.schema}.web_usage_events (
                event_date, site_key, actor_hash, event_kind, visit_id, platform, account_hash
            )
            SELECT $1, $2, 'online:' || account_hash, 'online', '', 'pbx', account_hash
            FROM unnest($3::text[]) AS accounts(account_hash)
            ON CONFLICT DO NOTHING""",
            event_date, site_key, account_hashes,
        )

    # Đếm hoạt động từng ngày và cả kỳ, khử trùng online theo tài khoản qua Web, Android và các site.
    async def usage_in_range(self, start_day, end_day, site_keys):
        return await read_usage_range(self.pg, start_day, end_day, site_keys)

    # Đọc số tài khoản đã ghi theo từng ngày cho các site đang báo cáo.
    async def account_totals_in_range(self, start_day, end_day, site_keys):
        return await read_account_totals(self.pg, start_day, end_day, site_keys)

    # Ghi số tài khoản vừa lấy từ tổng đài mà không sửa dữ liệu hoạt động trong ngày.
    async def record_account_totals(self, event_day, sampled_at, counts):
        await save_account_totals(self.pg, event_day, sampled_at, counts)

    # Khởi tạo bảng log khi dùng lần đầu, độc lập với giao dịch khởi tạo schema nghiệp vụ bắt buộc.
    async def _ensure_incident_schema(self):
        if self._incident_schema_ready:
            return
        async with self._incident_schema_lock:
            if self._incident_schema_ready:
                return
            # Nếu DB từ chối tạo bảng, tránh thử DDL liên tục theo mỗi dòng lỗi đang phát sinh.
            if time.monotonic() < self._incident_schema_retry_at:
                raise StorageDatabaseUnavailable("Chưa khởi tạo được bảng sự cố SmartCall.")
            schema = self.pg.schema
            try:
                await self.pg.execute(
                    f"""CREATE TABLE IF NOT EXISTS {schema}.operation_incidents (
                        request_id TEXT PRIMARY KEY,
                        occurred_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
                        code TEXT NOT NULL,
                        category TEXT NOT NULL,
                        site TEXT NOT NULL,
                        event JSONB NOT NULL
                    )""",
                )
                await self.pg.execute(
                    f"""CREATE INDEX IF NOT EXISTS operation_incidents_time
                    ON {schema}.operation_incidents (occurred_at DESC, request_id DESC)""",
                )
            except StorageDatabaseUnavailable:
                self._incident_schema_retry_at = time.monotonic() + 30
                raise
            self._incident_schema_ready = True

    # Lưu một sự cố đã lọc cho mỗi request và định kỳ dọn dữ liệu quá 30 ngày.
    async def record_incident(self, event):
        await self._ensure_incident_schema()
        schema = self.pg.schema
        await self.pg.execute(
            f"""INSERT INTO {schema}.operation_incidents (request_id, code, category, site, event)
            VALUES ($1, $2, $3, $4, $5::jsonb)
            ON CONFLICT (request_id) DO NOTHING""",
            event["request_id"], event["code"], event["category"], event["site"], json.dumps(event),
        )
        now = time.monotonic()
        if self._incident_pruned_at is None or now - self._incident_pruned_at >= 3600:
            self._incident_pruned_at = now
            await self.pg.execute(
                f"""DELETE FROM {schema}.operation_incidents
                WHERE occurred_at < CURRENT_TIMESTAMP - INTERVAL '30 days'""",
            )

    # Lọc theo khoảng thời gian, site, loại lỗi và mã tra cứu trước khi phân trang trong PostgreSQL.
    async def list_incidents(self, *, page, days, site, category, query):
        await self._ensure_incident_schema()
        schema = self.pg.schema
        # PostgreSQL không nhận byte NUL trong tham số text, kể cả khi truy vấn đã tham số hóa.
        filters = (days, clean_pg_text(site).strip(), category, clean_pg_text(query).strip())
        total_row = await self.pg.fetchrow(
            f"""SELECT count(*) AS total
            FROM {schema}.operation_incidents
            WHERE occurred_at >= CURRENT_TIMESTAMP - make_interval(days => $1::integer)
              AND ($2::text = '' OR site = $2)
              AND ($3::text = '' OR category = $3)
              AND ($4::text = '' OR strpos(lower(request_id), lower($4)) > 0 OR strpos(lower(code), lower($4)) > 0)""",
            *filters,
        )
        history = _admin_history_paging(int(total_row["total"]) if total_row else 0, page)
        rows = await self.pg.fetch(
            f"""SELECT occurred_at, event::text AS event
            FROM {schema}.operation_incidents
            WHERE occurred_at >= CURRENT_TIMESTAMP - make_interval(days => $1::integer)
              AND ($2::text = '' OR site = $2)
              AND ($3::text = '' OR category = $3)
              AND ($4::text = '' OR strpos(lower(request_id), lower($4)) > 0 OR strpos(lower(code), lower($4)) > 0)
            ORDER BY occurred_at DESC, request_id DESC
            LIMIT $5 OFFSET $6""",
            *filters, ADMIN_HISTORY_PAGE_SIZE, (history["history_page"] - 1) * ADMIN_HISTORY_PAGE_SIZE,
        )
        return {
            **history,
            "items": [{**json.loads(row["event"]), "occurred_at": row["occurred_at"]} for row in rows],
        }

    # Đọc mapping từ cơ sở dữ liệu, khớp chính xác package và không dùng site mặc định khi thiếu.
    async def site_for_package(self, package_name):
        schema = self.pg.schema
        row = await self.pg.fetchrow(
            f"""SELECT site_key
            FROM {schema}.app_package_sites
            WHERE package_name = $1""",
            package_name,
        )
        return row["site_key"] if row else ""

    # Xóa phiên server khi đăng xuất; không đụng mapping tài khoản.
    async def delete(self, resource, identifier):
        if identifier:
            await self.redis.delete(self.key(resource, identifier))

    # Tra quyền Admin còn hiệu lực và mã đợt cấp quyền (grant_id) để đối chiếu phiên quản trị.
    async def get_active_admin_by_email(self, email):
        normalized_email = _normalize_email(email)
        if not normalized_email:
            return None
        row = await self.pg.fetchrow(
            f"""SELECT email, role, grant_id, created_by, created_at
                FROM {self.pg.schema}.admin_users
                WHERE email = $1""",
            normalized_email,
        )
        if not row:
            return None
        record = self._public_admin_account(row)
        record["grant_id"] = str(row["grant_id"] or "")
        return record

    # Liệt kê toàn bộ tài khoản Admin trong PostgreSQL theo thứ tự email cho tab Quản lý Admin.
    async def list_admin_accounts(self) -> list[dict]:
        rows = await self.pg.fetch(
            f"""SELECT email, role, created_by, created_at
                FROM {self.pg.schema}.admin_users
                ORDER BY email"""
        )
        return [self._public_admin_account(row) for row in rows]

    # Chuẩn hóa bản ghi tài khoản Admin từ PostgreSQL, chỉ trả metadata an toàn cho giao diện.
    @staticmethod
    def _public_admin_account(row) -> dict:
        created_at = row["created_at"]
        formatted_created_at = created_at.isoformat() if hasattr(created_at, "isoformat") else str(created_at or "")
        return {
            "email": row["email"],
            "role": row["role"],
            "created_by": str(row["created_by"] or ""),
            "created_at": formatted_created_at,
        }

    # Khóa bảng admin_users trong giao dịch để kiểm tra lại quyền super_admin và chống xóa cạnh tranh.
    @asynccontextmanager
    async def _admin_management_transaction(self, actor_email: str):
        normalized_actor = _normalize_email(actor_email)
        async with self.pg.transaction() as conn:
            # Hai super_admin có thể cùng bấm xóa lẫn nhau hoặc xóa cùng lúc; khóa bảng để giữ ít nhất một super_admin.
            await conn.execute(f"LOCK TABLE {self.pg.schema}.admin_users IN SHARE ROW EXCLUSIVE MODE")
            actor = await conn.fetchrow(
                f"""SELECT email
                    FROM {self.pg.schema}.admin_users
                    WHERE email = $1 AND role = 'super_admin'""",
                normalized_actor,
            )
            if not actor:
                raise AdminManagementForbidden
            yield conn, actor["email"]

    # Thêm tài khoản Admin/Super Admin với mã grant_id mới để tách biệt hẳn với phiên cũ trước khi xóa.
    async def create_admin_account(self, actor_email: str, email: str, role: str) -> dict | None:
        normalized_email = _normalize_email(email)
        grant_id = secrets.token_urlsafe(24)
        async with self._admin_management_transaction(actor_email) as (conn, actor):
            result = await conn.execute(
                f"""INSERT INTO {self.pg.schema}.admin_users (email, role, grant_id, created_by)
                    VALUES ($1, $2, $3, $4)
                    ON CONFLICT (email) DO NOTHING""",
                normalized_email, role, grant_id, actor,
            )
            if not affected_rows(result):
                return None
            row = await conn.fetchrow(
                f"""SELECT email, role, created_by, created_at
                    FROM {self.pg.schema}.admin_users
                    WHERE email = $1""",
                normalized_email,
            )
            return self._public_admin_account(row)

    # Xóa trực tiếp một tài khoản khỏi bảng admin_users; chặn tự xóa và chặn xóa super_admin cuối cùng.
    async def delete_admin_account(self, actor_email: str, target_email: str) -> bool:
        normalized_target = _normalize_email(target_email)
        async with self._admin_management_transaction(actor_email) as (conn, actor):
            # Không cho tự xóa chính mình để tránh mất quyền ngay giữa phiên quản trị đang mở.
            if normalized_target == actor:
                raise AdminSelfDeleteError
            target = await conn.fetchrow(
                f"""SELECT email, role
                    FROM {self.pg.schema}.admin_users
                    WHERE email = $1""",
                normalized_target,
            )
            if not target:
                return False
            # Đảm bảo hệ thống luôn còn ít nhất một tài khoản super_admin sau thao tác xóa.
            if target["role"] == "super_admin":
                supers = await conn.fetch(
                    f"""SELECT email
                        FROM {self.pg.schema}.admin_users
                        WHERE role = 'super_admin'"""
                )
                if len(supers) <= 1:
                    raise AdminLastSuperAdminError
            result = await conn.execute(
                f"""DELETE FROM {self.pg.schema}.admin_users
                    WHERE email = $1""",
                normalized_target,
            )
            return affected_rows(result) > 0

    # Đọc toàn bộ mã nhân viên theo tenant để ghép với UUID danh bạ đã xác minh quyền.
    async def employee_ids(self, tenant) -> dict[str, str]:
        schema = self.pg.schema
        clean_tenant = clean_pg_text(tenant)
        rows = await self.pg.fetch(
            f"""SELECT user_uuid, employee_id
            FROM {schema}.directory_employee_ids
            WHERE tenant = $1""",
            clean_tenant,
        )
        return {row["user_uuid"]: row["employee_id"] for row in rows}

    # Giữ mã nhân viên dưới dạng chuỗi để không mất các số 0 ở đầu.
    async def remember_employee_id(self, tenant, user, employee_id) -> None:
        await self.remember_employee_ids(tenant, [(user, employee_id)])

    # Nhập lô mã nhân viên đã xác minh trong một giao dịch upsert nguyên tử.
    async def remember_employee_ids(self, tenant, updates) -> None:
        clean_tenant = clean_pg_text(tenant)
        records = [
            (clean_tenant, clean_pg_text(user), clean_pg_text(employee_id))
            for user, employee_id in (updates or ())
        ]
        if not records:
            return
        schema = self.pg.schema
        await self.pg.executemany(
            f"""INSERT INTO {schema}.directory_employee_ids (tenant, user_uuid, employee_id)
            VALUES ($1, $2, $3)
            ON CONFLICT (tenant, user_uuid) DO UPDATE
            SET employee_id = EXCLUDED.employee_id""",
            records,
        )

    # Đọc hoặc chèn mapping danh tính trong PostgreSQL; trùng khóa duy nhất sẽ ném StorageConflictError.
    async def mapping(self, identity, tenant, value=None):
        schema = self.pg.schema
        clean_identity = normalize_pg_identity(identity)
        clean_tenant = clean_pg_text(tenant)
        select_query = f"""SELECT identity, tenant, user_uuid, username, managed
            FROM {schema}.identities
            WHERE identity = $1 AND tenant = $2"""
        if not value:
            row = await self.pg.fetchrow(select_query, clean_identity, clean_tenant)
            return _serialize_identity_row(row)
        clean_user_uuid = clean_pg_text(value["user_uuid"])
        clean_username = clean_pg_text(value["username"])
        async with self.pg.transaction() as conn:
            await conn.execute(
                f"""INSERT INTO {schema}.identities (identity, tenant, user_uuid, username, managed)
                VALUES ($1, $2, $3, $4, $5)""",
                clean_identity,
                clean_tenant,
                clean_user_uuid,
                clean_username,
                bool(value["managed"]),
            )
            row = await conn.fetchrow(select_query, clean_identity, clean_tenant)
            return _serialize_identity_row(row)

    # Tự chuyển liên kết sang issuer mới (vd dev.idp -> ssodev.idp) nếu trùng user_uuid và khác issuer; chặn 2 sub cùng issuer.
    async def migrate_issuer_mapping(self, identity, tenant, value):
        schema = self.pg.schema
        clean_identity = normalize_pg_identity(identity)
        clean_tenant = clean_pg_text(tenant)
        clean_user_uuid = clean_pg_text(value["user_uuid"])
        clean_username = clean_pg_text(value["username"])
        new_issuer = split_identity(clean_identity)[0]
        select_by_identity = f"""SELECT identity, tenant, user_uuid, username, managed
            FROM {schema}.identities
            WHERE identity = $1 AND tenant = $2"""
        async with self.pg.transaction() as conn:
            by_identity = await conn.fetchrow(select_by_identity + " FOR UPDATE", clean_identity, clean_tenant)
            if by_identity is not None:
                if by_identity["user_uuid"] != clean_user_uuid:
                    raise StorageConflictError("identity already linked to another user_uuid")
                if (
                    bool(by_identity["managed"]) != bool(value["managed"])
                    or by_identity["username"] != clean_username
                ):
                    await conn.execute(
                        f"""UPDATE {schema}.identities
                        SET username = $1, managed = $2
                        WHERE identity = $3 AND tenant = $4 AND user_uuid = $5""",
                        clean_username,
                        bool(value["managed"]),
                        clean_identity,
                        clean_tenant,
                        clean_user_uuid,
                    )
                row = await conn.fetchrow(select_by_identity, clean_identity, clean_tenant)
                return _serialize_identity_row(row)

            by_user = await conn.fetchrow(
                f"""SELECT identity, tenant, user_uuid, username, managed
                FROM {schema}.identities
                WHERE tenant = $1 AND user_uuid = $2 FOR UPDATE""",
                clean_tenant,
                clean_user_uuid,
            )
            if by_user is None:
                await conn.execute(
                    f"""INSERT INTO {schema}.identities (identity, tenant, user_uuid, username, managed)
                    VALUES ($1, $2, $3, $4, $5)""",
                    clean_identity,
                    clean_tenant,
                    clean_user_uuid,
                    clean_username,
                    bool(value["managed"]),
                )
            else:
                old_issuer = split_identity(by_user["identity"])[0]
                # Hai subject khác nhau thuộc cùng một issuer tuyệt đối không được chiếm cùng user_uuid.
                if old_issuer == new_issuer:
                    raise StorageConflictError("same issuer subject conflict for user_uuid")
                status = await conn.execute(
                    f"""UPDATE {schema}.identities
                    SET identity = $1, username = $2, managed = $3
                    WHERE tenant = $4 AND user_uuid = $5 AND identity = $6""",
                    clean_identity,
                    clean_username,
                    bool(value["managed"]),
                    clean_tenant,
                    clean_user_uuid,
                    by_user["identity"],
                )
                if affected_rows(status) != 1:
                    raise StorageConflictError("failed to migrate issuer mapping")
            row = await conn.fetchrow(select_by_identity, clean_identity, clean_tenant)
            return _serialize_identity_row(row)

    # Tra liên kết hiện có theo user_uuid trong tenant để phát hiện xung đột cùng issuer trước khi đổi mật khẩu.
    async def user_mapping(self, tenant, user_uuid):
        schema = self.pg.schema
        row = await self.pg.fetchrow(
            f"""SELECT identity, tenant, user_uuid, username, managed
            FROM {schema}.identities
            WHERE tenant = $1 AND user_uuid = $2""",
            clean_pg_text(tenant),
            clean_pg_text(user_uuid),
        )
        return _serialize_identity_row(row)

    # Thay binding cũ theo UUID kỳ vọng với điều kiện khớp dòng để không ghi đè sửa đổi đồng thời.
    async def replace_mapping(self, identity, tenant, expected_user_uuid, value) -> None:
        schema = self.pg.schema
        status = await self.pg.execute(
            f"""UPDATE {schema}.identities
            SET user_uuid = $1, username = $2, managed = $3
            WHERE identity = $4 AND tenant = $5 AND user_uuid = $6""",
            clean_pg_text(value["user_uuid"]),
            clean_pg_text(value["username"]),
            bool(value["managed"]),
            normalize_pg_identity(identity),
            clean_pg_text(tenant),
            clean_pg_text(expected_user_uuid),
        )
        if affected_rows(status) != 1:
            from oidc import fail
            fail("WAZO_MAPPING_CHANGED", "Liên kết tài khoản vừa thay đổi; vui lòng đăng nhập lại.", 409)

    # Đọc yêu cầu phê duyệt đăng nhập Single ID theo tenant và email đã chuẩn hóa.
    async def get_registration_approval(self, tenant, email):
        clean_tenant = clean_pg_text(tenant)
        clean_email = _normalize_email(email)
        if not clean_tenant or not clean_email:
            return None
        schema = self.pg.schema
        row = await self.pg.fetchrow(
            f"""SELECT *
            FROM {schema}.sso_registration_requests
            WHERE tenant = $1 AND email = $2""",
            clean_tenant,
            clean_email,
        )
        return _serialize_approval_row(row)

    # Tạo hoặc cập nhật hồ sơ chờ duyệt mà không ghi đè trạng thái đã phê duyệt trước đó.
    async def upsert_pending_approval(self, tenant, email, profile, identity):
        clean_tenant = clean_pg_text(tenant)
        clean_email = _normalize_email(email)
        if not clean_tenant or not clean_email:
            raise ValueError("Cần tenant và email hợp lệ để lưu yêu cầu phê duyệt.")
        info = profile or {}
        name = clean_pg_text(info.get("name")).strip() or clean_email
        firstname = clean_pg_text(info.get("firstname")).strip()
        lastname = clean_pg_text(info.get("lastname")).strip()
        department = clean_pg_text(info.get("department")).strip()
        employee_id = clean_pg_text(info.get("employee_id")).strip()
        clean_identity = normalize_pg_identity(identity)
        now = datetime.now(timezone.utc).isoformat()
        schema = self.pg.schema
        async with self.pg.transaction() as conn:
            await conn.execute(
                f"""INSERT INTO {schema}.sso_registration_requests (
                    email, tenant, name, firstname, lastname, department, employee_id,
                    identity, approved, created_at, updated_at, approved_at, approved_by
                ) VALUES ($1, $2, $3, $4, $5, $6, $7, $8, FALSE, $9, $10, '', '')
                ON CONFLICT (tenant, email) DO UPDATE SET
                    name = EXCLUDED.name,
                    firstname = EXCLUDED.firstname,
                    lastname = EXCLUDED.lastname,
                    department = EXCLUDED.department,
                    employee_id = EXCLUDED.employee_id,
                    identity = EXCLUDED.identity,
                    updated_at = EXCLUDED.updated_at""",
                clean_email,
                clean_tenant,
                name,
                firstname,
                lastname,
                department,
                employee_id,
                clean_identity,
                now,
                now,
            )
            row = await conn.fetchrow(
                f"""SELECT *
                FROM {schema}.sso_registration_requests
                WHERE tenant = $1 AND email = $2""",
                clean_tenant,
                clean_email,
            )
            return _serialize_approval_row(row)

    # Liệt kê yêu cầu phê duyệt theo một tenant, nhiều tenant (sequence/set) hoặc toàn bộ tenant khi tenant=None.
    async def list_registration_approvals(self, tenant=None):
        schema = self.pg.schema
        if tenant is None:
            rows = await self.pg.fetch(
                f"""SELECT *
                FROM {schema}.sso_registration_requests
                ORDER BY approved ASC, updated_at DESC, created_at DESC, email ASC"""
            )
            return [_serialize_approval_row(row) for row in rows]
        if isinstance(tenant, str):
            clean_tenant = clean_pg_text(tenant)
            if not clean_tenant:
                return []
            rows = await self.pg.fetch(
                f"""SELECT *
                FROM {schema}.sso_registration_requests
                WHERE tenant = $1
                ORDER BY approved ASC, updated_at DESC, created_at DESC, email ASC""",
                clean_tenant,
            )
            return [_serialize_approval_row(row) for row in rows]
        clean_tenants = _normalize_filter_values(tenant)
        if not clean_tenants:
            return []
        rows = await self.pg.fetch(
            f"""SELECT *
            FROM {schema}.sso_registration_requests
            WHERE tenant = ANY($1::text[])
            ORDER BY approved ASC, updated_at DESC, created_at DESC, email ASC""",
            clean_tenants,
        )
        return [_serialize_approval_row(row) for row in rows]

    # Đọc hàng chờ theo site cùng một trang lịch sử đã phê duyệt hoặc đã từ chối.
    async def list_registration_approval_page(self, tenants, history_page, keyword="", *, rejected=False):
        if not tenants:
            return [], _admin_history_paging(0, history_page)
        schema = self.pg.schema
        pending = await self.pg.fetch(
            f"""SELECT *
            FROM {schema}.sso_registration_requests
            WHERE tenant = ANY($1::text[]) AND approved = FALSE
            ORDER BY updated_at DESC, created_at DESC, email ASC, tenant ASC""",
            tenants,
        )
        if rejected:
            history, paging = await self._list_registration_rejection_page(tenants, history_page, keyword)
            return [_serialize_approval_row(row) for row in pending] + history, paging
        count = await self.pg.fetchrow(
            f"""SELECT COUNT(*) AS total
            FROM {schema}.sso_registration_requests
            WHERE tenant = ANY($1::text[]) AND approved = TRUE
              AND (
                  STRPOS(LOWER(email), LOWER($2)) > 0
                  OR STRPOS(LOWER(name), LOWER($2)) > 0
                  OR STRPOS(employee_id, $2) > 0
              )""",
            tenants,
            keyword,
        )
        paging = _admin_history_paging(count["total"], history_page)
        history = await self.pg.fetch(
            f"""SELECT *
            FROM {schema}.sso_registration_requests
            WHERE tenant = ANY($1::text[]) AND approved = TRUE
              AND (
                  STRPOS(LOWER(email), LOWER($2)) > 0
                  OR STRPOS(LOWER(name), LOWER($2)) > 0
                  OR STRPOS(employee_id, $2) > 0
              )
            ORDER BY updated_at DESC, created_at DESC, email ASC, tenant ASC
            LIMIT $3 OFFSET $4""",
            tenants,
            keyword,
            ADMIN_HISTORY_PAGE_SIZE,
            (paging["history_page"] - 1) * ADMIN_HISTORY_PAGE_SIZE,
        )
        return [_serialize_approval_row(row) for row in [*pending, *history]], paging

    # Tìm và chia trang các lần từ chối theo site, kể cả khi cùng email gửi lại yêu cầu mới.
    async def _list_registration_rejection_page(self, tenants, history_page, keyword):
        schema = self.pg.schema
        count = await self.pg.fetchrow(
            f"""SELECT COUNT(*) AS total
            FROM {schema}.sso_registration_rejections
            WHERE tenant = ANY($1::text[])
              AND (
                  STRPOS(LOWER(email), LOWER($2)) > 0
                  OR STRPOS(LOWER(name), LOWER($2)) > 0
                  OR STRPOS(employee_id, $2) > 0
              )""",
            tenants,
            keyword,
        )
        paging = _admin_history_paging(count["total"], history_page)
        rows = await self.pg.fetch(
            f"""SELECT *
            FROM {schema}.sso_registration_rejections
            WHERE tenant = ANY($1::text[])
              AND (
                  STRPOS(LOWER(email), LOWER($2)) > 0
                  OR STRPOS(LOWER(name), LOWER($2)) > 0
                  OR STRPOS(employee_id, $2) > 0
              )
            ORDER BY rejected_at DESC, id ASC
            LIMIT $3 OFFSET $4""",
            tenants,
            keyword,
            ADMIN_HISTORY_PAGE_SIZE,
            (paging["history_page"] - 1) * ADMIN_HISTORY_PAGE_SIZE,
        )
        return [{**_serialize_approval_row(row), "rejected": True} for row in rows], paging

    # Đổi trạng thái hồ sơ đã tồn tại; Android chỉ cập nhật hồ sơ còn chờ để giữ người duyệt cũ.
    async def set_registration_approved(self, tenant, email, approved_by, approved=True, *, only_pending=False):
        clean_tenant = clean_pg_text(tenant)
        clean_email = _normalize_email(email)
        if not clean_tenant or not clean_email:
            return None
        now = datetime.now(timezone.utc).isoformat()
        approved_flag = bool(approved)
        approved_at = now if approved_flag else ""
        actor = clean_pg_text(approved_by).strip() if approved_flag else ""
        previous_states = [False] if only_pending else [False, True]
        schema = self.pg.schema
        async with self.pg.transaction() as conn:
            # Lọc trạng thái ngay khi ghi để hai lượt duyệt đồng thời không ghi đè người đã duyệt.
            status = await conn.execute(
                f"""UPDATE {schema}.sso_registration_requests
                SET approved = $1, approved_by = $2, approved_at = $3, updated_at = $4
                WHERE tenant = $5 AND email = $6 AND approved = ANY($7::boolean[])""",
                approved_flag,
                actor,
                approved_at,
                now,
                clean_tenant,
                clean_email,
                previous_states,
            )
            if affected_rows(status) != 1:
                return None
            row = await conn.fetchrow(
                f"""SELECT *
                FROM {schema}.sso_registration_requests
                WHERE tenant = $1 AND email = $2""",
                clean_tenant,
                clean_email,
            )
            return _serialize_approval_row(row)

    # Lưu lịch sử và gỡ hồ sơ chờ trong cùng giao dịch để lần đăng nhập mới có thể gửi yêu cầu khác.
    async def reject_registration_approval(self, tenant, email, reviewer) -> bool:
        clean_tenant = clean_pg_text(tenant)
        clean_email = _normalize_email(email)
        if not clean_tenant or not clean_email:
            return False
        schema = self.pg.schema
        async with self.pg.transaction() as conn:
            # Chỉ khóa hồ sơ còn chờ để thao tác từ màn hình cũ không gỡ một hồ sơ vừa được duyệt.
            pending = await conn.fetchrow(
                f"""SELECT *
                FROM {schema}.sso_registration_requests
                WHERE tenant = $1 AND email = $2 AND approved = FALSE
                FOR UPDATE""",
                clean_tenant,
                clean_email,
            )
            if pending is None:
                return False
            await conn.execute(
                f"""INSERT INTO {schema}.sso_registration_rejections (
                    id, tenant, email, name, department, employee_id, created_at, rejected_at, rejected_by
                ) VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9)""",
                str(uuid4()),
                clean_tenant,
                clean_email,
                pending["name"],
                pending["department"],
                pending["employee_id"],
                pending["created_at"],
                datetime.now(timezone.utc).isoformat(),
                clean_pg_text(reviewer).strip(),
            )
            await conn.execute(
                f"""DELETE FROM {schema}.sso_registration_requests
                WHERE tenant = $1 AND email = $2""",
                clean_tenant,
                clean_email,
            )
            return True

    # Đọc bản ghi phân bổ site hiện tại của một danh tính Single ID; trả None nếu chưa gán site.
    async def get_site_assignment(self, identity):
        clean_identity = normalize_pg_identity(identity)
        if not clean_identity:
            return None
        schema = self.pg.schema
        row = await self.pg.fetchrow(
            f"""SELECT *
            FROM {schema}.user_site_assignments
            WHERE identity = $1""",
            clean_identity,
        )
        return _serialize_row_dict(row)

    # Tra cứu phân bổ site theo email đã chuẩn hóa (dùng cho luồng App không có IdP identity).
    async def get_site_assignment_by_email(self, email):
        clean_email = _normalize_email(email)
        if not clean_email:
            return None
        schema = self.pg.schema
        row = await self.pg.fetchrow(
            f"""SELECT *
            FROM {schema}.user_site_assignments
            WHERE email = $1
            ORDER BY updated_at DESC, created_at DESC, identity ASC""",
            clean_email,
        )
        return _serialize_row_dict(row)

    # Tạo hoặc cập nhật phân bổ site hiện tại của người dùng trong một giao dịch nguyên tử.
    async def upsert_site_assignment(
        self,
        identity,
        email,
        site_key,
        tenant_uuid,
        user_uuid="",
        *,
        status="active",
    ):
        clean_identity = normalize_pg_identity(identity)
        clean_email = _normalize_email(email)
        clean_site_key = clean_pg_text(site_key).strip().lower()
        clean_tenant = clean_pg_text(tenant_uuid).strip()
        clean_user_uuid = clean_pg_text(user_uuid).strip()
        clean_status = clean_pg_text(status).strip() or "active"
        # Bắt buộc đủ identity, site_key và tenant_uuid để không tạo bản ghi định tuyến site mồ côi.
        if not clean_identity or not clean_site_key or not clean_tenant:
            raise ValueError("Cần identity, site_key và tenant_uuid hợp lệ để lưu phân bổ site.")
        now = datetime.now(timezone.utc).isoformat()
        schema = self.pg.schema
        async with self.pg.transaction() as conn:
            await conn.execute(
                f"""INSERT INTO {schema}.user_site_assignments (
                    identity, email, site_key, tenant_uuid, user_uuid, status, created_at, updated_at
                ) VALUES ($1, $2, $3, $4, $5, $6, $7, $8)
                ON CONFLICT (identity) DO UPDATE SET
                    email = EXCLUDED.email,
                    site_key = EXCLUDED.site_key,
                    tenant_uuid = EXCLUDED.tenant_uuid,
                    user_uuid = EXCLUDED.user_uuid,
                    status = EXCLUDED.status,
                    updated_at = EXCLUDED.updated_at""",
                clean_identity,
                clean_email,
                clean_site_key,
                clean_tenant,
                clean_user_uuid,
                clean_status,
                now,
                now,
            )
            row = await conn.fetchrow(
                f"""SELECT *
                FROM {schema}.user_site_assignments
                WHERE identity = $1""",
                clean_identity,
            )
            return _serialize_row_dict(row)

    # Đọc yêu cầu chuyển site đang mở (pending hoặc migration_partial) của một danh tính.
    async def get_open_site_change_request(self, identity):
        clean_identity = normalize_pg_identity(identity)
        if not clean_identity:
            return None
        schema = self.pg.schema
        row = await self.pg.fetchrow(
            f"""SELECT *
            FROM {schema}.site_change_requests
            WHERE identity = $1 AND status IN ('pending', 'migration_partial')""",
            clean_identity,
        )
        return _serialize_row_dict(row)

    # Đọc chi tiết một yêu cầu chuyển site theo mã request_id.
    async def get_site_change_request(self, request_id):
        clean_id = clean_pg_text(request_id).strip()
        if not clean_id:
            return None
        schema = self.pg.schema
        row = await self.pg.fetchrow(
            f"""SELECT *
            FROM {schema}.site_change_requests
            WHERE id = $1""",
            clean_id,
        )
        return _serialize_row_dict(row)

    # Tạo yêu cầu chuyển site mới hoặc trả lại yêu cầu đang mở trùng tuyến (from_site, to_site); xung đột tuyến khác ném StorageConflictError.
    async def create_or_get_site_change_request(
        self,
        identity,
        profile,
        from_site,
        to_site,
        reason="",
    ) -> tuple[dict, bool]:
        clean_identity = normalize_pg_identity(identity)
        clean_from = clean_pg_text(from_site).strip().lower()
        clean_to = clean_pg_text(to_site).strip().lower()
        info = profile or {}
        clean_email = _normalize_email(info.get("email"))
        if not clean_identity or not clean_email or not clean_from or not clean_to:
            raise ValueError("Cần identity, email, from_site và to_site hợp lệ để tạo yêu cầu chuyển site.")
        # Không cho tạo yêu cầu chuyển tới chính site hiện tại.
        if clean_from == clean_to:
            raise ValueError("Site đích phải khác site hiện tại.")
        name = clean_pg_text(info.get("name")).strip() or clean_email
        firstname = clean_pg_text(info.get("firstname")).strip()
        lastname = clean_pg_text(info.get("lastname")).strip()
        department = clean_pg_text(info.get("department")).strip()
        employee_id = clean_pg_text(info.get("employee_id")).strip()
        clean_reason = clean_pg_text(reason).strip()
        now = datetime.now(timezone.utc).isoformat()
        schema = self.pg.schema
        async with self.pg.transaction() as conn:
            existing = await conn.fetchrow(
                f"""SELECT *
                FROM {schema}.site_change_requests
                WHERE identity = $1 AND status IN ('pending', 'migration_partial')
                FOR UPDATE""",
                clean_identity,
            )
            if existing is not None:
                if existing["from_site"] == clean_from and existing["to_site"] == clean_to:
                    return _serialize_row_dict(existing), False
                raise StorageConflictError("Đã tồn tại yêu cầu chuyển site đang xử lý cho danh tính này.")

            request_id = str(uuid4())
            await conn.execute(
                f"""INSERT INTO {schema}.site_change_requests (
                    id, identity, email, name, firstname, lastname, department, employee_id,
                    from_site, to_site, reason, status, error_detail,
                    created_at, updated_at, reviewed_at, reviewed_by
                ) VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11, 'pending', '', $12, $13, '', '')""",
                request_id,
                clean_identity,
                clean_email,
                name,
                firstname,
                lastname,
                department,
                employee_id,
                clean_from,
                clean_to,
                clean_reason,
                now,
                now,
            )
            row = await conn.fetchrow(
                f"""SELECT *
                FROM {schema}.site_change_requests
                WHERE id = $1""",
                request_id,
            )
            return _serialize_row_dict(row), True

    # Liệt kê các yêu cầu chuyển site theo tất cả trạng thái, một trạng thái hoặc danh sách trạng thái.
    async def list_site_change_requests(self, status=None):
        schema = self.pg.schema
        if status is None or (isinstance(status, str) and not clean_pg_text(status).strip()):
            rows = await self.pg.fetch(
                f"""SELECT *
                FROM {schema}.site_change_requests
                ORDER BY updated_at DESC, created_at DESC, id ASC"""
            )
            return [_serialize_row_dict(row) for row in rows]
        statuses = _normalize_filter_values(status, split_comma=True)
        if not statuses:
            return []
        if len(statuses) == 1:
            rows = await self.pg.fetch(
                f"""SELECT *
                FROM {schema}.site_change_requests
                WHERE status = $1
                ORDER BY updated_at DESC, created_at DESC, id ASC""",
                statuses[0],
            )
            return [_serialize_row_dict(row) for row in rows]
        rows = await self.pg.fetch(
            f"""SELECT *
            FROM {schema}.site_change_requests
            WHERE status = ANY($1::text[])
            ORDER BY updated_at DESC, created_at DESC, id ASC""",
            statuses,
        )
        return [_serialize_row_dict(row) for row in rows]

    # Giữ hàng chờ và lọc lịch sử các trạng thái đã xử lý trước khi chia trang.
    async def list_site_change_page(self, statuses, history_page, keyword=""):
        schema = self.pg.schema
        pending_statuses = [status for status in ("pending", "migration_partial") if not statuses or status in statuses]
        history_statuses = [status for status in ("approved", "rejected") if not statuses or status in statuses]
        pending = await self.pg.fetch(
            f"""SELECT *
            FROM {schema}.site_change_requests
            WHERE status = ANY($1::text[])
            ORDER BY updated_at DESC, created_at DESC, id ASC""",
            pending_statuses,
        )
        count = await self.pg.fetchrow(
            f"""SELECT COUNT(*) AS total
            FROM {schema}.site_change_requests
            WHERE status = ANY($1::text[])
              AND (
                  STRPOS(LOWER(email), LOWER($2)) > 0
                  OR STRPOS(LOWER(name), LOWER($2)) > 0
                  OR STRPOS(employee_id, $2) > 0
              )""",
            history_statuses,
            keyword,
        )
        paging = _admin_history_paging(count["total"], history_page)
        history = await self.pg.fetch(
            f"""SELECT *
            FROM {schema}.site_change_requests
            WHERE status = ANY($1::text[])
              AND (
                  STRPOS(LOWER(email), LOWER($2)) > 0
                  OR STRPOS(LOWER(name), LOWER($2)) > 0
                  OR STRPOS(employee_id, $2) > 0
              )
            ORDER BY updated_at DESC, created_at DESC, id ASC
            LIMIT $3 OFFSET $4""",
            history_statuses,
            keyword,
            ADMIN_HISTORY_PAGE_SIZE,
            (paging["history_page"] - 1) * ADMIN_HISTORY_PAGE_SIZE,
        )
        return [_serialize_row_dict(row) for row in [*pending, *history]], paging

    # Cập nhật trạng thái yêu cầu chuyển site có kiểm tra điều kiện trạng thái nguồn (from_status) để tránh ghi đè đồng thời.
    async def update_site_change_status(
        self,
        request_id,
        *,
        status,
        reviewed_by="",
        error_detail="",
        from_status=None,
    ):
        clean_id = clean_pg_text(request_id).strip()
        clean_status = clean_pg_text(status).strip()
        if not clean_id:
            return None
        if not clean_status:
            raise ValueError("Trạng thái yêu cầu chuyển site không được rỗng.")
        clean_reviewer = clean_pg_text(reviewed_by).strip()
        clean_error = clean_pg_text(error_detail).strip()
        now = datetime.now(timezone.utc).isoformat()
        expected_statuses = None
        if from_status is not None:
            expected_statuses = _normalize_filter_values(from_status, split_comma=True)
            if not expected_statuses:
                return None

        update_review_meta = bool(clean_reviewer) or clean_status in ("approved", "rejected")
        schema = self.pg.schema
        async with self.pg.transaction() as conn:
            if update_review_meta:
                if expected_statuses is None:
                    cmd_status = await conn.execute(
                        f"""UPDATE {schema}.site_change_requests
                        SET status = $1, error_detail = $2, reviewed_by = $3, reviewed_at = $4, updated_at = $5
                        WHERE id = $6""",
                        clean_status,
                        clean_error,
                        clean_reviewer,
                        now,
                        now,
                        clean_id,
                    )
                elif len(expected_statuses) == 1:
                    cmd_status = await conn.execute(
                        f"""UPDATE {schema}.site_change_requests
                        SET status = $1, error_detail = $2, reviewed_by = $3, reviewed_at = $4, updated_at = $5
                        WHERE id = $6 AND status = $7""",
                        clean_status,
                        clean_error,
                        clean_reviewer,
                        now,
                        now,
                        clean_id,
                        expected_statuses[0],
                    )
                else:
                    cmd_status = await conn.execute(
                        f"""UPDATE {schema}.site_change_requests
                        SET status = $1, error_detail = $2, reviewed_by = $3, reviewed_at = $4, updated_at = $5
                        WHERE id = $6 AND status = ANY($7::text[])""",
                        clean_status,
                        clean_error,
                        clean_reviewer,
                        now,
                        now,
                        clean_id,
                        expected_statuses,
                    )
            else:
                if expected_statuses is None:
                    cmd_status = await conn.execute(
                        f"""UPDATE {schema}.site_change_requests
                        SET status = $1, error_detail = $2, updated_at = $3
                        WHERE id = $4""",
                        clean_status,
                        clean_error,
                        now,
                        clean_id,
                    )
                elif len(expected_statuses) == 1:
                    cmd_status = await conn.execute(
                        f"""UPDATE {schema}.site_change_requests
                        SET status = $1, error_detail = $2, updated_at = $3
                        WHERE id = $4 AND status = $5""",
                        clean_status,
                        clean_error,
                        now,
                        clean_id,
                        expected_statuses[0],
                    )
                else:
                    cmd_status = await conn.execute(
                        f"""UPDATE {schema}.site_change_requests
                        SET status = $1, error_detail = $2, updated_at = $3
                        WHERE id = $4 AND status = ANY($5::text[])""",
                        clean_status,
                        clean_error,
                        now,
                        clean_id,
                        expected_statuses,
                    )
            if affected_rows(cmd_status) != 1:
                return None
            row = await conn.fetchrow(
                f"""SELECT *
                FROM {schema}.site_change_requests
                WHERE id = $1""",
                clean_id,
            )
            return _serialize_row_dict(row)

    # Xóa sạch dữ liệu của người dùng tại tenant cũ trong một giao dịch khi chuyển sang site mới.
    async def purge_tenant_user_data(
        self,
        tenant_uuid,
        *,
        identity="",
        user_uuid="",
        email="",
        remove_site_assignment=False,
    ) -> dict[str, int]:
        clean_tenant = clean_pg_text(tenant_uuid).strip()
        if not clean_tenant:
            raise ValueError("Cần tenant_uuid hợp lệ để dọn dữ liệu tenant cũ.")
        clean_identity = normalize_pg_identity(identity)
        clean_user_uuid = clean_pg_text(user_uuid).strip()
        clean_email = _normalize_email(email)
        schema = self.pg.schema
        deleted = {
            "identities": 0,
            "directory_employee_ids": 0,
            "saved_call_groups": 0,
            "sso_registration_requests": 0,
        }
        async with self.pg.transaction() as conn:
            if clean_identity:
                res = await conn.execute(
                    f"""DELETE FROM {schema}.identities
                    WHERE tenant = $1 AND identity = $2""",
                    clean_tenant,
                    clean_identity,
                )
                deleted["identities"] += affected_rows(res)
            if clean_user_uuid:
                res = await conn.execute(
                    f"""DELETE FROM {schema}.identities
                    WHERE tenant = $1 AND user_uuid = $2""",
                    clean_tenant,
                    clean_user_uuid,
                )
                deleted["identities"] += affected_rows(res)
                res_emp = await conn.execute(
                    f"""DELETE FROM {schema}.directory_employee_ids
                    WHERE tenant = $1 AND user_uuid = $2""",
                    clean_tenant,
                    clean_user_uuid,
                )
                deleted["directory_employee_ids"] += affected_rows(res_emp)
                res_grp = await conn.execute(
                    f"""DELETE FROM {schema}.saved_call_groups
                    WHERE tenant = $1 AND owner = $2""",
                    clean_tenant,
                    clean_user_uuid,
                )
                deleted["saved_call_groups"] += affected_rows(res_grp)
            if clean_email:
                res_req = await conn.execute(
                    f"""DELETE FROM {schema}.sso_registration_requests
                    WHERE tenant = $1 AND email = $2""",
                    clean_tenant,
                    clean_email,
                )
                deleted["sso_registration_requests"] += affected_rows(res_req)
            if remove_site_assignment:
                if clean_identity:
                    res_req = await conn.execute(
                        f"""DELETE FROM {schema}.sso_registration_requests
                        WHERE tenant = $1 AND identity = $2""",
                        clean_tenant, clean_identity,
                    )
                    deleted["sso_registration_requests"] += affected_rows(res_req)
                # Gỡ liên kết site nguồn và đóng yêu cầu đang chờ, giữ lịch sử đã xử lý.
                await conn.execute(
                    f"""UPDATE {schema}.site_change_requests AS r
                    SET status = 'rejected', error_detail = '', updated_at = CURRENT_TIMESTAMP::text
                    WHERE r.status = 'pending' AND r.identity IN (
                        SELECT a.identity FROM {schema}.user_site_assignments AS a
                        WHERE a.tenant_uuid = $1 AND a.user_uuid = $2
                    )""",
                    clean_tenant, clean_user_uuid,
                )
                await conn.execute(
                    f"""DELETE FROM {schema}.user_site_assignments
                    WHERE tenant_uuid = $1 AND user_uuid = $2""",
                    clean_tenant, clean_user_uuid,
                )
                # Gỡ UUID khỏi nhóm của người khác và xóa nhóm còn dưới hai thành viên.
                await conn.execute(
                    f"""WITH remaining AS (
                        SELECT g.id,
                               jsonb_agg(m.value ORDER BY m.ordinality)
                                   FILTER (WHERE m.value <> $2) AS members
                        FROM {schema}.saved_call_groups AS g
                        CROSS JOIN LATERAL jsonb_array_elements_text(g.members::jsonb)
                            WITH ORDINALITY AS m(value, ordinality)
                        WHERE g.tenant = $1
                        GROUP BY g.id
                        HAVING bool_or(m.value = $2)
                    ), removed AS (
                        DELETE FROM {schema}.saved_call_groups AS g USING remaining AS r
                        WHERE g.id = r.id AND COALESCE(jsonb_array_length(r.members), 0) < 2
                    )
                    UPDATE {schema}.saved_call_groups AS g SET members = r.members::text
                    FROM remaining AS r
                    WHERE g.id = r.id AND jsonb_array_length(r.members) >= 2""",
                    clean_tenant, clean_user_uuid,
                )
        return deleted

    # Liệt kê toàn bộ các bản phát hành APK từ mới nhất đến cũ nhất để hiển thị trên cổng Admin.
    async def list_app_releases(self) -> list[dict]:
        schema = self.pg.schema
        rows = await self.pg.fetch(
            f"""SELECT id, version_code, version_name, file_name, original_name,
                       file_size, sha256, release_notes, force_update, created_by, created_at
            FROM {schema}.app_releases
            ORDER BY created_at DESC, id DESC"""
        )
        return [_serialize_app_release_row(row) for row in rows]

    # Tra cứu một bản phát hành APK theo mã id; trả None nếu id rỗng hoặc không tồn tại.
    async def get_app_release(self, release_id):
        clean_id = clean_pg_text(release_id).strip()
        if not clean_id:
            return None
        schema = self.pg.schema
        row = await self.pg.fetchrow(
            f"""SELECT id, version_code, version_name, file_name, original_name,
                       file_size, sha256, release_notes, force_update, created_by, created_at
            FROM {schema}.app_releases
            WHERE id = $1""",
            clean_id,
        )
        return _serialize_app_release_row(row)

    # Lấy bản phát hành APK mới nhất theo thời điểm phát hành giảm dần; trả None khi chưa có bản nào.
    async def get_latest_app_release(self):
        schema = self.pg.schema
        row = await self.pg.fetchrow(
            f"""SELECT id, version_code, version_name, file_name, original_name,
                       file_size, sha256, release_notes, force_update, created_by, created_at
            FROM {schema}.app_releases
            ORDER BY created_at DESC, id DESC"""
        )
        return _serialize_app_release_row(row)

    # Lưu bản ghi phát hành APK mới vào PostgreSQL trong giao dịch nguyên tử và trả bản ghi vừa chèn.
    async def create_app_release(self, record: dict) -> dict:
        data = record or {}
        raw_version_code = data.get("version_code")
        raw_file_size = data.get("file_size")
        # Trong Python bool kế thừa int nên phải chặn trước để tránh lưu nhầm True/False thành 1/0.
        if isinstance(raw_version_code, bool) or isinstance(raw_file_size, bool):
            raise ValueError("version_code và file_size phải là số nguyên dương.")
        version_code = int(raw_version_code or 0)
        file_size = int(raw_file_size or 0)
        version_name = clean_pg_text(data.get("version_name")).strip()
        file_name = clean_pg_text(data.get("file_name")).strip()
        original_name = clean_pg_text(data.get("original_name") or "").strip()
        sha256 = clean_pg_text(data.get("sha256")).strip().lower()
        release_notes = clean_pg_text(data.get("release_notes") or "").strip()
        force_update = bool(data.get("force_update"))
        created_by = clean_pg_text(data.get("created_by") or "").strip()

        # Kiểm tra dữ liệu tối thiểu để không lưu bản phát hành rỗng hoặc trỏ tới file không xác định.
        if version_code <= 0 or file_size <= 0 or not version_name or not file_name or not sha256:
            raise ValueError("Thiếu thông tin hợp lệ của bản phát hành APK.")

        default_id, default_created_at = _next_release_id_and_timestamp()
        release_id = clean_pg_text(data.get("id")).strip() or default_id
        created_at = clean_pg_text(data.get("created_at")).strip() or default_created_at

        schema = self.pg.schema
        async with self.pg.transaction() as conn:
            await conn.execute(
                f"""INSERT INTO {schema}.app_releases (
                    id, version_code, version_name, file_name, original_name,
                    file_size, sha256, release_notes, force_update, created_by, created_at
                ) VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11)""",
                release_id,
                version_code,
                version_name,
                file_name,
                original_name,
                file_size,
                sha256,
                release_notes,
                force_update,
                created_by,
                created_at,
            )
            row = await conn.fetchrow(
                f"""SELECT id, version_code, version_name, file_name, original_name,
                           file_size, sha256, release_notes, force_update, created_by, created_at
                FROM {schema}.app_releases
                WHERE id = $1""",
                release_id,
            )
            return _serialize_app_release_row(row)

    # Xóa một bản phát hành APK theo id khỏi PostgreSQL; trả True nếu có đúng bản ghi bị xóa.
    async def delete_app_release(self, release_id) -> bool:
        clean_id = clean_pg_text(release_id).strip()
        if not clean_id:
            return False
        schema = self.pg.schema
        status = await self.pg.execute(
            f"""DELETE FROM {schema}.app_releases
            WHERE id = $1""",
            clean_id,
        )
        return affected_rows(status) > 0
