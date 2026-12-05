"""API Single ID của SmartCall. Chạy: uvicorn main:app --host 127.0.0.1 --port 8801."""
from contextlib import asynccontextmanager
import logging
import secrets
import ssl
import time
from typing import Literal
from urllib.parse import urlencode
from uuid import UUID
import httpx
from fastapi import APIRouter, FastAPI, Header, HTTPException, Query, Request
from fastapi.exception_handlers import http_exception_handler, request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, RedirectResponse
from pydantic import BaseModel, ConfigDict, Field, field_validator
from redis.exceptions import RedisError
from starlette.exceptions import HTTPException as StarletteHTTPException
from avatar import fetch_avatar
from call_groups import CallGroupInput, call_groups
from config import Settings, normalize_admin_email
from directory import (
    DIRECTORY_SEARCH_LIMIT, Directory, department_name, directory_page_offset, normalize,
    public_contact, search_contacts, search_page,
)
from oidc import OidcClient, fail, log_oidc_failure
from payload_crypto import EncryptedPayloadRequest, decode_mobile_payload
from postgres_store import StorageConflictError, StorageDatabaseUnavailable
from store import AdminManagementForbidden, Store
from wazo import WazoClient
from wazo_directory_db import DirectoryDatabaseUnavailable, WazoDirectoryDB

logger = logging.getLogger(__name__)
WEB_OIDC_COOKIE = "smartcall_oidc_state"
ADMIN_OIDC_COOKIE = "smartcall_admin_oidc_state"


class WazoSessionRequest(BaseModel):
    """Chỉ nhận mã client và khóa site tùy chọn; không nhận email/quyền/UUID tin tưởng từ trình duyệt."""
    client_id: str = Field(min_length=3, max_length=100, pattern=r"^[a-zA-Z0-9_-]+$")
    site: str = Field(default="", max_length=64)


class SiteChangeRequestBody(BaseModel):
    """Yêu cầu chuyển site của người dùng đã xác thực Single ID."""
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)
    to_site: str = Field(min_length=1, max_length=64)
    reason: str = Field(default="", max_length=500)


class AdminLoginRequest(BaseModel):
    """Thông tin đăng nhập cổng quản trị độc lập với phiên Single ID."""
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)
    username: str = Field(min_length=1, max_length=128)
    password: str = Field(min_length=1, max_length=256)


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
    """Email và vai trò cho thao tác cấp quyền quản trị SmartCall."""
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, hide_input_in_errors=True)
    email: str = Field(min_length=3, max_length=254)
    role: Literal["admin", "super_admin"] = "admin"


class AdminAccountStatusRequest(BaseModel):
    """Trạng thái quyền của một tài khoản Admin đã có trong PostgreSQL."""
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, hide_input_in_errors=True)
    email: str = Field(min_length=3, max_length=254)
    enabled: bool = Field(strict=True)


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
            return settings.default_site_config()
        fail("SITE_INVALID", "Cần chọn site hợp lệ.", 400)
    matched = settings.site_by_key(clean_key)
    if matched is None:
        fail("SITE_INVALID", "Site đã chọn không tồn tại trong cấu hình hệ thống.", 400)
    return matched


# Chỉ nhận callback đúng browser/state, hoàn tất OIDC rồi cấp cookie phiên Web kèm site đã chọn.
@auth_router.get("/callback")
async def callback(request: Request):
    settings = request.app.state.settings
    # Dùng mã đối chiếu do server sinh, tách khỏi code/state để có thể gửi mã này khi báo lỗi.
    request_id = secrets.token_hex(12)
    request.state.oidc_request_id = request_id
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
    # Chỉ giao dịch Admin do chính server tạo mới có thể cấp cookie quản trị qua callback dùng chung.
    if is_admin != (transaction.get("purpose") == "admin"):
        fail("STATE_INVALID", "Giao dịch Single ID không khớp với màn hình đăng nhập.", 400)
    if is_admin and not settings.admin_sso_enabled:
        fail("ADMIN_SSO_DISABLED", "Chưa bật Single ID cho trang quản trị.", 403)
    if request.query_params.get("error"):
        log_oidc_failure(request_id, "callback", "idp_denied")
        page = "/admin" if is_admin else "/callback"
        response = RedirectResponse(settings.public_origin + page + "?error=idp_denied", status_code=302)
        response.delete_cookie(cookie_name, path="/api/auth")
        return response
    code = request.query_params.get("code")
    if not code:
        log_oidc_failure(request_id, "callback", "code_missing")
        fail("CODE_MISSING", "IdP chưa trả authorization code.", 400)
    session, ttl = await request.app.state.oidc.finish(code, transaction, request_id=request_id)
    if is_admin:
        return await _finish_admin_sign_in(request, session, ttl, transaction.get("previous_admin_session"))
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
    return session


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


# Dùng chung _directory_contacts_response ở mục API App, ngay dưới GET /api/v1/users.
# Lọc nguồn mà user được đọc trước khi cắt trang cố định.
@directory_router.get("/contacts")
@app_directory_router.get("/user", name="app_users")
async def directory_contacts(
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
    return await _directory_contacts_response(
        request, source, term, department, presence, field, offset, limit, refresh, x_auth_token,
        web_search=request.url.path == "/api/directory/contacts",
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
# Proxy ảnh đại diện nội bộ theo idKnox (tách từ email) và size cho Web/App không qua Mixed Content.
@avatar_router.get("/api/avatar")
@avatar_router.get("/api/v1/avatar", name="app_avatar_v1")
async def read_avatar(
    request: Request,
    id: str = Query("", max_length=256),
    size: str = Query("sm", max_length=16),
):
    return await fetch_avatar(request.app.state.avatar_client, request.app.state.settings, id, size)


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


# Trả trạng thái phiên quản trị và CSRF token hiện hành.
@admin_router.get("/me")
async def admin_me(request: Request):
    session = await require_admin_session(request)
    return {
        "authenticated": True,
        "username": session["username"],
        "csrf_token": session["csrf_token"],
        "expires_at": session["expires_at"],
        **({"role": session["role"]} if session.get("identity") else {}),
    }


# Kiểm tra cookie phiên quản trị trong Redis và CSRF cho thao tác ghi.
async def require_admin_session(request: Request, csrf: bool = False):
    settings = request.app.state.settings
    store = request.app.state.store
    session_id = request.cookies.get("smartcall_admin_session")
    session = await store.get("admin_sessions", session_id)
    # Phiên tạo bằng mật khẩu cũ hết hiệu lực ở chế độ Single ID và ngược lại.
    if (
        not session
        or session.get("expires_at", 0) <= time.time()
        or bool(session.get("identity")) != settings.admin_sso_enabled
    ):
        if settings.admin_sso_enabled:
            fail("ADMIN_SINGLE_ID_REQUIRED", "Cần đăng nhập Single ID để vào trang quản trị.", 401)
        fail("ADMIN_SESSION_EXPIRED", "Phiên quản trị không tồn tại hoặc đã hết hạn. Vui lòng đăng nhập lại.", 401)
    if csrf:
        supplied_csrf = request.headers.get("x-csrf-token", "")
        expected_csrf = str(session.get("csrf_token") or "")
        if not expected_csrf or not secrets.compare_digest(supplied_csrf.encode("utf-8"), expected_csrf.encode("utf-8")):
            fail("CSRF_INVALID", "Yêu cầu không thuộc phiên quản trị hiện tại.", 403)
    if settings.admin_sso_enabled:
        # Kiểm tra quyền tại DB trên mỗi request để thu hồi có hiệu lực dù cookie còn hạn.
        admin = await store.get_active_admin(session["identity"])
        if not admin:
            await store.delete("admin_sessions", session_id)
            fail("ADMIN_ACCESS_DENIED", "Bạn không có quyền truy cập trang quản trị SmartCall.", 403)
        return {**session, "username": admin["email"], "role": admin["role"]}
    return session


# Chỉ phiên Single ID có quyền super_admin hiện hành mới được quản lý quyền của Admin.
async def require_super_admin(request: Request, *, csrf: bool = False):
    session = await require_admin_session(request, csrf=csrf)
    if session.get("role") != "super_admin":
        fail("SUPER_ADMIN_REQUIRED", "Chỉ super admin được quản lý quyền quản trị.", 403)
    return session


# Kiểm tra email theo đúng các domain đang dùng khi đăng nhập Single ID.
def _admin_account_email(request: Request, email: str) -> str:
    try:
        return normalize_admin_email(email, request.app.state.settings.allowed_email_domains)
    except ValueError as error:
        fail("ADMIN_ACCOUNT_EMAIL_INVALID", str(error), 422)


# Liệt kê quyền Admin của Single ID hiện tại cho tab Quản lý Admin.
@admin_router.get("/accounts")
async def admin_accounts(request: Request):
    await require_super_admin(request)
    items = await request.app.state.store.list_admin_accounts(request.app.state.settings.idp_issuer)
    return {"items": items}


# Thêm email mới vào danh sách quyền để người đó liên kết bằng phiên Single ID của chính họ.
@admin_router.post("/accounts", status_code=201)
async def admin_create_account(body: AdminAccountRequest, request: Request):
    session = await require_super_admin(request, csrf=True)
    email = _admin_account_email(request, body.email)
    try:
        account = await request.app.state.store.create_admin_account(session["identity"], email, body.role)
    except AdminManagementForbidden:
        fail("SUPER_ADMIN_REQUIRED", "Quyền super admin đã thay đổi. Vui lòng tải lại trang.", 403)
    if account is None:
        fail("ADMIN_ACCOUNT_EXISTS", "Email này đã có trong danh sách quản trị.", 409)
    return account


# Thu hồi hoặc cấp lại quyền mà vẫn giữ danh tính Single ID đã liên kết của tài khoản đích.
@admin_router.patch("/accounts/status")
async def admin_set_account_status(body: AdminAccountStatusRequest, request: Request):
    session = await require_super_admin(request, csrf=True)
    email = _admin_account_email(request, body.email)
    # Không cho tự thu hồi phiên đang dùng để luôn còn quản trị viên có thể cấp lại quyền.
    if email == session["username"] and not body.enabled:
        fail("ADMIN_ACCOUNT_SELF_REVOKE", "Không thể thu hồi quyền của chính mình.", 409)
    try:
        account = await request.app.state.store.set_admin_enabled(session["identity"], email, body.enabled)
    except AdminManagementForbidden:
        fail("SUPER_ADMIN_REQUIRED", "Quyền super admin đã thay đổi. Vui lòng tải lại trang.", 403)
    if account is None:
        fail("ADMIN_ACCOUNT_NOT_FOUND", "Không tìm thấy quyền quản trị của email này.", 404)
    return account


# Khởi tạo Single ID cho Admin. Callback dùng cùng URL đã đăng ký với IdP của Web.
@admin_router.get("/sso/login")
async def admin_sso_login(request: Request):
    if not request.app.state.settings.admin_sso_enabled:
        fail("ADMIN_SSO_DISABLED", "Chưa bật Single ID cho trang quản trị.", 403)
    # Cookie phiên chỉ gửi đến /api/admin nên nhớ phiên trước ở đây để thu hồi sau callback.
    return await _begin_sign_in(request, ADMIN_OIDC_COOKIE, {
        "purpose": "admin",
        "previous_admin_session": request.cookies.get("smartcall_admin_session"),
    })


# Cấp cookie quản trị sau khi IdP và danh sách quyền PostgreSQL xác nhận đúng người dùng.
async def _finish_admin_sign_in(request: Request, session: dict, ttl: int, previous_admin_session: str | None):
    store = request.app.state.store
    identity = session["identity"]
    admin = await store.get_active_admin(identity)
    if not admin and session.get("email_verified") is True:
        admin = await store.bind_admin_by_verified_email(identity, session["profile"]["email"])
    if not admin:
        fail("ADMIN_ACCESS_DENIED", "Bạn không có quyền truy cập trang quản trị SmartCall.", 403)
    settings = request.app.state.settings
    session_id = secrets.token_urlsafe(48)
    await store.put("admin_sessions", session_id, {
        "identity": identity,
        "csrf_token": session["csrf_token"],
        "expires_at": session["expires_at"],
    }, ttl)
    await store.delete("admin_sessions", previous_admin_session)
    response = RedirectResponse(settings.public_origin + "/admin", status_code=302)
    response.delete_cookie(ADMIN_OIDC_COOKIE, path="/api/auth")
    response.set_cookie(
        "smartcall_admin_session", session_id, httponly=True, secure=settings.secure_cookie,
        samesite="lax", max_age=ttl, path="/api/admin",
    )
    return response


# Đăng nhập tài khoản quản trị cổng /admin bằng cấu hình riêng, độc lập phiên Single ID.
@admin_router.post("/login")
async def admin_login(body: AdminLoginRequest, request: Request):
    settings = request.app.state.settings
    if settings.admin_sso_enabled:
        fail("ADMIN_SINGLE_ID_REQUIRED", "Cần đăng nhập Single ID để vào trang quản trị.", 401)
    configured_user = str(settings.admin_login_username or "").strip()
    configured_pass = str(settings.admin_login_password or "")
    if not configured_user or not configured_pass:
        fail("ADMIN_NOT_CONFIGURED", "Tài khoản quản trị chưa được cấu hình trên backend.", 503)
    user_ok = secrets.compare_digest(body.username.strip().encode("utf-8"), configured_user.encode("utf-8"))
    pass_ok = secrets.compare_digest(body.password.encode("utf-8"), configured_pass.encode("utf-8"))
    if not (user_ok and pass_ok):
        fail("ADMIN_AUTH_INVALID", "Tên đăng nhập hoặc mật khẩu quản trị không đúng.", 401)
    ttl = max(1, int(settings.session_ttl))
    csrf_token = secrets.token_urlsafe(32)
    expires_at = int(time.time()) + ttl
    session_id = secrets.token_urlsafe(48)
    admin_session = {
        "username": configured_user,
        "csrf_token": csrf_token,
        "expires_at": expires_at,
    }
    await request.app.state.store.put("admin_sessions", session_id, admin_session, ttl)
    old_session_id = request.cookies.get("smartcall_admin_session")
    if old_session_id:
        await request.app.state.store.delete("admin_sessions", old_session_id)
    response = JSONResponse({
        "authenticated": True,
        "username": configured_user,
        "csrf_token": csrf_token,
        "expires_at": expires_at,
    })
    response.set_cookie(
        "smartcall_admin_session",
        session_id,
        httponly=True,
        secure=settings.secure_cookie,
        samesite="lax",
        max_age=ttl,
        path="/api/admin",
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


# Web Admin — yêu cầu cấp tài khoản và chuyển site


# Liệt kê danh sách yêu cầu phê duyệt đăng nhập Single ID theo tất cả site hoặc lọc theo site.
@admin_router.get("/approvals")
async def admin_list_approvals(request: Request, site: str = Query("", max_length=64)):
    await require_admin_session(request)
    settings = request.app.state.settings
    if site.strip():
        target_site = _resolve_requested_site(settings, site, allow_empty_default=False)
        raw_items = await request.app.state.store.list_registration_approvals(target_site.tenant_uuid)
    else:
        tenants = list(dict.fromkeys(item.tenant_uuid for item in settings.get_sites() if item.tenant_uuid))
        raw_items = await request.app.state.store.list_registration_approvals(tenants) if tenants else []
    return {"items": [_enrich_approval_item(settings, item) for item in raw_items]}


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
    deleted = await request.app.state.store.delete_registration_approval(target_site.tenant_uuid, body.email)
    if not deleted:
        fail("APPROVAL_REQUEST_NOT_FOUND", "Không tìm thấy yêu cầu phê duyệt cho email này.", 404)
    return {"deleted": True, "email": body.email}


# Liệt kê danh sách yêu cầu chuyển site (hỗ trợ lọc một hoặc nhiều trạng thái cách nhau bởi dấu phẩy) kèm nhãn site.
@admin_router.get("/site-changes")
async def admin_list_site_changes(request: Request, status: str = Query("", max_length=64)):
    await require_admin_session(request)
    settings = request.app.state.settings
    allowed_statuses = {"pending", "migration_partial", "approved", "rejected"}
    requested_statuses = [part.strip().lower() for part in status.split(",") if part.strip()]
    if any(item not in allowed_statuses for item in requested_statuses):
        fail("SITE_CHANGE_STATUS_INVALID", "Trạng thái lọc yêu cầu chuyển site không hợp lệ.", 400)
    items = await request.app.state.store.list_site_change_requests(
        status=",".join(requested_statuses) if requested_statuses else None,
    )
    return {"items": [_enrich_site_change_item(settings, item) for item in items]}


# Phê duyệt và thực thi chuyển tài khoản Wazo sang site đích (hoặc thử lại khi migration_partial).
@admin_router.post("/site-changes/{request_id}/approve")
async def admin_approve_site_change(request_id: str, request: Request):
    session = await require_admin_session(request, csrf=True)
    settings = request.app.state.settings
    clean_id = request_id.strip()
    if not clean_id:
        fail("SITE_CHANGE_NOT_FOUND", "Không tìm thấy yêu cầu chuyển site.", 404)
    updated = await request.app.state.wazo.execute_site_change(clean_id, session["username"])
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
    if field:
        clean_term = term.strip()
        matchable = (
            field == "department" and department.strip()
            or field == "extension" and len(clean_term) in (4, 5) and clean_term.isascii() and clean_term.isdecimal()
            or field in ("name", "employee_id", "email") and len(clean_term) >= 2
        )
        if not matchable:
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


# API App (Android)


# Đăng nhập lấy token, đọc danh bạ, tìm kiếm và Yêu thích.
# GET /api/v1/avatar dùng chung với Web, xem read_avatar ở mục Danh bạ, ảnh đại diện và nhóm gọi.


# payload_crypto.py giải mã dữ liệu. WazoClient.authenticate_mobile_user ở wazo.py xử lý tài khoản theo site.
# Xác minh payload Android trước khi tra package, lấy quyền dùng một lần và cấp phiên.
@app_directory_router.post("/v1/auth", name="app_auth_v1")
async def authenticate_app(body: EncryptedPayloadRequest, request: Request):
    settings = request.app.state.settings
    profile, nonce_hash, replay_ttl = decode_mobile_payload(body.payload, settings)
    # Không ánh xạ package V1 vào cấu hình một tenant dự phòng chỉ vì trùng site key.
    if not settings.sites_json.strip():
        fail("APP_AUTH_UNAVAILABLE", "Chưa cấu hình site Android.", 503)
    store = request.app.state.store
    site_key = await store.site_for_package(profile.package_name)
    site = settings.site_by_key(site_key)
    if site is None:
        fail("APP_PACKAGE_FORBIDDEN", "Package chưa được cấp quyền vào site SmartCall.", 403)
    if not await store.consume_mobile_nonce(nonce_hash, replay_ttl):
        fail("APP_PAYLOAD_REPLAYED", "Payload đã được sử dụng. Vui lòng đăng nhập lại.", 409)
    return await request.app.state.wazo.authenticate_mobile_user(
        profile, site, request.app.state.directory.invalidate_tenant,
    )


# Giữ mã lỗi chuẩn của FastAPI ở các route khác, tránh phản hồi lại payload hoặc trường body sai.
async def hide_mobile_payload_input(request: Request, error: RequestValidationError):
    if request.url.path == "/api/v1/auth":
        return JSONResponse(
            {"detail": {"code": "APP_PAYLOAD_INVALID", "message": "Body cần có đúng một trường payload hợp lệ."}},
            status_code=422,
        )
    return await request_validation_exception_handler(request, error)


# Bộ lọc chung nằm ngay dưới route. Directory.app_contacts trong directory.py đọc PostgreSQL mới.
# Đọc danh bạ Android trực tiếp theo site của token, giữ bộ lọc và định dạng hiện tại.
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
    result = await _directory_contacts_response(
        request, source, term, department, presence, field, offset, limit, refresh, x_auth_token,
        fresh_postgres=True,
    )
    data = result.pop("items")
    return {"status": "ok", "count": len(data), "data": data, **result}


# Dùng chung bộ lọc và định dạng danh bạ sau khi chọn cách nạp riêng cho từng API.
async def _directory_contacts_response(
    request, source, term, department, presence, field, offset, limit, refresh, x_auth_token,
    *, fresh_postgres=False, web_search=False,
):
    directory = request.app.state.directory
    owner, token, key, site = await directory.actor_with_site(x_auth_token)
    source_id = str(source) if source else None
    # Tìm kiếm mới phải có phạm vi. Máy lẻ chỉ khớp toàn bộ 4 hoặc 5 chữ số.
    if field:
        term = term.strip()
        matchable = (
            field == "department" and department.strip()
            or field == "extension" and len(term) in (4, 5) and term.isascii() and term.isdecimal()
            or field in ("name", "employee_id", "email") and len(term) >= 2
        )
        if not matchable:
            # Yêu cầu tìm quá ngắn vẫn phải qua quyền nguồn, nhưng không cần tải snapshot.
            if fresh_postgres:
                await directory.authorize_postgres_source(source_id, token, key, site=site)
            else:
                await directory.authorize_source(source_id, token, key, site=site)
            return {"items": [], "limited": False}
    sql_total = None
    if fresh_postgres:
        snapshot = await directory.app_contacts(source_id, token, key, site=site)
        refresh_state = "updated"
    elif web_search and (field or (not presence and (term.strip() or department.strip()))):
        snapshot, refresh_state, sql_total = await directory.web_contacts(
            source_id, token, key, site=site, owner=owner, term=term, department=department,
            field=field, offset=offset, limit=limit, refresh=refresh,
        )
    else:
        snapshot, refresh_state = await directory.contacts(
            source_id, token, key, refresh, use_dird=bool(presence and not field), site=site,
        )
    if sql_total is not None:
        result = {"items": [public_contact(row) for row in snapshot.rows]}
        if field:
            result["limited"] = field != "department" and sql_total > DIRECTORY_SEARCH_LIMIT
        else:
            result.update(total=sql_total, offset=directory_page_offset(sql_total, offset, limit))
    elif field:
        result = search_contacts(
            snapshot.rows, field, term, department, owner,
            allowed_email_domains=request.app.state.settings.allowed_email_domains,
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
    avatar_verify = verify if settings.avatar_tls_verify else False
    async with httpx.AsyncClient(trust_env=False, verify=verify, timeout=15, follow_redirects=False) as client:
        async with httpx.AsyncClient(trust_env=False, verify=avatar_verify, timeout=8, follow_redirects=False) as avatar_client:
            app.state.store = Store(settings)
            app.state.oidc = OidcClient(settings, client)
            app.state.wazo = WazoClient(settings, client, app.state.store)
            app.state.directory_db = WazoDirectoryDB(settings)
            app.state.directory = Directory(app.state.wazo, app.state.directory_db)
            app.state.avatar_client = avatar_client
            try:
                # Khởi tạo pool PostgreSQL SmartCall khi lên; ứng dụng vẫn chạy dù DB tạm gián đoạn.
                await app.state.store.start()
                # Chỉ mở pool PostgreSQL khi có ít nhất một site dùng nguồn danh bạ SQL; ứng dụng vẫn lên dù DB tạm ngưng.
                if settings.has_postgres_directory_site():
                    await app.state.directory_db.start()
                elif settings.directory_source == "postgres":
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
        return JSONResponse({"detail": {"code": "ORIGIN_INVALID", "message": "Origin không hợp lệ."}}, status_code=403)
    response = await call_next(request)
    is_cached_avatar = (
        request.method == "GET"
        and request.url.path in ("/api/avatar", "/api/v1/avatar")
        and response.status_code in (200, 404)
        and "cache-control" in response.headers
    )
    if is_cached_avatar:
        response.headers.setdefault("Referrer-Policy", "no-referrer")
    else:
        response.headers.update({"Cache-Control": "no-store", "Pragma": "no-cache", "Referrer-Policy": "no-referrer"})
    request_id = getattr(request.state, "oidc_request_id", None)
    if request_id:
        response.headers["X-Request-ID"] = request_id
    return response


# Giữ hợp đồng HTTP của API và đưa lỗi điều hướng HTML về màn đăng nhập.
async def handle_http_failure(request: Request, error: StarletteHTTPException):
    detail = error.detail
    code = detail.get("code") if isinstance(detail, dict) else None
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
        "request_id": getattr(request.state, "oidc_request_id", ""),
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
    return JSONResponse(
        {"detail": str(error) or "Không kết nối được cơ sở dữ liệu danh bạ Wazo."},
        status_code=503,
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
    app.get("/api/health")(health)
    app.include_router(sites_router)
    app.include_router(auth_router)
    app.include_router(admin_router)
    app.include_router(directory_router)
    app.include_router(app_directory_router)
    app.include_router(call_groups_router)
    app.include_router(avatar_router)
    return app


app = create_app()
if __name__ == "__main__":
    import uvicorn
    uvicorn.run("main:app", host="127.0.0.1", port=8801, reload=True)
