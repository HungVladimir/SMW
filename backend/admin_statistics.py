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


# Dùng site đang được cấu hình. Tất cả chỉ bao gồm hai site trong phạm vi báo cáo.
def statistics_sites(settings, site_key):
    sites = [site for site in settings.get_sites() if site.key in STATISTICS_SITE_KEYS and site.tenant_uuid]
    if site_key != "all":
        sites = [site for site in sites if site.key == site_key]
        if not sites:
            fail("SITE_INVALID", "Site đã chọn không tồn tại trong cấu hình hệ thống.", 400)
    return sites


# Dùng khoảng nửa mở để cuộc bắt đầu đúng 00:00 chỉ thuộc một ngày.
async def daily_call_statistics(directory_db, sites, day):
    if not sites:
        return None
    start = datetime.combine(day, time.min, tzinfo=VIETNAM_TIME)
    tenants = list(dict.fromkeys(UUID(site.tenant_uuid) for site in sites))
    try:
        return await directory_db.call_statistics(tenants, start, start + timedelta(days=1))
    except DirectoryDatabaseUnavailable:
        # Chỉ báo CDR chưa khả dụng; bộ đếm Web độc lập vẫn có giá trị.
        return None


# Tạo danh sách toàn site từ danh bạ, rồi đọc trạng thái riêng của từng UUID theo đúng tenant.
async def site_presence(directory, site):
    summary = {"key": site.key, "label": site.label, "online": 0, "offline": 0, "unknown": 0}
    try:
        snapshot, _ = await directory.admin_contacts(site=site)
    except (DirectoryDatabaseUnavailable, HTTPException):
        return {**summary, "available": False}, []
    contacts = {row["uuid"]: row for row in snapshot.rows if row.get("uuid")}
    states = await directory.admin_presences(contacts, site=site, registration=True)
    items = []
    for user_uuid, row in contacts.items():
        status = states.get(user_uuid, "unknown")
        summary[status] += 1
        contact = public_contact(row)
        items.append({
            "uuid": user_uuid,
            "site": site.key,
            "name": contact["name"],
            "number": contact["number"],
            "department": contact["department"],
            "presence": status,
        })
    return {**summary, "available": True}, items


# Giữ nguyên tổng theo site dù danh sách đang lọc trạng thái hoặc đang mở trang sau.
async def presence_statistics(directory, sites, status, page):
    results = await asyncio.gather(*(site_presence(directory, site) for site in sites))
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
        "checked_at": datetime.now(timezone.utc),
    }
