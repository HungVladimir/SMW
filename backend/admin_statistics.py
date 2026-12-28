"""Tổng hợp hoạt động theo ngày và trạng thái đăng ký thoại cho Admin."""

import asyncio
from contextlib import asynccontextmanager
from datetime import datetime, time, timedelta, timezone
import logging
from uuid import UUID

from fastapi import HTTPException

from oidc import fail
from postgres_store import StorageDatabaseUnavailable
from wazo_directory_db import DirectoryDatabaseUnavailable

STATISTICS_SITE_KEYS = ("v1", "v3")
VIETNAM_TIME = timezone(timedelta(hours=7))
REPORT_MAX_DAYS = 366
WEB_COUNTS = {"web_visits": 0, "web_online": 0}
ANDROID_COUNTS = {"android_logins": 0}
ONLINE_COUNTS = {"users_online": 0}
CALL_COUNTS = {"total_calls": 0, "outgoing_calls": 0, "answered_calls": 0, "missed_calls": 0}
ACCOUNT_SAMPLE_INTERVAL = timedelta(minutes=5)
ACCOUNT_CLOSE_MARGIN = timedelta(seconds=10)
logger = logging.getLogger("uvicorn.error")


# Dùng site đang được cấu hình. Tất cả chỉ bao gồm hai site trong phạm vi báo cáo.
def statistics_sites(settings, site_key):
    sites = [site for site in settings.get_sites() if site.key in STATISTICS_SITE_KEYS and site.tenant_uuid]
    if site_key != "all":
        sites = [site for site in sites if site.key == site_key]
        if not sites:
            fail("SITE_INVALID", "Site đã chọn không tồn tại trong cấu hình hệ thống.", 400)
    return sites


# Chuẩn hóa bộ lọc mới, đồng thời nhận tham số một ngày từ giao diện cũ.
def statistics_range(day, start_day, end_day):
    today = datetime.now(VIETNAM_TIME).date()
    if start_day is None and end_day is None:
        start_day = end_day = day or today
    if (start_day is None or end_day is None or start_day > end_day or end_day > today
            or (end_day - start_day).days >= REPORT_MAX_DAYS):
        fail("STATISTICS_RANGE_INVALID", "Khoảng ngày không hợp lệ hoặc vượt giới hạn 366 ngày.", 400)
    return start_day, end_day


# Đọc một nhóm số liệu CDR độc lập để lỗi truy vấn thời lượng không che các số đếm đang hoạt động.
async def read_cdr_statistics(query, tenants, start, end):
    try:
        return await query(tenants, start, end)
    except DirectoryDatabaseUnavailable:
        return None


# Dùng cùng khoảng ngày cho số cuộc, thời lượng kết nối và số người sử dụng; 00:00 sau ngày cuối thuộc kỳ kế tiếp.
async def daily_call_statistics(directory_db, sites, start_day, end_day):
    if not sites:
        return None, None, None
    start = datetime.combine(start_day, time.min, tzinfo=VIETNAM_TIME)
    end = datetime.combine(end_day + timedelta(days=1), time.min, tzinfo=VIETNAM_TIME)
    tenants = list(dict.fromkeys(UUID(site.tenant_uuid) for site in sites))
    return await asyncio.gather(
        read_cdr_statistics(directory_db.call_statistics, tenants, start, end),
        read_cdr_statistics(directory_db.call_talk_statistics, tenants, start, end),
        read_cdr_statistics(directory_db.call_active_user_statistics, tenants, start, end),
    )


# Tách các chỉ số sử dụng thành nhóm Web, Android và số người online chung.
def usage_counts(row):
    return {
        "web": {key: row.get(key, 0) for key in WEB_COUNTS},
        "android": {key: row.get(key, 0) for key in ANDROID_COUNTS},
        "online": {key: row.get(key, 0) for key in ONLINE_COUNTS},
    }


# Những ngày đã qua dùng số đã ghi, còn hôm nay đọc số tài khoản trực tiếp từ tổng đài.
async def daily_account_totals(store, directory_db, sites, start_day, end_day):
    today = datetime.now(VIETNAM_TIME).date()
    if start_day == today:
        return {today: await count_current_accounts(directory_db, sites)}
    if end_day < today:
        return await store.account_totals_in_range(start_day, end_day, [site.key for site in sites])
    totals, current = await asyncio.gather(
        store.account_totals_in_range(start_day, today - timedelta(days=1), [site.key for site in sites]),
        count_current_accounts(directory_db, sites),
    )
    return {**totals, today: current}


# Kết hợp báo cáo theo ngày và tổng kỳ để màn hình và bảng sao chép dùng chung một kết quả.
async def activity_statistics(store, directory_db, sites, site_key, start_day, end_day):
    usage_rows, (call_rows, talk_rows, active_user_rows), accounts_by_date = await asyncio.gather(
        store.usage_in_range(start_day, end_day, [site.key for site in sites]),
        daily_call_statistics(directory_db, sites, start_day, end_day),
        daily_account_totals(store, directory_db, sites, start_day, end_day),
    )
    usage_by_date = {row["date"]: row for row in usage_rows}
    calls_by_date = {row["date"]: {key: row[key] for key in CALL_COUNTS} for row in call_rows or []}
    talk_by_date = {row["date"]: row["talk_seconds"] for row in talk_rows or []}
    active_by_date = {row["date"]: row["active_users"] for row in active_user_rows or []}
    days = []
    for offset in range((end_day - start_day).days + 1):
        day = start_day + timedelta(days=offset)
        calls = None
        if call_rows is not None:
            calls = {
                **calls_by_date.get(day, CALL_COUNTS),
                "talk_seconds": talk_by_date.get(day, 0) if talk_rows is not None else None,
            }
        days.append({
            "date": day,
            "accounts": {"total_accounts": accounts_by_date.get(day)},
            **usage_counts(usage_by_date.get(day, {})),
            "active_users": {
                "active_users": active_by_date.get(day, 0) if active_user_rows is not None else None,
            },
            "calls": calls,
        })
    calls_total = None
    if call_rows is not None:
        calls_total = {key: sum(row["calls"][key] for row in days) for key in CALL_COUNTS}
        talk_seconds = [row["calls"]["talk_seconds"] for row in days]
        # Để trống tổng nếu bất kỳ ngày nào thiếu thời lượng, tránh báo số của một phần kỳ như toàn kỳ.
        calls_total["talk_seconds"] = None if None in talk_seconds else sum(talk_seconds)
    # Dùng dòng tổng GROUPING SETS (date IS NULL) thay vì cộng từng ngày để không đếm lặp người dùng qua nhiều ngày.
    active_users_total = {
        "active_users": active_by_date.get(None, 0) if active_user_rows is not None else None,
    }
    return {
        "date": start_day if start_day == end_day else None,
        "from": start_day,
        "to": end_day,
        "site": site_key,
        "days": days,
        "accounts": {"total_accounts": accounts_by_date.get(end_day)},
        **usage_counts(usage_by_date.get(None, {})),
        "active_users": active_users_total,
        "calls": calls_total,
    }


# Đếm trạng thái toàn site từ UUID danh bạ, không lấy hồ sơ cá nhân để trả cho giao diện.
async def site_presence(directory, site):
    summary = {"key": site.key, "label": site.label, "online": 0, "offline": 0, "unknown": 0}
    try:
        snapshot, _ = await directory.admin_contacts(site=site)
    except (DirectoryDatabaseUnavailable, HTTPException):
        return {**summary, "available": False}
    user_uuids = list(dict.fromkeys(row["uuid"] for row in snapshot.rows if row.get("uuid")))
    presences = await directory.admin_presences(user_uuids, site=site, registration=True)
    for user_uuid in user_uuids:
        summary[presences.get(user_uuid, "unknown")] += 1
    return {**summary, "available": True}


# Đọc tổng tài khoản độc lập với danh bạ có máy lẻ. Khi DB lỗi, trả giá trị thiếu thay vì báo 0.
async def count_current_accounts(directory_db, sites):
    if not sites:
        return None
    try:
        return await directory_db.count_tenant_accounts([site.tenant_uuid for site in sites])
    except DirectoryDatabaseUnavailable:
        return None


# Ghi một ảnh chụp theo giờ Việt Nam, bỏ lượt đọc qua nửa đêm để không ghi nhầm ngày cũ.
async def capture_account_totals(store, directory_db, sites):
    sampled_at = datetime.now(VIETNAM_TIME)
    totals = await directory_db.count_accounts_by_tenant([site.tenant_uuid for site in sites])
    if datetime.now(VIETNAM_TIME).date() != sampled_at.date():
        return
    await store.record_account_totals(
        sampled_at.date(), sampled_at, {site.key: totals[site.tenant_uuid] for site in sites},
    )


# Chọn lần ghi kế tiếp gần cuối ngày hoặc trong năm phút để vẫn có mẫu khi backend gián đoạn.
def next_account_sample_time(now):
    midnight = datetime.combine(now.date() + timedelta(days=1), time.min, tzinfo=VIETNAM_TIME)
    close_at = midnight - ACCOUNT_CLOSE_MARGIN
    if now >= close_at:
        return midnight
    return min(now + ACCOUNT_SAMPLE_INTERVAL, close_at)


# Ghi định kỳ độc lập với trang Admin. Lỗi đọc/ghi chỉ làm thiếu mẫu và được thử lại ở lượt sau.
async def run_account_snapshots(store, directory_db, sites):
    while True:
        started_at = datetime.now(VIETNAM_TIME)
        try:
            await capture_account_totals(store, directory_db, sites)
        except (DirectoryDatabaseUnavailable, StorageDatabaseUnavailable) as error:
            logger.warning("Chưa lưu được tổng tài khoản theo ngày (%s).", type(error).__name__)
        now = datetime.now(VIETNAM_TIME)
        delay = (next_account_sample_time(started_at) - now).total_seconds()
        await asyncio.sleep(max(delay, 0))


# Hủy tác vụ trước khi đóng pool, bao gồm lần ghi còn đang chờ lúc backend dừng.
@asynccontextmanager
async def account_snapshot_worker(store, directory_db, sites):
    if not sites:
        yield
        return
    task = asyncio.create_task(run_account_snapshots(store, directory_db, sites), name="usage-account-snapshots")
    try:
        yield
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)


# Chỉ trả các số tổng và thời điểm đọc, không sắp xếp, phân trang hoặc serialize hồ sơ người dùng.
async def presence_statistics(directory, sites):
    summaries = await asyncio.gather(
        *(site_presence(directory, site) for site in sites),
    )
    return {
        "sites": summaries,
        "checked_at": datetime.now(timezone.utc),
    }
