"""API Single ID của SmartCall. Chạy: python main.py hoặc uvicorn main:app --host <SMARTCALL_HOST> --port <SMARTCALL_PORT>."""
from contextlib import asynccontextmanager
from datetime import date
import hashlib
import logging
import re
import secrets
import ssl
import time
from typing import Literal
from urllib.parse import urlencode, urlsplit
from uuid import UUID
import httpx
from fastapi import APIRouter, FastAPI, Header, HTTPException, Query, Request
from fastapi.exception_handlers import http_exception_handler, request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse, RedirectResponse, Response
from pydantic import BaseModel, ConfigDict, Field, field_validator
from redis.exceptions import RedisError
from starlette.exceptions import HTTPException as StarletteHTTPException
from admin_statistics import (
    activity_statistics, presence_statistics, statistics_range, statistics_sites,
)
from avatar import fetch_avatar, parse_avatar_id
from audit_events import record_audit_event
from call_groups import CallGroupInput, call_groups
from config import Settings, normalize_admin_email
from directory import (
    DIRECTORY_SEARCH_LIMIT, Directory, department_name, directory_page_offset, normalize,
    public_contact, search_contacts, search_page,
)
from incidents import (
    CLIENT_INCIDENT_CODES, INCIDENT_CATEGORIES, annotate_incident, build_incident,
    capture_http_incident, incident_context, incident_validation_fields, safe_upstream_route, save_incident,
)
from oidc import OidcClient, fail, log_oidc_failure
from payload_crypto import EncryptedPayloadRequest, decode_mobile_payload
from postgres_store import StorageConflictError, StorageDatabaseUnavailable
from releases import (
    APK_MEDIA_TYPE,
    build_admin_releases_payload,
    build_check_update_payload,
    parse_release_upload_params,
    remove_apk_file_best_effort,
    remove_file_if_exists,
    resolve_apk_download_path,
    resolve_release_base_url,
    serialize_admin_release,
    stream_apk_upload,
)
from store import (
    AdminLastSuperAdminError,
    AdminManagementForbidden,
    AdminSelfDeleteError,
    Store,
)
from wazo import WazoClient
from wazo_directory_db import DirectoryDatabaseUnavailable, WazoDirectoryDB

logger = logging.getLogger("uvicorn.error")
WEB_OIDC_COOKIE = "smartcall_oidc_state"
ADMIN_OIDC_COOKIE = "smartcall_admin_oidc_state"
_SAFE_LOG_TOKEN_RE = re.compile(r"[^a-zA-Z0-9_.-]+")
_SENSITIVE_QUERY_OR_AUTH_RE = re.compile(
    r"((?:[?&]|\b)(?:[\w-]*token|password|secret|key|code|state|nonce)=)[^\s&#]+|(Bearer|Basic)\s+[A-Za-z0-9._~+/=-]+",
    re.IGNORECASE,
)


# Làm sạch chuỗi mã lỗi ngắn từ query/upstream (chỉ giữ ký tự an toàn để log).
def _sanitize_log_token(raw_value: object, *, max_length: int = 64) -> str:
    cleaned = _SAFE_LOG_TOKEN_RE.sub("_", str(raw_value or "").strip()).strip("_")
    return cleaned[:max_length]


# Rút gọn và che thông số nhạy cảm (token, secret, code, query) trước khi in lỗi ra terminal server.
def _sanitize_log_text(raw_value: object, *, max_length: int = 240) -> str:
    collapsed = " ".join(str(raw_value or "").split())
    if not collapsed:
        return ""
    redacted = _SENSITIVE_QUERY_OR_AUTH_RE.sub(lambda match: f"{match.group(1) or match.group(2) + ' '}[redacted]", collapsed)
    if len(redacted) > max_length:
        return redacted[:max_length] + "..."
    return redacted


# Trích mã lỗi và mô tả ngắn từ HTTPException.detail để ghi log đồng nhất trên terminal.
def _extract_http_error_log_parts(detail: object) -> tuple[str, str]:
    if isinstance(detail, dict):
        code = _sanitize_log_token(detail.get("code")) or "-"
        message = _sanitize_log_text(detail.get("message") or detail.get("detail") or "")
        return code, message or "-"
    return "-", _sanitize_log_text(detail) or "-"


class WazoSessionRequest(BaseModel):
    """Chỉ nhận mã client và khóa site tùy chọn; không nhận email/quyền/UUID tin tưởng từ trình duyệt."""
    client_id: str = Field(min_length=3, max_length=100, pattern=r"^[a-zA-Z0-9_-]+$")
    site: str = Field(default="", max_length=64)


# Chỉ nhận mã chẩn đoán đã định nghĩa, không nhận log tự do, thông tin thiết bị hay hồ sơ.
class ClientIncidentRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)
    code: str = Field(min_length=1, max_length=64)


class WebUsageRequest(BaseModel):
    """Mã lượt mở chỉ để khử trùng; danh tính và site được backend đối chiếu."""
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)
    site: Literal["v1", "v3"]
    visit_id: UUID | None = None
    online: bool = False


class SiteChangeRequestBody(BaseModel):
    """Yêu cầu chuyển site của người dùng đã xác thực Single ID."""
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)
    to_site: str = Field(min_length=1, max_length=64)
    reason: str = Field(default="", max_length=500)


class AdminCreateUserRequest(BaseModel):
    """Thông tin Admin cần để tạo một tài khoản tại site được chọn."""
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, hide_input_in_errors=True)
    site: str = Field(min_length=1, max_length=64)
    email: str = Field(min_length=3, max_length=254)
    firstname: str = Field(min_length=1, max_length=128)
    lastname: str = Field(min_length=1, max_length=128)
    department: str = Field(default="", max_length=256)
    employee_id: str = Field(default="", max_length=128)


class AdminAccountRequest(BaseModel):
    """Email (hoặc phần tên trước @ nếu chỉ có một domain) và vai trò cho thao tác cấp quyền Admin."""
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, hide_input_in_errors=True)
    email: str = Field(min_length=1, max_length=254)
    role: Literal["admin", "super_admin"] = "admin"


class AdminApprovalEmailRequest(BaseModel):
    """Email nhân viên (kèm site/tenant tùy chọn) cho thao tác phê duyệt hoặc từ chối tài khoản SSO."""
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)
    email: str = Field(min_length=3, max_length=256)
    site: str = Field(default="", max_length=64)
    tenant: str = Field(default="", max_length=64)

    # Chuẩn hóa và kiểm tra định dạng email trước khi truy vấn bảng phê duyệt.
    @field_validator("email")
    @classmethod
    def clean_email(cls, value):
        cleaned = str(value or "").strip().casefold()
        if not cleaned or "@" not in cleaned or any(ch.isspace() or ord(ch) < 32 for ch in cleaned):
            raise ValueError("Email không hợp lệ.")
        return cleaned


class AdminSiteChangeRejectRequest(BaseModel):
    """Lý do tùy chọn khi quản trị viên từ chối yêu cầu chuyển site."""
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)
    reason: str = Field(default="", max_length=500)


sites_router = APIRouter(tags=["sites"])
auth_router = APIRouter(prefix="/api/auth", tags=["auth"])
admin_router = APIRouter(prefix="/api/admin", tags=["admin"])
directory_router = APIRouter(prefix="/api/directory", tags=["directory"])
app_directory_router = APIRouter(prefix="/api", tags=["app_directory"])
call_groups_router = APIRouter(prefix="/api/call-groups", tags=["call_groups"])
avatar_router = APIRouter(tags=["avatar"])
releases_router = APIRouter(tags=["releases"])


# API Web


# Chọn site, đăng nhập Single ID và quản lý phiên


# Công bố danh mục site và site mặc định để Web/App chọn tổng đài trước khi đăng nhập.
@sites_router.get("/api/sites")
async def list_public_sites(request: Request):
    settings = request.app.state.settings
    return {
        "items": [_site_public_summary(site) for site in settings.get_sites()],
        "default_site": settings.default_site_config().key,
    }


# Tạo bản tóm tắt site công khai cho Web/App chọn site trước khi kết nối Wazo.
def _site_public_summary(site) -> dict:
    return {
        "key": site.key,
        "label": site.label,
        "wazo_url": site.wazo_url,
        "extension_digits": site.extension_digits,
    }


# Đọc tiếp OidcClient trong oidc.py để xem cách tạo URL authorize và xác minh callback.
# Chuyển cửa sổ tới authorization endpoint, gắn cookie giao dịch và site đã chọn cho browser.
@auth_router.get("/login")
async def login(request: Request, site: str = Query("", max_length=64)):
    settings = request.app.state.settings
    target_site = _resolve_requested_site(settings, site)
    return await _begin_sign_in(request, WEB_OIDC_COOKIE, {"selected_site": target_site.key})


# Tạo giao dịch Single ID cho mục đích do route server chọn, tách cookie giữa Web và Admin.
async def _begin_sign_in(request: Request, cookie_name: str, context: dict):
    settings = request.app.state.settings
    state, transaction, location = await request.app.state.oidc.begin()
    await request.app.state.store.put(
        "transactions", state, {**transaction, **context}, 300,
    )
    response = RedirectResponse(location, status_code=302)
    response.set_cookie(
        cookie_name,
        state,
        httponly=True,
        secure=settings.secure_cookie,
        samesite="lax",
        max_age=300,
        path="/api/auth",
    )
    return response


# Phân giải tham số site thành SiteConfig; từ chối ngay khi client gửi khóa site không tồn tại.
def _resolve_requested_site(settings, raw_site: str = "", *, allow_empty_default: bool = True):
    clean_key = str(raw_site or "").strip().lower()
    if not clean_key:
        if allow_empty_default:
            matched = settings.default_site_config()
            annotate_incident(site=matched.key)
            return matched
        fail("SITE_INVALID", "Cần chọn site hợp lệ.", 400)
    matched = settings.site_by_key(clean_key)
    if matched is None:
        fail("SITE_INVALID", "Site đã chọn không tồn tại trong cấu hình hệ thống.", 400)
    annotate_incident(site=matched.key)
    return matched


# Chỉ nhận callback đúng browser/state, hoàn tất OIDC rồi cấp cookie phiên Web kèm site đã chọn.
@auth_router.get("/callback")
async def callback(request: Request):
    settings = request.app.state.settings
    # Dùng mã đối chiếu do server sinh, tách khỏi code/state để có thể gửi mã này khi báo lỗi.
    request_id = getattr(request.state, "request_id", None) or secrets.token_hex(12)
    state = request.query_params.get("state", "")
    admin_state = request.cookies.get(ADMIN_OIDC_COOKIE, "")
    web_state = request.cookies.get(WEB_OIDC_COOKIE, "")
    is_admin = bool(state and admin_state and secrets.compare_digest(state.encode(), admin_state.encode()))
    request.state.admin_sign_in = is_admin or bool(admin_state and not web_state)
    cookie_name = ADMIN_OIDC_COOKIE if is_admin else WEB_OIDC_COOKIE
    cookie_state = admin_state if is_admin else web_state
    # Ràng buộc state query với cookie HttpOnly của đúng trình duyệt bắt đầu đăng nhập để chặn login CSRF.
    if not state or not cookie_state or not secrets.compare_digest(state.encode(), cookie_state.encode()):
        log_oidc_failure(request_id, "callback", "state_invalid")
        fail("STATE_INVALID", "Callback không thuộc trình duyệt bắt đầu đăng nhập.", 400)
    transaction = await request.app.state.store.get("transactions", state, consume=True)
    # Mỗi transaction OIDC chỉ dùng một lần; bỏ qua kiểm tra này sẽ cho phép replay callback.
    if not transaction:
        log_oidc_failure(request_id, "callback", "state_expired")
        fail("STATE_EXPIRED", "Giao dịch đăng nhập hết hạn hoặc đã sử dụng.", 400)
    annotate_incident(site=transaction.get("selected_site", ""))
    # Chỉ giao dịch Admin do chính server tạo mới có thể cấp cookie quản trị qua callback dùng chung.
    if is_admin != (transaction.get("purpose") == "admin"):
        fail("STATE_INVALID", "Giao dịch Single ID không khớp với màn hình đăng nhập.", 400)
    idp_error = request.query_params.get("error")
    if idp_error:
        safe_idp_error = _sanitize_log_token(idp_error) or "unknown"
        log_oidc_failure(request_id, "callback", f"idp_denied:{safe_idp_error}")
        logger.warning(
            "[AUTH] IdP từ chối callback %s %s -> error=%s (request_id=%s)",
            request.method,
            request.url.path,
            safe_idp_error,
            request_id,
        )
        page = "/admin" if is_admin else "/callback"
        response = RedirectResponse(settings.public_origin + page + "?error=idp_denied", status_code=302)
        response.delete_cookie(cookie_name, path="/api/auth")
        return response
    code = request.query_params.get("code")
    if not code:
        log_oidc_failure(request_id, "callback", "code_missing")
        fail("CODE_MISSING", "IdP chưa trả authorization code.", 400)
    session, ttl = await request.app.state.oidc.finish(code, transaction, request_id=request_id)
    annotate_incident(actor_email=(session.get("profile") or {}).get("email"))
    if is_admin:
        return await _finish_admin_sign_in(request, session, transaction.get("previous_admin_session"))
    raw_selected = str(transaction.get("selected_site") or "").strip().lower()
    selected_site = settings.site_by_key(raw_selected) if raw_selected else None
    session_payload = {
        **session,
        "selected_site": selected_site.key if selected_site else settings.default_site_config().key,
    }
    session_id = secrets.token_urlsafe(48)
    await request.app.state.store.put("sessions", session_id, session_payload, ttl)
    # Xoay phiên ứng dụng khi đổi tài khoản; không dùng session_state của IdP làm cookie.
    await request.app.state.store.delete("sessions", request.cookies.get("smartcall_session"))
    response = RedirectResponse(settings.public_origin + "/callback", status_code=302)
    response.delete_cookie(WEB_OIDC_COOKIE, path="/api/auth")
    response.set_cookie(
        "smartcall_session",
        session_id,
        httponly=True,
        secure=settings.secure_cookie,
        samesite="lax",
        max_age=ttl,
        path="/api/auth",
    )
    return response


# Trả profile, CSRF token và thông tin site đã chọn/đã gán; không trả access/refresh/ID token của IdP.
@auth_router.get("/user_info")
async def user_info(request: Request):
    settings = request.app.state.settings
    session = await require_session(request)
    assignment = await request.app.state.store.get_site_assignment(session["identity"])
    selected_key = str(session.get("selected_site") or "").strip().lower()
    selected_site = settings.site_by_key(selected_key) or settings.default_site_config()
    assigned_key = str((assignment or {}).get("site_key") or "").strip().lower()
    assigned_site = settings.site_by_key(assigned_key) if assigned_key else None
    effective_site = assigned_site or selected_site
    mapping = None
    if effective_site.tenant_uuid:
        mapping = await request.app.state.store.mapping(session["identity"], effective_site.tenant_uuid)
    return {
        "profile": session["profile"],
        "csrf_token": session["csrf_token"],
        "wazo_user_uuid": mapping["user_uuid"] if mapping else None,
        "expires_at": session["expires_at"],
        "selected_site": selected_site.key,
        "assigned_site": assigned_site.key if assigned_site else None,
        "site": _site_public_summary(effective_site),
    }


# Kiểm tra hạn phiên server mỗi request, kể cả profile đã được cache; dùng bytes UTF-8 khi đối chiếu CSRF để tránh HTTP 500 với ký tự ngoài ASCII.
async def require_session(request: Request, csrf: bool = False):
    session = await request.app.state.store.get("sessions", request.cookies.get("smartcall_session"))
    # Từ chối ngay khi thiếu phiên hoặc đã quá hạn, tránh kéo dài hiệu lực cookie cũ; bỏ qua sẽ cho phép dùng cookie hết hạn.
    if not session or session.get("expires_at", 0) <= time.time():
        fail("SESSION_EXPIRED", "Phiên Single ID không tồn tại hoặc đã hết hạn. Vui lòng đăng nhập lại.", 401)
    # Các thao tác ghi bằng cookie phiên bắt buộc đối chiếu CSRF token dạng byte UTF-8 để chặn giả mạo và tránh TypeError khi header chứa ký tự ngoài ASCII.
    if csrf:
        supplied_csrf = request.headers.get("x-csrf-token", "")
        expected_csrf = str(session.get("csrf_token") or "")
        if not expected_csrf or not secrets.compare_digest(supplied_csrf.encode("utf-8"), expected_csrf.encode("utf-8")):
            fail("CSRF_INVALID", "Yêu cầu không thuộc phiên hiện tại.", 403)
    annotate_incident(site=session.get("selected_site", ""), actor_email=(session.get("profile") or {}).get("email"))
    return session


# Báo sự cố thiết bị từ Web sau xác thực phiên và CSRF; không thu thập payload hay định danh thiết bị.
@auth_router.post("/incidents", status_code=204)
async def report_client_incident(body: ClientIncidentRequest, request: Request):
    session = await require_session(request, csrf=True)
    if body.code not in CLIENT_INCIDENT_CODES:
        fail("CLIENT_INCIDENT_INVALID", "Loại sự cố Web không hợp lệ.", 422)
    store = request.app.state.store
    identity_hash = hashlib.sha256(session["identity"].encode()).hexdigest()
    if await store.allow_client_incident(identity_hash, body.code):
        try:
            assignment = await store.get_site_assignment(session["identity"])
        except StorageDatabaseUnavailable:
            # Vẫn ghi log máy chủ theo site của phiên nếu DB không truy cập được.
            assignment = None
        site = (assignment or {}).get("site_key") or session.get("selected_site", "")
        event = build_incident(
            request, 0, {**(incident_context.get() or {}), "code": body.code, "site": site}, browser=True,
        )
        if event is not None:
            await save_incident(request, event)
    return Response(status_code=204)


# Ghi hoạt động Web qua cookie Single ID và CSRF sau khi xác nhận site của tài khoản hiện tại.
@auth_router.post("/web-usage", status_code=204)
async def report_web_usage(body: WebUsageRequest, request: Request):
    session = await require_session(request, csrf=True)
    store = request.app.state.store
    assignment = await store.get_site_assignment(session["identity"])
    site = request.app.state.settings.site_by_key(body.site)
    if (
        not site or not assignment or assignment.get("status") != "active"
        or assignment.get("site_key") != site.key or str(assignment.get("tenant_uuid")) != site.tenant_uuid
    ):
        fail("SITE_INVALID", "Site đã chọn không khớp với tài khoản hiện tại.", 400)
    if body.visit_id or body.online:
        actor_hash = hashlib.sha256(session["identity"].encode()).hexdigest()
        await store.record_web_usage(site.key, actor_hash, str(body.visit_id or ""), body.online)
    return Response(status_code=204)


# Nghiệp vụ tìm hoặc cấp tài khoản nằm trong WazoClient ở wazo.py.
# Tìm/tạo tài khoản trên site đích và trả token người dùng Wazo sau xác thực cookie + CSRF.
@auth_router.post("/wazo-session")
async def wazo_session(body: WazoSessionRequest, request: Request):
    settings = request.app.state.settings
    session = await require_session(request, csrf=True)
    if body.site.strip():
        target_site = _resolve_requested_site(settings, body.site, allow_empty_default=False)
    else:
        selected_key = str(session.get("selected_site") or "").strip().lower()
        target_site = (settings.site_by_key(selected_key) if selected_key else None) or settings.default_site_config()
    annotate_incident(site=target_site.key)
    result = await request.app.state.wazo.provision(session, body.client_id, site=target_site)
    # Cấp phát có thể mất thời gian; phiên bị logout/hết hạn không được nhận token mới.
    try:
        current_session = await require_session(request, csrf=True)
        if current_session["identity"] != session["identity"]:
            fail("SESSION_CHANGED", "Phiên đã thay đổi trong lúc cấp tài khoản.", 401)
        if current_session["expires_at"] <= time.time():
            fail("SESSION_EXPIRED", "Phiên Single ID đã hết hạn. Vui lòng đăng nhập lại.", 401)
        target_tenant = (
            str((result.get("site") or {}).get("tenant_uuid") or "").strip()
            or target_site.tenant_uuid
            or settings.wazo_tenant_uuid
        )
        employee_id = str(session["profile"].get("employee_id") or "").strip()
        if employee_id and target_tenant:
            await request.app.state.store.remember_employee_id(target_tenant, result["user_uuid"], employee_id)
    except Exception:
        try:
            await request.app.state.wazo.revoke_session(result, body.client_id, site=target_site)
        except Exception as error:
            # Không giao credential ra ngoài; token vẫn có thời hạn phía Wazo nếu thu hồi thất bại.
            logger.warning("Không thu hồi được phiên Wazo sau khi phiên backend thay đổi (%s).", type(error).__name__)
        raise
    return result


# Tạo hoặc trả yêu cầu chuyển site đang mở cho người dùng đã đăng nhập Single ID.
@auth_router.post("/site-change-request")
async def site_change_request(body: SiteChangeRequestBody, request: Request):
    settings = request.app.state.settings
    session = await require_session(request, csrf=True)
    target_site = _resolve_requested_site(settings, body.to_site, allow_empty_default=False)
    store = request.app.state.store
    wazo = request.app.state.wazo
    identity = session["identity"]
    profile = session.get("profile") or {}
    email = str(profile.get("email") or "").strip().casefold()

    assignment = await store.get_site_assignment(identity)
    current_site = settings.site_by_key(assignment["site_key"]) if assignment and assignment.get("site_key") else None
    if current_site is None:
        for candidate in settings.get_sites():
            if not candidate.tenant_uuid:
                continue
            mapped = await store.mapping(identity, candidate.tenant_uuid)
            if mapped:
                current_site = candidate
                await store.upsert_site_assignment(
                    identity, email, candidate.key, candidate.tenant_uuid, mapped["user_uuid"], status="active",
                )
                break
    if current_site is None and email and settings.wazo_admin_username and settings.wazo_admin_password:
        async with wazo.admin_token_scope("smartcall-site-change-lookup", expiration=60) as admin_token:
            matched_site, user_record, other_tenant = await wazo.find_email_across_sites(email, admin_token)
        if other_tenant:
            fail(
                "WAZO_EMAIL_OTHER_TENANT",
                "Email tồn tại ở tenant chưa được cấu hình. Không thể tự yêu cầu chuyển site.",
                409,
            )
        if matched_site and user_record:
            current_site = matched_site
            await store.upsert_site_assignment(
                identity, email, matched_site.key, matched_site.tenant_uuid,
                str(user_record.get("uuid") or ""), status="active",
            )
    if current_site is None:
        fail("SITE_ASSIGNMENT_NOT_FOUND", "Tài khoản chưa thuộc site nào trên hệ thống.", 404)
    if current_site.key == target_site.key:
        fail("SITE_ALREADY_ASSIGNED", f"Tài khoản hiện đã thuộc site {target_site.label}.", 409)
    try:
        record, created = await store.create_or_get_site_change_request(
            identity,
            profile,
            current_site.key,
            target_site.key,
            str(body.reason or "").strip(),
        )
    except StorageConflictError:
        fail(
            "SITE_CHANGE_CONFLICT",
            "Bạn đã có một yêu cầu chuyển site đang chờ xử lý sang site khác.",
            409,
        )
    return {"request": _enrich_site_change_item(settings, record), "created": created}


# Bổ sung nhãn hiển thị site nguồn/đích cho bản ghi yêu cầu chuyển site.
def _enrich_site_change_item(settings, item: dict) -> dict:
    from_site = settings.site_by_key(item.get("from_site"))
    to_site = settings.site_by_key(item.get("to_site"))
    return {
        **item,
        "from_site_label": from_site.label if from_site else str(item.get("from_site") or ""),
        "to_site_label": to_site.label if to_site else str(item.get("to_site") or ""),
    }


# Hủy phiên SmartCall backend; SDK frontend phụ trách thu hồi phiên Wazo của nó.
@auth_router.post("/logout")
async def logout(request: Request):
    await require_session(request, csrf=True)
    await request.app.state.store.delete("sessions", request.cookies.get("smartcall_session"))
    response = JSONResponse({"status": "logged_out"})
    response.delete_cookie("smartcall_session", path="/api/auth")
    return response


# Danh bạ, ảnh đại diện và nhóm gọi


# Đọc danh bạ Web (ưu tiên truy vấn SQL khi tìm kiếm/lọc) và giữ nguyên đường dẫn tương thích GET /api/user.
@directory_router.get("/contacts")
@app_directory_router.get("/user", name="app_users")
async def directory_contacts(
    request: Request,
    source: UUID | None = None,
    term: str = Query("", max_length=160),
    department: str = Query("", max_length=160),
    presence: str = Query("", pattern="^(online|offline)?$"),
    field: str = Query("", pattern="^(name|extension|extension_contains|employee_id|email|department)?$"),
    offset: int = Query(0, ge=0, le=10000),
    limit: int = Query(30, ge=1, le=50),
    refresh: bool = False,
    x_auth_token: str = Header(""),
):
    is_web_directory = request.url.path == "/api/directory/contacts"
    # Chế độ khớp một phần máy lẻ chỉ dùng cho Web, giữ hợp đồng trường tìm kiếm của alias Android.
    if field == "extension_contains" and not is_web_directory:
        raise HTTPException(422, detail="Invalid directory search field")
    directory = request.app.state.directory
    owner, token, key, site = await directory.actor_with_site(x_auth_token)
    source_id = str(source) if source else None
    normalized_term = term.strip() if field else term
    # Yêu cầu tìm theo trường quá ngắn vẫn phải kiểm tra quyền đọc nguồn, nhưng không nạp danh bạ.
    if field == "extension_contains":
        matchable = (
            3 <= len(normalized_term) <= site.extension_digits
            and normalized_term.isascii()
            and normalized_term.isdecimal()
        )
    else:
        matchable = _is_matchable_directory_field_query(field, normalized_term, department)
    if field and not matchable:
        await directory.authorize_source(source_id, token, key, site=site)
        return {"items": [], "limited": False}
    use_web_sql_search = is_web_directory and bool(
        field or (not presence and (term.strip() or department.strip()))
    )
    sql_total = None
    if use_web_sql_search:
        snapshot, refresh_state, sql_total = await directory.web_contacts(
            source_id,
            token,
            key,
            site=site,
            owner=owner,
            term=normalized_term,
            department=department,
            field=field,
            offset=offset,
            limit=limit,
            refresh=refresh,
        )
    else:
        snapshot, refresh_state = await directory.contacts(
            source_id, token, key, refresh, site=site,
        )
    return await _format_directory_contacts_result(
        directory,
        request.app.state.settings,
        owner,
        token,
        key,
        site,
        snapshot,
        refresh_state,
        term=normalized_term,
        department=department,
        presence=presence,
        field=field,
        offset=offset,
        limit=limit,
        sql_total=sql_total,
    )


# Giữ cả alias /api/department. Nguồn và cách nạp danh bạ nằm trong Directory ở directory.py.
# Lấy danh mục bộ phận từ toàn bộ nguồn đã xác minh quyền.
@directory_router.get("/departments")
@app_directory_router.get("/department", name="app_departments")
async def directory_departments(
    request: Request,
    source: UUID | None = None,
    refresh: bool = False,
    x_auth_token: str = Header(""),
):
    directory = request.app.state.directory
    _, token, key, site = await directory.actor_with_site(x_auth_token)
    snapshot, refresh_state = await directory.contacts(
        str(source) if source else None, token, key, refresh, site=site,
    )
    labels = {}
    for row in snapshot.rows:
        label = department_name(row)
        if label:
            labels.setdefault(normalize(label), label)
    return {
        "items": sorted(labels.values(), key=normalize),
        "notice": snapshot.notice,
        "notice_code": getattr(snapshot, "notice_code", ""),
        "has_unassigned": any(row.get("department_state") == "empty" for row in snapshot.rows),
        "fetched_at": snapshot.fetched_at,
        "refresh_state": refresh_state,
    }


# Phân giải đúng UUID của nhóm đã lưu hoặc mục Yêu thích, hỗ trợ bỏ source khi chỉ gửi ids.
@directory_router.get("/members")
async def directory_members(
    request: Request,
    source: UUID | None = None,
    ids: list[UUID] = Query(default=[], max_length=100),
    entry_ids: list[str] = Query(default=[], max_length=100),
    x_auth_token: str = Header(""),
):
    directory = request.app.state.directory
    _, token, key, site = await directory.actor_with_site(x_auth_token)
    # Entry ID chỉ có ý nghĩa trong nguồn Dird đã tạo nó; tra UUID thuần có thể bỏ source.
    if entry_ids and source is None:
        raise HTTPException(422, "Cần source khi tra entry_ids của Dird.")
    return await directory.members(
        str(source) if source else None,
        token,
        key,
        [str(user) for user in ids],
        entry_ids,
        site=site,
    )


# Cả Web và Android có thể dùng /api/v1/avatar. Xem fetch_avatar trong avatar.py để theo luồng đọc ảnh.
# Chỉ cho phép đọc ảnh của người có email trong danh bạ đúng tenant.
async def _scoped_avatar(request, site, image_id, size):
    key = parse_avatar_id(image_id).casefold()
    snapshot, _ = await request.app.state.directory.admin_contacts(site=site)
    for row in snapshot.rows:
        email = str(row.get("email") or "").strip()
        local_part, separator, domain = email.rpartition("@")
        if separator and domain and local_part.casefold() == key:
            return await fetch_avatar(request.app.state.avatar_client, request.app.state.settings, local_part, size)
    # Dùng 404 cho ảnh ngoài phạm vi để không công bố sự tồn tại của tài khoản ở tenant khác.
    raise HTTPException(404, detail="File not found")


# Proxy avatar cho Android và đường tương thích, xác minh token người dùng trước khi đọc ảnh.
@avatar_router.get("/api/avatar")
@avatar_router.get("/api/v1/avatar", name="app_avatar_v1")
async def read_avatar(
    request: Request,
    id: str = Query("", max_length=256),
    size: str = Query("sm", max_length=16),
    x_auth_token: str = Header(""),
):
    _, _, _, site = await request.app.state.directory.actor_with_site(x_auth_token)
    return await _scoped_avatar(request, site, id, size)


# Ảnh trong thẻ img của Web dùng cookie Single ID và site được gán từ server.
@auth_router.get("/avatar")
async def read_web_avatar(request: Request, id: str = Query("", max_length=256), size: str = Query("sm", max_length=16)):
    session = await require_session(request)
    assignment = await request.app.state.store.get_site_assignment(session["identity"])
    if not assignment or assignment.get("status") != "active":
        raise HTTPException(403, detail="Avatar access requires an active site assignment.")
    site = _resolve_requested_site(request.app.state.settings, assignment["site_key"], allow_empty_default=False)
    if site.tenant_uuid != str(assignment.get("tenant_uuid") or ""):
        raise HTTPException(403, detail="Avatar access requires a matching tenant.")
    return await _scoped_avatar(request, site, id, size)


# Admin dùng cookie riêng cho ảnh hồ sơ hoặc ảnh người dùng trong site đang quản lý.
@admin_router.get("/avatar")
async def read_admin_avatar(
    request: Request, id: str = Query("", max_length=256), size: str = Query("sm", max_length=16),
    site: str = Query("", max_length=64),
):
    session = await require_admin_session(request)
    if site:
        target = _resolve_requested_site(request.app.state.settings, site, allow_empty_default=False)
        return await _scoped_avatar(request, target, id, size)
    if parse_avatar_id(id).casefold() != parse_avatar_id(session["email"]).casefold():
        raise HTTPException(404, detail="File not found")
    return await fetch_avatar(request.app.state.avatar_client, request.app.state.settings, session["email"], size)


# Các thao tác đọc, tạo, sửa và xóa nhóm gọi dùng chung call_groups trong call_groups.py.
# Đọc nhóm gọi của tài khoản đã xác thực theo tenant của site.
@call_groups_router.get("")
async def list_call_groups(request: Request, x_auth_token: str = Header("")):
    owner, _, _, site = await request.app.state.directory.actor_with_site(x_auth_token)
    return await call_groups(request.app.state.store, owner, site.tenant_uuid, "list")


# Tạo nhóm mới và trả snapshot sau commit.
@call_groups_router.post("")
async def create_call_group(body: CallGroupInput, request: Request, x_auth_token: str = Header("")):
    owner, _, _, site = await request.app.state.directory.actor_with_site(x_auth_token)
    return await call_groups(request.app.state.store, owner, site.tenant_uuid, "save", value=body)


# Chỉ chỉnh sửa nhóm thuộc chủ và tenant hiện tại.
@call_groups_router.put("/{group}")
async def update_call_group(group: UUID, body: CallGroupInput, request: Request, x_auth_token: str = Header("")):
    owner, _, _, site = await request.app.state.directory.actor_with_site(x_auth_token)
    return await call_groups(request.app.state.store, owner, site.tenant_uuid, "save", str(group), body)


# Xóa cấu hình nhóm lưu của chủ, không gửi lệnh kết thúc cuộc gọi.
@call_groups_router.delete("/{group}")
async def delete_call_group(group: UUID, request: Request, x_auth_token: str = Header("")):
    owner, _, _, site = await request.app.state.directory.actor_with_site(x_auth_token)
    return await call_groups(request.app.state.store, owner, site.tenant_uuid, "delete", str(group))


# Web Admin — kiểm tra phiên, đăng nhập và chọn site


# Trả hồ sơ hiển thị và CSRF của phiên quản trị; phiên cũ hiện email nếu chưa có tên.
@admin_router.get("/me")
async def admin_me(request: Request):
    session = await require_admin_session(request)
    return {
        "authenticated": True,
        "username": session["email"],
        "email": session["email"],
        "name": session.get("name") or session["email"],
        "department": session.get("department") or "",
        "role": session["role"],
        "csrf_token": session["csrf_token"],
        "expires_at": session["expires_at"],
    }


# Kiểm tra cookie phiên quản trị trong Redis, CSRF cho thao tác ghi và đối chiếu quyền hiện hành trong PostgreSQL.
async def require_admin_session(request: Request, csrf: bool = False):
    store = request.app.state.store
    session_id = request.cookies.get("smartcall_admin_session")
    session = await store.get("admin_sessions", session_id)
    admin_email = str(session.get("email") or "").strip().casefold() if isinstance(session, dict) else ""
    if not session or session.get("expires_at", 0) <= time.time() or not admin_email:
        fail("ADMIN_SINGLE_ID_REQUIRED", "Cần đăng nhập Single ID để vào trang quản trị.", 401)
    if csrf:
        supplied_csrf = request.headers.get("x-csrf-token", "")
        expected_csrf = str(session.get("csrf_token") or "")
        if not expected_csrf or not secrets.compare_digest(supplied_csrf.encode("utf-8"), expected_csrf.encode("utf-8")):
            fail("CSRF_INVALID", "Yêu cầu không thuộc phiên quản trị hiện tại.", 403)
    annotate_incident(actor_email=admin_email)
    # Kiểm tra lại quyền và mã đợt cấp quyền (grant_id) tại bảng admin_users trên mỗi request.
    # Nhờ đối chiếu grant_id, thao tác xóa rồi tạo lại ngay sau đó không làm sống lại cookie Redis cũ trước khi hết TTL.
    expected_grant_id = str(session.get("grant_id") or "")
    admin = await store.get_active_admin_by_email(admin_email)
    actual_grant_id = str((admin or {}).get("grant_id") or "")
    if (
        not admin
        or not expected_grant_id
        or not actual_grant_id
        or not secrets.compare_digest(actual_grant_id.encode("utf-8"), expected_grant_id.encode("utf-8"))
    ):
        await store.delete("admin_sessions", session_id)
        fail("ADMIN_ACCESS_DENIED", "Bạn không có quyền truy cập trang quản trị SmartCall.", 403)
    return {**session, "username": admin["email"], "email": admin["email"], "role": admin["role"]}


# Chỉ phiên Single ID có quyền super_admin hiện hành mới được quản lý tài khoản Admin.
async def require_super_admin(request: Request, *, csrf: bool = False):
    session = await require_admin_session(request, csrf=csrf)
    if session.get("role") != "super_admin":
        fail("SUPER_ADMIN_REQUIRED", "Chỉ super admin được quản lý quyền quản trị.", 403)
    return session


# Chuẩn hóa email (hoặc local-part khi chỉ có 1 domain Single ID) từ form/API quản trị.
def _admin_account_email(request: Request, email: str) -> str:
    try:
        return normalize_admin_email(email, request.app.state.settings.allowed_email_domains)
    except ValueError as error:
        fail("ADMIN_ACCOUNT_EMAIL_INVALID", str(error), 422)


# Liệt kê danh sách tài khoản Admin trong PostgreSQL cho tab Quản lý Admin.
@admin_router.get("/accounts")
async def admin_accounts(request: Request):
    await require_super_admin(request)
    items = await request.app.state.store.list_admin_accounts()
    return {"items": items}


# Thêm một tài khoản vào bảng admin_users để đăng nhập /admin qua Single ID.
@admin_router.post("/accounts", status_code=201)
async def admin_create_account(body: AdminAccountRequest, request: Request):
    session = await require_super_admin(request, csrf=True)
    email = _admin_account_email(request, body.email)
    annotate_incident(audit_target={"email": email, "role": body.role})
    try:
        account = await request.app.state.store.create_admin_account(session["email"], email, body.role)
    except AdminManagementForbidden:
        fail("SUPER_ADMIN_REQUIRED", "Quyền super admin đã thay đổi. Vui lòng tải lại trang.", 403)
    if account is None:
        fail("ADMIN_ACCOUNT_EXISTS", "Email này đã có trong danh sách quản trị.", 409)
    return account


# Xóa hẳn tài khoản quản trị khỏi bảng admin_users; chặn tự xóa và chặn xóa super_admin cuối cùng.
@admin_router.delete("/accounts/{email}")
async def admin_delete_account(email: str, request: Request):
    session = await require_super_admin(request, csrf=True)
    normalized_email = _admin_account_email(request, email)
    annotate_incident(audit_target={"email": normalized_email})
    try:
        deleted = await request.app.state.store.delete_admin_account(session["email"], normalized_email)
    except AdminManagementForbidden:
        fail("SUPER_ADMIN_REQUIRED", "Quyền super admin đã thay đổi. Vui lòng tải lại trang.", 403)
    except AdminSelfDeleteError:
        fail("ADMIN_ACCOUNT_SELF_DELETE", "Không thể tự xóa tài khoản quản trị đang sử dụng.", 409)
    except AdminLastSuperAdminError:
        fail("ADMIN_LAST_SUPER_ADMIN", "Không thể xóa Super Admin cuối cùng trong hệ thống.", 409)
    if not deleted:
        fail("ADMIN_ACCOUNT_NOT_FOUND", "Không tìm thấy tài khoản quản trị cho email này.", 404)
    return {"deleted": True, "email": normalized_email}


# Khởi tạo Single ID cho cổng /admin. Callback dùng cùng URL đã đăng ký với IdP của Web.
@admin_router.get("/sso/login")
async def admin_sso_login(request: Request):
    # Cookie phiên chỉ gửi đến /api/admin nên nhớ phiên trước ở đây để thu hồi sau callback.
    return await _begin_sign_in(request, ADMIN_OIDC_COOKIE, {
        "purpose": "admin",
        "previous_admin_session": request.cookies.get("smartcall_admin_session"),
    })


# Cấp cookie quản trị cho email được cấp quyền và lưu tên, bộ phận Single ID để hiển thị.
async def _finish_admin_sign_in(request: Request, session: dict, previous_admin_session: str | None):
    store = request.app.state.store
    profile = session.get("profile", {})
    email = str(profile.get("email") or "").strip().casefold()
    # Không đòi lại claim email_verified hay khóa subject vì oidc.finish() đã xác thực chữ ký IdP và domain.
    admin = await store.get_active_admin_by_email(email)
    if not admin:
        fail("ADMIN_ACCESS_DENIED", "Bạn không có quyền truy cập trang quản trị SmartCall.", 403)
    settings = request.app.state.settings
    # IdP doanh nghiệp có thể cấp ID token hết hạn sau ~3 phút; tách TTL phiên /admin khỏi hạn ID token
    # để tránh đá quản trị viên về màn hình đăng nhập khi đang thao tác, trong khi require_admin_session() vẫn
    # kiểm tra lại quyền và grant_id trong PostgreSQL ở mọi request.
    admin_ttl = int(settings.admin_session_ttl)
    admin_expires_at = int(time.time()) + admin_ttl
    session_id = secrets.token_urlsafe(48)
    await store.put("admin_sessions", session_id, {
        "email": admin["email"],
        "username": admin["email"],
        "name": str(profile.get("name") or "").strip(),
        "department": str(profile.get("department") or "").strip(),
        "role": admin["role"],
        "grant_id": admin["grant_id"],
        "identity": session.get("identity", ""),
        "csrf_token": session["csrf_token"],
        "expires_at": admin_expires_at,
    }, admin_ttl)
    await store.delete("admin_sessions", previous_admin_session)
    response = RedirectResponse(settings.public_origin + "/admin", status_code=302)
    response.delete_cookie(ADMIN_OIDC_COOKIE, path="/api/auth")
    response.set_cookie(
        "smartcall_admin_session", session_id, httponly=True, secure=settings.secure_cookie,
        samesite="lax", max_age=admin_ttl, path="/api/admin",
    )
    return response


# Đăng xuất phiên quản trị và xóa cookie phạm vi /api/admin.
@admin_router.post("/logout")
async def admin_logout(request: Request):
    await require_admin_session(request, csrf=True)
    await request.app.state.store.delete("admin_sessions", request.cookies.get("smartcall_admin_session"))
    response = JSONResponse({"status": "logged_out"})
    response.delete_cookie("smartcall_admin_session", path="/api/admin")
    return response


# Liệt kê danh sách site đã cấu hình cho cổng quản trị.
@admin_router.get("/sites")
async def admin_list_sites(request: Request):
    await require_admin_session(request)
    settings = request.app.state.settings
    return {
        "items": [_site_admin_summary(site) for site in settings.get_sites()],
        "default_site": settings.default_site_config().key,
    }


# Tạo bản tóm tắt site đầy đủ thông số tenant/context cho cổng quản trị.
def _site_admin_summary(site) -> dict:
    return {
        "key": site.key,
        "label": site.label,
        "extension_digits": site.extension_digits,
        "tenant_uuid": site.tenant_uuid,
        "context": site.context,
    }


# Trả tổng theo ngày cho Admin, lấy CDR từ kết nối chỉ đọc và hoạt động Web từ schema SmartCall.
@admin_router.get("/statistics")
async def admin_statistics(
    request: Request,
    site: Literal["all", "v1", "v3"] = "all",
    day: date | None = Query(None, alias="date"),
    start_day: date | None = Query(None, alias="from"),
    end_day: date | None = Query(None, alias="to"),
):
    await require_admin_session(request)
    start, end = statistics_range(day, start_day, end_day)
    sites = statistics_sites(request.app.state.settings, site)
    return await activity_statistics(request.app.state.store, request.app.state.directory_db, sites, site, start, end)


# Đếm trạng thái toàn site và trả một trang liên hệ đã lọc, chỉ sau khi xác minh quyền Admin.
@admin_router.get("/statistics/presence")
async def admin_statistics_presence(
    request: Request,
    site: Literal["all", "v1", "v3"] = "all",
    status: Literal["all", "online", "offline", "unknown"] = "all",
    page: int = Query(1, ge=1),
):
    await require_admin_session(request)
    sites = statistics_sites(request.app.state.settings, site)
    return await presence_statistics(request.app.state.directory, sites, status, page)


# Web Admin — yêu cầu cấp tài khoản và chuyển site


# Cả Admin và Super Admin được xem cùng dữ liệu sự cố đã loại thông tin nhạy cảm.
@admin_router.get("/incidents")
async def admin_list_incidents(
    request: Request,
    page: int = Query(1, ge=1, le=100000),
    days: int = Query(7, ge=1, le=30),
    site: str = Query("", max_length=64),
    category: str = Query("", max_length=24),
    q: str = Query("", max_length=80),
):
    await require_admin_session(request)
    if category and category not in INCIDENT_CATEGORIES:
        fail("INCIDENT_FILTER_INVALID", "Nhóm sự cố không hợp lệ.", 422)
    return await request.app.state.store.list_incidents(
        page=page, days=days, site=site, category=category, query=q,
    )


# Liệt kê phê duyệt theo site. Console chỉ đọc một trang tài khoản đã phê duyệt mỗi lượt.
@admin_router.get("/approvals")
async def admin_list_approvals(
    request: Request,
    site: str = Query("", max_length=64),
    history_page: int | None = Query(None, ge=1),
    history_query: str = Query("", max_length=160),
):
    await require_admin_session(request)
    settings = request.app.state.settings
    if site.strip():
        target_site = _resolve_requested_site(settings, site, allow_empty_default=False)
        tenants = [target_site.tenant_uuid]
    else:
        tenants = list(dict.fromkeys(item.tenant_uuid for item in settings.get_sites() if item.tenant_uuid))
    store = request.app.state.store
    keyword = history_query.strip()
    if history_page is not None or keyword:
        items, paging = await store.list_registration_approval_page(tenants, history_page or 1, keyword)
    else:
        items = await store.list_registration_approvals(tenants) if tenants else []
        paging = {}
    return {"items": [_enrich_approval_item(settings, item) for item in items], **paging}


# Bổ sung site_key và site_label theo tenant cho từng bản ghi hàng chờ phê duyệt.
def _enrich_approval_item(settings, item: dict) -> dict:
    matched_site = settings.site_by_tenant(item.get("tenant"))
    return {
        **item,
        "site_key": matched_site.key if matched_site else "",
        "site_label": matched_site.label if matched_site else "",
    }


# Phê duyệt yêu cầu theo email trên site đích để lần đăng nhập Single ID tiếp theo được cấp phát tài khoản Wazo.
@admin_router.post("/approvals/approve")
async def admin_approve_registration(body: AdminApprovalEmailRequest, request: Request):
    session = await require_admin_session(request, csrf=True)
    settings = request.app.state.settings
    target_site = _resolve_approval_site(settings, body)
    annotate_incident(site=target_site.key, audit_target={"email": body.email})
    updated = await request.app.state.store.set_registration_approved(
        target_site.tenant_uuid, body.email, session["username"], approved=True,
    )
    if not updated:
        fail("APPROVAL_REQUEST_NOT_FOUND", "Không tìm thấy yêu cầu phê duyệt cho email này.", 404)
    return {"item": _enrich_approval_item(settings, updated)}


# Xác định site đích cho thao tác phê duyệt/từ chối từ site key, tenant UUID hoặc site mặc định.
def _resolve_approval_site(settings, body: AdminApprovalEmailRequest):
    if body.site.strip():
        return _resolve_requested_site(settings, body.site, allow_empty_default=False)
    if body.tenant.strip():
        matched = settings.site_by_tenant(body.tenant.strip())
        if matched is None:
            fail("SITE_INVALID", "Tenant đã chọn không thuộc cấu hình hệ thống.", 400)
        return matched
    return settings.default_site_config()


# Từ chối/xóa yêu cầu phê duyệt theo email và site đích khỏi bảng PostgreSQL.
@admin_router.post("/approvals/reject")
async def admin_reject_registration(body: AdminApprovalEmailRequest, request: Request):
    await require_admin_session(request, csrf=True)
    settings = request.app.state.settings
    target_site = _resolve_approval_site(settings, body)
    annotate_incident(site=target_site.key, audit_target={"email": body.email})
    deleted = await request.app.state.store.delete_registration_approval(target_site.tenant_uuid, body.email)
    if not deleted:
        fail("APPROVAL_REQUEST_NOT_FOUND", "Không tìm thấy yêu cầu phê duyệt cho email này.", 404)
    return {"deleted": True, "email": body.email}


# Liệt kê yêu cầu chuyển site theo trạng thái, có thể chỉ đọc một trang lịch sử của console.
@admin_router.get("/site-changes")
async def admin_list_site_changes(
    request: Request,
    status: str = Query("", max_length=64),
    history_page: int | None = Query(None, ge=1),
    history_query: str = Query("", max_length=160),
):
    await require_admin_session(request)
    settings = request.app.state.settings
    allowed_statuses = {"pending", "migration_partial", "approved", "rejected"}
    requested_statuses = [part.strip().lower() for part in status.split(",") if part.strip()]
    if any(item not in allowed_statuses for item in requested_statuses):
        fail("SITE_CHANGE_STATUS_INVALID", "Trạng thái lọc yêu cầu chuyển site không hợp lệ.", 400)
    store = request.app.state.store
    keyword = history_query.strip()
    if history_page is not None or keyword:
        items, paging = await store.list_site_change_page(requested_statuses, history_page or 1, keyword)
    else:
        items = await store.list_site_change_requests(
            status=",".join(requested_statuses) if requested_statuses else None,
        )
        paging = {}
    return {"items": [_enrich_site_change_item(settings, item) for item in items], **paging}


# Phê duyệt và thực thi chuyển tài khoản Wazo sang site đích (hoặc thử lại khi migration_partial).
@admin_router.post("/site-changes/{request_id}/approve")
async def admin_approve_site_change(request_id: str, request: Request):
    session = await require_admin_session(request, csrf=True)
    settings = request.app.state.settings
    clean_id = request_id.strip()
    if not clean_id:
        fail("SITE_CHANGE_NOT_FOUND", "Không tìm thấy yêu cầu chuyển site.", 404)
    updated = await request.app.state.wazo.execute_site_change(clean_id, session["username"])
    annotate_incident(audit_target={"request_id": updated["id"]}, site=updated.get("to_site", ""))
    return {"item": _enrich_site_change_item(settings, updated)}


# Từ chối yêu cầu chuyển site đang ở trạng thái pending; chặn nếu không tồn tại hoặc đã xử lý trước đó.
@admin_router.post("/site-changes/{request_id}/reject")
async def admin_reject_site_change(
    request_id: str,
    request: Request,
    body: AdminSiteChangeRejectRequest | None = None,
):
    session = await require_admin_session(request, csrf=True)
    settings = request.app.state.settings
    store = request.app.state.store
    clean_id = request_id.strip()
    existing = await store.get_site_change_request(clean_id)
    if not existing:
        fail("SITE_CHANGE_NOT_FOUND", "Không tìm thấy yêu cầu chuyển site.", 404)
    annotate_incident(audit_target={"request_id": existing["id"]}, site=existing.get("to_site", ""))
    if existing.get("status") != "pending":
        fail("SITE_CHANGE_NOT_PENDING", "Yêu cầu chuyển site không còn ở trạng thái chờ duyệt.", 409)
    reject_reason = str(body.reason or "").strip() if body else ""
    updated = await store.update_site_change_status(
        clean_id,
        status="rejected",
        reviewed_by=session["username"],
        error_detail=reject_reason,
        from_status="pending",
    )
    if not updated:
        fail("SITE_CHANGE_NOT_PENDING", "Yêu cầu chuyển site đã được xử lý trước đó.", 409)
    return {"item": _enrich_site_change_item(settings, updated)}


# Web Admin — tra cứu, tạo và xóa tài khoản


# Lấy danh mục bộ phận theo site cho tab tra cứu danh bạ của quản trị viên.
@admin_router.get("/directory/departments")
async def admin_directory_departments(
    request: Request,
    site: str = Query("", max_length=64),
    refresh: bool = False,
):
    await require_admin_session(request)
    target_site = _resolve_requested_site(request.app.state.settings, site)
    snapshot, refresh_state = await request.app.state.directory.admin_contacts(refresh=refresh, site=target_site)
    labels = {}
    for row in snapshot.rows:
        label = department_name(row)
        if label:
            labels.setdefault(normalize(label), label)
    return {
        "items": sorted(labels.values(), key=normalize),
        "has_unassigned": any(row.get("department_state") == "empty" for row in snapshot.rows),
        "notice": snapshot.notice,
        "notice_code": getattr(snapshot, "notice_code", ""),
        "fetched_at": snapshot.fetched_at,
        "refresh_state": refresh_state,
    }


# Tra cứu danh bạ cho quản trị viên theo site (chỉ đọc, không cần Wazo user token).
@admin_router.get("/directory/contacts")
async def admin_directory_contacts(
    request: Request,
    term: str = Query("", max_length=160),
    department: str = Query("", max_length=160),
    field: str = Query("", pattern="^(name|extension|employee_id|email|department)?$"),
    site: str = Query("", max_length=64),
    offset: int = Query(0, ge=0, le=10000),
    limit: int = Query(30, ge=1, le=50),
    refresh: bool = False,
):
    await require_admin_session(request)
    settings = request.app.state.settings
    target_site = _resolve_requested_site(settings, site)
    directory = request.app.state.directory
    # Tìm theo trường quá ngắn vẫn trả rỗng như Web, tránh tải danh bạ quản trị không cần thiết.
    if field and not _is_matchable_directory_field_query(field, term.strip(), department):
        return {"items": [], "total": 0, "offset": 0, "limited": False, "notice": ""}
    snapshot, refresh_state = await directory.admin_contacts(refresh=refresh, site=target_site)
    if field:
        page_result = search_contacts(
            snapshot.rows,
            field,
            term,
            department,
            "",
            allowed_email_domains=settings.allowed_email_domains,
        )
        items = page_result["items"]
        total = len(items)
        result_offset = 0
        limited = bool(page_result.get("limited", False))
    else:
        page_result = search_page(snapshot.rows, term, department, "", {}, offset, limit, "")
        items = page_result["items"]
        total = page_result["total"]
        result_offset = page_result["offset"]
        limited = False
    states = await directory.admin_presences([item["uuid"] for item in items if item.get("uuid")], site=target_site)
    for item in items:
        item["presence"] = states.get(item.get("uuid"), "unknown")
    return {
        "items": items,
        "total": total,
        "offset": result_offset,
        "limited": limited,
        "notice": snapshot.notice,
        "notice_code": getattr(snapshot, "notice_code", ""),
        "fetched_at": snapshot.fetched_at,
        "refresh_state": refresh_state,
    }


# Tạo tài khoản đã được Admin cấp quyền ở đúng site và buộc danh bạ nạp lại.
@admin_router.post("/users", status_code=201)
async def admin_create_user(body: AdminCreateUserRequest, request: Request):
    session = await require_admin_session(request, csrf=True)
    site = _resolve_requested_site(request.app.state.settings, body.site, allow_empty_default=False)
    annotate_incident(audit_target={"email": body.email})
    item = await request.app.state.wazo.create_admin_user(body, site, session["username"])
    request.app.state.directory.invalidate_tenant(site.tenant_uuid)
    return {"item": item}


# Xóa tài khoản theo UUID thật và site, chỉ cho phép phiên Admin có CSRF hợp lệ.
@admin_router.delete("/sites/{site}/users/{user_uuid}")
async def admin_delete_user(site: str, user_uuid: UUID, request: Request):
    await require_admin_session(request, csrf=True)
    target_site = _resolve_requested_site(request.app.state.settings, site, allow_empty_default=False)
    try:
        return await request.app.state.wazo.delete_admin_user(target_site, str(user_uuid))
    finally:
        # Tổng đài có thể đã xóa user dù bước dọn DB lỗi, nên không giữ danh bạ cũ.
        request.app.state.directory.invalidate_tenant(target_site.tenant_uuid)


# Web Admin — quản lý phát hành phiên bản APK Android


# Liệt kê cấu hình endpoint check-update, bản mới nhất và lịch sử phát hành APK cho cổng Admin.
@admin_router.get("/releases")
async def admin_list_releases(request: Request):
    await require_admin_session(request)
    items = await request.app.state.store.list_app_releases()
    base_url = resolve_release_base_url(request, request.app.state.settings)
    return build_admin_releases_payload(items, base_url)


# Tải lên file .apk nhị phân (stream) kèm metadata qua query params để phát hành phiên bản App mới.
@admin_router.post("/releases", status_code=201)
async def admin_create_release(
    request: Request,
    versionCode: str = Query(""),
    versionName: str = Query(""),
    releaseNotes: str = Query(""),
    forceUpdate: str = Query("false"),
    fileName: str = Query("app-release.apk"),
):
    session = await require_super_admin(request, csrf=True)
    metadata = parse_release_upload_params(versionCode, versionName, releaseNotes, forceUpdate)
    annotate_incident(audit_target={"version_code": metadata["version_code"]})
    settings = request.app.state.settings
    uploaded = await stream_apk_upload(
        request,
        settings.apk_storage_dir,
        settings.apk_max_size_bytes,
        version_code=metadata["version_code"],
        version_name=metadata["version_name"],
        original_name=fileName,
        settings=settings,
    )
    try:
        saved = await request.app.state.store.create_app_release({
            "version_code": metadata["version_code"],
            "version_name": metadata["version_name"],
            "file_name": uploaded["file_name"],
            "original_name": uploaded["original_name"],
            "file_size": uploaded["file_size"],
            "sha256": uploaded["sha256"],
            "release_notes": metadata["release_notes"],
            "force_update": metadata["force_update"],
            "created_by": session["email"],
            "security_verified": True,
        })
    except BaseException:
        # Nếu ghi PostgreSQL thất bại thì xóa ngay file APK vừa lưu để không để rác trên đĩa.
        remove_file_if_exists(uploaded["file_path"])
        raise
    base_url = resolve_release_base_url(request, settings)
    return {
        "message": "Phát hành phiên bản mới thành công!",
        "release": serialize_admin_release(saved, base_url),
    }


# Xóa bản phát hành APK khỏi PostgreSQL và dọn file vật lý tương ứng trên đĩa (best-effort).
@admin_router.delete("/releases/{release_id}")
async def admin_delete_release(release_id: str, request: Request):
    await require_super_admin(request, csrf=True)
    clean_id = release_id.strip()
    if not clean_id:
        fail("RELEASE_NOT_FOUND", "Không tìm thấy phiên bản.", 404)
    store = request.app.state.store
    existing = await store.get_app_release(clean_id)
    if not existing:
        fail("RELEASE_NOT_FOUND", "Không tìm thấy phiên bản.", 404)
    annotate_incident(audit_target={"release_id": existing["id"]})
    deleted = await store.delete_app_release(clean_id)
    if not deleted:
        fail("RELEASE_NOT_FOUND", "Không tìm thấy phiên bản.", 404)
    remove_apk_file_best_effort(request.app.state.settings.apk_storage_dir, existing["file_name"])
    return {
        "deleted": True,
        "removedId": clean_id,
        "message": "Đã xóa phiên bản",
    }


# Kiểm tra phiên bản APK mới nhất theo hợp đồng 10 trường JSON cho App Android và trang /download.
@releases_router.get("/api/v1/check-update")
@releases_router.get("/api/check-update", name="app_check_update_legacy")
async def check_app_update(request: Request):
    latest = await request.app.state.store.get_latest_app_release()
    base_url = resolve_release_base_url(request, request.app.state.settings)
    return build_check_update_payload(latest, base_url)


# Phục vụ tải trực tiếp file .apk theo tên file đã xác thực chống path traversal.
@releases_router.get("/api/v1/apk/{file_name}")
@releases_router.get("/apk/{file_name}", name="download_apk_legacy")
async def download_app_apk(file_name: str, request: Request):
    apk_path = resolve_apk_download_path(request.app.state.settings.apk_storage_dir, file_name)
    if not await request.app.state.store.is_verified_app_release_file(apk_path.name):
        fail("RELEASE_FILE_NOT_FOUND", "Không tìm thấy file APK.", 404)
    return FileResponse(
        apk_path,
        media_type=APK_MEDIA_TYPE,
        filename=apk_path.name,
    )


# API App (Android)


# Đăng nhập lấy token, đọc danh bạ, tìm kiếm và Yêu thích.
# GET /api/v1/avatar dùng chung với Web, xem read_avatar ở mục Danh bạ, ảnh đại diện và nhóm gọi.


# payload_crypto.py giải mã dữ liệu. WazoClient.authenticate_mobile_user ở wazo.py xử lý tài khoản theo site.
# Xác minh payload Android trước khi tra package, lấy quyền dùng một lần và cấp phiên.
@app_directory_router.post("/v1/auth", name="app_auth_v1")
async def authenticate_app(body: EncryptedPayloadRequest, request: Request):
    settings = request.app.state.settings
    profile, nonce_hash, replay_ttl = decode_mobile_payload(body.payload, settings)
    annotate_incident(actor_email=profile.email)
    # Không ánh xạ package V1 vào cấu hình một tenant dự phòng chỉ vì trùng site key.
    if not settings.sites_json.strip():
        fail("APP_AUTH_UNAVAILABLE", "Chưa cấu hình site Android.", 503)
    store = request.app.state.store
    site_key = await store.site_for_package(profile.package_name)
    site = settings.site_by_key(site_key)
    if site is None:
        fail("APP_PACKAGE_FORBIDDEN", "Package chưa được cấp quyền vào site SmartCall.", 403)
    annotate_incident(site=site.key)
    if not await store.consume_mobile_nonce(nonce_hash, replay_ttl):
        fail("APP_PAYLOAD_REPLAYED", "Payload đã được sử dụng. Vui lòng đăng nhập lại.", 409)
    return await request.app.state.wazo.authenticate_mobile_user(
        profile, site, request.app.state.directory.invalidate_tenant,
    )


# Giữ mã lỗi chuẩn của FastAPI ở các route khác, tránh phản hồi lại payload hoặc trường body sai.
async def hide_mobile_payload_input(request: Request, error: RequestValidationError):
    annotate_incident(code="VALIDATION_FAILED", fields=incident_validation_fields(error.errors()))
    if request.url.path == "/api/v1/auth":
        annotate_incident(code="APP_PAYLOAD_INVALID")
        logger.warning(
            "[VALIDATION 422] %s %s -> APP_PAYLOAD_INVALID (%d field error(s))",
            request.method,
            request.url.path,
            len(error.errors()),
        )
        return JSONResponse(
            {"detail": {"code": "APP_PAYLOAD_INVALID", "message": "Body cần có đúng một trường payload hợp lệ."}},
            status_code=422,
        )
    fields = ", ".join(
        f"{'.'.join(str(part) for part in item.get('loc', ()))}:{item.get('type', 'invalid')}"
        for item in error.errors()[:5]
    )
    logger.warning("[VALIDATION 422] %s %s -> %s", request.method, request.url.path, fields or "invalid_request")
    return await request_validation_exception_handler(request, error)


# Đọc danh bạ Android trực tiếp từ PostgreSQL theo site của token, giữ bộ lọc và định dạng response v1.
@app_directory_router.get("/v1/users", name="app_users_v1")
async def app_users_v1(
    request: Request,
    source: UUID | None = None,
    term: str = Query("", max_length=160),
    department: str = Query("", max_length=160),
    presence: str = Query("", pattern="^(online|offline)?$"),
    field: str = Query("", pattern="^(name|extension|employee_id|email|department)?$"),
    offset: int = Query(0, ge=0, le=10000),
    limit: int = Query(30, ge=1, le=50),
    refresh: bool = False,
    x_auth_token: str = Header(""),
):
    directory = request.app.state.directory
    owner, token, key, site = await directory.actor_with_site(x_auth_token)
    source_id = str(source) if source else None
    normalized_term = term.strip() if field else term
    # Tìm theo trường quá ngắn chỉ xác minh quyền nguồn nội bộ rồi trả rỗng ngay.
    if field and not _is_matchable_directory_field_query(field, normalized_term, department):
        await directory.authorize_postgres_source(source_id, token, key, site=site)
        result = {"items": [], "limited": False}
    else:
        snapshot = await directory.app_contacts(source_id, token, key, site=site)
        result = await _format_directory_contacts_result(
            directory,
            request.app.state.settings,
            owner,
            token,
            key,
            site,
            snapshot,
            "updated",
            term=normalized_term,
            department=department,
            presence=presence,
            field=field,
            offset=offset,
            limit=limit,
        )
    data = result.pop("items")
    return {"status": "ok", "count": len(data), "data": data, **result}


# Hai helper dùng chung cho cả danh bạ Web (/api/directory/contacts, /api/user), Admin (/api/admin/directory/contacts) và Android (/api/v1/users).
# Kiểm tra truy vấn tìm kiếm theo trường cụ thể đã đủ độ dài/định dạng trước khi đọc dữ liệu.
def _is_matchable_directory_field_query(field, term, department):
    return bool(
        field == "department" and department.strip()
        or field == "extension" and len(term) in (4, 5) and term.isascii() and term.isdecimal()
        or field in ("name", "employee_id", "email") and len(term) >= 2
    )


# Định dạng kết quả lọc, phân trang và gắn trạng thái hiện diện dùng chung cho Web và Android.
async def _format_directory_contacts_result(
    directory,
    settings,
    owner,
    token,
    key,
    site,
    snapshot,
    refresh_state,
    *,
    term,
    department,
    presence,
    field,
    offset,
    limit,
    sql_total=None,
):
    if sql_total is not None:
        result = {"items": [public_contact(row) for row in snapshot.rows]}
        if field:
            result["limited"] = field != "department" and sql_total > DIRECTORY_SEARCH_LIMIT
        else:
            result.update(total=sql_total, offset=directory_page_offset(sql_total, offset, limit))
    elif field:
        result = search_contacts(
            snapshot.rows,
            field,
            term,
            department,
            owner,
            allowed_email_domains=settings.allowed_email_domains,
        )
    else:
        states = await directory.status(snapshot.source, owner, token, key, snapshot, site=site) if presence else {}
        result = search_page(snapshot.rows, term, department, presence, states, offset, limit, owner)
    return dict(
        result,
        notice=snapshot.notice,
        notice_code=getattr(snapshot, "notice_code", ""),
        fetched_at=snapshot.fetched_at,
        refresh_state=refresh_state,
    )


# Truy vấn email, tên, bộ phận và máy lẻ nằm trong WazoDirectoryDB.search_users ở wazo_directory_db.py.
# Xác minh quyền đọc nguồn nội bộ trước khi tìm trên PostgreSQL theo tenant của site token.
@app_directory_router.get("/v1/search", name="app_search")
async def app_search(
    request: Request,
    keyword: str = Query(..., min_length=1, max_length=100),
    x_auth_token: str = Header(""),
):
    directory = request.app.state.directory
    owner, token, key, site = await directory.actor_with_site(x_auth_token)
    _, source_name = await directory.authorize_postgres_source(None, token, key, site=site)
    results = await request.app.state.directory_db.search_users(
        site.tenant_uuid, keyword, owner_uuid=owner, source_name=source_name,
    )
    return {"status": "ok", "count": len(results), "query": keyword, "data": results}


# Dùng chung app_favorite_users ở mục API tương thích ngay bên dưới.
# Đọc mục yêu thích của chủ phiên từ site đã xác minh theo token Android.
@app_directory_router.get("/v1/favorite/user")
async def app_favorite_users_v1(request: Request, x_auth_token: str = Header("")):
    result = await app_favorite_users(request, x_auth_token)
    favorites = result["items"]
    return {"status": "ok", "count": len(favorites), "data": favorites}


# API tương thích chưa có tiền tố v1.
# GET /api/user và GET /api/department dùng chung handler với Web, xem directory_contacts và directory_departments.


# Đọc mục Yêu thích theo chủ token đã xác thực, dùng token đó khi gọi Wazo Dird.
@app_directory_router.get("/favorite/user")
async def app_favorite_users(request: Request, x_auth_token: str = Header("")):
    directory = request.app.state.directory
    _, token, key, site = await directory.actor_with_site(x_auth_token)
    return {"items": await directory.favorites(token, key, site=site)}


# Đọc đủ thành viên của một bộ phận từ cùng nguồn danh bạ đã xác minh quyền.
@app_directory_router.get("/department/user")
async def app_department_users(
    request: Request,
    department: str = Query(..., min_length=1, max_length=160),
    source: UUID | None = None,
    refresh: bool = False,
    x_auth_token: str = Header(""),
):
    directory = request.app.state.directory
    owner, token, key, site = await directory.actor_with_site(x_auth_token)
    department = department.strip()
    # Từ chối bộ phận trống để truy vấn luôn có phạm vi rõ ràng.
    if not normalize(department):
        raise HTTPException(422, "Cần tên bộ phận.")
    snapshot, refresh_state = await directory.contacts(
        str(source) if source else None, token, key, refresh, site=site,
    )
    return dict(
        search_contacts(snapshot.rows, "department", "", department, owner),
        notice=snapshot.notice,
        notice_code=getattr(snapshot, "notice_code", ""),
        fetched_at=snapshot.fetched_at,
        refresh_state=refresh_state,
    )


# Hạ tầng FastAPI dùng chung


# Kiểm tra tiến trình, vòng đời kết nối, middleware, ánh xạ lỗi và đăng ký router.


# Kiểm tra tiến trình; không tiết lộ cấu hình/credential.
async def health():
    return {"status": "ok"}


# Dùng chung pool HTTP/Redis và luôn đóng tài nguyên khi tắt backend.
@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = app.state.settings
    verify = ssl.create_default_context(cafile=settings.tls_ca_file or None)
    wazo_verify = ssl.create_default_context(cafile=settings.wazo_tls_ca_file or None)
    avatar_verify = verify if settings.avatar_tls_verify else False
    # Wazo có trust store riêng cho CA nội bộ; vẫn kiểm tra chuỗi chứng chỉ, tên máy và thời hạn.
    async with (
        httpx.AsyncClient(
            trust_env=False,
            verify=verify,
            timeout=15,
            follow_redirects=False,
        ) as client,
        httpx.AsyncClient(
            trust_env=False,
            verify=wazo_verify,
            timeout=15,
            follow_redirects=False,
        ) as wazo_client,
        httpx.AsyncClient(
            trust_env=False,
            verify=avatar_verify,
            timeout=8,
            follow_redirects=False,
        ) as avatar_client,
    ):
        app.state.store = Store(settings)
        app.state.oidc = OidcClient(settings, client)
        app.state.wazo = WazoClient(settings, wazo_client, app.state.store)
        app.state.directory_db = WazoDirectoryDB(settings)
        app.state.directory = Directory(app.state.wazo, app.state.directory_db)
        app.state.avatar_client = avatar_client

        try:
            # Khởi tạo pool PostgreSQL SmartCall khi lên; ứng dụng vẫn chạy dù DB tạm gián đoạn.
            await app.state.store.start()

            # Chỉ mở pool PostgreSQL khi có ít nhất một site dùng nguồn danh bạ SQL; ứng dụng vẫn lên dù DB tạm ngưng.
            if settings.has_postgres_directory_site():
                await app.state.directory_db.start()
            else:
                logger.warning("Chưa cấu hình UUID nguồn danh bạ nội bộ; tiếp tục đọc qua Dird.")

            yield
        finally:
            try:
                await app.state.directory_db.close()
            finally:
                await app.state.store.close()


# Không cache hồ sơ/token; chặn thao tác ghi sai Origin trước khi xử lý, mở ngoại lệ không Origin cho client native.
async def protect_response(request: Request, call_next):
    settings = request.app.state.settings
    request.state.request_id = secrets.token_hex(12)
    origin = request.headers.get("origin")
    # Client native (Android/Postman) xác thực bằng payload hoặc X-Auth-Token nên không gửi Origin;
    # trình duyệt gửi Origin khác public_origin vẫn phải bị từ chối để ngăn CSRF.
    native_client_route = (
        (
            request.method == "POST"
            and request.url.path in (
                "/api/v1/auth",
                "/api/call-groups",
            )
        )
        or (
            request.method in ("PUT", "DELETE")
            and request.url.path.startswith("/api/call-groups/")
        )
    )
    allow_native_without_origin = native_client_route and origin is None
    # Mọi phương thức ghi có Origin không khớp public_origin (hoặc thiếu Origin ngoài danh sách native) đều bị chặn.
    if (
        request.method not in ("GET", "HEAD", "OPTIONS")
        and origin != settings.public_origin
        and not allow_native_without_origin
    ):
        return JSONResponse(
            {"detail": {"code": "ORIGIN_INVALID", "message": "Origin không hợp lệ."}},
            status_code=403, headers={"X-Request-ID": request.state.request_id},
        )
    metadata = {}
    context_token = incident_context.set(metadata)
    try:
        response = await call_next(request)
        await capture_http_incident(request, response.status_code, metadata)
        record_audit_event(request, metadata.get("status", response.status_code), metadata)
    except Exception as error:
        metadata.update(code="INTERNAL_ERROR", reason=type(error).__name__, status=500)
        await capture_http_incident(request, 500, metadata)
        record_audit_event(request, 500, metadata)
        raise
    finally:
        incident_context.reset(context_token)
    response.headers.update({"Cache-Control": "no-store", "Pragma": "no-cache", "Referrer-Policy": "no-referrer"})
    response.headers["X-Request-ID"] = request.state.request_id
    return response


# Giữ hợp đồng HTTP của API và đưa lỗi điều hướng HTML về màn đăng nhập.
async def handle_http_failure(request: Request, error: StarletteHTTPException):
    detail = error.detail
    code = detail.get("code") if isinstance(detail, dict) else None
    annotate_incident(status=error.status_code, code=code)
    annotate_incident(**getattr(error, "incident_metadata", {}))
    log_code, log_message = _extract_http_error_log_parts(detail)
    log_fn = logger.error if int(error.status_code) >= 500 else logger.warning
    log_fn(
        "[HTTP %s] %s %s -> code=%s message=%s",
        error.status_code,
        request.method,
        request.url.path,
        log_code,
        log_message,
    )
    return redirect_browser_sign_in_error(request, code or "SIGN_IN_FAILED") or await http_exception_handler(
        request, error,
    )


# Chuyển lỗi bắt đầu hoặc hoàn tất Single ID sang màn Vue để dịch theo ngôn ngữ đã chọn.
def redirect_browser_sign_in_error(request: Request, code: str):
    accept = request.headers.get("accept", "")
    path = request.url.path
    # Client API vẫn cần mã HTTP và JSON hiện tại. Chỉ đổi cách hiển thị khi trình duyệt yêu cầu HTML.
    if path not in ("/api/auth/login", "/api/auth/callback", "/api/admin/sso/login") or "text/html" not in accept.lower():
        return None
    settings = request.app.state.settings
    query = urlencode({
        "error": code,
        "request_id": getattr(request.state, "request_id", ""),
    })
    admin_sign_in = path == "/api/admin/sso/login" or getattr(request.state, "admin_sign_in", False)
    page = "/admin" if admin_sign_in else "/callback"
    response = RedirectResponse(settings.public_origin + page + "?" + query, status_code=303)
    # Chỉ dọn cookie khi xử lý callback lỗi để giữ giao dịch trước nếu bước khởi tạo mới thất bại.
    if path == "/api/auth/callback":
        response.delete_cookie(ADMIN_OIDC_COOKIE if admin_sign_in else WEB_OIDC_COOKIE, path="/api/auth")
    return response


# Không phản chiếu URL/token upstream trong lỗi gửi về trình duyệt.
async def upstream_failure(request: Request, error: httpx.HTTPError):
    annotate_incident(status=502, code="UPSTREAM_UNAVAILABLE", reason=type(error).__name__)
    upstream_req = getattr(error, "request", None)
    target = "-"
    if upstream_req is not None and getattr(upstream_req, "url", None) is not None:
        parsed = urlsplit(str(upstream_req.url))
        if parsed.scheme and parsed.netloc:
            target = f"{parsed.scheme}://{parsed.netloc}{parsed.path}"
            annotate_incident(
                upstream_method=upstream_req.method,
                upstream_route=safe_upstream_route(parsed.path),
            )
    logger.error(
        "[UPSTREAM 502] %s %s -> target=%s %s: %s",
        request.method,
        request.url.path,
        target,
        type(error).__name__,
        _sanitize_log_text(error) or "-",
    )
    return redirect_browser_sign_in_error(request, "UPSTREAM_UNAVAILABLE") or JSONResponse(
        {
            "detail": {
                "code": "UPSTREAM_UNAVAILABLE",
                "message": "Không kết nối được IdP/Wazo. Kiểm tra mạng, CA và cấu hình backend.",
            }
        },
        status_code=502,
    )


# Mất Redis thì từ chối phiên, không dùng dữ liệu phiên cũ hoặc bỏ qua xác thực.
async def redis_failure(request: Request, error: RedisError):
    annotate_incident(status=503, code="SESSION_STORE_UNAVAILABLE", reason=type(error).__name__)
    logger.error(
        "[REDIS 503] %s %s -> %s: %s",
        request.method,
        request.url.path,
        type(error).__name__,
        _sanitize_log_text(error) or "-",
    )
    return redirect_browser_sign_in_error(request, "SESSION_STORE_UNAVAILABLE") or JSONResponse(
        {
            "detail": {
                "code": "SESSION_STORE_UNAVAILABLE",
                "message": "Không truy cập được Redis quản lý phiên.",
            }
        },
        status_code=503,
    )


# Không để hai danh tính chiếm cùng một tài khoản Wazo.
async def identity_conflict(request: Request, error: StorageConflictError):
    annotate_incident(status=409, code="IDENTITY_CONFLICT")
    logger.warning(
        "[CONFLICT 409] %s %s -> IDENTITY_CONFLICT: %s",
        request.method,
        request.url.path,
        _sanitize_log_text(error) or "-",
    )
    return JSONResponse(
        {
            "detail": {
                "code": "IDENTITY_CONFLICT",
                "message": "Tài khoản Wazo đã được liên kết với danh tính khác.",
            }
        },
        status_code=409,
    )


# Mất kết nối hoặc lỗi PostgreSQL nghiệp vụ SmartCall thì trả 503, không nuốt lỗi.
async def storage_db_failure(request: Request, error: StorageDatabaseUnavailable):
    annotate_incident(status=503, code="STORAGE_DATABASE_UNAVAILABLE", reason=type(error.__cause__ or error).__name__)
    logger.error(
        "[PG-STORAGE 503] %s %s -> %s",
        request.method,
        request.url.path,
        _sanitize_log_text(error) or type(error).__name__,
    )
    if getattr(request.state, "admin_sign_in", False):
        redirect = redirect_browser_sign_in_error(request, "ADMIN_ACCESS_UNAVAILABLE")
        if redirect:
            return redirect
    return JSONResponse(
        {"detail": str(error) or "Không kết nối được cơ sở dữ liệu SmartCall PostgreSQL."},
        status_code=503,
    )


# Mất kết nối hoặc timeout PostgreSQL danh bạ thì trả 503, không nuốt lỗi hoặc dùng dữ liệu cũ.
async def directory_db_failure(request: Request, error: DirectoryDatabaseUnavailable):
    annotate_incident(status=503, code="DIRECTORY_DATABASE_UNAVAILABLE", reason=type(error.__cause__ or error).__name__)
    logger.error(
        "[PG-DIRECTORY 503] %s %s -> %s",
        request.method,
        request.url.path,
        _sanitize_log_text(error) or type(error).__name__,
    )
    return JSONResponse(
        {"detail": str(error) or "Không kết nối được cơ sở dữ liệu danh bạ Wazo."},
        status_code=503,
    )


# Giữ nội dung 500 mặc định, chỉ thêm mã đối chiếu khi middleware bắt được lỗi ngoài dự kiến.
async def unexpected_failure(request: Request, _error: Exception):
    return PlainTextResponse(
        "Internal Server Error", status_code=500,
        headers={"X-Request-ID": getattr(request.state, "request_id", "")},
    )


# Lắp ghép cấu hình/adapter; cho phép test thay HTTP/Redis mà không gọi hạ tầng thật.
def create_app(settings=None):
    app = FastAPI(title="SmartCall Backend", lifespan=lifespan)
    app.state.settings = settings or Settings()
    app.middleware("http")(protect_response)
    app.add_exception_handler(StarletteHTTPException, handle_http_failure)
    app.add_exception_handler(RequestValidationError, hide_mobile_payload_input)
    app.add_exception_handler(httpx.HTTPError, upstream_failure)
    app.add_exception_handler(RedisError, redis_failure)
    app.add_exception_handler(StorageConflictError, identity_conflict)
    app.add_exception_handler(StorageDatabaseUnavailable, storage_db_failure)
    app.add_exception_handler(DirectoryDatabaseUnavailable, directory_db_failure)
    app.add_exception_handler(Exception, unexpected_failure)
    app.get("/api/health")(health)
    app.include_router(sites_router)
    app.include_router(auth_router)
    app.include_router(admin_router)
    app.include_router(directory_router)
    app.include_router(app_directory_router)
    app.include_router(call_groups_router)
    app.include_router(avatar_router)
    app.include_router(releases_router)
    return app


app = create_app()


# Khởi chạy Uvicorn với host, port và reload đọc từ cấu hình Settings để dễ đổi khi triển khai server.
def run_server() -> None:
    import uvicorn

    # Dùng lại instance Settings đã gắn trên app.state để đồng nhất với backend/.env và biến môi trường.
    server_settings = app.state.settings
    uvicorn.run(
        "main:app",
        host=server_settings.host,
        port=server_settings.port,
        reload=server_settings.reload,
    )


if __name__ == "__main__":
    run_server()
