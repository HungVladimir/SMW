"""Tổng hợp hoạt động theo ngày và trạng thái đăng ký thoại cho Admin."""

import asyncio
from datetime import datetime, time, timedelta, timezone
from uuid import UUID

from fastapi import HTTPException

from directory import public_contact
from oidc import fail
from wazo_directory_db import DirectoryDatabaseUnavailable

STATISTICS_SITE_KEYS = ("v1", "v3")
VIETNAM_TIME = timezone(timedelta(hours=7))
PRESENCE_PAGE_SIZE = 20
REPORT_MAX_DAYS = 366
WEB_COUNTS = {"web_visits": 0, "web_online": 0}
ANDROID_COUNTS = {"android_logins": 0}
ONLINE_COUNTS = {"users_online": 0}
CALL_COUNTS = {"total_calls": 0, "outgoing_calls": 0, "answered_calls": 0, "missed_calls": 0}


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


# Đọc tổng theo từng ngày trong một truy vấn; 00:00 sau ngày cuối thuộc khoảng kế tiếp.
async def daily_call_statistics(directory_db, sites, start_day, end_day):
    if not sites:
        return None
    start = datetime.combine(start_day, time.min, tzinfo=VIETNAM_TIME)
    end = datetime.combine(end_day + timedelta(days=1), time.min, tzinfo=VIETNAM_TIME)
    tenants = list(dict.fromkeys(UUID(site.tenant_uuid) for site in sites))
    try:
        return await directory_db.call_statistics(tenants, start, end)
    except DirectoryDatabaseUnavailable:
        # Chỉ báo CDR chưa khả dụng; bộ đếm Web độc lập vẫn có giá trị.
        return None


# Tách các chỉ số sử dụng thành nhóm Web, Android và số người online chung.
def usage_counts(row):
    return {
        "web": {key: row.get(key, 0) for key in WEB_COUNTS},
        "android": {key: row.get(key, 0) for key in ANDROID_COUNTS},
        "online": {key: row.get(key, 0) for key in ONLINE_COUNTS},
    }


# Kết hợp báo cáo theo ngày và tổng kỳ để màn hình và bảng sao chép dùng chung một kết quả.
async def activity_statistics(store, directory_db, sites, site_key, start_day, end_day):
    usage_rows, call_rows = await asyncio.gather(
        store.usage_in_range(start_day, end_day, [site.key for site in sites]),
        daily_call_statistics(directory_db, sites, start_day, end_day),
    )
    usage_by_date = {row["date"]: row for row in usage_rows}
    calls_by_date = {row["date"]: {key: row[key] for key in CALL_COUNTS} for row in call_rows or []}
    days = []
    for offset in range((end_day - start_day).days + 1):
        day = start_day + timedelta(days=offset)
        days.append({
            "date": day,
            **usage_counts(usage_by_date.get(day, {})),
            "calls": calls_by_date.get(day, CALL_COUNTS) if call_rows is not None else None,
        })
    return {
        "date": start_day if start_day == end_day else None,
        "from": start_day,
        "to": end_day,
        "site": site_key,
        "days": days,
        **usage_counts(usage_by_date.get(None, {})),
        "calls": {key: sum(row["calls"][key] for row in days) for key in CALL_COUNTS}
        if call_rows is not None else None,
    }


# Tạo danh sách toàn site từ danh bạ, rồi đọc trạng thái riêng của từng UUID theo đúng tenant.
async def site_presence(directory, site):
    summary = {"key": site.key, "label": site.label, "online": 0, "offline": 0, "unknown": 0}
    try:
        snapshot, _ = await directory.admin_contacts(site=site)
    except (DirectoryDatabaseUnavailable, HTTPException):
        return {**summary, "available": False}, []
    contacts = {row["uuid"]: row for row in snapshot.rows if row.get("uuid")}
    presences = await directory.admin_presences(contacts, site=site, registration=True)
    items = []
    for user_uuid, row in contacts.items():
        presence = presences.get(user_uuid, {})
        status = presence.get("presence", "unknown")
        summary[status] += 1
        contact = public_contact(row)
        items.append({
            "uuid": user_uuid,
            "site": site.key,
            "name": contact["name"],
            "number": contact["number"],
            "department": contact["department"],
            "presence": status,
            "mobile_online": presence.get("mobile_online", False),
        })
    return {**summary, "available": True}, items


# Đọc tổng tài khoản độc lập với danh bạ có máy lẻ. Khi DB lỗi, trả giá trị thiếu thay vì báo 0.
async def count_current_accounts(directory_db, sites):
    if not sites:
        return None
    try:
        return await directory_db.count_tenant_accounts([site.tenant_uuid for site in sites])
    except DirectoryDatabaseUnavailable:
        return None


# Giữ nguyên tổng theo tenant dù danh sách đang lọc trạng thái hoặc đang mở trang sau.
async def presence_statistics(directory, directory_db, sites, status, page):
    total_accounts, *results = await asyncio.gather(
        count_current_accounts(directory_db, sites),
        *(site_presence(directory, site) for site in sites),
    )
    summaries = [summary for summary, _ in results]
    items = [item for _, contacts in results for item in contacts if status == "all" or item["presence"] == status]

    # Sắp xếp ổn định để một lần làm mới không đảo thứ tự các liên hệ có cùng tên.
    def item_order(item):
        return item["name"].casefold(), item["site"], item["number"], item["uuid"]

    items.sort(key=item_order)
    pages = max(1, (len(items) + PRESENCE_PAGE_SIZE - 1) // PRESENCE_PAGE_SIZE)
    page = min(page, pages)
    offset = (page - 1) * PRESENCE_PAGE_SIZE
    return {
        "sites": summaries,
        "items": items[offset:offset + PRESENCE_PAGE_SIZE],
        "page": page,
        "pages": pages,
        "total": len(items),
        "total_accounts": total_accounts,
        "checked_at": datetime.now(timezone.utc),
    }
