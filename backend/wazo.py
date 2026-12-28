"""Cấp tài khoản WebRTC qua Confd theo site/tenant; chỉ trả token của user, tuyệt đối không trả token quản trị."""
import asyncio
from contextlib import asynccontextmanager
import hashlib
import logging
import re
import secrets
from urllib.parse import quote
from fastapi import HTTPException
import httpx
from httpx import BasicAuth
from redis.exceptions import RedisError
from oidc import fail
from incidents import annotate_incident, safe_upstream_route
from postgres_store import StorageDatabaseUnavailable, encode_identity, normalize_pg_identity, split_identity

logger = logging.getLogger(__name__)
APP_SITE_IDENTITY_ISSUER = "smartcall:app"
ANDROID_REVIEWER = "smartcall-android"
# Chờ tổng cộng 15 giây giữa 11 lần thử lại khóa kho máy lẻ. Thời gian Redis và Wazo xử lý tính riêng.
PROVISION_LOCK_RETRY_DELAYS_SECONDS = (0.25, 0.5, 0.75, 1.0, 1.0, 1.5, 2.0, 2.0, 2.0, 2.0, 2.0)


# Giữ đường dẫn mẫu, site và mã HTTP gốc của lỗi tổng đài mà không lưu body upstream vào tab Admin.
def _upstream_incident(method, path, site, status, *, nested_status=None):
    return {
        "site": site.key,
        "upstream_method": method,
        "upstream_route": safe_upstream_route(path),
        "upstream_status": status,
        "nested_status": nested_status,
    }


# Chuẩn hóa bản tóm tắt site công khai phục vụ phiên đăng nhập và phản hồi lỗi chuyển site.
def _site_summary(site) -> dict:
    return {
        "key": site.key,
        "label": site.label,
        "tenant_uuid": site.tenant_uuid,
        "extension_digits": site.extension_digits,
        "wazo_url": site.wazo_url,
    }


# Kiểm tra bản ghi user Confd có trùng email liên hệ hoặc email xác thực Wazo Auth hay không.
def _match_user_email(user: dict, normalized_email: str) -> bool:
    contact_email = str(user.get("email") or "").strip().casefold()
    if contact_email == normalized_email:
        return True
    authentication_emails = (user.get("auth") or {}).get("emails") or []
    for address in authentication_emails:
        if isinstance(address, dict) and str(address.get("address") or "").strip().casefold() == normalized_email:
            return True
    return False


# Trích xuất danh sách duy nhất (giữ nguyên thứ tự) line ID, SIP endpoint UUID và extension ID từ hồ sơ Confd.
def _collect_confd_resource_ids(user_record: dict) -> tuple[list[str], list[str], list[str]]:
    line_ids = []
    sip_uuids = []
    extension_ids = []
    seen_lines = set()
    seen_sips = set()
    seen_extensions = set()

    for line in user_record.get("lines") or []:
        if not isinstance(line, dict):
            continue
        raw_line_id = line.get("id")
        if raw_line_id is not None and str(raw_line_id).strip():
            line_id = str(raw_line_id).strip()
            if line_id not in seen_lines:
                seen_lines.add(line_id)
                line_ids.append(line_id)

        endpoint_sip = line.get("endpoint_sip")
        if isinstance(endpoint_sip, dict) and endpoint_sip.get("uuid"):
            sip_uuid = str(endpoint_sip["uuid"]).strip()
            if sip_uuid and sip_uuid not in seen_sips:
                seen_sips.add(sip_uuid)
                sip_uuids.append(sip_uuid)

        for extension in line.get("extensions") or []:
            if not isinstance(extension, dict):
                continue
            raw_ext_id = extension.get("id")
            if raw_ext_id is not None and str(raw_ext_id).strip():
                ext_id = str(raw_ext_id).strip()
                if ext_id not in seen_extensions:
                    seen_extensions.add(ext_id)
                    extension_ids.append(ext_id)

    return line_ids, sip_uuids, extension_ids


# Dựng chi tiết lỗi HTTP 409 SITE_CHANGE_REQUIRED gồm site hiện tại, site yêu cầu và yêu cầu chuyển site đang mở (nếu có).
def _build_site_change_conflict_detail(current_site, requested_site, pending_request=None) -> dict:
    return {
        "code": "SITE_CHANGE_REQUIRED",
        "message": (
            f"Tài khoản hiện thuộc site {current_site.label}, "
            f"không thể cấp phiên trực tiếp ở site {requested_site.label}."
        ),
        "current_site": _site_summary(current_site),
        "requested_site": _site_summary(requested_site),
        "pending_request": pending_request,
    }


# Nhận diện lỗi HTTP 400/404/409 không nghiêm trọng khi dọn line/SIP/extension có thể đã bị Confd xóa dây chuyền.
def _is_non_fatal_cleanup_error(error: HTTPException) -> bool:
    if error.status_code in (400, 404, 409):
        return True
    detail = error.detail if isinstance(error.detail, dict) else {}
    message = str(detail.get("message") or error.detail or "")
    return any(code_text in message for code_text in ("(HTTP 400)", "(HTTP 404)", "(HTTP 409)"))


# Chuẩn hóa thông báo lỗi an toàn (không chứa mật khẩu/token) để lưu error_detail khi bước tạo tài khoản đích lỗi.
def _safe_error_detail(error: Exception) -> str:
    if isinstance(error, HTTPException):
        detail = error.detail
        if isinstance(detail, dict):
            code = str(detail.get("code") or "").strip()
            message = str(detail.get("message") or "").strip()
            combined = f"{code}: {message}" if code and message else (code or message)
            return combined[:400]
        return str(detail or f"HTTP {error.status_code}")[:400]
    return f"{type(error).__name__}: {str(error)[:300]}"


_SENSITIVE_ERROR_KEYS = frozenset({
    "password",
    "sip_password",
    "secret",
    "token",
    "access_token",
    "refresh_token",
    "admin_password",
    "authorization",
    "api_key",
})
_WAZO_URL_PATTERN = re.compile(r"https?://[^\s'\",;)}\]]+", re.IGNORECASE)
_AUTH_HEADER_VALUE_PATTERN = re.compile(r"\b(Bearer|Basic)\s+[A-Za-z0-9._~+/=-]+", re.IGNORECASE)


# Che URL nội bộ và chuỗi Bearer/Basic token nếu xuất hiện trong nội dung lỗi trả về từ Wazo.
def _redact_sensitive_wazo_text(raw_text: str) -> str:
    collapsed = " ".join(str(raw_text or "").split())
    if not collapsed:
        return ""
    without_urls = _WAZO_URL_PATTERN.sub("[url]", collapsed)
    return _AUTH_HEADER_VALUE_PATTERN.sub(r"\1 [redacted]", without_urls)


# Nhận diện khóa trường nhạy cảm để ẩn giá trị vô hướng nhưng vẫn giữ được danh sách thông báo validate.
def _is_sensitive_error_key(key: str) -> bool:
    clean_key = str(key or "").strip().casefold()
    return clean_key in _SENSITIVE_ERROR_KEYS or clean_key.endswith(
        ("_password", "_secret", "_token", "_api_key")
    )


# Chuyển cấu trúc chi tiết lỗi (dict/list/scalar) từ Wazo thành chuỗi ngắn gọn, không lộ dữ liệu mật.
def _format_safe_wazo_detail_value(value, *, depth: int = 0) -> str:
    # Giới hạn độ sâu đệ quy để tránh bùng nổ chuỗi khi Wazo trả cây details lồng nhiều tầng.
    if depth >= 6:
        return "..."
    if isinstance(value, dict):
        parts = []
        for index, (raw_key, raw_item) in enumerate(value.items()):
            if index >= 6:
                parts.append("...")
                break
            key_text = str(raw_key or "").strip()
            if _is_sensitive_error_key(key_text) and not isinstance(raw_item, (dict, list, tuple)):
                formatted_item = "***"
            else:
                formatted_item = _format_safe_wazo_detail_value(raw_item, depth=depth + 1)
            if formatted_item:
                parts.append(f"{key_text}: {formatted_item}" if key_text else formatted_item)
        return ", ".join(parts)
    if isinstance(value, (list, tuple)):
        items = []
        for raw_item in value[:4]:
            formatted_item = _format_safe_wazo_detail_value(raw_item, depth=depth + 1)
            if formatted_item:
                items.append(formatted_item)
        return "; ".join(items)
    if value is None:
        return ""
    return _redact_sensitive_wazo_text(str(value))


# Trích xuất thông báo lỗi chi tiết (đã lọc secret/URL/HTML) từ phản hồi HTTP >= 400 của Wazo.
def _extract_safe_wazo_error_detail(response) -> str:
    if not getattr(response, "content", None):
        return ""
    summary = ""
    try:
        payload = response.json()
    except (ValueError, TypeError):
        raw_text = (getattr(response, "text", "") or "").strip()
        # Bỏ qua trang HTML lỗi của proxy/nginx để không đẩy markup thô ra UI hoặc log.
        if raw_text and not raw_text.startswith("<"):
            summary = _redact_sensitive_wazo_text(raw_text)
    else:
        if isinstance(payload, list):
            summary = _format_safe_wazo_detail_value(payload)
        elif isinstance(payload, dict):
            segments = []
            seen_segments = set()
            for field_name in ("message", "reason", "details", "resource", "error_id"):
                if field_name not in payload:
                    continue
                formatted_field = _format_safe_wazo_detail_value(payload.get(field_name))
                if not formatted_field:
                    continue
                label_value = (
                    f"{field_name}: {formatted_field}"
                    if field_name in ("details", "resource", "error_id")
                    else formatted_field
                )
                if label_value not in seen_segments:
                    seen_segments.add(label_value)
                    segments.append(label_value)
            summary = " | ".join(segments) if segments else _format_safe_wazo_detail_value(payload)
        elif payload is not None:
            summary = _format_safe_wazo_detail_value(payload)

    normalized = " ".join(summary.split())
    if len(normalized) > 320:
        return normalized[:317] + "..."
    return normalized


# Dựng hồ sơ người dùng từ bản ghi yêu cầu chuyển site để tạo tài khoản mới ở site đích.
def _build_migration_profile(request_record: dict, email: str, employee_id: str) -> dict:
    name = " ".join(str(request_record.get("name") or "").split()) or email
    firstname = " ".join(str(request_record.get("firstname") or "").split())
    lastname = " ".join(str(request_record.get("lastname") or "").split())
    department = " ".join(str(request_record.get("department") or "").split())
    # Wazo Confd yêu cầu firstname khác rỗng khi POST /users; dự phòng theo tên hiển thị hoặc phần trước @ nếu thiếu.
    if not firstname:
        firstname = name or email.split("@", 1)[0]
    return {
        "name": name,
        "firstname": firstname,
        "lastname": lastname,
        "email": email,
        "department": department,
        "employee_id": employee_id,
    }


# Lấy giá trị định danh chuỗi đầu tiên khác rỗng trong danh sách trường cho phép của bản ghi Wazo Auth.
def _first_matching_auth_id(item: dict, id_fields: tuple[str, ...]) -> str:
    for field in id_fields:
        value = item.get(field)
        if isinstance(value, str) and value:
            return value
    return ""


# Lấy giá trị cấu hình xác thực SIP nguyên văn để giữ cả ký tự đặc biệt trong mật khẩu.
def _sip_auth_option(endpoint: dict, name: str) -> str | None:
    options = endpoint.get("auth_section_options")
    if not isinstance(options, (list, tuple)):
        return None
    for option in options:
        if isinstance(option, (list, tuple)) and len(option) >= 2 and option[0] == name:
            value = option[1]
            return value if isinstance(value, str) and value.strip() else None
    return None


class WazoClient:
    """Tìm/liên kết/tạo/chuyển site user theo email đã xác minh, có khóa cấp phát theo tenant."""

    # Nhận settings, HTTP client và store; không gọi máy chủ cho tới khi có thao tác đăng nhập hoặc quản trị.
    def __init__(self, settings, client, store):
        self.settings = settings
        self.client = client
        self.store = store

    # Phân giải tham số site (None/rỗng -> site mặc định, chuỗi -> tìm theo key, SiteConfig -> giữ nguyên).
    def _resolve_site(self, site=None):
        if site is None:
            return self.settings.default_site_config()
        if isinstance(site, str):
            clean_key = site.strip().lower()
            if not clean_key:
                return self.settings.default_site_config()
            matched = self.settings.site_by_key(clean_key)
            if matched is None:
                fail("SITE_INVALID", f"Site '{clean_key}' không tồn tại trong cấu hình hệ thống.", 400)
            return matched
        return site

    # Áp dụng URL/tenant của site và chuyển lỗi HTTP thành thông báo an toàn không lộ secret.
    async def request(
        self,
        method,
        path,
        *,
        token=None,
        allow_not_found=False,
        include_error_detail=True,
        site=None,
        tenant_override=None,
        **kwargs,
    ):
        resolved_site = self._resolve_site(site)
        headers = {"Accept": "application/json"}
        # Cho phép quét đa tenant qua auth_tenant hoặc bỏ Wazo-Tenant khi tenant_override được truyền tường minh.
        if tenant_override is not None:
            if tenant_override:
                headers["Wazo-Tenant"] = tenant_override
        else:
            headers["Wazo-Tenant"] = resolved_site.tenant_uuid
        if token:
            headers["X-Auth-Token"] = token
        response = await self.client.request(method, resolved_site.wazo_url + path, headers=headers, **kwargs)
        if response.status_code == 404 and allow_not_found:
            return None
        # Username do email quyết định: để Wazo chặn trùng, không tự thêm hậu tố hay chiếm tài khoản cũ.
        if response.status_code == 409 and method == "POST" and path == "/api/confd/1.1/users":
            wazo_detail = _extract_safe_wazo_error_detail(response)
            logger.warning(
                "Wazo báo xung đột 409 khi tạo user trên site %s: %s",
                resolved_site.key,
                wazo_detail or "<no detail>",
            )
            fail(
                "WAZO_CREATE_CONFLICT",
                "Wazo báo xung đột khi tạo tài khoản. Kiểm tra username lấy từ email, tài khoản xác thực còn sót hoặc máy lẻ bị trùng; không tự liên kết theo username.",
                409,
                incident=_upstream_incident(method, path, resolved_site, response.status_code),
            )
        if response.status_code >= 400:
            clean_path = path.split("?", 1)[0]
            # Khi đọc credential, body lỗi upstream có thể chứa chính cấu hình cần bảo vệ.
            wazo_detail = _extract_safe_wazo_error_detail(response) if include_error_detail else ""
            wrapped_conflict = (
                response.status_code == 400 and method == "POST" and clean_path == "/api/confd/1.1/users"
                and re.search(r"\b409\s+(?:Client Error\b.*\bConflict\b|Conflict\b)", wazo_detail, re.IGNORECASE)
            )
            incident = _upstream_incident(
                method, clean_path, resolved_site, response.status_code,
                nested_status=409 if wrapped_conflict else None,
            )
            if wrapped_conflict:
                # Chỉ chuẩn hóa phân loại vận hành; giữ hợp đồng status/body API hiện có.
                incident["code"] = "WAZO_CREATE_CONFLICT"
            logger.warning(
                "Wazo từ chối %s %s trên site %s (HTTP %s): %s",
                method,
                clean_path,
                resolved_site.key,
                response.status_code,
                wazo_detail or "<no detail>",
            )
            if wazo_detail:
                fail(
                    "WAZO_REQUEST_FAILED",
                    f"Wazo từ chối {method} {clean_path} (HTTP {response.status_code}): {wazo_detail}",
                    502,
                    incident=incident,
                )
            fail(
                "WAZO_REQUEST_FAILED",
                f"Wazo từ chối {method} {clean_path} (HTTP {response.status_code}). Kiểm tra quyền và cấu hình trên tổng đài.",
                502,
                incident=incident,
            )
        return response.json() if response.content else {}

    # Đăng nhập Wazo tại site chỉ định bằng credential riêng; token IdP không được dùng làm password.
    async def token(self, username, password, client_id, user=True, *, expiration=3600, site=None):
        resolved_site = self._resolve_site(site)
        headers = {"Wazo-Tenant": resolved_site.auth_tenant_uuid} if resolved_site.auth_tenant_uuid else {}
        body = {
            "backend": "wazo_user",
            "expiration": expiration,
            **({"access_type": "offline", "client_id": client_id} if user else {}),
        }
        response = await self.client.post(
            resolved_site.wazo_url + "/api/auth/0.1/token",
            headers=headers,
            auth=BasicAuth(username, password),
            json=body,
        )
        incident = _upstream_incident("POST", "/api/auth/0.1/token", resolved_site, response.status_code)
        if response.status_code == 401 and user:
            fail(
                "WAZO_CREDENTIALS_REQUIRED",
                "Tài khoản Wazo đã có nhưng không đăng nhập được bằng mật khẩu cấu hình. Không tự đổi mật khẩu tài khoản cũ.",
                409,
                incident=incident,
            )
        if response.status_code == 403 and user:
            fail("WAZO_AUTH_FORBIDDEN", "Tài khoản Wazo không có quyền đăng nhập hoặc đang bị hạn chế truy cập.", 403, incident=incident)
        if response.status_code >= 400:
            fail(
                "WAZO_AUTH_FAILED",
                "Không đăng nhập được Wazo. Kiểm tra credential/quyền quản trị hoặc trạng thái tài khoản.",
                502,
                incident=incident,
            )
        data = response.json().get("data", {})
        if not data.get("token"):
            fail("WAZO_RESPONSE_INVALID", "Wazo chưa trả token hợp lệ.", 502)
        return data

    # Thu hồi token Wazo theo cơ chế best-effort; cảnh báo khi lỗi mạng hoặc HTTP >= 400, giữ nguyên lỗi gốc và không lộ token.
    async def _revoke_token_best_effort(self, path, *, label, headers=None, site=None):
        resolved_site = self._resolve_site(site)
        try:
            response = await self.client.delete(resolved_site.wazo_url + path, headers=headers)
        except httpx.HTTPError as error:
            logger.warning("Không thu hồi được %s (%s).", label, type(error).__name__)
            return
        if response.status_code >= 400:
            logger.warning("Không thu hồi được %s (HTTP %s).", label, response.status_code)

    # Thử lấy khóa kho máy lẻ theo lịch chờ, rồi trả 409 nếu khóa tiếp tục bận.
    async def _acquire_provision_lock(self, site, busy_message, *, retry_delays=None):
        delays = PROVISION_LOCK_RETRY_DELAYS_SECONDS if retry_delays is None else retry_delays
        lock = self.store.redis.lock(
            self.store.key("provision", site.tenant_uuid), timeout=180, blocking_timeout=0,
        )
        if await lock.acquire(blocking=False):
            return lock
        for delay in delays:
            await asyncio.sleep(delay)
            if await lock.acquire(blocking=False):
                return lock
        fail("WAZO_PROVISION_BUSY", busy_message, 409)

    # Giải phóng khóa cấp phát theo cơ chế best-effort; bỏ qua LockNotOwnedError/RedisError sau khi hết hạn 180s để không làm hỏng phản hồi.
    async def _release_lock_best_effort(self, lock):
        try:
            if await lock.owned():
                await lock.release()
        except RedisError as error:
            logger.warning("Không giải phóng được khóa cấp phát Wazo (%s).", type(error).__name__)

    # Cấp phát admin token ngắn hạn tại site đích và luôn thu hồi sau khi thao tác dùng xong.
    @asynccontextmanager
    async def admin_token_scope(self, client_id, *, expiration=60, site=None):
        resolved_site = self._resolve_site(site)
        self._ensure_admin_configured(site=resolved_site)
        settings = self.settings

        admin_session = await self.token(
            settings.wazo_admin_username,
            settings.wazo_admin_password,
            client_id,
            user=False,
            expiration=expiration,
            site=resolved_site,
        )
        admin_token = admin_session["token"]
        try:
            yield admin_token
        finally:
            # Cố gắng thu hồi ngay cả khi xử lý thất bại. Giữ lỗi gốc nếu thu hồi gặp lỗi mạng hoặc HTTP >= 400.
            await self._revoke_token_best_effort(
                "/api/auth/0.1/token/" + admin_token,
                label="admin token Wazo sau thao tác",
                site=resolved_site,
            )

    # Kiểm tra username đã tồn tại trong danh sách user của tenant thuộc site đích hay chưa.
    async def find_username(self, username, token, *, site=None):
        resolved_site = self._resolve_site(site)
        users = await self.list_items("/api/confd/1.1/users", token, site=resolved_site, search=username)
        for user in users:
            user_tenant = user.get("tenant_uuid")
            if user_tenant and user_tenant != resolved_site.tenant_uuid:
                continue
            auth_username = str((user.get("auth") or {}).get("username") or "").strip().casefold()
            direct_username = str(user.get("username") or "").strip().casefold()
            if username in (auth_username, direct_username):
                return user
        return None

    # Lấy đủ các trang trước khi kết luận không tồn tại; lỗi API không phải danh sách rỗng.
    async def list_items(self, path, token, *, site=None, tenant_override=None, **params):
        resolved_site = self._resolve_site(site)
        result = []
        for offset in range(0, 100000, 100):
            data = await self.request(
                "GET",
                path,
                token=token,
                site=resolved_site,
                tenant_override=tenant_override,
                params={"recurse": True, **params, "limit": 100, "offset": offset},
            )
            items = data.get("items")
            if not isinstance(items, list):
                fail("WAZO_RESPONSE_INVALID", "Danh sách Wazo không đúng định dạng.", 502)
            result.extend(items)
            if len(items) < 100 or (isinstance(data.get("total"), int) and len(result) >= data["total"]):
                return result
        fail("WAZO_LIST_TOO_LARGE", "Danh sách quá lớn để cấp phát an toàn; cần thu hẹp tenant.", 502)

    # Tìm email trên toàn bộ trang của tenant đích; có tùy chọn bỏ qua lỗi khác tenant để luồng multi-site kiểm tra tiếp.
    async def find_email(self, email, token, *, site=None, allow_other_tenant=False):
        resolved_site = self._resolve_site(site)
        clean_email = str(email or "").strip().casefold()
        users = await self.list_items(
            "/api/confd/1.1/users",
            token,
            site=resolved_site,
            search=clean_email,
        )
        matching_users = []
        email_exists_in_other_tenant = False
        for user in users:
            if not _match_user_email(user, clean_email):
                continue
            user_tenant_uuid = user.get("tenant_uuid")
            if user_tenant_uuid and user_tenant_uuid != resolved_site.tenant_uuid:
                email_exists_in_other_tenant = True
            else:
                matching_users.append(user)

        if len(matching_users) > 1:
            fail("WAZO_EMAIL_CONFLICT", "Có nhiều tài khoản Wazo cùng email trong tenant đích; cần quản trị liên kết.", 409)
        if not matching_users and email_exists_in_other_tenant:
            if allow_other_tenant:
                return None
            fail("WAZO_EMAIL_OTHER_TENANT", "Email tồn tại ở tenant khác. Kiểm tra tenant đích; không tự liên kết hoặc tạo trùng.", 409)
        return matching_users[0] if matching_users else None

    # Quét danh sách user theo email trên một máy chủ Wazo (dùng recurse=True để thấy cả tenant cấu hình lẫn tenant ngoài).
    async def _scan_users_by_email_on_host(self, clean_email: str, admin_token: str, url_sites: list, anchor_site):
        auth_tenant = str(anchor_site.auth_tenant_uuid or self.settings.wazo_auth_tenant_uuid or "").strip()
        # Khi chỉ có 1 site và không đặt auth_tenant riêng, giữ Wazo-Tenant của site đó; đa site dùng auth_tenant hoặc bỏ header để recurse toàn bộ sub-tenant.
        tenant_override = auth_tenant if (len(url_sites) > 1 or auth_tenant) else anchor_site.tenant_uuid
        users = await self.list_items(
            "/api/confd/1.1/users",
            admin_token,
            site=anchor_site,
            tenant_override=tenant_override,
            search=clean_email,
        )
        configured_matches = []
        other_tenant_uuid = ""
        for user in users:
            if not _match_user_email(user, clean_email):
                continue
            user_tenant_uuid = str(user.get("tenant_uuid") or "").strip()
            if not user_tenant_uuid:
                if len(url_sites) == 1:
                    configured_matches.append((url_sites[0], user))
                continue
            matched_site = self.settings.site_by_tenant(user_tenant_uuid)
            if matched_site is not None:
                configured_matches.append((matched_site, user))
            elif not other_tenant_uuid:
                other_tenant_uuid = user_tenant_uuid
        return configured_matches, other_tenant_uuid

    # Tìm email trên tất cả site đã cấu hình: trả (matched_site, user_record, "") hoặc (None, None, other_tenant_uuid).
    # Tham số token_site chỉ rõ site đã cấp admin_token truyền vào để tránh gửi nhầm token sang host Wazo khác.
    async def find_email_across_sites(self, email, admin_token, *, token_site=None):
        clean_email = str(email or "").strip().casefold()
        if not clean_email:
            return None, None, ""
        sites = self.settings.get_sites()
        resolved_token_site = self._resolve_site(token_site)

        sites_by_url = {}
        for site_cfg in sites:
            sites_by_url.setdefault(site_cfg.wazo_url, []).append(site_cfg)

        configured_matches = []
        other_tenant_uuid = ""
        for wazo_url, url_sites in sites_by_url.items():
            if wazo_url == resolved_token_site.wazo_url:
                matched, foreign = await self._scan_users_by_email_on_host(
                    clean_email, admin_token, url_sites, resolved_token_site,
                )
            else:
                host_site = url_sites[0]
                async with self.admin_token_scope("smartcall-cross-site-lookup", expiration=60, site=host_site) as host_token:
                    matched, foreign = await self._scan_users_by_email_on_host(
                        clean_email, host_token, url_sites, host_site,
                    )
            configured_matches.extend(matched)
            if foreign and not other_tenant_uuid:
                other_tenant_uuid = foreign

        if len(configured_matches) > 1:
            fail("WAZO_EMAIL_CONFLICT", "Có nhiều tài khoản Wazo cùng email trên các site cấu hình; cần quản trị liên kết.", 409)
        if configured_matches:
            matched_site, matched_user = configured_matches[0]
            return matched_site, matched_user, ""
        if other_tenant_uuid:
            return None, None, other_tenant_uuid
        return None, None, ""

    # Context phải đúng tên thật và thuộc tenant của site sẽ nhận user mới.
    async def load_provisioning_context(self, admin_token, *, site=None):
        resolved_site = self._resolve_site(site)
        available_contexts = await self.list_items(
            "/api/confd/1.1/contexts",
            admin_token,
            site=resolved_site,
        )
        matching_contexts = []
        for context in available_contexts:
            name_matches = context.get("name") == resolved_site.context
            tenant_matches = context.get("tenant_uuid") in (None, resolved_site.tenant_uuid)
            is_enabled = context.get("enabled") is not False
            if name_matches and tenant_matches and is_enabled:
                matching_contexts.append(context)

        if len(matching_contexts) != 1:
            fail(
                "WAZO_CONTEXT_NOT_FOUND",
                "Không tìm thấy đúng context nội bộ trong tenant đích. Kiểm tra context và tenant_uuid của site cấu hình.",
                409,
            )
        return matching_contexts[0]

    # Chuyển từng label cấu hình thành UUID template thật trong tenant của site đích.
    async def load_sip_templates(self, admin_token, *, site=None):
        resolved_site = self._resolve_site(site)
        available_templates = await self.list_items(
            "/api/confd/1.1/endpoints/sip/templates",
            admin_token,
            site=resolved_site,
        )
        required_template_labels = [
            label.strip()
            for label in resolved_site.template_labels.split(",")
            if label.strip()
        ]
        selected_templates = []
        for required_label in required_template_labels:
            matching_templates = [
                template
                for template in available_templates
                if template.get("label") == required_label
                and template.get("tenant_uuid") in (None, resolved_site.tenant_uuid)
            ]
            if len(matching_templates) != 1 or not matching_templates[0].get("uuid"):
                fail(
                    "WAZO_TEMPLATE_NOT_FOUND",
                    f"Không xác định được SIP template '{required_label}' trong tenant đích.",
                    409,
                )
            selected_templates.append({"uuid": matching_templates[0]["uuid"]})

        if not selected_templates:
            fail("WAZO_TEMPLATE_NOT_FOUND", "Chưa cấu hình template WebRTC.", 409)
        return selected_templates

    # Chỉ chọn số nằm trong cả kho của site và user_ranges mà context cho phép.
    async def choose_extension_number(self, selected_context, admin_token, *, site=None):
        resolved_site = self._resolve_site(site)
        allowed_context_ranges = []
        for context_range in selected_context.get("user_ranges") or []:
            try:
                first_number = int(context_range["start"])
                last_number = int(context_range["end"])
            except (KeyError, TypeError, ValueError):
                fail("WAZO_CONTEXT_RANGE_INVALID", "user_ranges của context không đúng định dạng số.", 409)
            if first_number > last_number:
                fail("WAZO_CONTEXT_RANGE_INVALID", "Điểm đầu user_ranges lớn hơn điểm cuối.", 409)
            allowed_context_ranges.append((first_number, last_number))

        existing_extensions = await self.list_items(
            "/api/confd/1.1/extensions",
            admin_token,
            site=resolved_site,
        )
        occupied_extension_numbers = {
            str(extension.get("exten"))
            for extension in existing_extensions
            if extension.get("context") == resolved_site.context
        }
        available_extension_numbers = []
        configured_number_pool = range(
            resolved_site.extension_min,
            resolved_site.extension_max + 1,
        )
        for extension_number in configured_number_pool:
            is_allowed_by_context = not allowed_context_ranges or any(
                first_number <= extension_number <= last_number
                for first_number, last_number in allowed_context_ranges
            )
            extension_text = str(extension_number)
            if is_allowed_by_context and extension_text not in occupied_extension_numbers:
                available_extension_numbers.append(extension_text)

        if not available_extension_numbers:
            fail(
                "WAZO_EXTENSION_POOL_EMPTY",
                "Không còn máy lẻ trống trong phần giao giữa kho số cấu hình và user_ranges của context.",
                409,
            )
        return secrets.choice(available_extension_numbers)

    # Credential đăng nhập Wazo khác credential SIP; không dùng token IdP làm mật khẩu.
    def build_user_payload(
        self,
        user_profile,
        wazo_username,
        identity_marker,
        selected_templates,
        selected_extension_number,
        password=None,
        *,
        site=None,
    ):
        resolved_site = self._resolve_site(site)
        authentication_payload = {
            "username": wazo_username,
            "password": self.settings.wazo_default_password if password is None else password,
            "email_address": user_profile["email"],
            "firstname": user_profile["firstname"],
            "lastname": user_profile["lastname"],
            "purpose": "user",
        }
        sip_username = wazo_username + "_" + selected_extension_number
        sip_password = secrets.token_urlsafe(32)
        sip_endpoint_payload = {
            # SDK dùng auth username làm SIP URI; đồng bộ tên PJSIP để nhận diện endpoint/AoR.
            "name": sip_username,
            "templates": selected_templates,
            "auth_section_options": [
                ["username", sip_username],
                ["password", sip_password],
            ],
        }
        extension_payload = {
            "exten": selected_extension_number,
            "context": resolved_site.context,
        }
        line_payload = {
            "context": resolved_site.context,
            "extensions": [extension_payload],
            "endpoint_sip": sip_endpoint_payload,
        }
        return {
            "firstname": user_profile["firstname"],
            "lastname": user_profile["lastname"],
            "email": user_profile["email"],
            "description": " ".join(str(user_profile.get("department") or "").split()),
            "userfield": identity_marker,
            "auth": authentication_payload,
            "lines": [line_payload],
        }

    # Cấp phát đầy đủ user + line + extension trên site đích và trả thêm số máy lẻ đã chọn.
    async def _create_user_with_extension(
        self,
        user_profile,
        wazo_username,
        identity_marker,
        admin_token,
        provisioning_lock,
        password=None,
        *,
        site=None,
    ):
        resolved_site = self._resolve_site(site)
        selected_context = await self.load_provisioning_context(admin_token, site=resolved_site)
        selected_templates = await self.load_sip_templates(admin_token, site=resolved_site)
        selected_extension_number = await self.choose_extension_number(selected_context, admin_token, site=resolved_site)
        create_user_payload = self.build_user_payload(
            user_profile,
            wazo_username,
            identity_marker,
            selected_templates,
            selected_extension_number,
            password=password,
            site=resolved_site,
        )

        # Giữ khóa kho số tới lúc POST; lỗi/timeout không được retry tạo user mù.
        if not await provisioning_lock.owned():
            fail("WAZO_PROVISION_BUSY", "Khóa cấp phát đã hết hạn; vui lòng thử lại.", 409)
        await provisioning_lock.extend(180, replace_ttl=True)

        user = await self.request(
            "POST",
            "/api/confd/1.1/users",
            token=admin_token,
            site=resolved_site,
            json=create_user_payload,
        )
        return user, selected_extension_number

    # Kiểm tra bật cấp phát và đủ thông tin quản trị + tenant_uuid của site trước khi gọi API Wazo.
    def _ensure_admin_configured(self, site=None):
        resolved_site = self._resolve_site(site)
        if not self.settings.wazo_admin_username or not self.settings.wazo_admin_password or not resolved_site.tenant_uuid:
            fail("WAZO_NOT_CONFIGURED", "Chưa cấu hình tài khoản quản trị và tenant Wazo.", 503)

    # Chuẩn hóa email và kiểm tra domain được phép trước khi gọi API tổng đài.
    def _normalize_allowed_email(self, raw_email):
        email = str(raw_email or "").strip().casefold()
        if any(ch.isspace() or ord(ch) < 32 for ch in email) or email.count("@") != 1:
            fail("REGISTER_EMAIL_INVALID", "Email đăng ký không hợp lệ.", 422)
        local, domain = email.split("@", 1)
        if not local or not domain or "." not in domain:
            fail("REGISTER_EMAIL_INVALID", "Email đăng ký không hợp lệ.", 422)
        allowed_domains = {
            item.strip().casefold() for item in self.settings.allowed_email_domains.split(",") if item.strip()
        }
        if allowed_domains and domain not in allowed_domains:
            fail("EMAIL_NOT_ALLOWED", "Email không thuộc phạm vi được cấp tài khoản SmartCall.", 403)
        return email

    # Đọc bổ sung hồ sơ Confd và username Auth khi danh sách users không trả đủ lines/auth.
    async def _read_user_detail(self, user, admin_token, *, site=None):
        resolved_site = self._resolve_site(site)
        record = dict(user)
        username = str(record.get("username") or (record.get("auth") or {}).get("username") or "").strip()
        user_uuid = record.get("uuid")
        if user_uuid and (not record.get("lines") or not username):
            detail = await self.request(
                "GET",
                f"/api/confd/1.1/users/{user_uuid}",
                token=admin_token,
                allow_not_found=True,
                site=resolved_site,
            )
            if isinstance(detail, dict):
                record = {**record, **detail}
                username = str(record.get("username") or (record.get("auth") or {}).get("username") or "").strip()
        if user_uuid and not username:
            auth_user = await self.request(
                "GET",
                f"/api/auth/0.1/users/{user_uuid}",
                token=admin_token,
                allow_not_found=True,
                site=resolved_site,
            )
            if isinstance(auth_user, dict) and auth_user.get("username"):
                username = str(auth_user["username"]).strip()
        return record, username

    # Trích số máy lẻ đầu tiên gắn với tài khoản Wazo; trả chuỗi rỗng nếu chưa có line/extension.
    def _extract_extension(self, record):
        for line in record.get("lines") or []:
            if not isinstance(line, dict):
                continue
            for extension in line.get("extensions") or []:
                if isinstance(extension, dict) and extension.get("exten"):
                    return str(extension["exten"])
        return ""

    # Tạo bản tóm tắt hồ sơ công khai kèm thông tin site, không chứa auth, password, secret hoặc userfield nội bộ.
    def _build_public_user_summary(self, record, username, fallback_email, *, site=None):
        resolved_site = self._resolve_site(site)
        description = " ".join(str(record.get("description") or "").split())
        email = str(record.get("email") or fallback_email).strip().casefold()
        return {
            "user_uuid": str(record.get("uuid") or ""),
            "username": username,
            "email": email,
            "firstname": str(record.get("firstname") or ""),
            "lastname": str(record.get("lastname") or ""),
            "department": description,
            "description": description,
            "extension": self._extract_extension(record),
            "enabled": bool(record.get("enabled", True)),
            "host": resolved_site.wazo_url,
            "tenant_uuid": resolved_site.tenant_uuid,
            "site": resolved_site.key,
            "site_label": resolved_site.label,
            "extension_digits": resolved_site.extension_digits,
        }

    # Đăng nhập bằng credential người dùng tại site đích và xác minh token trả về khớp đúng UUID đã liên kết.
    async def _login_verified_user(
        self,
        username,
        password,
        client_id,
        expected_user_uuid,
        *,
        revoke_other_sessions=True,
        site=None,
    ):
        resolved_site = self._resolve_site(site)
        user_token = await self.token(username, password, client_id, user=True, site=resolved_site)
        metadata = user_token.get("metadata") or {}
        token_user_uuid = metadata.get("pbx_user_uuid") or metadata.get("uuid") or user_token.get("pbx_user_uuid")
        if token_user_uuid != expected_user_uuid:
            await self._revoke_token_best_effort(
                "/api/auth/0.1/token/" + user_token["token"],
                label="token Wazo lệch danh tính",
                site=resolved_site,
            )
            fail("WAZO_IDENTITY_MISMATCH", "Token Wazo không khớp với tài khoản vừa liên kết.", 502)
        if revoke_other_sessions:
            await self._revoke_other_sessions_and_tokens(
                user_token["token"],
                expected_user_uuid,
                user_token.get("session_uuid") or metadata.get("session_uuid"),
                client_id,
                site=resolved_site,
            )
        return user_token

    # Thu hồi phiên/refresh token cũ trên site đích; thiếu định danh phiên mới thì bỏ qua để tránh tự thu hồi.
    async def _revoke_other_sessions_and_tokens(self, token, user_uuid, current_session_uuid, current_client_id, *, site=None):
        if not current_session_uuid or not current_client_id:
            return
        resolved_site = self._resolve_site(site)
        headers = {"X-Auth-Token": token, "Accept": "application/json"}
        path = "/api/auth/0.1/users/" + quote(str(user_uuid), safe="")
        await self._revoke_other_auth_items(
            path + "/sessions", headers, current_session_uuid, ("uuid",), "phiên Wazo cũ", site=resolved_site,
        )
        await self._revoke_other_auth_items(
            path + "/tokens", headers, current_client_id, ("client_id", "clientId"), "refresh token Wazo cũ", site=resolved_site,
        )

    # Chỉ xóa định danh do Wazo trả về và giữ phiên hiện tại. Lỗi từ Wazo được ghi log.
    async def _revoke_other_auth_items(self, path, headers, current_id, id_fields, label, *, site=None):
        resolved_site = self._resolve_site(site)
        try:
            response = await self.client.get(resolved_site.wazo_url + path, headers=headers)
            response.raise_for_status()
            payload = response.json()
        except (httpx.HTTPError, ValueError) as error:
            logger.warning("Không đọc được danh sách %s (%s).", label, type(error).__name__)
            return
        items = payload.get("items") if isinstance(payload, dict) else None
        if not isinstance(items, list):
            logger.warning("Wazo trả danh sách %s không hợp lệ.", label)
            return
        for item in items:
            if not isinstance(item, dict):
                continue
            item_id = _first_matching_auth_id(item, id_fields)
            if item_id and item_id != current_id:
                await self._revoke_token_best_effort(
                    path + "/" + quote(item_id, safe=""), label=label, headers=headers, site=resolved_site,
                )

    # Trả về bộ phận có đổi sau khi đồng bộ Wazo; thu hồi phiên vừa cấp nếu cập nhật thất bại.
    async def _sync_description_or_rollback(
        self,
        user_record,
        profile,
        admin_token,
        user_uuid,
        user_token_value,
        client_id,
        *,
        site=None,
    ) -> bool:
        resolved_site = self._resolve_site(site)
        try:
            return await self.synchronize_department_description(user_record, profile, admin_token, site=resolved_site)
        except Exception:
            # Không giữ phiên hoạt động nếu cập nhật bộ phận lỗi; lỗi thu hồi chỉ cảnh báo để giữ nguyên lỗi gốc.
            try:
                await self.revoke_session(
                    {"token": user_token_value, "user_uuid": user_uuid},
                    client_id,
                    site=resolved_site,
                )
            except Exception as error:
                logger.warning("Không thu hồi được phiên Wazo sau lỗi đồng bộ bộ phận (%s).", type(error).__name__)
            raise

    # Dùng quyền quản trị đặt lại mật khẩu Wazo Auth khi tài khoản cũ chưa khớp mật khẩu cấu hình.
    async def _reset_user_password(self, user_uuid, new_password, admin_token, *, site=None):
        resolved_site = self._resolve_site(site)
        await self.request(
            "POST",
            "/api/auth/0.1/users/password/reset",
            token=admin_token,
            site=resolved_site,
            params={"user_uuid": user_uuid},
            json={"password": new_password},
        )

    # Thử đăng nhập Wazo; chỉ reset mật khẩu đúng 1 lần khi được phép và lỗi trả về là 401 sai mật khẩu.
    async def _login_or_reset_user(
        self,
        username,
        password,
        client_id,
        user_uuid,
        admin_token,
        *,
        allow_reset,
        revoke_other_sessions=True,
        site=None,
    ):
        resolved_site = self._resolve_site(site)
        try:
            return await self._login_verified_user(
                username,
                password,
                client_id,
                user_uuid,
                revoke_other_sessions=revoke_other_sessions,
                site=resolved_site,
            )
        except HTTPException as error:
            detail = error.detail if isinstance(error.detail, dict) else {}
            if not allow_reset or detail.get("code") != "WAZO_CREDENTIALS_REQUIRED":
                raise
            await self._reset_user_password(user_uuid, password, admin_token, site=resolved_site)
            return await self._login_verified_user(
                username,
                password,
                client_id,
                user_uuid,
                revoke_other_sessions=revoke_other_sessions,
                site=resolved_site,
            )

    # Kiểm tra UUID và email Auth trước khi được phép reset mật khẩu hoặc xóa user.
    async def _require_mobile_account(self, user, email, site, admin_token):
        user_uuid = str(user.get("uuid") or "")
        if not user_uuid or user.get("tenant_uuid") not in (None, site.tenant_uuid) or user.get("enabled") is False:
            fail("WAZO_USER_UNAVAILABLE", "Tài khoản bị khóa hoặc không thuộc site xác thực.", 403)
        auth_user = await self.request(
            "GET", f"/api/auth/0.1/users/{quote(user_uuid, safe='')}", token=admin_token,
            allow_not_found=True, site=site,
        )
        # Email liên hệ trong Confd không đủ để chứng minh quyền đối với Identity tổng đài.
        if (
            not isinstance(auth_user, dict) or auth_user.get("uuid") != user_uuid
            or auth_user.get("tenant_uuid") != site.tenant_uuid or auth_user.get("enabled") is False
            or not any(
                isinstance(entry, dict) and str(entry.get("address") or "").strip().casefold() == email
                for entry in (auth_user.get("emails") or [])
            )
        ):
            fail("WAZO_IDENTITY_MISMATCH", "Email xác thực không khớp tài khoản tổng đài.", 409)
        return user_uuid

    # Cấp phiên Android, đồng bộ bộ phận launcher sau khi xác thực và trả hồ sơ đã lưu.
    async def _login_mobile_account(self, user, profile, client_id, site, invalidate_tenant, *, created, exists):
        email = profile["email"]
        async with self.admin_token_scope("smartcall-mobile-login", site=site) as admin_token:
            user_uuid = await self._require_mobile_account(user, email, site, admin_token)
            record, username = await self._read_user_detail(user, admin_token, site=site)
            if not username:
                fail("WAZO_USERNAME_MISSING", "Không lấy được username tài khoản tổng đài.", 409)
            session = await self._login_or_reset_user(
                username, self.settings.wazo_default_password, client_id, user_uuid, admin_token,
                allow_reset=True, site=site,
            )
            # Chỉ ghi bộ phận sau khi token đã khớp UUID; bỏ snapshot cũ nếu danh bạ vừa thay đổi.
            department_changed = await self._sync_description_or_rollback(
                record, profile, admin_token, user_uuid, session["token"], client_id, site=site,
            )
            if department_changed:
                invalidate_tenant(site.tenant_uuid)
            sip_username, sip_password = await self._read_mobile_sip_credentials(user_uuid, admin_token, site=site)
        return {
            **self._build_public_user_summary(record, username, email, site=site),
            "created": created,
            "exists": exists,
            "authenticated": True,
            "reason": "",
            "token": session["token"],
            "refresh_token": session.get("refresh_token", ""),
            "sip_username": sip_username,
            "sip_password": sip_password,
        }

    # Đọc credential SIP của line chính sau khi phiên Android đã khớp với UUID người dùng.
    async def _read_mobile_sip_credentials(self, user_uuid, admin_token, *, site):
        try:
            endpoint = await self.request(
                "GET", f"/api/confd/1.1/users/{quote(user_uuid, safe='')}/lines/main/associated/endpoints/sip",
                token=admin_token, site=site, params={"view": "merged"}, allow_not_found=True,
                include_error_detail=False,
            )
        except (HTTPException, httpx.RequestError, ValueError) as error:
            # Phiên vẫn dùng được cho danh bạ và các API khác, dù App chưa thể kết nối thoại.
            logger.warning("Không đọc được cấu hình SIP Android trên site %s (%s).", site.key, type(error).__name__)
            return None, None
        # Chỉ trả credential của endpoint thuộc site đích. Một số phản hồi tổng đài bỏ trường tenant_uuid.
        if not isinstance(endpoint, dict) or endpoint.get("tenant_uuid") not in (None, site.tenant_uuid):
            return None, None
        sip_username = _sip_auth_option(endpoint, "username")
        sip_password = _sip_auth_option(endpoint, "password")
        if not sip_username or not sip_password:
            return None, None
        return sip_username, sip_password

    # Cấp mới tại site đã cấu hình, kiểm tra lại trùng email/username trong khóa kho số.
    async def _create_mobile_account(self, profile, site):
        lock = await self._acquire_provision_lock(
            site, "Site đang cấp phát tài khoản. Vui lòng thử lại.",
        )
        try:
            async with self.admin_token_scope("smartcall-mobile-create", site=site) as admin_token:
                email = profile["email"]
                username = self.username_from_email(email)
                if await self.find_email(email, admin_token, site=site) or await self.find_username(
                    username, admin_token, site=site,
                ):
                    fail("WAZO_USERNAME_EXISTS", "Tài khoản vừa thay đổi. Vui lòng đăng nhập lại.", 409)
                marker = "smartcall:register:" + hashlib.sha256(email.encode()).hexdigest()
                user, _ = await self._create_user_with_extension(
                    profile, username, marker, admin_token, lock, site=site,
                )
                return user
        finally:
            await self._release_lock_best_effort(lock)

    # Tạo bản ghi chuyển site bằng UUID đã xác minh để dùng lại cơ chế phục hồi của Web/Admin.
    async def _prepare_mobile_transfer(self, profile, user, from_site, to_site, assignment):
        email = profile["email"]
        async with self.admin_token_scope("smartcall-mobile-transfer-check", site=from_site) as admin_token:
            user_uuid = await self._require_mobile_account(user, email, from_site, admin_token)
        # Không đổi liên kết hiện hành nếu phân bổ trong DB thuộc một tài khoản khác.
        if assignment and (assignment.get("tenant_uuid"), assignment.get("user_uuid")) != (
            from_site.tenant_uuid, user_uuid,
        ):
            fail("SITE_CHANGE_CONFLICT", "Phân bổ site không khớp tài khoản hiện hành.", 409)
        mapping = await self.store.user_mapping(from_site.tenant_uuid, user_uuid)
        identity = (mapping or assignment or {}).get("identity") or encode_identity(APP_SITE_IDENTITY_ISSUER, email)
        if not assignment or assignment["identity"] != identity:
            await self.store.upsert_site_assignment(identity, email, from_site.key, from_site.tenant_uuid, user_uuid)
        request, _ = await self.store.create_or_get_site_change_request(
            identity, profile, from_site.key, to_site.key, "Chuyển theo package Android đã cấp",
        )
        return request

    # Mở phiên từ payload đã xác minh rồi cập nhật hồ sơ Web cùng site; tuần tự hóa đăng nhập theo email.
    async def authenticate_mobile_user(self, mobile, target_site, invalidate_tenant):
        if not self.settings.wazo_provisioning_enabled:
            fail("WAZO_DISABLED", "Cấp tài khoản tổng đài đang tắt.", 409)
        self._ensure_admin_configured(site=target_site)
        email = self._normalize_allowed_email(mobile.email)
        profile = {
            "email": email,
            # Launcher gửi họ và tên đệm trong first_name, tên gọi trong last_name.
            "firstname": mobile.last_name,
            "lastname": mobile.first_name,
            "name": f"{mobile.first_name} {mobile.last_name}",
            "department": mobile.department_name,
        }
        lock_key = hashlib.sha256(email.encode()).hexdigest()
        lock = self.store.redis.lock(self.store.key("mobile_auth", lock_key), timeout=600, blocking_timeout=0)
        if not await lock.acquire(blocking=False):
            fail("APP_AUTH_BUSY", "Tài khoản đang được xử lý. Vui lòng thử lại.", 409)
        try:
            result = await self._authenticate_mobile_account(
                profile, mobile.client_id, target_site, invalidate_tenant,
            )
            # Chỉ duyệt hồ sơ đã có sau khi hoàn tất cấp phiên. Nếu DB lỗi, lượt đăng nhập sau sẽ thử lại.
            try:
                await self.store.set_registration_approved(
                    target_site.tenant_uuid, email, ANDROID_REVIEWER, only_pending=True,
                )
            except StorageDatabaseUnavailable as error:
                logger.warning("Không cập nhật được phê duyệt Android ở site %s (%s).", target_site.key, type(error).__name__)
            return result
        finally:
            await self._release_lock_best_effort(lock)

    # Phân biệt tài khoản mới, cùng site và chuyển site, kể cả lần thử lại sau lỗi cấp tài khoản đích.
    async def _authenticate_mobile_account(self, profile, client_id, target_site, invalidate_tenant):
        email = profile["email"]
        assignment = await self.store.get_site_assignment_by_email(email)
        pending = await self.store.get_open_site_change_request(assignment["identity"]) if assignment else None
        async with self.admin_token_scope("smartcall-mobile-lookup", site=target_site) as admin_token:
            current_site, user, foreign_tenant = await self.find_email_across_sites(
                email, admin_token, token_site=target_site,
            )
        if foreign_tenant:
            fail("WAZO_EMAIL_OTHER_TENANT", "Tài khoản thuộc tenant chưa được cấu hình cho Android.", 409)

        resuming_transfer = pending and (pending["status"] == "migration_partial" or not user)
        if resuming_transfer or (current_site and current_site.key != target_site.key):
            if resuming_transfer:
                if pending["to_site"] != target_site.key:
                    fail("SITE_CHANGE_CONFLICT", "Đang chuyển tài khoản sang site khác.", 409)
                transfer = pending
                old_uuid = assignment.get("user_uuid") or ""
            else:
                transfer = await self._prepare_mobile_transfer(profile, user, current_site, target_site, assignment)
                old_uuid = user["uuid"]
            try:
                await self.execute_site_change(transfer["id"], ANDROID_REVIEWER, expected_source_uuid=old_uuid)
            finally:
                source_site = self.settings.site_by_key(transfer["from_site"])
                if source_site:
                    invalidate_tenant(source_site.tenant_uuid)
                invalidate_tenant(target_site.tenant_uuid)
            async with self.admin_token_scope("smartcall-mobile-read-target", site=target_site) as admin_token:
                user = await self.find_email(email, admin_token, site=target_site)
            if not user:
                fail("WAZO_RESPONSE_INVALID", "Chưa tìm thấy tài khoản tại site đích.", 502)
            return await self._login_mobile_account(
                user, profile, client_id, target_site, invalidate_tenant, created=True, exists=True,
            )

        if user:
            return await self._login_mobile_account(
                user, profile, client_id, target_site, invalidate_tenant, created=False, exists=True,
            )

        user = await self._create_mobile_account(profile, target_site)
        invalidate_tenant(target_site.tenant_uuid)
        return await self._login_mobile_account(
            user, profile, client_id, target_site, invalidate_tenant, created=True, exists=False,
        )

    # Thu hồi token/refresh mới cấp trên đúng site nếu phiên backend bị hủy trước khi giao cho Web.
    async def revoke_session(self, result, client_id, *, site=None):
        inferred_site = site
        if inferred_site is None and isinstance(result, dict):
            site_info = result.get("site")
            if isinstance(site_info, dict) and site_info.get("key"):
                inferred_site = site_info["key"]
            elif isinstance(site_info, str) and site_info:
                inferred_site = site_info
        resolved_site = self._resolve_site(inferred_site)
        try:
            await self._revoke_token_best_effort(
                "/api/auth/0.1/users/" + result["user_uuid"] + "/tokens/" + client_id,
                label="refresh token Wazo",
                headers={"X-Auth-Token": result["token"]},
                site=resolved_site,
            )
        finally:
            await self._revoke_token_best_effort(
                "/api/auth/0.1/token/" + result["token"],
                label="user token Wazo",
                site=resolved_site,
            )

    # Xóa best-effort một tài nguyên Confd dư thừa (line/SIP/extension), bỏ qua 400/404/409 nếu Confd đã cascade.
    async def _delete_confd_resource_best_effort(self, path: str, admin_token: str, *, site, label: str) -> None:
        try:
            await self.request("DELETE", path, token=admin_token, allow_not_found=True, site=site)
        except HTTPException as error:
            if _is_non_fatal_cleanup_error(error):
                return
            logger.warning("Không xóa được %s dư thừa sau khi xóa user (%s).", label, error.status_code)
        except httpx.HTTPError as error:
            logger.warning("Lỗi mạng khi xóa %s dư thừa (%s).", label, type(error).__name__)

    # Thu hồi mọi session và refresh token đang hoạt động của user trước khi xóa tài khoản trên site cũ.
    async def _revoke_all_user_auth_sessions(self, quoted_uuid: str, admin_token: str, *, site) -> None:
        try:
            sessions_payload = await self.request(
                "GET",
                f"/api/auth/0.1/users/{quoted_uuid}/sessions",
                token=admin_token,
                allow_not_found=True,
                site=site,
            )
        except (HTTPException, httpx.HTTPError) as error:
            logger.warning("Không đọc được danh sách session Wazo Auth để thu hồi (%s).", type(error).__name__)
            sessions_payload = None

        for session_item in (sessions_payload or {}).get("items") or []:
            if not isinstance(session_item, dict):
                continue
            sid = session_item.get("uuid")
            if not sid:
                continue
            try:
                await self.request(
                    "DELETE",
                    f"/api/auth/0.1/users/{quoted_uuid}/sessions/{quote(str(sid), safe='')}",
                    token=admin_token,
                    allow_not_found=True,
                    site=site,
                )
            except (HTTPException, httpx.HTTPError) as error:
                logger.warning("Không thu hồi được session Wazo Auth (%s).", type(error).__name__)

        try:
            tokens_payload = await self.request(
                "GET",
                f"/api/auth/0.1/users/{quoted_uuid}/tokens",
                token=admin_token,
                allow_not_found=True,
                site=site,
            )
        except (HTTPException, httpx.HTTPError):
            return

        for token_item in (tokens_payload or {}).get("items") or []:
            if not isinstance(token_item, dict):
                continue
            client_id = _first_matching_auth_id(token_item, ("client_id", "clientId"))
            if not client_id:
                continue
            try:
                await self.request(
                    "DELETE",
                    f"/api/auth/0.1/users/{quoted_uuid}/tokens/{quote(client_id, safe='')}",
                    token=admin_token,
                    allow_not_found=True,
                    site=site,
                )
            except (HTTPException, httpx.HTTPError) as error:
                logger.warning("Không thu hồi được refresh token Wazo Auth (%s).", type(error).__name__)

    # Tìm và xóa các Auth Identity mồ côi thuộc đúng tenant nguồn theo email hoặc username sau khi Confd user đã mất.
    async def _cleanup_orphaned_auth_users_by_email(self, email: str, admin_token: str, *, site=None) -> list[str]:
        resolved_site = self._resolve_site(site)
        clean_email = str(email or "").strip().casefold()
        if not clean_email or not resolved_site.tenant_uuid:
            return []
        expected_username = ""
        if "@" in clean_email:
            expected_username = clean_email.rpartition("@")[0]

        deleted_uuids = []
        seen_uuids = set()
        for needle in tuple(dict.fromkeys(item for item in (clean_email, expected_username) if item)):
            payload = await self.request(
                "GET",
                "/api/auth/0.1/users",
                token=admin_token,
                allow_not_found=True,
                site=resolved_site,
                params={"search": needle, "limit": 100},
            )
            items = (payload or {}).get("items") if isinstance(payload, dict) else None
            if not isinstance(items, list):
                continue
            for auth_user in items:
                if not isinstance(auth_user, dict):
                    continue
                auth_uuid = str(auth_user.get("uuid") or "").strip()
                # Chỉ được xóa Identity nằm đúng tenant nguồn để tránh động nhầm tài khoản ở site khác.
                if not auth_uuid or auth_uuid in seen_uuids or auth_user.get("tenant_uuid") != resolved_site.tenant_uuid:
                    continue
                auth_username = str(auth_user.get("username") or "").strip().casefold()
                email_matches = any(
                    isinstance(entry, dict) and str(entry.get("address") or "").strip().casefold() == clean_email
                    for entry in (auth_user.get("emails") or [])
                )
                if not email_matches and (not expected_username or auth_username != expected_username):
                    continue
                seen_uuids.add(auth_uuid)
                await self._revoke_all_user_auth_sessions(quote(auth_uuid, safe=""), admin_token, site=resolved_site)
                delete_res = await self.request(
                    "DELETE",
                    f"/api/auth/0.1/users/{quote(auth_uuid, safe='')}",
                    token=admin_token,
                    allow_not_found=True,
                    site=resolved_site,
                )
                if delete_res is not None:
                    deleted_uuids.append(auth_uuid)
        return deleted_uuids

    # Gỡ sạch tài khoản Wazo (cả Confd user lẫn Auth Identity) và line/SIP/extension ở site cũ để giải phóng máy lẻ và auth_email/username.
    async def deprovision_user_in_site(self, site, user_uuid: str, admin_token: str) -> dict:
        resolved_site = self._resolve_site(site)
        clean_uuid = str(user_uuid or "").strip()
        if not clean_uuid:
            return {
                "deleted_user": False,
                "deleted_auth_user": False,
                "line_ids": [],
                "sip_uuids": [],
                "extension_ids": [],
            }
        quoted_uuid = quote(clean_uuid, safe="")

        # Bước 1: Thu hồi best-effort các phiên và refresh token đang mở của user trên Wazo Auth.
        await self._revoke_all_user_auth_sessions(quoted_uuid, admin_token, site=resolved_site)

        # Bước 2: Đọc trước line ID, SIP endpoint UUID và extension ID gắn với user để dọn phần dư sau khi xóa user.
        user_record = await self.request(
            "GET",
            f"/api/confd/1.1/users/{quoted_uuid}",
            token=admin_token,
            allow_not_found=True,
            site=resolved_site,
        )
        deleted_user = False
        line_ids = []
        sip_uuids = []
        extension_ids = []
        if isinstance(user_record, dict):
            line_ids, sip_uuids, extension_ids = _collect_confd_resource_ids(user_record)

            # Bước 3: Xóa user Confd rồi dọn line -> SIP endpoint -> extension dư thừa.
            confd_delete_res = await self.request(
                "DELETE",
                f"/api/confd/1.1/users/{quoted_uuid}",
                token=admin_token,
                allow_not_found=True,
                site=resolved_site,
            )
            deleted_user = confd_delete_res is not None
            for line_id in line_ids:
                await self._delete_confd_resource_best_effort(
                    f"/api/confd/1.1/lines/{quote(line_id, safe='')}",
                    admin_token,
                    site=resolved_site,
                    label="line Wazo",
                )
            for sip_uuid in sip_uuids:
                await self._delete_confd_resource_best_effort(
                    f"/api/confd/1.1/endpoints/sip/{quote(sip_uuid, safe='')}",
                    admin_token,
                    site=resolved_site,
                    label="SIP endpoint Wazo",
                )
            for ext_id in extension_ids:
                await self._delete_confd_resource_best_effort(
                    f"/api/confd/1.1/extensions/{quote(ext_id, safe='')}",
                    admin_token,
                    site=resolved_site,
                    label="extension Wazo",
                )

        # Bước 4: Xóa tường minh Auth Identity (Credentials -> Identities) kể cả khi Confd user đã mất trước đó.
        auth_delete_res = await self.request(
            "DELETE",
            f"/api/auth/0.1/users/{quoted_uuid}",
            token=admin_token,
            allow_not_found=True,
            site=resolved_site,
        )
        deleted_auth_user = auth_delete_res is not None
        return {
            "deleted_user": deleted_user,
            "deleted_auth_user": deleted_auth_user,
            "line_ids": line_ids,
            "sip_uuids": sip_uuids,
            "extension_ids": extension_ids,
        }

    # Cấp tài khoản do quản trị viên chỉ định, không tạo phiên người dùng hoặc dùng khóa thử nghiệm App.
    async def create_admin_user(self, payload, site, reviewer):
        if not self.settings.wazo_provisioning_enabled:
            fail("WAZO_DISABLED", "Cấp tài khoản tổng đài đang tắt.", 409)
        email = self._normalize_allowed_email(payload.email)
        firstname = " ".join(payload.firstname.split())
        lastname = " ".join(payload.lastname.split())
        if not firstname or not lastname:
            fail("REGISTER_NAME_INVALID", "Cần nhập đầy đủ họ và tên.", 422)
        username = self.username_from_email(email)
        marker = "smartcall:register:admin:" + hashlib.sha256(email.encode()).hexdigest()
        lock = await self._acquire_provision_lock(
            site, "Đang cập nhật tài khoản trong site. Vui lòng thử lại.",
        )
        try:
            async with self.admin_token_scope("smartcall-admin-create", site=site) as token:
                assignment = await self.store.get_site_assignment_by_email(email)
                if assignment and assignment["site_key"] != site.key:
                    fail("SITE_CHANGE_REQUIRED", "Tài khoản đã thuộc site khác. Cần chuyển site.", 409)
                existing = await self.find_email(email, token, site=site, allow_other_tenant=True)
                if not existing and len(self.settings.get_sites()) > 1:
                    matched_site, existing, other_tenant = await self.find_email_across_sites(
                        email, token, token_site=site,
                    )
                    if other_tenant or (matched_site and matched_site.key != site.key):
                        fail("WAZO_EMAIL_OTHER_TENANT", "Email đã thuộc site khác.", 409)
                # Cho phép hoàn tất metadata khi lần trước đã cấp đúng user từ form Admin.
                if existing and existing.get("userfield") != marker:
                    fail("ADMIN_USER_EXISTS", "Email đã có tài khoản tại site này.", 409)
                if not existing and await self.find_username(username, token, site=site):
                    fail("WAZO_USERNAME_EXISTS", "Tên đăng nhập đã tồn tại.", 409)
                profile = {
                    "email": email,
                    "firstname": firstname,
                    "lastname": lastname,
                    "department": " ".join(payload.department.split()),
                }
                if existing:
                    user, _ = await self._read_user_detail(existing, token, site=site)
                    if any(str(user.get(key) or "").strip() != profile[key]
                           for key in ("firstname", "lastname")):
                        fail("ADMIN_USER_EXISTS", "Email đã có tài khoản tại site này.", 409)
                    extension = self._extract_extension(user)
                    profile["department"] = str(user.get("description") or "").strip()
                else:
                    # Dấu tài khoản do SmartCall cấp cho phép Single ID liên kết ở lần đăng nhập đầu.
                    user, extension = await self._create_user_with_extension(
                        profile, username, marker, token, lock, site=site,
                    )
                if not user.get("uuid"):
                    fail("WAZO_RESPONSE_INVALID", "Tổng đài chưa trả UUID sau cấp phát.", 502)
                if payload.employee_id.strip():
                    await self.store.remember_employee_id(site.tenant_uuid, user["uuid"], payload.employee_id.strip())
                await self.store.set_registration_approved(site.tenant_uuid, email, reviewer, approved=True)
                return {**profile, "uuid": user["uuid"], "extension": extension, "site": site.key}
        finally:
            await self._release_lock_best_effort(lock)

    # Xóa đúng UUID trong site và giữ email để thử lại việc dọn DB nếu bước trung gian thất bại.
    async def delete_admin_user(self, site, user_uuid):
        tenant = site.tenant_uuid
        lock = await self._acquire_provision_lock(
            site, "Đang cập nhật tài khoản trong site. Vui lòng thử lại.",
        )
        transfer_lock = None
        try:
            async with self.admin_token_scope("smartcall-admin-delete", expiration=120, site=site) as token:
                cleanup_id = tenant + ":" + user_uuid
                cleanup = await self.store.get("admin_user_cleanup", cleanup_id)
                path = f"/api/confd/1.1/users/{user_uuid}"
                auth_path = f"/api/auth/0.1/users/{user_uuid}"
                if not cleanup:
                    user = await self.request("GET", path, token=token, allow_not_found=True, site=site)
                    # Kiểm tra site từ dữ liệu do tổng đài trả về trước khi thực hiện thao tác xóa.
                    if (not user or str(user.get("tenant_uuid") or "") != tenant
                            or str(user.get("uuid") or "") != user_uuid):
                        fail("ADMIN_USER_NOT_FOUND", "Không tìm thấy người dùng trong site này.", 404)
                    auth = await self.request("GET", auth_path, token=token, allow_not_found=True, site=site)
                    if auth is not None and str(auth.get("tenant_uuid") or "") != tenant:
                        fail("ADMIN_USER_NOT_FOUND", "Tài khoản xác thực không thuộc site này.", 404)
                    mapping = await self.store.user_mapping(tenant, user_uuid)
                    identity = mapping["identity"] if mapping else ""
                    assignment = await self.store.get_site_assignment(identity) if identity else None
                    email = str(user.get("email") or "").strip().casefold()
                    if not email and assignment and assignment.get("user_uuid") == user_uuid:
                        email = str(assignment.get("email") or "").strip().casefold()
                    if not identity and email:
                        assignment = await self.store.get_site_assignment_by_email(email)
                        if (assignment and assignment.get("tenant_uuid") == tenant
                                and assignment.get("user_uuid") == user_uuid):
                            identity = str(assignment.get("identity") or "")
                    line_ids, sip_uuids, extension_ids = _collect_confd_resource_ids(user)
                    cleanup = {
                        "email": email,
                        "identity": identity,
                        "resources": [
                            f"/api/confd/1.1/{collection}/{quote(identifier, safe='')}"
                            for collection, identifiers in (
                                ("lines", line_ids), ("endpoints/sip", sip_uuids), ("extensions", extension_ids),
                            )
                            for identifier in identifiers
                        ],
                    }
                if cleanup["identity"]:
                    # Dùng chung khóa danh tính với luồng chuyển site để hai thao tác không xóa cùng lúc.
                    candidate_lock = self.store.redis.lock(
                        self.store.key("site_change", cleanup["identity"]), timeout=180, blocking_timeout=0,
                    )
                    if not await candidate_lock.acquire(blocking=False):
                        fail("SITE_CHANGE_BUSY", "Đang xử lý yêu cầu chuyển site.", 409)
                    transfer_lock = candidate_lock
                    transfer = await self.store.get_open_site_change_request(cleanup["identity"])
                    if transfer and transfer.get("status") == "migration_partial":
                        fail("SITE_CHANGE_BUSY", "Cần hoàn tất yêu cầu chuyển site trước khi xóa.", 409)
                await self.store.put("admin_user_cleanup", cleanup_id, cleanup, 7 * 86400)
                await self.deprovision_user_in_site(site, user_uuid, token)
                # Chỉ dọn liên kết và phê duyệt khi cả user điện thoại lẫn tài khoản Auth đã biến mất.
                for resource in (path, auth_path):
                    remaining = await self.request("GET", resource, token=token, allow_not_found=True, site=site)
                    if remaining is not None:
                        fail("ADMIN_USER_DELETE_INCOMPLETE", "Tổng đài chưa xác nhận xóa tài khoản.", 502)
                # Dọn lại tài nguyên còn sót bằng danh sách chụp trước khi xóa, kể cả khi thử lại.
                for resource in cleanup.get("resources", []):
                    await self.request("DELETE", resource, token=token, allow_not_found=True, site=site)
                await self.store.purge_tenant_user_data(
                    tenant, identity=cleanup["identity"], user_uuid=user_uuid, email=cleanup["email"],
                    remove_site_assignment=True,
                )
                await self.store.delete("admin_user_cleanup", cleanup_id)
                return {"deleted": True, "uuid": user_uuid, "site": site.key}
        finally:
            try:
                if transfer_lock is not None:
                    await self._release_lock_best_effort(transfer_lock)
            finally:
                await self._release_lock_best_effort(lock)

    # Tạo tài khoản mới ở site đích cho luồng chuyển site (hoặc nhận lại tài khoản nếu đã được tạo ở lượt chạy dở trước đó).
    async def _provision_destination_user_for_migration(
        self,
        req: dict,
        identity: str,
        email: str,
        employee_id: str,
        to_site,
        reviewer_username: str,
        provision_lock,
    ) -> tuple[str, str]:
        profile = _build_migration_profile(req, email, employee_id)
        app_only = split_identity(identity)[0] == APP_SITE_IDENTITY_ISSUER
        # Duyệt trước hồ sơ ở tenant đích để lần đăng nhập SSO kế tiếp không bị chặn gate phê duyệt.
        await self.store.upsert_pending_approval(to_site.tenant_uuid, email, profile, identity)
        await self.store.set_registration_approved(to_site.tenant_uuid, email, reviewer_username, approved=True)

        async with self.admin_token_scope("smartcall-site-change-provision", expiration=120, site=to_site) as to_token:
            to_user, existing_to_mapping, stale_to_mapping = await self.find_provisioning_user(
                identity,
                email,
                to_token,
                site=to_site,
                allow_other_tenant=True,
            )

            default_username = self.username_from_email(email)
            if to_user is None:
                if await self.find_username(default_username, to_token, site=to_site):
                    fail("WAZO_USERNAME_EXISTS", "Username đã tồn tại trên tổng đài site đích.", 409)
                # Danh tính riêng của App chỉ dùng định tuyến, để lần đăng nhập Single ID đầu liên kết bằng tài khoản SmartCall cấp.
                marker = (
                    "smartcall:register:" + hashlib.sha256(email.encode()).hexdigest()
                    if app_only else "smartcall:sso:" + hashlib.sha256(identity.encode()).hexdigest()
                )
                to_user, _ = await self._create_user_with_extension(
                    profile,
                    default_username,
                    marker,
                    to_token,
                    provision_lock,
                    site=to_site,
                )
                if not to_user.get("uuid"):
                    fail("WAZO_RESPONSE_INVALID", "Wazo site đích chưa trả UUID user sau cấp phát.", 502)
                resolved_username = default_username
            else:
                resolved_username = await self.resolve_account_username(
                    to_user, existing_to_mapping, False, default_username, to_token, site=to_site,
                )

            # Chừa ràng buộc mỗi UUID một liên kết trong identities cho danh tính Single ID thật.
            if not app_only:
                mapping_value = {"user_uuid": to_user["uuid"], "username": resolved_username, "managed": True}
                if stale_to_mapping:
                    await self.store.replace_mapping(
                        identity, to_site.tenant_uuid, stale_to_mapping["user_uuid"], mapping_value,
                    )
                elif not existing_to_mapping:
                    await self.store.mapping(identity, to_site.tenant_uuid, mapping_value)
            if employee_id:
                await self.store.remember_employee_id(to_site.tenant_uuid, to_user["uuid"], employee_id)
            return to_user["uuid"], resolved_username

    # Nhóm helper chuyển site: xếp theo đúng trình tự chạy của execute_site_change() bên dưới.
    # Bước 1: Đọc yêu cầu chuyển site và xác nhận còn ở trạng thái hợp lệ (pending hoặc migration_partial).
    async def _load_executable_site_change(self, request_id: str) -> dict:
        if not self.settings.wazo_provisioning_enabled:
            fail("WAZO_DISABLED", "Cấp tài khoản Wazo đang tắt trong cấu hình backend.", 409)
        req = await self.store.get_site_change_request(request_id)
        if not req:
            fail("SITE_CHANGE_NOT_FOUND", "Không tìm thấy yêu cầu chuyển site.", 404)
        if req.get("status") not in ("pending", "migration_partial"):
            fail("SITE_CHANGE_INVALID_STATUS", "Yêu cầu chuyển site đã được xử lý trước đó.", 409)
        return req

    # Bước 2: Phân giải site nguồn/đích của yêu cầu và kiểm tra sẵn sàng thông tin đăng nhập admin.
    def _resolve_site_change_endpoints(self, req: dict) -> tuple:
        from_site = self.settings.site_by_key(req.get("from_site"))
        to_site = self.settings.site_by_key(req.get("to_site"))
        if from_site is None or to_site is None:
            fail("SITE_INVALID", "Site nguồn hoặc site đích của yêu cầu không còn trong cấu hình.", 409)
        self._ensure_admin_configured(site=to_site)
        if req.get("status") == "pending":
            self._ensure_admin_configured(site=from_site)
        return from_site, to_site

    # Giữ khóa danh tính dùng chung giữa cấp phiên Web và chuyển site, trả lỗi ngay nếu đang có thao tác khác.
    async def _acquire_site_change_lock(self, identity: str):
        site_lock = self.store.redis.lock(self.store.key("site_change", identity), timeout=180, blocking_timeout=0)
        if not await site_lock.acquire(blocking=False):
            fail("SITE_CHANGE_BUSY", "Đang xử lý yêu cầu chuyển site cho tài khoản này. Vui lòng thử lại sau.", 409)
        return site_lock

    # Bước 3: Giữ khóa danh tính và khóa kho số site đích; nhả khóa đầu nếu không lấy được khóa sau.
    async def _acquire_site_change_locks(self, identity: str, to_site, *, provision_retry_delays=None):
        site_lock = await self._acquire_site_change_lock(identity)
        # Nhả khóa danh tính khi khóa đích bận, Redis lỗi hoặc request bị hủy trong lúc chờ.
        try:
            provision_lock = await self._acquire_provision_lock(
                to_site, "Đang cấp phát tài khoản khác ở site đích. Vui lòng thử lại sau.",
                retry_delays=provision_retry_delays,
            )
        except (Exception, asyncio.CancelledError):
            await self._release_lock_best_effort(site_lock)
            raise
        return site_lock, provision_lock

    # Kiểm tra trước cho luồng Android: xác nhận UUID nguồn còn khớp và site đích còn username/số trống trước khi xóa user cũ.
    async def _preflight_mobile_site_change(
        self,
        email: str,
        old_user_uuid: str,
        to_site,
        expected_source_uuid: str,
    ) -> None:
        # Android chỉ được xóa UUID đã đối chiếu, kể cả khi Web xử lý song song.
        if not expected_source_uuid or old_user_uuid != expected_source_uuid:
            fail("SITE_CHANGE_CONFLICT", "Tài khoản site nguồn đã thay đổi.", 409)
        # Phát hiện sớm site đích hết số hoặc sai cấu hình khi tài khoản nguồn vẫn còn dùng được.
        async with self.admin_token_scope("smartcall-mobile-preflight", site=to_site) as to_token:
            username = self.username_from_email(email)
            if await self.find_username(username, to_token, site=to_site):
                fail("WAZO_USERNAME_EXISTS", "Username đã tồn tại trên tổng đài site đích.", 409)
            context = await self.load_provisioning_context(to_token, site=to_site)
            await self.load_sip_templates(to_token, site=to_site)
            await self.choose_extension_number(context, to_token, site=to_site)

    # Bước 4: Gỡ tài khoản tại site cũ, dọn dữ liệu tenant cũ và ghi trạng thái trung gian migration_partial/pending_provision.
    async def _deprovision_source_site_for_migration(
        self,
        request_id: str,
        identity: str,
        email: str,
        employee_id: str,
        from_site,
        to_site,
        reviewer_username: str,
        expected_source_uuid,
    ) -> str:
        assignment = await self.store.get_site_assignment(identity)
        old_user_uuid = ""
        if assignment and assignment.get("site_key") == from_site.key and assignment.get("user_uuid"):
            old_user_uuid = str(assignment["user_uuid"]).strip()
        if not old_user_uuid:
            old_mapping = await self.store.mapping(identity, from_site.tenant_uuid)
            if old_mapping and old_mapping.get("user_uuid"):
                old_user_uuid = str(old_mapping["user_uuid"]).strip()

        if expected_source_uuid is not None:
            await self._preflight_mobile_site_change(email, old_user_uuid, to_site, expected_source_uuid)

        async with self.admin_token_scope("smartcall-site-change-deprovision", expiration=120, site=from_site) as from_token:
            if not old_user_uuid and email:
                found_old = await self.find_email(email, from_token, site=from_site, allow_other_tenant=True)
                if found_old and found_old.get("uuid"):
                    old_user_uuid = str(found_old["uuid"]).strip()

            if not employee_id and old_user_uuid:
                emp_map = await self.store.employee_ids(from_site.tenant_uuid)
                employee_id = str(emp_map.get(old_user_uuid) or "").strip()

            deleted_auth_user = False
            if old_user_uuid:
                deprov_result = await self.deprovision_user_in_site(from_site, old_user_uuid, from_token)
                deleted_auth_user = bool(deprov_result.get("deleted_auth_user"))
                # Nếu UUID cũ đã không còn trên Wazo nhưng vẫn còn user trùng email tại site cũ, dọn nốt để giải phóng auth_email.
                if expected_source_uuid is None and not deprov_result["deleted_user"] and email:
                    fallback_old = await self.find_email(email, from_token, site=from_site, allow_other_tenant=True)
                    if fallback_old and fallback_old.get("uuid") and fallback_old["uuid"] != old_user_uuid:
                        fallback_res = await self.deprovision_user_in_site(from_site, fallback_old["uuid"], from_token)
                        deleted_auth_user = deleted_auth_user or bool(fallback_res.get("deleted_auth_user"))
            if expected_source_uuid is None and email and not deleted_auth_user:
                await self._cleanup_orphaned_auth_users_by_email(email, from_token, site=from_site)

        await self.store.purge_tenant_user_data(
            from_site.tenant_uuid,
            identity=identity,
            user_uuid=old_user_uuid,
            email=email,
        )
        # Ghi nhận migration_partial + pending_provision trước khi sang site đích để retry an toàn nếu bước sau lỗi.
        await self.store.update_site_change_status(
            request_id,
            status="migration_partial",
            reviewed_by=reviewer_username,
            error_detail="",
            from_status="pending",
        )
        await self.store.upsert_site_assignment(
            identity,
            email,
            to_site.key,
            to_site.tenant_uuid,
            "",
            status="pending_provision",
        )
        return employee_id

    # Bước 5: Cấp user ở site đích (ghi nhận error_detail khi lỗi để thử lại), kích hoạt assignment và chốt approved.
    async def _finalize_destination_migration(
        self,
        request_id: str,
        req: dict,
        identity: str,
        email: str,
        employee_id: str,
        to_site,
        reviewer_username: str,
        provision_lock,
    ) -> dict:
        try:
            new_user_uuid, _ = await self._provision_destination_user_for_migration(
                req, identity, email, employee_id, to_site, reviewer_username, provision_lock,
            )
        except Exception as error:
            annotate_incident(stage="migration_destination", site=to_site.key)
            try:
                await self.store.update_site_change_status(
                    request_id,
                    status="migration_partial",
                    reviewed_by=reviewer_username,
                    error_detail=_safe_error_detail(error),
                    from_status="migration_partial",
                )
            except Exception as record_error:
                logger.warning("Không lưu được error_detail cho migration_partial (%s).", type(record_error).__name__)
            raise

        await self.store.upsert_site_assignment(
            identity,
            email,
            to_site.key,
            to_site.tenant_uuid,
            new_user_uuid,
            status="active",
        )
        updated_request = await self.store.update_site_change_status(
            request_id,
            status="approved",
            reviewed_by=reviewer_username,
            error_detail="",
            from_status="migration_partial",
        )
        if not updated_request:
            fail("SITE_CHANGE_INVALID_STATUS", "Không thể hoàn tất trạng thái yêu cầu chuyển site.", 409)
        return updated_request

    # Chốt từ chối trong cùng khóa danh tính với Android và Admin để không chen vào lúc đang chuyển site.
    async def reject_site_change(self, request_id, reviewer_username, reason):
        request = await self.store.get_site_change_request(request_id)
        if not request:
            fail("SITE_CHANGE_NOT_FOUND", "Không tìm thấy yêu cầu chuyển site.", 404)
        if request["status"] != "pending":
            fail("SITE_CHANGE_NOT_PENDING", "Yêu cầu chuyển site không còn ở trạng thái chờ duyệt.", 409)
        site_lock = await self._acquire_site_change_lock(normalize_pg_identity(request["identity"]))
        try:
            # Kiểm tra trạng thái lúc ghi vì Android có thể đã hoàn tất trước khi lấy được khóa.
            updated = await self.store.update_site_change_status(
                request_id, status="rejected", reviewed_by=reviewer_username,
                error_detail=reason, from_status="pending",
            )
            if not updated:
                fail("SITE_CHANGE_NOT_PENDING", "Yêu cầu chuyển site đã được xử lý trước đó.", 409)
            return updated
        finally:
            await self._release_lock_best_effort(site_lock)

    # Thực thi chuyển site có khóa phân tán và trạng thái trung gian để thử lại bước cấp tài khoản đích.
    async def execute_site_change(self, request_id: str, reviewer_username: str, *, expected_source_uuid=None) -> dict:
        req = await self._load_executable_site_change(request_id)
        from_site, to_site = self._resolve_site_change_endpoints(req)
        identity = normalize_pg_identity(req["identity"])
        # Cả Android và Admin chuyển site đều chờ ngắn theo PROVISION_LOCK_RETRY_DELAYS_SECONDS khi kho số site đích bận.
        site_lock, provision_lock = await self._acquire_site_change_locks(identity, to_site)
        try:
            # Đọc lại yêu cầu bên trong khóa để tránh chạy lặp khi hai yêu cầu duyệt đến sát nhau.
            req = await self._load_executable_site_change(request_id)
            email = str(req.get("email") or "").strip().casefold()
            employee_id = str(req.get("employee_id") or "").strip()
            if req["status"] == "pending":
                employee_id = await self._deprovision_source_site_for_migration(
                    request_id,
                    identity,
                    email,
                    employee_id,
                    from_site,
                    to_site,
                    reviewer_username,
                    expected_source_uuid,
                )
            return await self._finalize_destination_migration(
                request_id,
                req,
                identity,
                email,
                employee_id,
                to_site,
                reviewer_username,
                provision_lock,
            )
        finally:
            try:
                await self._release_lock_best_effort(provision_lock)
            finally:
                await self._release_lock_best_effort(site_lock)

    # Đồng bộ tên endpoint cũ do SmartCall quản lý trên site đích, giữ nguyên password và các option SIP.
    async def repair_managed_sip_name(self, user_uuid, admin_token, *, site=None):
        resolved_site = self._resolve_site(site)
        endpoint = await self.request(
            "GET",
            f"/api/confd/1.1/users/{user_uuid}/lines/main/associated/endpoints/sip",
            token=admin_token,
            site=resolved_site,
            params={"view": "merged"},
        )
        sip_username = _sip_auth_option(endpoint, "username")
        if not endpoint.get("uuid") or not sip_username:
            fail("WAZO_SIP_CONFIG_INVALID", "Line chính chưa có endpoint UUID hoặc SIP username hợp lệ.", 409)
        if endpoint.get("name") != sip_username:
            # Chỉ sửa endpoint của user được xác nhận managed; không sửa template hoặc credential.
            await self.request(
                "PUT",
                "/api/confd/1.1/endpoints/sip/" + endpoint["uuid"],
                token=admin_token,
                site=resolved_site,
                json={"name": sip_username},
            )

    # Ghi bộ phận từ hồ sơ đã xác thực vào Wazo và trả True khi đã ghi; giữ mô tả cũ nếu bộ phận rỗng.
    async def synchronize_department_description(self, user, profile, admin_token, *, site=None) -> bool:
        resolved_site = self._resolve_site(site)
        department = " ".join(str(profile.get("department") or "").split())
        if not department or user.get("description") == department:
            return False
        # Chỉ cập nhật field đã thống nhất; không gửi lại auth/password/line hay marker userfield.
        await self.request(
            "PUT",
            "/api/confd/1.1/users/" + user["uuid"],
            token=admin_token,
            site=resolved_site,
            json={"description": department},
        )
        user["description"] = department
        return True

    # Lấy nguyên phần trước @ làm username auth; chuẩn hóa chữ thường theo email từ IdP.
    def username_from_email(self, email):
        normalized_email = str(email or "").strip().casefold()
        username, separator, domain = normalized_email.rpartition("@")
        # Không bỏ ký tự hay nối hậu tố: username phải phản ánh đúng email công ty đã xác thực.
        if (
            not separator
            or not username
            or not domain
            or "@" in username
            or len(username) > 256
            or any(character.isspace() or ord(character) < 32 for character in normalized_email)
        ):
            fail("WAZO_EMAIL_INVALID", "Email Single ID không hợp lệ để tạo username Wazo.", 409)
        return username

    # Tìm bằng UUID đã liên kết trong tenant của site đích trước; chỉ tìm theo email khi chưa có liên kết hợp lệ.
    async def find_provisioning_user(self, identity, email, admin_token, *, site=None, allow_other_tenant=False):
        resolved_site = self._resolve_site(site)
        mapping = await self.store.mapping(identity, resolved_site.tenant_uuid)
        stale_mapping = None
        user = None
        if mapping:
            user = await self.request(
                "GET",
                "/api/confd/1.1/users/" + mapping["user_uuid"],
                token=admin_token,
                allow_not_found=True,
                site=resolved_site,
            )
            # Chỉ 404 của UUID cụ thể mới cho phép tìm/tạo lại; 401/403/timeout vẫn dừng.
            if user is None:
                stale_mapping = mapping
                mapping = None
        if not mapping:
            user = await self.find_email(
                email, admin_token, site=resolved_site, allow_other_tenant=allow_other_tenant,
            )
        return user, mapping, stale_mapping

    # Ưu tiên username đã lưu, sau đó đọc username Auth thực tế của tài khoản cũ trên site đích.
    async def resolve_account_username(self, user, mapping, created, default_username, admin_token, *, site=None):
        resolved_site = self._resolve_site(site)
        auth = user.get("auth") or {}
        username = mapping["username"] if mapping else auth.get("username")
        # Chỉ user vừa tạo mới có username theo quy tắc mới; user cũ phải đọc username thật.
        if not username and created:
            username = default_username
        if not username:
            auth_user = await self.request(
                "GET",
                "/api/auth/0.1/users/" + user["uuid"],
                token=admin_token,
                site=resolved_site,
            )
            username = auth_user.get("username")
        if not username:
            fail("WAZO_USERNAME_MISSING", "Không lấy được username Wazo của tài khoản hiện có.", 409)
        return username

    # Tìm xem người dùng đã có mapping đang hoạt động trên một site cấu hình khác hay chưa (tự backfill assignment nếu tìm thấy).
    async def _backfill_assignment_from_other_site_mappings(self, identity: str, email: str, target_site):
        for candidate_site in self.settings.get_sites():
            if candidate_site.key == target_site.key or not candidate_site.tenant_uuid:
                continue
            cand_mapping = await self.store.mapping(identity, candidate_site.tenant_uuid)
            if not cand_mapping or not cand_mapping.get("user_uuid"):
                continue
            async with self.admin_token_scope("smartcall-check-site", expiration=60, site=candidate_site) as cand_token:
                cand_user = await self.request(
                    "GET",
                    "/api/confd/1.1/users/" + cand_mapping["user_uuid"],
                    token=cand_token,
                    allow_not_found=True,
                    site=candidate_site,
                )
            if cand_user is not None:
                await self.store.upsert_site_assignment(
                    identity,
                    email,
                    candidate_site.key,
                    candidate_site.tenant_uuid,
                    cand_user.get("uuid") or cand_mapping["user_uuid"],
                    status="active",
                )
                pending_req = await self.store.get_open_site_change_request(identity)
                raise HTTPException(
                    409,
                    detail=_build_site_change_conflict_detail(candidate_site, target_site, pending_req),
                )

    # Đọc phân bổ hiện tại và trả thông tin chuyển site nếu yêu cầu cấp phiên không còn đúng khu vực.
    async def _require_provision_site_assignment(self, identity: str, target_site):
        assignment = await self.store.get_site_assignment(identity)
        # Site có thể đổi trong khi chờ khóa, nên kiểm tra lại trước khi dùng phân bổ để cấp phiên.
        if assignment is not None and assignment.get("site_key") != target_site.key:
            current_site = self.settings.site_by_key(assignment.get("site_key"))
            if current_site is None:
                fail("SITE_INVALID", "Site hiện tại của tài khoản không còn trong cấu hình hệ thống.", 409)
            pending_req = await self.store.get_open_site_change_request(identity)
            raise HTTPException(409, detail=_build_site_change_conflict_detail(current_site, target_site, pending_req))
        return assignment

    # Tìm tài khoản Wazo trên site đích (hoặc phát hiện xung đột site/tenant khác) và kiểm tra cổng phê duyệt đăng ký mới.
    async def _resolve_or_gate_provision_user(
        self,
        identity,
        profile,
        clean_email,
        assignment,
        was_pending_provision,
        multi_site,
        target_site,
        admin_token,
    ):
        issuer, subject = split_identity(identity)
        digest = hashlib.sha256(identity.encode()).hexdigest()
        marker = "smartcall:sso:" + digest
        # Chấp nhận thêm hash theo định dạng cũ (iss\0sub) để không mất liên kết tài khoản Wazo đã cấp trước đó.
        legacy_markers = {marker}
        if subject:
            legacy_identity = f"{issuer}\0{subject}"
            legacy_markers.add("smartcall:sso:" + hashlib.sha256(legacy_identity.encode()).hexdigest())
        default_username = self.username_from_email(profile["email"])
        user, mapping, stale_mapping = await self.find_provisioning_user(
            identity,
            profile["email"],
            admin_token,
            site=target_site,
            allow_other_tenant=multi_site,
        )

        # Nếu chưa có assignment và chưa có user tại site đích ở chế độ multi-site, kiểm tra toàn bộ các site trước khi duyệt/tạo mới.
        if assignment is None and not user and multi_site:
            matched_site, matched_user, other_tenant_uuid = await self.find_email_across_sites(
                clean_email, admin_token, token_site=target_site,
            )
            if matched_site is not None and matched_user is not None and matched_site.key != target_site.key:
                await self.store.upsert_site_assignment(
                    identity,
                    clean_email,
                    matched_site.key,
                    matched_site.tenant_uuid,
                    str(matched_user.get("uuid") or ""),
                    status="active",
                )
                pending_req = await self.store.get_open_site_change_request(identity)
                raise HTTPException(
                    409,
                    detail=_build_site_change_conflict_detail(matched_site, target_site, pending_req),
                )
            if other_tenant_uuid:
                fail(
                    "WAZO_EMAIL_OTHER_TENANT",
                    "Email tồn tại ở tenant khác. Kiểm tra tenant đích; không tự liên kết hoặc tạo trùng.",
                    409,
                )

        # Tài khoản bị khóa hoặc thuộc tenant khác không được phép liên kết vào phiên hiện tại.
        if user and (user.get("tenant_uuid") not in (None, target_site.tenant_uuid) or user.get("enabled") is False):
            fail("WAZO_USER_UNAVAILABLE", "Tài khoản Wazo bị khóa hoặc không thuộc tenant cấu hình.", 403)

        # Khi pending_provision từ yêu cầu chuyển site đã được duyệt, cho phép cấp luôn ở site đích mà không chặn lại gate phê duyệt.
        if not user and bool(self.settings.sso_approval_required) and not was_pending_provision:
            approval = await self.store.get_registration_approval(target_site.tenant_uuid, clean_email)
            if not approval or not approval.get("approved"):
                await self.store.upsert_pending_approval(
                    target_site.tenant_uuid, clean_email, profile, identity,
                )
                default_contact = "quản trị viên hệ thống"
                contact_text = str(self.settings.approval_contact_text or "").strip() or default_contact
                detail = {
                    "code": "WAZO_APPROVAL_REQUIRED",
                    "message": f"Tài khoản chưa được phê duyệt sử dụng. Vui lòng liên hệ {contact_text} để được phê duyệt.",
                }
                # Web dịch vai trò mặc định, còn dữ liệu liên hệ do công ty cung cấp được giữ nguyên.
                if contact_text != default_contact:
                    detail["contact"] = contact_text
                raise HTTPException(403, detail=detail)

        return user, mapping, stale_mapping, issuer, marker, legacy_markers, default_username

    # Liên kết tài khoản hiện có hoặc tạo user+máy lẻ mới, kiểm tra trùng danh tính, gia hạn khóa và lưu mapping ngay khi vừa tạo.
    async def _link_or_create_provision_user(
        self,
        identity,
        profile,
        target_site,
        admin_token,
        lock,
        user,
        mapping,
        stale_mapping,
        issuer,
        marker,
        legacy_markers,
        default_username,
    ):
        settings = self.settings
        auto_link_old_issuer = bool(settings.wazo_sso_auto_link_old_issuer)
        can_login_existing = bool(settings.wazo_existing_password_login or auto_link_old_issuer)
        userfield = str(user.get("userfield") or "") if user else ""
        # Tài khoản Android do SmartCall cấp mang tiền tố smartcall:register:, cho phép Web SSO liên kết.
        was_originally_managed = (
            bool(mapping and mapping["managed"])
            or userfield in legacy_markers
            or userfield.startswith("smartcall:register:")
        )
        created = False
        if not user:
            user, _ = await self._create_user_with_extension(
                profile,
                default_username,
                marker,
                admin_token,
                lock,
                site=target_site,
            )
            was_originally_managed = True
            created = True
        if not user.get("uuid"):
            fail("WAZO_RESPONSE_INVALID", "Wazo chưa trả UUID user sau cấp phát.", 502)
        if not was_originally_managed and not can_login_existing:
            fail(
                "WAZO_ACCOUNT_LINK_REQUIRED",
                "Email đã có tài khoản Wazo. Cần cơ chế SSO hoặc cho phép thử mật khẩu cấu hình; backend không đổi mật khẩu cũ.",
                409,
            )
        managed = bool(was_originally_managed or auto_link_old_issuer)
        if was_originally_managed and not created:
            await self.repair_managed_sip_name(user["uuid"], admin_token, site=target_site)
        username = await self.resolve_account_username(
            user, mapping, created, default_username, admin_token, site=target_site,
        )
        # Không để hai sub thuộc cùng một issuer chiếm chung tài khoản trước khi thử reset mật khẩu.
        if not created and not mapping:
            existing_binding = await self.store.user_mapping(target_site.tenant_uuid, user["uuid"])
            if existing_binding and normalize_pg_identity(existing_binding["identity"]) != identity:
                old_issuer = split_identity(existing_binding["identity"])[0]
                if not auto_link_old_issuer or old_issuer == issuer:
                    fail("IDENTITY_CONFLICT", "Tài khoản Wazo đã được liên kết với danh tính khác.", 409)
        # Gia hạn khóa trước khi ghi mapping để tránh mất quyền giữ chỗ khi Wazo phản hồi chậm.
        if not await lock.owned():
            fail("WAZO_PROVISION_BUSY", "Khóa cấp phát đã hết hạn; vui lòng thử lại.", 409)
        await lock.extend(180, replace_ttl=True)
        mapping_value = dict(user_uuid=user["uuid"], username=username, managed=managed)
        if created:
            # Lưu ngay sau khi tạo mới: retry không được phép tạo trùng user thứ hai.
            if stale_mapping:
                await self.store.replace_mapping(
                    identity, target_site.tenant_uuid, stale_mapping["user_uuid"], mapping_value,
                )
            else:
                await self.store.mapping(identity, target_site.tenant_uuid, mapping_value)
        return user, created, username, mapping_value, auto_link_old_issuer

    # Lấy token Wazo cho user, cập nhật mapping/mô tả phòng ban, kích hoạt assignment và chốt yêu cầu chuyển site đang chờ.
    async def _finalize_provision_session(
        self,
        identity,
        profile,
        clean_email,
        target_site,
        admin_token,
        client_id,
        user,
        created,
        username,
        mapping,
        stale_mapping,
        mapping_value,
        auto_link_old_issuer,
        was_pending_provision,
    ):
        user_token = await self._login_or_reset_user(
            username,
            self.settings.wazo_default_password,
            client_id,
            user["uuid"],
            admin_token,
            allow_reset=bool(self.settings.wazo_sso_reset_password),
            site=target_site,
        )
        if not created:
            if stale_mapping:
                await self.store.replace_mapping(
                    identity, target_site.tenant_uuid, stale_mapping["user_uuid"], mapping_value,
                )
            elif auto_link_old_issuer:
                await self.store.migrate_issuer_mapping(identity, target_site.tenant_uuid, mapping_value)
            elif not mapping:
                await self.store.mapping(identity, target_site.tenant_uuid, mapping_value)
        # Chỉ cập nhật tài khoản cũ sau khi token đã được xác nhận đúng UUID đã liên kết.
        await self._sync_description_or_rollback(
            user,
            profile,
            admin_token,
            user["uuid"],
            user_token["token"],
            client_id,
            site=target_site,
        )
        # Lưu hoặc kích hoạt phân bổ site ngay sau khi phiên user trên site đích đã hợp lệ hoàn toàn.
        if target_site.tenant_uuid:
            await self.store.upsert_site_assignment(
                identity,
                clean_email,
                target_site.key,
                target_site.tenant_uuid,
                user["uuid"],
                status="active",
            )
        if was_pending_provision:
            open_req = await self.store.get_open_site_change_request(identity)
            if (
                open_req
                and open_req.get("status") == "migration_partial"
                and open_req.get("to_site") == target_site.key
            ):
                await self.store.update_site_change_status(
                    open_req["id"],
                    status="approved",
                    reviewed_by=open_req.get("reviewed_by") or "system",
                    error_detail="",
                    from_status="migration_partial",
                )
                if open_req.get("employee_id") and target_site.tenant_uuid:
                    await self.store.remember_employee_id(
                        target_site.tenant_uuid, user["uuid"], open_req["employee_id"],
                    )
        return dict(
            token=user_token["token"],
            refresh_token=user_token.get("refresh_token", ""),
            user_uuid=user["uuid"],
            host=target_site.wazo_url,
            username=username,
            created=created,
            profile=profile,
            site=_site_summary(target_site),
        )

    # Cấp phát có khóa phân tán theo site đích; kiểm tra gán site chống đăng nhập chéo site và giữ tương thích đơn site.
    async def provision(self, session, client_id, *, site=None):
        settings = self.settings
        if not settings.wazo_provisioning_enabled:
            fail("WAZO_DISABLED", "Đã xác thực Single ID. Cấp phiên Wazo đang tắt trong cấu hình backend.", 409)
        target_site = self._resolve_site(site or session.get("selected_site"))
        self._ensure_admin_configured(site=target_site)
        identity = normalize_pg_identity(session["identity"])
        profile = session["profile"]
        clean_email = str(profile.get("email") or "").strip().casefold()
        multi_site = len(settings.get_sites()) > 1
        await self._require_provision_site_assignment(identity, target_site)

        # Khóa tenant bảo vệ kho máy lẻ trước khi đọc và cấp tài khoản.
        lock = await self._acquire_provision_lock(
            target_site, "Đang cấp phát tài khoản khác. Vui lòng thử lại sau.",
        )
        site_lock = None
        try:
            # Lấy khóa danh tính không chờ vì luồng chuyển site có thể đang giữ khóa này và đợi kho số.
            site_lock = await self._acquire_site_change_lock(identity)
            assignment = await self._require_provision_site_assignment(identity, target_site)
            was_pending_provision = bool(assignment and assignment.get("status") == "pending_provision")
            if assignment is None and multi_site:
                await self._backfill_assignment_from_other_site_mappings(identity, clean_email, target_site)
            async with self.admin_token_scope("smartcall-provision", expiration=3600, site=target_site) as admin_token:
                (
                    user,
                    mapping,
                    stale_mapping,
                    issuer,
                    marker,
                    legacy_markers,
                    default_username,
                ) = await self._resolve_or_gate_provision_user(
                    identity,
                    profile,
                    clean_email,
                    assignment,
                    was_pending_provision,
                    multi_site,
                    target_site,
                    admin_token,
                )
                user, created, username, mapping_value, auto_link_old_issuer = await self._link_or_create_provision_user(
                    identity,
                    profile,
                    target_site,
                    admin_token,
                    lock,
                    user,
                    mapping,
                    stale_mapping,
                    issuer,
                    marker,
                    legacy_markers,
                    default_username,
                )
                return await self._finalize_provision_session(
                    identity,
                    profile,
                    clean_email,
                    target_site,
                    admin_token,
                    client_id,
                    user,
                    created,
                    username,
                    mapping,
                    stale_mapping,
                    mapping_value,
                    auto_link_old_issuer,
                    was_pending_provision,
                )
        finally:
            try:
                if site_lock is not None:
                    await self._release_lock_best_effort(site_lock)
            finally:
                await self._release_lock_best_effort(lock)
