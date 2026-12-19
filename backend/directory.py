"""Danh bạ phân trang lấy từ nguồn Wazo đã được cấp quyền."""
import asyncio
import hashlib
import unicodedata
from collections import OrderedDict
from dataclasses import dataclass
from datetime import datetime, timezone
from time import monotonic
from urllib.parse import urlencode
from uuid import UUID

import httpx
from fastapi import HTTPException

from incidents import annotate_incident
from postgres_store import StorageDatabaseUnavailable
from wazo_directory_db import DirectoryDatabaseUnavailable

SNAPSHOT_TTL = 120
MANUAL_REFRESH_INTERVAL = 30
PRESENCE_TTL = 15
REGISTRATION_PRESENCE_TTL = 12
SNAPSHOT_LIMIT = 32
UUID_QUERY_BUDGET = 2800
DIRECTORY_SEARCH_LIMIT = 50


@dataclass
class DirectorySnapshot:
    rows: list
    fetched_at: str
    loaded_at: float
    notice: str = ""
    source: str = ""

    # Cung cấp mã ổn định để Web dịch cảnh báo, vẫn giữ notice cũ cho các client hiện tại.
    @property
    def notice_code(self):
        return DIRECTORY_NOTICE_CODES.get(self.notice, "")


DEPARTMENTS_PARTIAL_ACCESS = "Tài khoản chưa có quyền đọc đầy đủ bộ phận từ Wazo."
DEPARTMENTS_UPDATE_INCOMPLETE = "Chưa cập nhật được một phần bộ phận từ Wazo."
DEPARTMENTS_DATA_INCOMPLETE = "Wazo chưa trả đủ dữ liệu bộ phận."
DIRECTORY_NOTICE_CODES = {
    DEPARTMENTS_PARTIAL_ACCESS: "DIRECTORY_DEPARTMENTS_PARTIAL_ACCESS",
    DEPARTMENTS_UPDATE_INCOMPLETE: "DIRECTORY_DEPARTMENTS_UPDATE_INCOMPLETE",
    DEPARTMENTS_DATA_INCOMPLETE: "DIRECTORY_DEPARTMENTS_DATA_INCOMPLETE",
}


# Chia UUID theo cả số lượng và độ dài truy vấn đã mã hóa để qua được proxy.
def uuid_batches(ids, parameter, limit=60):
    batch = []
    for identifier in ids:
        encoded = urlencode({parameter: ",".join([*batch, identifier])})
        if batch and (len(batch) >= limit or len(encoded) > UUID_QUERY_BUDGET):
            yield batch
            batch = []
        batch.append(identifier)
    if batch:
        yield batch


# Chuẩn hóa tên tìm kiếm tiếng Việt, email và description bằng cùng quy tắc.
def normalize(value):
    text = " ".join(str(value or "").casefold().split()).replace("đ", "d")
    return "".join(char for char in unicodedata.normalize("NFD", text)
                   if unicodedata.category(char) != "Mn")


# Chọn nhãn bộ phận có nội dung, ưu tiên description từ Wazo.
def department_name(row):
    if row.get("department_state") == "empty":
        return ""
    for key in ("description", "department", "society", "title"):
        value = " ".join(str(row.get(key) or "").split())
        if value:
            return value
    return ""


# Chỉ công bố trường danh bạ và lấy số từ cấu trúc Dird/Confd đã biết.
def published_row(contact, user_uuid):
    number = next((contact.get(key) for key in ("exten", "extension", "number", "callable", "number_office", "phone_number")
                   if contact.get(key)), "")
    numbers = contact.get("numbers") or []
    if not number and numbers:
        number = numbers[0]
        if isinstance(number, dict):
            number = number.get("number") or number.get("exten") or ""
    lines = contact.get("lines") or []
    if not number and lines:
        extensions = lines[0].get("extensions") or []
        number = extensions[0].get("exten", "") if extensions else ""
    # Mã nhân viên lấy từ chỉ mục SmartCall theo UUID để tránh đọc nhầm mã kỹ thuật do nguồn Dird công bố.
    keys = ("id", "firstname", "lastname", "name", "display_name", "displayName",
            "description", "department", "society", "title", "email", "source")
    published = {key: contact[key] for key in keys if isinstance(contact.get(key), (str, int))}
    addresses = contact.get("emails") or []
    if not published.get("email") and addresses and isinstance(addresses[0], dict):
        published["email"] = addresses[0].get("email") or addresses[0].get("address") or ""
    return dict(published, uuid=user_uuid, number=str(number))


# Chuẩn hóa trường công khai để Web và App dùng cùng dữ liệu danh bạ.
def public_contact(row):
    return dict(
        row,
        name=contact_name(row),
        number=str(row.get("number") or row.get("extension") or row.get("exten") or ""),
        email=row.get("email") or "",
        employee_id=str(row.get("employee_id") or ""),
        department=department_name(row),
        department_state=row.get("department_state", "unknown"),
    )


# Đổi hàng Yêu thích Dird sang dữ liệu liên hệ công khai và giữ ID mục theo nguồn.
def favorite_contact(row, columns):
    if not isinstance(row, dict):
        raise HTTPException(502, "Wazo Dird trả mục Yêu thích không hợp lệ.")
    contact = row
    if columns is not None:
        values = row.get("column_values")
        if not isinstance(values, list):
            raise HTTPException(502, "Wazo Dird trả hàng Yêu thích thiếu giá trị cột.")
        contact = dict(zip(columns, values))
    relations = row.get("relations")
    if not isinstance(relations, dict):
        relations = {}
    user_uuid = relations.get("user_uuid") or row.get("user_uuid") or contact.get("uuid") or contact.get("user_uuid")
    entry_id = relations.get("source_entry_id") or row.get("id") or contact.get("id") or contact.get("contact_id")
    source = row.get("source") or row.get("backend") or contact.get("source")
    return published_row(dict(contact, id=entry_id, source=source), user_uuid)


# Dựng tên hiển thị từ các dạng dữ liệu mà Dird có thể trả, luôn ưu tiên ghép lastname trước firstname theo chuẩn tiếng Việt.
def contact_name(row):
    split_name = " ".join(
        part
        for part in (str(row.get("lastname") or "").strip(), str(row.get("firstname") or "").strip())
        if part
    )
    if split_name:
        return split_name
    return str(row.get("name") or row.get("display_name") or row.get("displayName") or "").strip()


# Ưu tiên máy lẻ và email khớp nguyên giá trị trước các chuỗi chỉ chứa từ khóa.
def search_rank(row, name, department, term):
    if not term:
        return 0
    extension = normalize(row.get("number") or row.get("extension") or row.get("exten"))
    email = normalize(row.get("email"))
    employee_id = search_field(row, "employee_id")
    email_username = email.partition("@")[0]
    fields = (name, extension, email, employee_id, department)
    if term == extension or term == email:
        return 0
    if term in (name, employee_id, department, email_username):
        return 1
    if any(term in field for field in fields):
        return 2
    return None


# Lọc theo từ khóa chung và các bộ lọc, rồi sắp ổn định trước khi cắt trang.
def search_page(rows, term, department, presence, states, offset, limit, owner):
    term = normalize(term)
    department_filter = normalize(department)
    selected = []
    for row in rows:
        if row.get("uuid") == owner:
            continue
        department_label = normalize(department_name(row))
        if department == "__unassigned__":
            if department_label or row.get("department_state") == "unknown":
                continue
        elif department_filter and department_label != department_filter:
            continue
        if presence and states.get(row.get("uuid")) != presence:
            continue
        name = search_field(row, "name")
        rank = search_rank(row, name, department_label, term)
        if rank is not None:
            selected.append((rank, name, str(row.get("uuid") or ""), row))
    selected.sort(key=directory_order)
    total = len(selected)
    limit = max(1, int(limit))
    offset = directory_page_offset(total, offset, limit)
    return {"items": [public_contact(item[3]) for item in selected[offset:offset + limit]],
            "total": total, "offset": offset}

# Chỉ dùng kiểu so sánh được và không phụ thuộc nội dung từ điển.
def directory_order(item):
    return item[:3]


# Khi số kết quả giảm, dịch offset về đầu trang cuối giống truy vấn SQL dành cho Web.
def directory_page_offset(total, offset, limit):
    return min(max(0, int(offset)), max(0, (total - 1) // limit) * limit)


# Chuẩn hóa danh sách hậu tố @domain hợp lệ từ chuỗi cấu hình allowed_email_domains.
def _allowed_email_suffixes(allowed_email_domains) -> tuple[str, ...]:
    raw = str(allowed_email_domains or "")
    suffixes = []
    for item in raw.split(","):
        domain = normalize(item).lstrip("@")
        if domain:
            suffixes.append(f"@{domain}")
    return tuple(dict.fromkeys(suffixes))


# Kiểm tra email danh bạ có khớp từ khóa; chỉ tách hậu tố khi bản ghi thiếu @domain và khớp allowlist.
def _email_matches_term(email_value: str, term: str, allowed_suffixes: tuple[str, ...]) -> bool:
    if term in email_value:
        return True
    if "@" not in email_value:
        for suffix in allowed_suffixes:
            if term.endswith(suffix):
                local_part = term[: -len(suffix)]
                return bool(local_part) and local_part in email_value
    return False


# Trả danh sách cho một truy vấn có phạm vi, không cho tải toàn bộ nguồn từ giao diện tìm kiếm.
def search_contacts(rows, field, term, department, owner, *, allowed_email_domains=None):
    term = normalize(term)
    allowed_suffixes = _allowed_email_suffixes(allowed_email_domains) if allowed_email_domains is not None else ()
    if field == "email":
        # Chặn tìm kiếm chỉ có @domain (không có phần tên) để tránh trả hàng loạt liên hệ cùng tên miền.
        if term.startswith("@"):
            return {"items": [], "limited": False}
    if field != "department" and not term:
        return {"items": [], "limited": False}
    if field == "department" and department == "__unassigned__":
        rows = [row for row in rows if row.get("department_state") == "empty"]
    elif field == "department":
        rows = [row for row in rows if normalize(department_name(row)) == normalize(department)]
    elif field == "extension":
        rows = [row for row in rows if normalize(row.get("number")) == term]
    elif field == "extension_contains":
        rows = [row for row in rows if term in normalize(row.get("number"))]
    elif field == "email" and term:
        rows = [row for row in rows if _email_matches_term(search_field(row, "email"), term, allowed_suffixes)]
    elif term:
        key = {"employee_id": "employee_id", "name": "name"}[field]
        rows = [row for row in rows if term in search_field(row, key)]
    limit = max(1, len(rows)) if field == "department" else DIRECTORY_SEARCH_LIMIT
    result = search_page(rows, "", "", "", {}, 0, limit, owner)
    return {"items": result["items"], "limited": result["total"] > limit}


# Chuẩn hóa đúng trường đã chọn, giữ số 0 đầu mã nhân viên.
def search_field(row, field):
    if field == "name":
        return normalize(contact_name(row))
    return normalize(row.get(field))


# Presence thiếu chứng cứ phải là unknown để không lọt vào bộ lọc ngoại tuyến.
def presence_state(record):
    line_states = {"available", "unavailable", "talking", "holding", "ringing", "progressing"}
    lines = [line.get("state") for line in record.get("lines") or []
             if isinstance(line, dict) and line.get("state") in line_states]
    state = record.get("state")
    if state in ("unavailable", "offline"):
        return "offline"
    if state == "invisible":
        return "unknown"
    if not lines and record.get("line_state") in line_states:
        lines = [record["line_state"]]
    if lines:
        return "online" if any(value != "unavailable" for value in lines) else "offline"
    if state in ("available", "online", "away") or record.get("connected") is True:
        return "online"
    if record.get("connected") is False:
        return "offline"
    return "unknown"


# Đếm kết nối thoại của Admin theo line trước; trạng thái bận do ứng dụng đặt không làm mất đăng ký SIP.
def registration_presence_state(record, *, allow_connected=True):
    connected_states = {"available", "talking", "holding", "ringing", "progressing"}
    known_states = connected_states | {"unavailable", "offline"}
    states = [line.get("state") for line in record.get("lines") or [] if isinstance(line, dict)]
    states = [state for state in states if isinstance(state, str) and state in known_states]
    line_state = record.get("line_state")
    if not states and isinstance(line_state, str) and line_state in known_states:
        states = [line_state]
    if states:
        return "online" if any(state in connected_states for state in states) else "offline"
    if allow_connected and isinstance(record.get("connected"), bool):
        return "online" if record["connected"] else "offline"
    return "unknown"


# Giữ dấu hiệu điện thoại từ cùng phản hồi Chatd mà danh bạ Web đang sử dụng.
def registration_presence_details(record):
    state = registration_presence_state(record)
    status_text = str(record.get("status") or "").lower()
    lines = record.get("lines")
    mobile_line = isinstance(lines, list) and any(
        line.get("mobile") for line in lines if isinstance(line, dict)
    )
    return {
        "presence": state,
        "mobile_online": state == "online" and bool(record.get("mobile") or mobile_line or "android" in status_text),
    }


# Chỉ dùng trạng thái đường thoại để thống kê SIP, bỏ cờ kết nối của ứng dụng.
def sip_registration_state(record):
    return registration_presence_state(record, allow_connected=False)


# Kiểm tra chuỗi có đúng định dạng UUID để tránh gửi giá trị rác xuống bộ lọc SQL/Dird.
def _is_valid_uuid(value) -> bool:
    try:
        UUID(str(value or ""))
    except ValueError:
        return False
    return True


# Chỉ gọi bù dữ liệu danh bạ khi mục Yêu thích của Dird còn thiếu trường hiển thị chính hoặc thiếu họ/tên tách rời.
def _needs_favorite_enrichment(contact) -> bool:
    has_lookup_key = _is_valid_uuid(contact.get("uuid")) or (
        bool(contact.get("id")) and bool(contact.get("source"))
    )
    if not has_lookup_key:
        return False
    # Wazo Dird thường ghép cột name ngược (firstname + lastname) và ẩn hai trường gốc; cần tra thêm để dựng lại lastname + firstname.
    has_split_name = bool(
        str(contact.get("firstname") or "").strip() and str(contact.get("lastname") or "").strip()
    )
    if not has_split_name:
        return True
    return not all(
        str(contact.get(field) or "").strip()
        for field in ("number", "email", "department", "employee_id")
    )


# Điền các trường còn thiếu từ danh bạ nguồn, không ghi đè định danh/số Dird đã có và dựng lại name theo lastname + firstname.
def _merge_favorite_member(target, member) -> None:
    for field in ("uuid", "firstname", "lastname", "name", "number", "email", "employee_id", "directory_source_uuid"):
        if not str(target.get(field) or "").strip() and str(member.get(field) or "").strip():
            target[field] = member[field]
    if not str(target.get("department") or "").strip() and str(member.get("department") or "").strip():
        target["department"] = member["department"]
        target["description"] = member.get("description") or member["department"]
        target["department_state"] = member.get("department_state") or "confirmed"
    elif target.get("department_state") == "unknown" and member.get("department_state") in ("confirmed", "empty"):
        target["department_state"] = member["department_state"]
    # Dựng lại name ưu tiên lastname + firstname sau khi bù họ/tên từ nguồn để tránh chuỗi tên ngược từ Wazo Dird.
    rebuilt_name = contact_name(target)
    if rebuilt_name:
        target["name"] = rebuilt_name


class Directory:
    # Tách riêng cache snapshot theo từng token Dird với snapshot toàn tenant (PostgreSQL/Admin Confd) để không đẩy nhầm khỏi LRU.
    def __init__(self, wazo, db=None):
        self.wazo = wazo
        self.db = db
        self.samples = OrderedDict()
        self.tenant_samples = OrderedDict()
        self.presence = OrderedDict()
        self.user_refresh_after = OrderedDict()
        self.refresh_after = OrderedDict()
        self.locks = [asyncio.Lock() for _ in range(8)]

    # Giới hạn bộ nhớ theo worker và ưu tiên giữ cache presence quản trị khi dùng chung bảng presence.
    def remember(self, cache, scope, value):
        cache[scope] = value
        cache.move_to_end(scope)
        if len(cache) > SNAPSHOT_LIMIT:
            if cache is self.presence:
                for oldest_scope in list(cache.keys()):
                    if not (isinstance(oldest_scope, tuple) and oldest_scope and oldest_scope[0] == "admin-presence"):
                        cache.pop(oldest_scope, None)
                        return
            cache.popitem(last=False)

    # Bỏ snapshot và giới hạn làm mới của tenant sau khi dữ liệu danh bạ thay đổi.
    def invalidate_tenant(self, tenant_uuid):
        for cache in (self.samples, self.tenant_samples, self.presence,
                      self.user_refresh_after, self.refresh_after):
            for scope in list(cache):
                if isinstance(scope, tuple) and len(scope) >= 2 and scope[1] == tenant_uuid:
                    cache.pop(scope, None)

    # Chuẩn hóa cấu hình site từ đối tượng SiteConfig, khóa site hoặc mặc định từ Settings.
    def _resolve_site(self, site=None):
        if site is None:
            return self.wazo.settings.default_site_config()
        if isinstance(site, str):
            clean_key = site.strip().lower()
            if not clean_key:
                return self.wazo.settings.default_site_config()
            matched = self.wazo.settings.site_by_key(clean_key)
            if matched is None:
                raise HTTPException(400, detail={"code": "SITE_INVALID", "message": "Site không tồn tại trong cấu hình."})
            return matched
        return site

    # Xóa cache per-user theo token key (hoặc đúng bộ key/tenant/source) khi mất quyền hoặc thu hồi phiên.
    def _clear_user_cache(self, key, resolved_uuid=None, tenant_uuid=None) -> None:
        if resolved_uuid is not None and tenant_uuid is not None:
            scope = (key, tenant_uuid, resolved_uuid)
            self.samples.pop(scope, None)
            self.presence.pop(scope, None)
            self.user_refresh_after.pop(scope, None)
            return
        for cache in (self.samples, self.presence, self.user_refresh_after):
            for scope_item in list(cache.keys()):
                if not (isinstance(scope_item, tuple) and scope_item and scope_item[0] == key):
                    continue
                if tenant_uuid is not None and (len(scope_item) < 2 or scope_item[1] != tenant_uuid):
                    continue
                if resolved_uuid is not None and (len(scope_item) < 3 or scope_item[2] != resolved_uuid):
                    continue
                cache.pop(scope_item, None)

    # Gom các lượt dựng lại của cùng phạm vi và giới hạn số lượt đồng thời vào Wazo.
    def lock_for(self, scope):
        return self.locks[hash(scope) % len(self.locks)]

    # Xác minh trực tiếp token với Wazo Auth trên từng request (không giữ TTL 15s) và ánh xạ tenant về SiteConfig.
    async def actor_with_site(self, token, *, fresh=False, site=None):
        del fresh  # Giữ tham số tương thích chữ ký cũ; luôn xác minh trực tiếp với Wazo Auth.
        try:
            token = str(UUID(token or ""))
        except ValueError:
            raise HTTPException(401, "Cần token Wazo hợp lệ.") from None
        key = hashlib.sha256(token.encode()).hexdigest()
        explicit_site = self._resolve_site(site) if site is not None else None
        if explicit_site is not None:
            candidate_urls = [explicit_site.wazo_url]
        else:
            default_site = self.wazo.settings.default_site_config()
            candidate_urls = list(
                dict.fromkeys([default_site.wazo_url, *(item.wazo_url for item in self.wazo.settings.get_sites())])
            )
        result = None
        verified_url = ""
        for index, base_url in enumerate(candidate_urls):
            try:
                response = await self.wazo.client.get(
                    base_url + "/api/auth/0.1/token/" + token,
                    headers={"X-Auth-Token": token},
                )
            except httpx.RequestError:
                raise HTTPException(502, "Chưa kết nối được Wazo Auth.") from None
            if response.is_success:
                result = response
                verified_url = base_url
                break
            has_next = index + 1 < len(candidate_urls)
            if response.status_code in (401, 403, 404) and has_next:
                continue
            raise HTTPException(
                401 if response.status_code in (401, 403, 404) else 502,
                "Không xác minh được phiên Wazo.",
            )
        try:
            payload = result.json()
        except ValueError:
            raise HTTPException(502, "Wazo Auth trả dữ liệu không hợp lệ.") from None
        if not isinstance(payload, dict) or not isinstance(payload.get("data"), dict):
            raise HTTPException(502, "Wazo Auth trả dữ liệu không hợp lệ.")
        data = payload["data"]
        meta = data.get("metadata") or {}
        if not isinstance(meta, dict):
            meta = {}
        user = meta.get("pbx_user_uuid")
        token_tenant = str(meta.get("tenant_uuid") or data.get("tenant_uuid") or "").strip()
        if explicit_site is not None:
            matched_site = explicit_site if token_tenant and token_tenant == explicit_site.tenant_uuid else None
        else:
            matched_site = self.wazo.settings.site_by_tenant(token_tenant) if token_tenant else None
            # Không chấp nhận token hợp lệ trên một host nhưng tự nhận tenant thuộc host khác trong cấu hình.
            if matched_site is not None and matched_site.wazo_url != verified_url:
                matched_site = None
        # Đối chiếu tenant ngay tại backend để không chấp nhận token từ tenant chưa cấu hình hoặc khác site.
        if not user or not token_tenant or matched_site is None:
            raise HTTPException(403, "Tài khoản không thuộc tenant Wazo được cấu hình.")
        annotate_incident(actor_uuid=user)
        return user, token, key, matched_site

    # Giữ tương thích chữ ký 3 giá trị cho các caller/test cũ và ủy quyền xác minh sang actor_with_site.
    async def actor(self, token, *, fresh=False, site=None):
        user, verified_token, key, _ = await self.actor_with_site(token, fresh=fresh, site=site)
        return user, verified_token, key

    # Gọi API bằng token người dùng trên đúng host/tenant của site và nêu rõ bước lỗi.
    async def read(self, path, token, *, operation, allow_list=False, site=None, **params):
        resolved_site = self._resolve_site(site)
        headers = {"X-Auth-Token": token}
        # Với Dird, dùng tenant gốc của token như Web gọi trực tiếp. actor đã đối chiếu tenant này.
        if not path.startswith("/api/dird/"):
            headers["Wazo-Tenant"] = resolved_site.tenant_uuid
        try:
            response = await self.wazo.client.get(
                resolved_site.wazo_url + path, params=params, headers=headers)
        except httpx.RequestError:
            raise HTTPException(502, f"Chưa kết nối được {operation}.") from None
        if not response.is_success:
            status = response.status_code if response.status_code in (401, 403) else 502
            raise HTTPException(status, f"{operation} trả HTTP {response.status_code}.")
        try:
            data = response.json()
        except ValueError:
            raise HTTPException(502, f"{operation} trả dữ liệu không hợp lệ.") from None
        if not isinstance(data, dict) and not (allow_list and isinstance(data, list)):
            raise HTTPException(502, f"{operation} trả dữ liệu không hợp lệ.")
        return data

    # Bổ sung máy lẻ, email, bộ phận và mã nhân viên cho mục Yêu thích theo đúng site của token.
    async def _enrich_favorites(self, favorites, token, key, *, site=None):
        missing = [item for item in favorites if _needs_favorite_enrichment(item)]
        if not missing:
            return favorites
        try:
            resolved_site = self._resolve_site(site)
            scope_key = key or hashlib.sha256(token.encode()).hexdigest()
            # Chỉ xác minh nguồn một lần cho cả lượt làm giàu Yêu thích thay vì lặp lại authorize_source theo từng lô.
            authorized = await self.authorize_source(None, token, scope_key, site=resolved_site)
            resolved_uuid, resolved_name, _, _ = authorized
            member_by_uuid = {}
            uuids = list(dict.fromkeys(str(item["uuid"]) for item in missing if _is_valid_uuid(item.get("uuid"))))
            for offset in range(0, len(uuids), 100):
                batch = uuids[offset:offset + 100]
                resolved = await self._members_with_authorized(
                    authorized, token, scope_key, batch, [], site=resolved_site,
                )
                for member in resolved.get("items") or []:
                    if member.get("uuid"):
                        member_by_uuid[member["uuid"]] = member
            for item in missing:
                matched = member_by_uuid.get(item.get("uuid"))
                if matched:
                    _merge_favorite_member(item, matched)

            unresolved_entries = [
                item for item in missing
                if not _is_valid_uuid(item.get("uuid")) and item.get("id") and item.get("source")
            ]
            if unresolved_entries:
                entry_ids = list(
                    dict.fromkeys(
                        str(item["id"])
                        for item in unresolved_entries
                        if item.get("source") in (resolved_name, resolved_uuid)
                    )
                )
                member_by_entry = {}
                for offset in range(0, len(entry_ids), 100):
                    batch = entry_ids[offset:offset + 100]
                    resolved = await self._members_with_authorized(
                        authorized, token, scope_key, [], batch, site=resolved_site,
                    )
                    for member in resolved.get("items") or []:
                        entry_key = str(member.get("id") or "")
                        if entry_key:
                            member_by_entry[entry_key] = member
                for item in unresolved_entries:
                    if item.get("source") in (resolved_name, resolved_uuid):
                        matched = member_by_entry.get(str(item["id"]))
                        if matched:
                            _merge_favorite_member(item, matched)
        except (HTTPException, DirectoryDatabaseUnavailable, StorageDatabaseUnavailable, httpx.HTTPError):
            return favorites
        return favorites

    # Đọc danh sách riêng từ Dird theo site của token, hỗ trợ cả danh sách mục và bảng cột.
    async def favorites(self, token, key=None, *, site=None):
        resolved_site = self._resolve_site(site)
        data = await self.read(
            "/api/dird/0.1/directories/favorites/default", token,
            operation="Wazo Dird (Yêu thích)", allow_list=True, site=resolved_site,
        )
        columns = None
        items = data if isinstance(data, list) else data.get("items")
        if not isinstance(items, list) and isinstance(data, dict):
            items = data.get("results")
            columns = data.get("column_types")
            if not isinstance(columns, list) or not all(isinstance(name, str) for name in columns):
                raise HTTPException(502, "Wazo Dird trả bảng Yêu thích không hợp lệ.")
        if not isinstance(items, list):
            raise HTTPException(502, "Wazo Dird trả danh sách Yêu thích không hợp lệ.")
        rows = [favorite_contact(item, columns) for item in items]
        favorites = [public_contact(row) for row in rows]
        return await self._enrich_favorites(favorites, token, key, site=resolved_site)

    # Đối chiếu nguồn Dird được cấp phép theo site, đồng thời xác định nguồn nội bộ mặc định nếu client bỏ qua source.
    def _resolve_source(self, sources, requested, *, site=None):
        resolved_site = self._resolve_site(site)
        items = sources.get("items")
        if not isinstance(items, list):
            raise HTTPException(502, "Wazo Dird không trả danh sách nguồn hợp lệ.")
        valid_items = []
        for item in items:
            if not isinstance(item, dict):
                continue
            try:
                source_id = str(UUID(str(item.get("uuid"))))
            except ValueError:
                continue
            source_name = str(item.get("name") or "").strip()
            valid_items.append((source_id, source_name))
        if not valid_items:
            raise HTTPException(403, "Không có nguồn danh bạ phù hợp trong profile Wazo.")

        configured_uuid = str(getattr(resolved_site, "directory_source_uuid", "") or "").strip().lower()
        # Chỉ UUID cấu hình của site mới ánh xạ tới toàn tenant SQL. Tên nguồn và số nguồn trong
        # profile không xác nhận nguồn đó công bố toàn bộ user trong tenant.
        requested_uuid = configured_uuid or valid_items[0][0]
        if requested is not None:
            try:
                requested_uuid = str(UUID(str(requested)))
            except ValueError:
                raise HTTPException(403, "Không có nguồn danh bạ phù hợp trong profile Wazo.") from None

        for source_id, source_name in valid_items:
            if source_id == requested_uuid:
                return source_id, source_name or "wazo_user", source_id == configured_uuid
        raise HTTPException(403, "Không có nguồn danh bạ phù hợp trong profile Wazo.")

    # Đọc lại profile và xác minh quyền đọc nguồn trên đúng site trước khi dùng PostgreSQL hoặc cache.
    async def authorize_source(self, source, token, key, *, site=None):
        resolved_site = self._resolve_site(site)
        resolved_uuid = source
        try:
            sources = await self.read(
                "/api/dird/0.1/directories/default/sources",
                token,
                operation="Wazo Dird (danh sách nguồn)",
                site=resolved_site,
                backend="wazo",
            )
            resolved_uuid, resolved_name, is_internal = self._resolve_source(sources, source, site=resolved_site)
            path = f"/api/dird/0.1/backends/wazo/sources/{resolved_uuid}/contacts"
            # Profile có source vẫn cần quyền thực đọc endpoint danh bạ.
            await self.read(path, token, operation="Wazo Dird (liên hệ)", site=resolved_site, limit=1, offset=0)
        except HTTPException:
            self._clear_user_cache(key, resolved_uuid, tenant_uuid=resolved_site.tenant_uuid)
            raise
        return resolved_uuid, resolved_name, is_internal, path

    # Xác minh đúng nguồn nội bộ trước khi API Android đọc dữ liệu của cả tenant bằng SQL.
    async def authorize_postgres_source(self, source, token, key, *, site):
        # Không suy ra quyền SQL từ nguồn Dird bất kỳ khi site thiếu UUID cấu hình.
        if not site.directory_source_uuid:
            raise DirectoryDatabaseUnavailable("Chưa cấu hình nguồn danh bạ nội bộ cho site.")
        resolved_uuid, resolved_name, is_internal, _ = await self.authorize_source(source, token, key, site=site)
        if not is_internal:
            raise HTTPException(403, "Không có quyền đọc nguồn danh bạ nội bộ.")
        return resolved_uuid, resolved_name

    # Ghép mã nhân viên từ chỉ mục SmartCall theo UUID trước khi lọc/tìm kiếm, giữ nguyên các số 0 ở đầu.
    async def _attach_employee_ids(self, rows, tenant_uuid=None):
        if not rows:
            return rows
        tenant = tenant_uuid if tenant_uuid is not None else self._resolve_site(None).tenant_uuid
        labels = await self.wazo.store.employee_ids(tenant)
        for row in rows:
            if row["uuid"] in labels:
                row["employee_id"] = labels[row["uuid"]]
        return rows

    # Đọc danh bạ trực tiếp từ PostgreSQL và gắn mã nhân viên theo tenant trước khi lọc.
    async def _read_postgres_snapshot(self, tenant_uuid, resolved_uuid, resolved_name):
        if self.db is None:
            raise DirectoryDatabaseUnavailable("Chưa cấu hình kết nối cơ sở dữ liệu danh bạ Wazo.")
        rows = await self.db.fetch_tenant_directory(tenant_uuid, source_name=resolved_name)
        # Trả UUID nguồn gốc để client đối chiếu liên hệ với mục Yêu thích.
        for row in rows:
            row["directory_source_uuid"] = resolved_uuid
        await self._attach_employee_ids(rows, tenant_uuid)
        return DirectorySnapshot(rows, datetime.now(timezone.utc).isoformat(), monotonic(), "", resolved_uuid)

    # Mỗi lượt lấy danh bạ Android kiểm tra quyền và đọc lại PostgreSQL, không dùng snapshot cache của Web.
    async def app_contacts(self, source, token, key, *, site):
        resolved_uuid, resolved_name = await self.authorize_postgres_source(source, token, key, site=site)
        return await self._read_postgres_snapshot(site.tenant_uuid, resolved_uuid, resolved_name)

    # Đọc mới kết quả tìm kiếm Web từ nguồn SQL nội bộ, giữ cách đọc nguồn Dird cho cấu hình cũ.
    async def web_contacts(
        self, source, token, key, *, site, owner, term, department, field, offset, limit, refresh,
    ):
        resolved_uuid, resolved_name, is_internal, path = await self.authorize_source(source, token, key, site=site)
        # Nguồn ngoài danh bạ nội bộ chỉ được đọc qua chính nguồn Dird đã xác minh quyền.
        if not is_internal:
            snapshot, state = await self._load_dird_snapshot(
                resolved_uuid, resolved_name, path, token, key, refresh=refresh, site=site,
            )
            return snapshot, state, None
        if self.db is None:
            raise DirectoryDatabaseUnavailable("Chưa cấu hình kết nối cơ sở dữ liệu danh bạ Wazo.")
        term_key = normalize(term)
        email_local_part = ""
        if field == "email":
            for suffix in _allowed_email_suffixes(self.wazo.settings.allowed_email_domains):
                if term_key.endswith(suffix):
                    email_local_part = term_key[:-len(suffix)]
                    break
        unassigned = field in ("", "department") and department == "__unassigned__"
        department_key = "" if unassigned else normalize(department)
        page_limit = {"": limit, "department": None}.get(field, DIRECTORY_SEARCH_LIMIT)
        rows, total = await self.db.fetch_web_contacts(
            site.tenant_uuid, owner, term_key, department_key, field, page_limit, offset if not field else 0,
            email_local_part, unassigned, source_name=resolved_name,
        )
        for row in rows:
            row["directory_source_uuid"] = resolved_uuid
        snapshot = DirectorySnapshot(rows, datetime.now(timezone.utc).isoformat(), monotonic(), "", resolved_uuid)
        return snapshot, "updated", total

    # Nạp hoặc tái sử dụng snapshot PostgreSQL theo tenant; không dùng cache cũ làm fallback khi DB lỗi.
    async def _load_postgres_snapshot(self, tenant_uuid, resolved_uuid, resolved_name, refresh=False):
        scope = ("postgres", tenant_uuid, resolved_uuid, resolved_name)
        async with self.lock_for(scope):
            cached = self.tenant_samples.get(scope)
            now = monotonic()
            valid = cached and now - cached.loaded_at < SNAPSHOT_TTL
            if valid and not refresh:
                self.tenant_samples.move_to_end(scope)
                return cached, "cached"
            if refresh and valid and now < self.refresh_after.get(scope, 0):
                self.tenant_samples.move_to_end(scope)
                return cached, "cooldown"
            snapshot = await self._read_postgres_snapshot(tenant_uuid, resolved_uuid, resolved_name)
            self.remember(self.tenant_samples, scope, snapshot)
            if refresh:
                self.remember(self.refresh_after, scope, snapshot.loaded_at + MANUAL_REFRESH_INTERVAL)
            return snapshot, "updated"

    # Tải toàn bộ trang danh bạ Dird theo quyền của token hiện tại và giữ cache tách theo tenant + nguồn.
    async def _load_dird_snapshot(self, source, source_name, path, token, key, refresh=False, *, site=None):
        resolved_site = self._resolve_site(site)
        scope = (key, resolved_site.tenant_uuid, source)
        async with self.lock_for(scope):
            cached = self.samples.get(scope)
            now = monotonic()
            valid = cached and now - cached.loaded_at < SNAPSHOT_TTL
            if valid and not refresh:
                self.samples.move_to_end(scope)
                return cached, "cached"
            if refresh and valid and now < self.user_refresh_after.get(scope, 0):
                self.samples.move_to_end(scope)
                return cached, "cooldown"
            if refresh:
                self.remember(self.user_refresh_after, scope, now + MANUAL_REFRESH_INTERVAL)
            try:
                rows = await self.load_rows(path, token, site=resolved_site)
                for row in rows:
                    if not row.get("source"):
                        row["source"] = source_name
                notice = await self.describe(token, rows, site=resolved_site)
            except HTTPException as error:
                if error.status_code in (401, 403):
                    self._clear_user_cache(key, source, tenant_uuid=resolved_site.tenant_uuid)
                elif valid:
                    return cached, "failed"
                raise
            snapshot = DirectorySnapshot(rows, datetime.now(timezone.utc).isoformat(), monotonic(), notice, source)
            self.remember(self.samples, scope, snapshot)
            if refresh:
                self.remember(self.user_refresh_after, scope, snapshot.loaded_at + MANUAL_REFRESH_INTERVAL)
            return snapshot, "updated"

    # Xác minh quyền nguồn theo site trước khi đọc snapshot PostgreSQL nội bộ (hoặc Dird nếu là nguồn ngoài).
    async def contacts(self, source, token, key, refresh=False, *, site=None):
        resolved_site = self._resolve_site(site)
        resolved_uuid, resolved_name, is_internal, path = await self.authorize_source(
            source, token, key, site=resolved_site,
        )
        if is_internal:
            return await self._load_postgres_snapshot(
                resolved_site.tenant_uuid,
                resolved_uuid,
                resolved_name,
                refresh=refresh,
            )
        return await self._load_dird_snapshot(
            resolved_uuid, resolved_name, path, token, key, refresh=refresh, site=resolved_site,
        )

    # Tải danh bạ toàn tenant theo site cho cổng quản trị: đọc PostgreSQL khi site có directory_source_uuid, ngược lại đọc Confd.
    async def admin_contacts(self, refresh=False, *, site=None):
        resolved_site = self._resolve_site(site)
        if resolved_site.directory_source_uuid:
            return await self._load_postgres_snapshot(
                resolved_site.tenant_uuid,
                resolved_site.directory_source_uuid,
                "wazo_user",
                refresh=refresh,
            )
        return await self._load_admin_confd_snapshot(resolved_site, refresh=refresh)

    # Tải toàn bộ user trong tenant của site từ Confd bằng quyền quản trị và lưu cache theo SNAPSHOT_TTL.
    async def _load_admin_confd_snapshot(self, site=None, refresh=False):
        if isinstance(site, str):
            resolved_site = self.wazo.settings.site_by_tenant(site) or self._resolve_site(site)
        else:
            resolved_site = self._resolve_site(site)
        self.wazo._ensure_admin_configured(site=resolved_site)
        tenant_uuid = resolved_site.tenant_uuid
        scope = ("admin", tenant_uuid)
        async with self.lock_for(scope):
            cached = self.tenant_samples.get(scope)
            now = monotonic()
            valid = cached and now - cached.loaded_at < SNAPSHOT_TTL
            if valid and not refresh:
                self.tenant_samples.move_to_end(scope)
                return cached, "cached"
            if refresh and valid and now < self.refresh_after.get(scope, 0):
                self.tenant_samples.move_to_end(scope)
                return cached, "cooldown"
            if refresh:
                self.remember(self.refresh_after, scope, now + MANUAL_REFRESH_INTERVAL)
            try:
                rows, seen = [], set()
                async with self.wazo.admin_token_scope(
                    "smartcall-admin-directory", expiration=60, site=resolved_site,
                ) as admin_token:
                    for offset in range(0, 10000, 100):
                        data = await self.read(
                            "/api/confd/1.1/users",
                            admin_token,
                            operation="Wazo Confd (danh bạ quản trị)",
                            site=resolved_site,
                            limit=100,
                            offset=offset,
                            recurse="false",
                        )
                        page = data.get("items")
                        if not isinstance(page, list) or len(page) > 100:
                            raise HTTPException(502, "Nguồn Confd không trả trang danh bạ hợp lệ.")
                        if offset and page and all((item.get("uuid") or item.get("id")) in seen for item in page):
                            raise HTTPException(502, "Wazo lặp trang danh bạ quản trị.")
                        for contact in page:
                            if not isinstance(contact, dict):
                                continue
                            if contact.get("tenant_uuid") not in (None, tenant_uuid) or contact.get("enabled") is False:
                                continue
                            uuid = contact.get("uuid")
                            if not uuid or uuid in seen:
                                continue
                            seen.add(uuid)
                            row = published_row(contact, uuid)
                            if not row.get("number"):
                                for line in contact.get("lines") or []:
                                    if not isinstance(line, dict):
                                        continue
                                    ext = next(
                                        (
                                            item.get("exten")
                                            for item in (line.get("extensions") or [])
                                            if isinstance(item, dict) and item.get("exten")
                                        ),
                                        "",
                                    )
                                    if ext:
                                        row["number"] = str(ext)
                                        break
                            if not row.get("email"):
                                auth_emails = (contact.get("auth") or {}).get("emails") or []
                                first_addr = next(
                                    (
                                        item.get("address")
                                        for item in auth_emails
                                        if isinstance(item, dict) and item.get("address")
                                    ),
                                    "",
                                )
                                if first_addr:
                                    row["email"] = str(first_addr)
                            desc = " ".join(str(row.get("description") or "").split())
                            row["description"] = desc
                            row["department_state"] = "confirmed" if desc else "empty"
                            if not row.get("source"):
                                row["source"] = "wazo_user"
                            rows.append(row)
                        total = data.get("filtered", data.get("total"))
                        if len(page) < 100 or (isinstance(total, int) and offset + len(page) >= total):
                            break
                    else:
                        raise HTTPException(503, "Nguồn danh bạ vượt giới hạn 10.000 liên hệ.")
            except HTTPException as error:
                if error.status_code not in (401, 403, 503) and valid:
                    return cached, "failed"
                raise
            await self._attach_employee_ids(rows, tenant_uuid)
            snapshot = DirectorySnapshot(rows, datetime.now(timezone.utc).isoformat(), monotonic(), "", "confd")
            self.remember(self.tenant_samples, scope, snapshot)
            if refresh:
                self.remember(self.refresh_after, scope, snapshot.loaded_at + MANUAL_REFRESH_INTERVAL)
            return snapshot, "updated"

    # Đọc trạng thái Chatd cho trang kết quả quản trị theo site; bỏ qua an toàn nếu Chatd từ chối quyền admin.
    async def admin_presences(self, uuids, *, site=None, registration=False, sip_only=False):
        requested = list(dict.fromkeys(str(uid) for uid in (uuids or ()) if uid))
        if not requested:
            return {}
        resolved_site = self._resolve_site(site)
        tenant_uuid = resolved_site.tenant_uuid
        settings = self.wazo.settings
        if not (settings.wazo_admin_username and settings.wazo_admin_password and tenant_uuid):
            return {}
        scope = ("admin-presence", tenant_uuid)
        normalize_presence = presence_state
        ttl = PRESENCE_TTL
        if sip_only:
            # Ảnh chụp đầu ngày phải đọc trạng thái mới, không dùng cache trước 00:00 của Admin.
            scope += ("sip",)
            normalize_presence = sip_registration_state
            ttl = 0
        elif registration:
            scope += ("registration",)
            normalize_presence = registration_presence_details
            ttl = REGISTRATION_PRESENCE_TTL
        # Gộp các lượt đọc trùng cache từ nhiều cửa sổ Admin để tránh tạo đồng thời token dịch vụ.
        async with self.lock_for(scope):
            return await self._read_admin_presences(requested, resolved_site, scope, normalize_presence, ttl)

    # Đọc từng lô UUID theo tenant và giữ các trạng thái còn hạn khi Chatd trả dữ liệu một phần.
    async def _read_admin_presences(self, requested, resolved_site, scope, normalize_presence, ttl):
        now = monotonic()
        cache = self.presence.get(scope)
        if not isinstance(cache, dict):
            cache = {}
        results = {}
        missing = []
        for uid in requested:
            entry = cache.get(uid)
            if entry and entry[0] > now:
                results[uid] = entry[1]
            else:
                missing.append(uid)
        if not missing:
            return results
        try:
            async with self.wazo.admin_token_scope(
                "smartcall-admin-presence", expiration=60, site=resolved_site,
            ) as admin_token:
                for batch in uuid_batches(missing, "user_uuid"):
                    data = await self.read(
                        "/api/chatd/1.0/users/presences",
                        admin_token,
                        operation="Wazo Chatd (trạng thái quản trị)",
                        site=resolved_site,
                        user_uuid=",".join(batch),
                    )
                    items = data.get("items")
                    if isinstance(items, dict):
                        items = [
                            dict(record, uuid=uuid)
                            for uuid, record in items.items()
                            if isinstance(record, dict)
                        ]
                    if not isinstance(items, list):
                        return results
                    seen_batch = set()
                    for record in items:
                        if not isinstance(record, dict):
                            continue
                        uid = record.get("uuid") or record.get("user_uuid")
                        if uid in batch:
                            state = normalize_presence(record)
                            results[uid] = state
                            seen_batch.add(uid)
                            cache[uid] = (monotonic() + ttl, state)
                    for uid in batch:
                        if uid not in seen_batch:
                            # Dùng cùng kiểu phản hồi khi Chatd bỏ sót một UUID trong lô.
                            results.setdefault(uid, normalize_presence({}))
        except (HTTPException, httpx.HTTPError):
            return results
        if len(cache) > 4096:
            fresh_now = monotonic()
            cache = {uid: entry for uid, entry in cache.items() if entry[0] > fresh_now}
        self.remember(self.presence, scope, cache)
        return results

    # Phân giải danh sách thành viên theo UUID và/hoặc entry_ids trên đúng site; giữ id/source Dird khi trùng UUID.
    async def members(self, source, token, key, ids, entry_ids, *, site=None):
        resolved_site = self._resolve_site(site)
        authorized = await self.authorize_source(source, token, key, site=resolved_site)
        return await self._members_with_authorized(
            authorized, token, key, ids, entry_ids, site=resolved_site,
        )

    # Phân giải thành viên bằng thông tin nguồn đã xác minh quyền để dùng chung giữa /members và làm giàu Yêu thích.
    async def _members_with_authorized(self, authorized, token, key, ids, entry_ids, *, site=None):
        resolved_site = self._resolve_site(site)
        resolved_uuid, resolved_name, is_internal, path = authorized
        requested_ids = list(dict.fromkeys(str(user) for user in (ids or ()) if str(user)))
        requested_set = set(requested_ids)
        entries = {entry for entry in (entry_ids or ()) if isinstance(entry, str) and 0 < len(entry) <= 160}

        if not is_internal:
            snapshot, _ = await self._load_dird_snapshot(
                resolved_uuid, resolved_name, path, token, key, site=resolved_site,
            )
            return {
                "items": [
                    public_contact(row)
                    for row in snapshot.rows
                    if row["uuid"] in requested_set or str(row.get("id", row["uuid"])) in entries
                ]
            }

        tenant_uuid = resolved_site.tenant_uuid
        merged_by_uuid = OrderedDict()
        if requested_ids:
            if self.db is None:
                raise DirectoryDatabaseUnavailable("Chưa cấu hình kết nối cơ sở dữ liệu danh bạ Wazo.")
            sql_rows = await self.db.fetch_tenant_members(tenant_uuid, requested_ids, source_name=resolved_name)
            await self._attach_employee_ids(sql_rows, tenant_uuid)
            for row in sql_rows:
                row["directory_source_uuid"] = resolved_uuid
                contact = public_contact(row)
                merged_by_uuid[contact["uuid"]] = contact

        if entries:
            dird_snapshot, _ = await self._load_dird_snapshot(
                resolved_uuid, resolved_name, path, token, key, site=resolved_site,
            )
            for row in dird_snapshot.rows:
                if str(row.get("id", row["uuid"])) not in entries:
                    continue
                dird_contact = public_contact(row)
                user_uuid = dird_contact["uuid"]
                if user_uuid in merged_by_uuid:
                    existing = merged_by_uuid[user_uuid]
                    # Bảo toàn id và source gốc từ Dird để Web đối chiếu đúng thao tác Yêu thích.
                    if "id" in dird_contact:
                        existing["id"] = dird_contact["id"]
                    if dird_contact.get("source"):
                        existing["source"] = dird_contact["source"]
                else:
                    merged_by_uuid[user_uuid] = dird_contact

        return {"items": list(merged_by_uuid.values())}

    # Thu đủ các trang Dird theo quyền của phiên trên site tương ứng trước khi tìm kiếm và lọc.
    async def load_rows(self, path, token, *, site=None):
        resolved_site = self._resolve_site(site)
        rows, seen = [], set()
        for offset in range(0, 10000, 100):
            data = await self.read(
                path, token, operation="Wazo Dird (liên hệ)", site=resolved_site, limit=100, offset=offset,
            )
            page = data.get("items")
            if not isinstance(page, list) or len(page) > 100:
                raise HTTPException(502, "Nguồn Dird không trả trang hợp lệ.")
            if offset and page and all((item.get("uuid") or item.get("user_uuid")) in seen for item in page):
                raise HTTPException(502, "Wazo lặp trang danh bạ.")
            for contact in page:
                uuid = contact.get("uuid") or contact.get("user_uuid")
                if not uuid or uuid in seen:
                    continue
                seen.add(uuid)
                rows.append(published_row(contact, uuid))
            total = data.get("filtered", data.get("total"))
            if len(page) < 100 or isinstance(total, int) and offset + len(page) >= total:
                await self._attach_employee_ids(rows, resolved_site.tenant_uuid)
                return rows
        raise HTTPException(503, "Nguồn danh bạ vượt giới hạn 10.000 liên hệ.")

    # Đọc từng lô description từ Confd theo site bằng token chỉ định (admin khi có cấu hình, fallback user token).
    async def _read_descriptions(self, auth_token, missing, *, verify_user_token=None, site=None):
        resolved_site = self._resolve_site(site)
        notice = ""
        path = "/api/confd/1.1/users"
        for batch in uuid_batches(missing, "uuid"):
            try:
                data = await self.read(
                    path, auth_token, operation="Wazo Confd (bộ phận)", site=resolved_site,
                    view="directory", uuid=",".join(batch), limit=len(batch), recurse="false",
                )
                if not isinstance(data.get("items"), list):
                    raise HTTPException(502, "Nguồn Confd không trả danh sách bộ phận.")
            except HTTPException as error:
                if verify_user_token:
                    if error.status_code == 401:
                        await self.actor(verify_user_token, fresh=True, site=resolved_site)
                    # Chỉ thiếu phần bổ sung khi token người dùng còn hiệu lực nhưng Confd từ chối.
                    if error.status_code in (401, 403):
                        return DEPARTMENTS_PARTIAL_ACCESS
                notice = DEPARTMENTS_UPDATE_INCOMPLETE
                continue
            for item in data["items"]:
                uuid = item.get("uuid")
                if uuid not in batch or "description" not in item:
                    continue
                description = str(item.get("description") or "").strip()
                missing[uuid]["description"] = description
                missing[uuid]["department_state"] = "confirmed" if description else "empty"
        if not notice and any(row["department_state"] == "unknown" for row in missing.values()):
            return DEPARTMENTS_DATA_INCOMPLETE
        return notice

    # Phân biệt description rỗng được Confd xác nhận với thiếu quyền; ưu tiên admin token trên đúng site.
    async def describe(self, token, rows, *, site=None):
        resolved_site = self._resolve_site(site)
        missing = {}
        for row in rows:
            if str(row.get("description") or "").strip():
                row["department_state"] = "confirmed"
            else:
                row["department_state"] = "unknown"
                missing[row["uuid"]] = row
        if not missing:
            return ""
        settings = self.wazo.settings
        # User thường bị Confd chặn đọc description của người khác; khi backend có credential quản trị, dùng admin token đọc hộ đúng tập UUID từ Dird.
        if settings.wazo_admin_username and settings.wazo_admin_password and resolved_site.tenant_uuid:
            try:
                async with self.wazo.admin_token_scope(
                    "smartcall-directory-departments", expiration=60, site=resolved_site,
                ) as admin_token:
                    return await self._read_descriptions(
                        admin_token, missing, verify_user_token=None, site=resolved_site,
                    )
            except (HTTPException, httpx.HTTPError):
                return DEPARTMENTS_UPDATE_INCOMPLETE
        return await self._read_descriptions(token, missing, verify_user_token=token, site=resolved_site)

    # Chỉ lấy trạng thái của UUID thuộc snapshot đã cấp quyền cho chính token và tenant của site này.
    async def status(self, source, user, token, key, snapshot, *, site=None):
        resolved_site = self._resolve_site(site)
        path = "/api/chatd/1.0/users/presences"
        scope = (key, resolved_site.tenant_uuid, source)
        try:
            await self.read(path, token, operation="Wazo Chatd (trạng thái)", site=resolved_site, user_uuid=user)
        except HTTPException:
            self.presence.pop(scope, None)
            raise
        async with self.lock_for(scope):
            cached = self.presence.get(scope)
            if cached and cached[0] > monotonic() and cached[1] is snapshot:
                self.presence.move_to_end(scope)
                return cached[2]
            ids = [row["uuid"] for row in snapshot.rows]
            states = {}
            try:
                for batch in uuid_batches(ids, "user_uuid"):
                    data = await self.read(
                        path, token, operation="Wazo Chatd (trạng thái)",
                        site=resolved_site, user_uuid=",".join(batch),
                    )
                    items = data.get("items")
                    if isinstance(items, dict):
                        items = [dict(record, uuid=uuid) for uuid, record in items.items()
                                 if isinstance(record, dict)]
                    if not isinstance(items, list):
                        raise HTTPException(502, "Nguồn presence không trả trạng thái hợp lệ.")
                    for record in items:
                        if not isinstance(record, dict):
                            continue
                        uuid = record.get("uuid") or record.get("user_uuid")
                        if uuid in batch:
                            states[uuid] = presence_state(record)
            except HTTPException:
                self.presence.pop(scope, None)
                raise
            self.remember(self.presence, scope, (monotonic() + PRESENCE_TTL, snapshot, states))
            return states
