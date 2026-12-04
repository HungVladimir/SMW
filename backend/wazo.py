"""Cấp tài khoản WebRTC qua Confd theo site/tenant; chỉ trả token của user, tuyệt đối không trả token quản trị."""
from contextlib import asynccontextmanager
import hashlib
import logging
import re
import secrets
from urllib.parse import quote
from uuid import UUID
from fastapi import HTTPException
import httpx
from httpx import BasicAuth
from redis.exceptions import RedisError
from oidc import fail
from postgres_store import encode_identity, normalize_pg_identity, split_identity

logger = logging.getLogger(__name__)
APP_SITE_IDENTITY_ISSUER = "smartcall:app"


# So khớp phân bổ với đúng user và tenant từ token đã xác minh.
def owns_site_assignment(assignment, user_uuid, site):
    return bool(
        assignment and assignment.get("status") == "active"
        and assignment.get("tenant_uuid") == site.tenant_uuid
        and assignment.get("user_uuid") == user_uuid
    )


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


# Lấy chuỗi SIP username đầu tiên trong auth_section_options của endpoint SIP Wazo.
def _extract_sip_username(endpoint: dict) -> str | None:
    for option in endpoint.get("auth_section_options") or []:
        if isinstance(option, (list, tuple)) and len(option) >= 2 and option[0] == "username":
            return option[1]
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
            )
        if response.status_code >= 400:
            clean_path = path.split("?", 1)[0]
            wazo_detail = _extract_safe_wazo_error_detail(response)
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
                )
            fail(
                "WAZO_REQUEST_FAILED",
                f"Wazo từ chối {method} {clean_path} (HTTP {response.status_code}). Kiểm tra quyền và cấu hình trên tổng đài.",
                502,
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
        if response.status_code == 401 and user:
            fail(
                "WAZO_CREDENTIALS_REQUIRED",
                "Tài khoản Wazo đã có nhưng không đăng nhập được bằng mật khẩu cấu hình. Không tự đổi mật khẩu tài khoản cũ.",
                409,
            )
        if response.status_code == 403 and user:
            fail("WAZO_AUTH_FORBIDDEN", "Tài khoản Wazo không có quyền đăng nhập hoặc đang bị hạn chế truy cập.", 403)
        if response.status_code >= 400:
            fail(
                "WAZO_AUTH_FAILED",
                "Không đăng nhập được Wazo. Kiểm tra credential/quyền quản trị hoặc trạng thái tài khoản.",
                502,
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

    # Đồng bộ bộ phận lên Wazo sau khi có user token; thu hồi phiên vừa cấp nếu cập nhật thất bại.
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
    ):
        resolved_site = self._resolve_site(site)
        try:
            await self.synchronize_department_description(user_record, profile, admin_token, site=resolved_site)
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

    # Xác thực tài khoản hiện có trên site đích để cấp user token; chỉ đặt lại mật khẩu khi allow_reset=True.
    async def _resolve_existing_user_session(
        self,
        existing_user,
        email,
        admin_token,
        *,
        department="",
        password=None,
        client_id="smartcall-app",
        sync_department=False,
        allow_reset=True,
        revoke_other_sessions=True,
        site=None,
    ):
        resolved_site = self._resolve_site(site)
        record, existing_username = await self._read_user_detail(existing_user, admin_token, site=resolved_site)
        summary = self._build_public_user_summary(record, existing_username, email, site=resolved_site)
        # Chặn đăng nhập và không đồng bộ mật khẩu khi tài khoản trên tổng đài đang bị khóa.
        if record.get("enabled") is False:
            return summary, False, "", "", "WAZO_USER_DISABLED"
        # Không thể gọi Wazo Auth nếu chưa đọc được username của tài khoản hiện có.
        if not existing_username:
            return summary, False, "", "", "WAZO_USERNAME_MISSING"

        effective_password = self.settings.wazo_default_password if password is None else password
        try:
            user_token = await self._login_or_reset_user(
                existing_username,
                effective_password,
                client_id,
                record["uuid"],
                admin_token,
                allow_reset=allow_reset,
                revoke_other_sessions=revoke_other_sessions,
                site=resolved_site,
            )
        except HTTPException as error:
            detail = error.detail if isinstance(error.detail, dict) else {}
            # GET check-email là thao tác chỉ đọc nên không tự đổi mật khẩu; vẫn trả hồ sơ công khai kèm lý do.
            if not allow_reset and detail.get("code") == "WAZO_CREDENTIALS_REQUIRED":
                return summary, False, "", "", "WAZO_CREDENTIALS_REQUIRED"
            raise

        authenticated = True
        token_value = user_token["token"]
        refresh_value = user_token.get("refresh_token", "")
        reason = ""

        # Chỉ ghi đè description sau khi token đăng nhập vừa cấp đã xác minh khớp đúng UUID của user.
        if sync_department and department:
            await self._sync_description_or_rollback(
                record,
                {"department": department},
                admin_token,
                record["uuid"],
                token_value,
                client_id,
                site=resolved_site,
            )
            summary = self._build_public_user_summary(record, existing_username, email, site=resolved_site)

        return summary, authenticated, token_value, refresh_value, reason

    # Đọc hồ sơ công khai (không cấp token) khi phát hiện user thuộc site khác trong luồng check-email của App.
    async def _build_cross_site_check_response(
        self,
        email: str,
        actual_site,
        requested_site,
        existing_user=None,
        *,
        user_uuid: str = "",
    ) -> dict:
        summary = None
        if existing_user is not None or user_uuid:
            async with self.admin_token_scope("smartcall-check-email", expiration=60, site=actual_site) as actual_token:
                target_record = existing_user
                if target_record is None and user_uuid:
                    target_record = await self.request(
                        "GET",
                        f"/api/confd/1.1/users/{quote(str(user_uuid), safe='')}",
                        token=actual_token,
                        allow_not_found=True,
                        site=actual_site,
                    )
                if isinstance(target_record, dict):
                    record, existing_username = await self._read_user_detail(target_record, actual_token, site=actual_site)
                    summary = self._build_public_user_summary(record, existing_username, email, site=actual_site)
        return {
            "exists": True,
            "email": email,
            "authenticated": False,
            "reason": "SITE_CHANGE_REQUIRED",
            "token": "",
            "refresh_token": "",
            "host": actual_site.wazo_url,
            "tenant_uuid": actual_site.tenant_uuid,
            "site": actual_site.key,
            "site_label": actual_site.label,
            "extension_digits": actual_site.extension_digits,
            "requested_site": requested_site.key,
            "requested_site_label": requested_site.label,
            "user": summary,
        }

    # Kiểm tra email đã tồn tại trên Wazo (tự dò site nếu bỏ trống site_key, hoặc báo SITE_CHANGE_REQUIRED nếu lệch site chỉ định).
    async def check_register_email(
        self,
        raw_email,
        *,
        password=None,
        client_id="smartcall-app",
        allow_reset=True,
        site_key="",
    ):
        clean_site_key = str(site_key or "").strip()
        requested_site = self._resolve_site(clean_site_key) if clean_site_key else None
        self._ensure_admin_configured(site=requested_site)
        email = self._normalize_allowed_email(raw_email)
        sites = self.settings.get_sites()

        assignment = await self.store.get_site_assignment_by_email(email)
        assigned_site = (
            self.settings.site_by_key(assignment["site_key"])
            if assignment and assignment.get("site_key")
            else None
        )

        # Khi App chỉ định rõ site mà user đã thuộc site khác trong hệ thống, từ chối đăng nhập thẳng và báo SITE_CHANGE_REQUIRED.
        if requested_site is not None and assigned_site is not None and assigned_site.key != requested_site.key:
            return await self._build_cross_site_check_response(
                email,
                assigned_site,
                requested_site,
                user_uuid=str(assignment.get("user_uuid") or ""),
            )

        initial_site = requested_site or assigned_site or self.settings.default_site_config()
        target_site = initial_site
        existing_user = None

        async with self.admin_token_scope("smartcall-check-email", expiration=60, site=initial_site) as admin_token:
            if requested_site is not None or assigned_site is not None or len(sites) == 1:
                existing_user = await self.find_email(
                    email,
                    admin_token,
                    site=initial_site,
                    allow_other_tenant=len(sites) > 1,
                )
            if not existing_user and len(sites) > 1:
                matched_site, matched_user, other_tenant_uuid = await self.find_email_across_sites(
                    email, admin_token, token_site=initial_site,
                )
                if other_tenant_uuid:
                    fail(
                        "WAZO_EMAIL_OTHER_TENANT",
                        "Email tồn tại ở tenant khác. Kiểm tra tenant đích; không tự liên kết hoặc tạo trùng.",
                        409,
                    )
                if matched_site is not None and matched_user is not None:
                    if requested_site is not None and matched_site.key != requested_site.key:
                        return await self._build_cross_site_check_response(
                            email, matched_site, requested_site, existing_user=matched_user,
                        )
                    target_site = matched_site
                    existing_user = matched_user

            if not existing_user:
                return {
                    "exists": False,
                    "email": email,
                    "authenticated": False,
                    "reason": "",
                    "token": "",
                    "refresh_token": "",
                    "host": target_site.wazo_url,
                    "tenant_uuid": target_site.tenant_uuid,
                    "site": target_site.key,
                    "site_label": target_site.label,
                    "extension_digits": target_site.extension_digits,
                    "user": None,
                }

            # Nếu site tìm thấy khác host của initial_site (tự dò đa máy chủ), mở admin token đúng host của target_site.
            if target_site.wazo_url != initial_site.wazo_url:
                async with self.admin_token_scope("smartcall-check-email", expiration=60, site=target_site) as target_token:
                    summary, authenticated, token_value, refresh_value, reason = await self._resolve_existing_user_session(
                        existing_user,
                        email,
                        target_token,
                        password=password,
                        client_id=client_id,
                        sync_department=False,
                        allow_reset=allow_reset,
                        revoke_other_sessions=allow_reset,
                        site=target_site,
                    )
            else:
                summary, authenticated, token_value, refresh_value, reason = await self._resolve_existing_user_session(
                    existing_user,
                    email,
                    admin_token,
                    password=password,
                    client_id=client_id,
                    sync_department=False,
                    allow_reset=allow_reset,
                    revoke_other_sessions=allow_reset,
                    site=target_site,
                )

            return {
                "exists": True,
                "email": email,
                "authenticated": authenticated,
                "reason": reason,
                "token": token_value,
                "refresh_token": refresh_value,
                "host": target_site.wazo_url,
                "tenant_uuid": target_site.tenant_uuid,
                "site": target_site.key,
                "site_label": target_site.label,
                "extension_digits": target_site.extension_digits,
                "user": summary,
            }

    # Trả hồ sơ phẳng theo hợp đồng Android; cờ created ở đây báo đã tìm thấy tài khoản.
    async def login_user(self, raw_email, *, password=None, client_id="smartcall-app", site_key=""):
        result = await self.check_register_email(
            raw_email, password=password, client_id=client_id, site_key=site_key,
        )
        if not result["exists"]:
            return {
                "created": False,
                "site": result["site"],
                "site_label": result["site_label"],
                "extension_digits": result["extension_digits"],
                "tenant_uuid": result["tenant_uuid"],
            }
        summary = result.pop("user") or {}
        return {**result, **summary, "created": True}

    # Giữ hợp đồng Android v1 và chỉ tìm tài khoản trong tổng đài đơn do nhóm biến WAZO cũ cấu hình.
    async def login_user_v1(self, raw_email, *, password=None, client_id="smartcall-app"):
        site = self.settings.legacy_site_config()
        self._ensure_admin_configured(site=site)
        email = self._normalize_allowed_email(raw_email)
        async with self.admin_token_scope("smartcall-check-email", expiration=60, site=site) as admin_token:
            user = await self.find_email(email, admin_token, site=site)
            if user is None:
                return {"created": False}
            summary, authenticated, token, refresh_token, reason = await self._resolve_existing_user_session(
                user, email, admin_token, password=password, client_id=client_id, site=site,
            )
        return {
            **self._legacy_account_fields(summary),
            "created": True,
            "exists": True,
            "authenticated": authenticated,
            "reason": reason,
            "token": token,
            "refresh_token": refresh_token,
        }

    # Bỏ ba trường được thêm khi hỗ trợ đa site để giữ nguyên JSON phẳng của Android v1.
    @staticmethod
    def _legacy_account_fields(result):
        return {
            key: value for key, value in result.items()
            if key not in ("site", "site_label", "extension_digits")
        }

    # Cấp tài khoản v1 trong tenant cũ, bỏ qua việc tìm và phân bổ tài khoản giữa các site mới.
    async def register_user_v1(self, payload):
        if not self.settings.wazo_provisioning_enabled:
            fail("WAZO_DISABLED", "Cấp tài khoản Wazo đang tắt trong cấu hình backend.", 409)
        site = self.settings.legacy_site_config()
        self._ensure_admin_configured(site=site)
        email = self._normalize_allowed_email(payload.email)
        result = await self._register_user_in_site(payload, email, site, check_other_sites=False)
        return {**self._legacy_account_fields(result), "created": True}

    # Kiểm tra email trên Wazo tại site đích (hoặc site mặc định): nếu chưa có thì tạo mới + trả token; nếu lệch site chỉ định thì báo 409 SITE_CHANGE_REQUIRED.
    async def register_user(self, payload, *, site_key=""):
        settings = self.settings
        if not settings.wazo_provisioning_enabled:
            fail("WAZO_DISABLED", "Cấp tài khoản Wazo đang tắt trong cấu hình backend.", 409)

        clean_site_key = (
            str(site_key or "").strip()
            or str(getattr(payload, "site", "") or "").strip()
            or str(getattr(payload, "site_key", "") or "").strip()
        )
        explicit_site = self._resolve_site(clean_site_key) if clean_site_key else None
        self._ensure_admin_configured(site=explicit_site)

        email = self._normalize_allowed_email(payload.email)
        sites = settings.get_sites()

        assignment = await self.store.get_site_assignment_by_email(email)
        assigned_site = (
            settings.site_by_key(assignment["site_key"])
            if assignment and assignment.get("site_key")
            else None
        )

        if explicit_site is not None:
            if assigned_site is not None and assigned_site.key != explicit_site.key:
                pending_req = (
                    await self.store.get_open_site_change_request(assignment["identity"])
                    if assignment.get("identity")
                    else None
                )
                raise HTTPException(409, detail=_build_site_change_conflict_detail(assigned_site, explicit_site, pending_req))
            target_site = explicit_site
        elif assigned_site is not None:
            target_site = assigned_site
        elif len(sites) > 1:
            # Chưa có phân bổ site và App không truyền site: dò trước xem email đã tồn tại ở site nào để đăng nhập đúng site, nếu chưa có thì cấp vào site mặc định.
            async with self.admin_token_scope("smartcall-register-lookup", expiration=60) as lookup_token:
                matched_site, _, other_tenant_uuid = await self.find_email_across_sites(email, lookup_token)
            if other_tenant_uuid:
                fail(
                    "WAZO_EMAIL_OTHER_TENANT",
                    "Email tồn tại ở tenant khác. Kiểm tra tenant đích; không tự liên kết hoặc tạo trùng.",
                    409,
                )
            target_site = matched_site or settings.default_site_config()
        else:
            target_site = settings.default_site_config()

        return await self._register_user_in_site(
            payload, email, target_site, check_other_sites=len(sites) > 1, assignment=assignment,
        )

    # Tìm hoặc cấp tài khoản tại tenant đã chọn và giữ khóa kho số tới khi xác minh phiên.
    async def _register_user_in_site(self, payload, email, target_site, *, check_other_sites, assignment=None):
        firstname = " ".join(payload.firstname.split())
        lastname = " ".join(payload.lastname.split())
        department = " ".join(payload.department.split())
        effective_password = self.settings.wazo_default_password if payload.password is None else payload.password
        lock = self.store.redis.lock(
            self.store.key("provision", target_site.tenant_uuid),
            timeout=180,
            blocking_timeout=0,
        )
        if not await lock.acquire(blocking=False):
            fail("WAZO_PROVISION_BUSY", "Đang cấp phát tài khoản khác. Vui lòng thử lại sau.", 409)
        try:
            async with self.admin_token_scope("smartcall-register", expiration=60, site=target_site) as admin_token:
                existing_user = await self.find_email(
                    email,
                    admin_token,
                    site=target_site,
                    allow_other_tenant=check_other_sites,
                )
                if not existing_user and check_other_sites:
                    matched_site, _, other_tenant_uuid = await self.find_email_across_sites(
                        email, admin_token, token_site=target_site,
                    )
                    if matched_site is not None and matched_site.key != target_site.key:
                        raise HTTPException(
                            409,
                            detail=_build_site_change_conflict_detail(matched_site, target_site),
                        )
                    if other_tenant_uuid:
                        fail(
                            "WAZO_EMAIL_OTHER_TENANT",
                            "Email tồn tại ở tenant khác. Kiểm tra tenant đích; không tự liên kết hoặc tạo trùng.",
                            409,
                        )

                if existing_user:
                    # Tài khoản bị khóa hoặc khác tenant phải bị từ chối thay vì trả thông tin hay cấp phiên.
                    if (
                        existing_user.get("tenant_uuid") not in (None, target_site.tenant_uuid)
                        or existing_user.get("enabled") is False
                    ):
                        fail("WAZO_USER_UNAVAILABLE", "Tài khoản Wazo bị khóa hoặc không thuộc tenant cấu hình.", 403)

                    summary, authenticated, token_value, refresh_value, reason = await self._resolve_existing_user_session(
                        existing_user,
                        email,
                        admin_token,
                        department=department,
                        password=payload.password,
                        client_id=payload.client_id,
                        sync_department=True,
                        site=target_site,
                    )
                    if reason == "WAZO_USERNAME_MISSING":
                        fail("WAZO_USERNAME_MISSING", "Không lấy được username Wazo của tài khoản hiện có.", 409)

                    return {
                        "created": False,
                        "exists": True,
                        "authenticated": authenticated,
                        "reason": reason,
                        **summary,
                        "token": token_value,
                        "refresh_token": refresh_value,
                    }

                if not firstname or not lastname:
                    fail("REGISTER_NAME_INVALID", "Cần nhập đầy đủ firstname và lastname để tạo tài khoản mới.", 422)

                username = self.username_from_email(email) if payload.username is None else payload.username.strip().casefold()
                if not re.fullmatch(r"[a-z0-9][a-z0-9._+-]{0,255}", username) or username.endswith(".") or ".." in username:
                    fail("REGISTER_USERNAME_INVALID", "Username chỉ được dùng chữ thường, số và . _ + -.", 422)

                if await self.find_username(username, admin_token, site=target_site):
                    fail("WAZO_USERNAME_EXISTS", "Username đã tồn tại trên tổng đài Wazo.", 409)

                profile = {
                    "firstname": firstname,
                    "lastname": lastname,
                    "email": email,
                    "department": department,
                }
                marker = "smartcall:register:" + hashlib.sha256(email.encode()).hexdigest()
                user, assigned_extension = await self._create_user_with_extension(
                    profile,
                    username,
                    marker,
                    admin_token,
                    lock,
                    password=effective_password,
                    site=target_site,
                )
                if not user.get("uuid"):
                    fail("WAZO_RESPONSE_INVALID", "Wazo chưa trả UUID user sau khi đăng ký.", 502)

            user_token = await self._login_verified_user(
                username,
                effective_password,
                payload.client_id,
                user["uuid"],
                site=target_site,
            )
            if assignment and assignment.get("identity") and assignment.get("site_key") == target_site.key:
                await self.store.upsert_site_assignment(
                    assignment["identity"],
                    email,
                    target_site.key,
                    target_site.tenant_uuid,
                    user["uuid"],
                    status="active",
                )
            return {
                "created": True,
                "exists": False,
                "authenticated": True,
                "reason": "",
                "user_uuid": user["uuid"],
                "username": username,
                "email": email,
                "firstname": firstname,
                "lastname": lastname,
                "department": department,
                "description": department,
                "extension": assigned_extension,
                "enabled": bool(user.get("enabled", True)),
                "host": target_site.wazo_url,
                "tenant_uuid": target_site.tenant_uuid,
                "site": target_site.key,
                "site_label": target_site.label,
                "extension_digits": target_site.extension_digits,
                "token": user_token["token"],
                "refresh_token": user_token.get("refresh_token", ""),
            }
        finally:
            await self._release_lock_best_effort(lock)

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
        lock = self.store.redis.lock(
            self.store.key("provision", site.tenant_uuid), timeout=180, blocking_timeout=0,
        )
        if not await lock.acquire(blocking=False):
            fail("WAZO_PROVISION_BUSY", "Đang cập nhật tài khoản trong site. Vui lòng thử lại.", 409)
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
        lock = self.store.redis.lock(self.store.key("provision", tenant), timeout=180, blocking_timeout=0)
        if not await lock.acquire(blocking=False):
            fail("WAZO_PROVISION_BUSY", "Đang cập nhật tài khoản trong site. Vui lòng thử lại.", 409)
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
            existing_to_mapping = await self.store.mapping(identity, to_site.tenant_uuid)
            stale_to_mapping = None
            to_user = None
            if existing_to_mapping:
                to_user = await self.request(
                    "GET",
                    "/api/confd/1.1/users/" + existing_to_mapping["user_uuid"],
                    token=to_token,
                    allow_not_found=True,
                    site=to_site,
                )
                if to_user is None:
                    stale_to_mapping = existing_to_mapping
                    existing_to_mapping = None
            if to_user is None:
                to_user = await self.find_email(email, to_token, site=to_site, allow_other_tenant=True)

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

    # Tạo yêu cầu từ tài khoản App đã xác minh, đọc hồ sơ và email xác thực trên đúng site nguồn.
    async def request_app_site_change(self, user_uuid, from_site, to_site, reason):
        try:
            user_uuid = str(UUID(str(user_uuid)))
        except ValueError:
            fail("SITE_ASSIGNMENT_NOT_FOUND", "Không tìm thấy tài khoản đang hoạt động tại site nguồn.", 404)
        self._ensure_admin_configured(site=from_site)
        async with self.admin_token_scope("smartcall-app-site-change", expiration=60, site=from_site) as token:
            confd_user = await self.request(
                "GET", f"/api/confd/1.1/users/{user_uuid}", token=token,
                allow_not_found=True, site=from_site,
            )
            auth_user = await self.request(
                "GET", f"/api/auth/0.1/users/{user_uuid}", token=token,
                allow_not_found=True, site=from_site,
            )
        # Tránh dùng email liên hệ có thể khác email xác thực, hoặc tạo yêu cầu từ tài khoản đã bị khóa.
        if (
            not confd_user or not auth_user or confd_user.get("uuid") != user_uuid
            or auth_user.get("uuid") != user_uuid or auth_user.get("tenant_uuid") != from_site.tenant_uuid
            or confd_user.get("tenant_uuid") not in (None, from_site.tenant_uuid)
            or confd_user.get("enabled") is False or auth_user.get("enabled") is False
        ):
            fail("SITE_ASSIGNMENT_NOT_FOUND", "Không tìm thấy tài khoản đang hoạt động tại site nguồn.", 404)
        emails = [
            entry for entry in (auth_user.get("emails") or [])
            if isinstance(entry, dict) and str(entry.get("address") or "").strip()
        ]
        email_entry = next((entry for entry in emails if entry.get("main")), None)
        if email_entry is None and len(emails) == 1:
            email_entry = emails[0]
        if email_entry is None:
            fail("SITE_CHANGE_EMAIL_REQUIRED", "Tài khoản chưa có email xác thực chính.", 409)
        email = self._normalize_allowed_email(email_entry["address"])
        assignment = await self.store.get_site_assignment_by_email(email)
        identity = assignment["identity"] if assignment else encode_identity(APP_SITE_IDENTITY_ISSUER, email)
        lock = self.store.redis.lock(self.store.key("site_change", identity), timeout=30, blocking_timeout=0)
        if not await lock.acquire(blocking=False):
            fail("SITE_CHANGE_BUSY", "Đang xử lý chuyển site cho tài khoản này. Vui lòng thử lại sau.", 409)
        try:
            current_assignment = await self.store.get_site_assignment_by_email(email)
            # Đọc lại sau khi giữ khóa để token site cũ không ghi đè phân bổ vừa được Admin chuyển.
            if current_assignment:
                if current_assignment["identity"] != identity or not owns_site_assignment(
                    current_assignment, user_uuid, from_site,
                ):
                    fail("SITE_CHANGE_CONFLICT", "Phân bổ site đã thay đổi. Vui lòng đăng nhập lại.", 409)
            elif assignment:
                fail("SITE_CHANGE_CONFLICT", "Phân bổ site đã thay đổi. Vui lòng đăng nhập lại.", 409)
            else:
                await self.store.upsert_site_assignment(
                    identity, email, from_site.key, from_site.tenant_uuid, user_uuid,
                )
            firstname = str(confd_user.get("firstname") or "").strip()
            lastname = str(confd_user.get("lastname") or "").strip()
            profile = {
                "email": email,
                "firstname": firstname,
                "lastname": lastname,
                "name": " ".join(part for part in (lastname, firstname) if part),
                "department": str(confd_user.get("description") or "").strip(),
            }
            return await self.store.create_or_get_site_change_request(
                identity, profile, from_site.key, to_site.key, reason.strip(),
            )
        finally:
            await self._release_lock_best_effort(lock)

    # Thực thi chuyển site có khóa phân tán và trạng thái trung gian để thử lại bước cấp tài khoản đích.
    async def execute_site_change(self, request_id: str, reviewer_username: str) -> dict:
        if not self.settings.wazo_provisioning_enabled:
            fail("WAZO_DISABLED", "Cấp tài khoản Wazo đang tắt trong cấu hình backend.", 409)
        req = await self.store.get_site_change_request(request_id)
        if not req:
            fail("SITE_CHANGE_NOT_FOUND", "Không tìm thấy yêu cầu chuyển site.", 404)
        if req.get("status") not in ("pending", "migration_partial"):
            fail("SITE_CHANGE_INVALID_STATUS", "Yêu cầu chuyển site đã được xử lý trước đó.", 409)

        from_site = self.settings.site_by_key(req.get("from_site"))
        to_site = self.settings.site_by_key(req.get("to_site"))
        if from_site is None or to_site is None:
            fail("SITE_INVALID", "Site nguồn hoặc site đích của yêu cầu không còn trong cấu hình.", 409)
        self._ensure_admin_configured(site=to_site)
        if req.get("status") == "pending":
            self._ensure_admin_configured(site=from_site)

        identity = normalize_pg_identity(req["identity"])
        # Khóa theo từng danh tính và kho số site đích để chặn duyệt trùng hoặc cấp trùng máy lẻ đồng thời.
        site_lock = self.store.redis.lock(self.store.key("site_change", identity), timeout=180, blocking_timeout=0)
        if not await site_lock.acquire(blocking=False):
            fail("SITE_CHANGE_BUSY", "Đang xử lý yêu cầu chuyển site cho tài khoản này. Vui lòng thử lại sau.", 409)
        provision_lock = self.store.redis.lock(self.store.key("provision", to_site.tenant_uuid), timeout=180, blocking_timeout=0)
        if not await provision_lock.acquire(blocking=False):
            await self._release_lock_best_effort(site_lock)
            fail("WAZO_PROVISION_BUSY", "Đang cấp phát tài khoản khác ở site đích. Vui lòng thử lại sau.", 409)

        try:
            # Đọc lại yêu cầu bên trong khóa để tránh chạy lặp khi hai yêu cầu duyệt đến sát nhau.
            req = await self.store.get_site_change_request(request_id)
            if not req:
                fail("SITE_CHANGE_NOT_FOUND", "Không tìm thấy yêu cầu chuyển site.", 404)
            if req.get("status") not in ("pending", "migration_partial"):
                fail("SITE_CHANGE_INVALID_STATUS", "Yêu cầu chuyển site đã được xử lý trước đó.", 409)

            email = str(req.get("email") or "").strip().casefold()
            employee_id = str(req.get("employee_id") or "").strip()

            if req["status"] == "pending":
                assignment = await self.store.get_site_assignment(identity)
                old_user_uuid = ""
                if assignment and assignment.get("site_key") == from_site.key and assignment.get("user_uuid"):
                    old_user_uuid = str(assignment["user_uuid"]).strip()
                if not old_user_uuid:
                    old_mapping = await self.store.mapping(identity, from_site.tenant_uuid)
                    if old_mapping and old_mapping.get("user_uuid"):
                        old_user_uuid = str(old_mapping["user_uuid"]).strip()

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
                        if not deprov_result["deleted_user"] and email:
                            fallback_old = await self.find_email(email, from_token, site=from_site, allow_other_tenant=True)
                            if fallback_old and fallback_old.get("uuid") and fallback_old["uuid"] != old_user_uuid:
                                fallback_res = await self.deprovision_user_in_site(from_site, fallback_old["uuid"], from_token)
                                deleted_auth_user = deleted_auth_user or bool(fallback_res.get("deleted_auth_user"))
                    if email and not deleted_auth_user:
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

            try:
                new_user_uuid, _ = await self._provision_destination_user_for_migration(
                    req, identity, email, employee_id, to_site, reviewer_username, provision_lock,
                )
            except Exception as error:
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
        sip_username = _extract_sip_username(endpoint)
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

    # Ghi bộ phận IdP vào description của user Wazo trên site đích; thiếu department không xóa mô tả cũ.
    async def synchronize_department_description(self, user, profile, admin_token, *, site=None):
        resolved_site = self._resolve_site(site)
        department = " ".join(str(profile.get("department") or "").split())
        if not department or user.get("description") == department:
            return
        # Chỉ cập nhật field đã thống nhất; không gửi lại auth/password/line hay marker userfield.
        await self.request(
            "PUT",
            "/api/confd/1.1/users/" + user["uuid"],
            token=admin_token,
            site=resolved_site,
            json={"description": department},
        )
        user["description"] = department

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
        sites = settings.get_sites()

        # Kiểm tra phân bổ site trước khi khóa kho số của site đích để chặn sớm trường hợp lệch site.
        assignment = await self.store.get_site_assignment(identity)
        if assignment is not None and assignment.get("site_key") != target_site.key:
            current_site = settings.site_by_key(assignment.get("site_key"))
            if current_site is None:
                fail("SITE_INVALID", "Site hiện tại của tài khoản không còn trong cấu hình hệ thống.", 409)
            pending_req = await self.store.get_open_site_change_request(identity)
            raise HTTPException(409, detail=_build_site_change_conflict_detail(current_site, target_site, pending_req))

        was_pending_provision = bool(
            assignment is not None
            and assignment.get("site_key") == target_site.key
            and assignment.get("status") == "pending_provision"
        )
        if assignment is None and len(sites) > 1:
            await self._backfill_assignment_from_other_site_mappings(identity, clean_email, target_site)

        # Khóa tenant của site đích bảo vệ cả kho máy lẻ, không chỉ việc tạo trùng cùng một người.
        lock = self.store.redis.lock(
            self.store.key("provision", target_site.tenant_uuid),
            timeout=180,
            blocking_timeout=0,
        )
        if not await lock.acquire(blocking=False):
            fail("WAZO_PROVISION_BUSY", "Đang cấp phát tài khoản khác. Vui lòng thử lại sau.", 409)
        try:
            async with self.admin_token_scope("smartcall-provision", expiration=3600, site=target_site) as admin_token:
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
                    allow_other_tenant=len(sites) > 1,
                )

                # Nếu chưa có assignment và chưa có user tại site đích ở chế độ multi-site, kiểm tra toàn bộ các site trước khi duyệt/tạo mới.
                if assignment is None and not user and len(sites) > 1:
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
                if not user and bool(settings.sso_approval_required) and not was_pending_provision:
                    approval = await self.store.get_registration_approval(target_site.tenant_uuid, clean_email)
                    if not approval or not approval.get("approved"):
                        await self.store.upsert_pending_approval(
                            target_site.tenant_uuid, clean_email, profile, identity,
                        )
                        default_contact = "quản trị viên hệ thống"
                        contact_text = str(settings.approval_contact_text or "").strip() or default_contact
                        detail = {
                            "code": "WAZO_APPROVAL_REQUIRED",
                            "message": f"Tài khoản chưa được phê duyệt sử dụng. Vui lòng liên hệ {contact_text} để được phê duyệt.",
                        }
                        # Web dịch vai trò mặc định, còn dữ liệu liên hệ do công ty cung cấp được giữ nguyên.
                        if contact_text != default_contact:
                            detail["contact"] = contact_text
                        raise HTTPException(403, detail=detail)

                auto_link_old_issuer = bool(settings.wazo_sso_auto_link_old_issuer)
                can_login_existing = bool(settings.wazo_existing_password_login or auto_link_old_issuer)
                userfield = str(user.get("userfield") or "") if user else ""
                # Tài khoản tạo từ App (/api/register) mang tiền tố smartcall:register: cũng thuộc SmartCall quản lý nên Web SSO được liên kết thẳng.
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
                        new_issuer = issuer
                        if not auto_link_old_issuer or old_issuer == new_issuer:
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
                user_token = await self._login_or_reset_user(
                    username,
                    settings.wazo_default_password,
                    client_id,
                    user["uuid"],
                    admin_token,
                    allow_reset=bool(settings.wazo_sso_reset_password),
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
        finally:
            await self._release_lock_best_effort(lock)
