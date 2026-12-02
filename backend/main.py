"""API Single ID của SmartCall. Chạy: uvicorn main:app --host 127.0.0.1 --port 8801."""
from contextlib import asynccontextmanager
import logging
import secrets
import ssl
import time
from uuid import UUID
import httpx
from fastapi import APIRouter, FastAPI, Header, HTTPException, Query, Request
from fastapi.responses import JSONResponse, RedirectResponse
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator
from redis.exceptions import RedisError
from avatar import fetch_avatar
from call_groups import CallGroupInput, call_groups
from config import Settings
from directory import Directory, department_name, normalize, search_contacts, search_page
from oidc import OidcClient, fail, log_oidc_failure
from postgres_store import StorageConflictError, StorageDatabaseUnavailable
from store import Store
from wazo import WazoClient
from wazo_directory_db import DirectoryDatabaseUnavailable, WazoDirectoryDB

logger = logging.getLogger(__name__)


class WazoWrapperQuery(BaseModel):
    """Chỉ nhận các tham số phân trang của thao tác đọc context."""
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)
    limit: int = Field(default=30, ge=1, le=50, strict=True)
    offset: int = Field(default=0, ge=0, le=10000, strict=True)


class WazoWrapperCommand(BaseModel):
    """Mô tả yêu cầu gửi tới wrapper; backend tự kiểm tra đường dẫn và gắn token quản trị."""
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)
    method: str = Field(min_length=1, max_length=12)
    path: str = Field(min_length=1, max_length=320)
    query: dict[str, str | int | float | bool] = Field(default_factory=dict)
    body: dict | list | None = None


class CheckRegisterEmailRequest(BaseModel):
    """Email cần kiểm tra tồn tại trên tổng đài Wazo cho Web và Android."""
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)
    email: str = Field(min_length=3, max_length=256)
    password: str | None = Field(default=None, min_length=1, max_length=128)
    client_id: str = Field(default="smartcall-app", min_length=3, max_length=100, pattern=r"^[a-zA-Z0-9_-]+$")


class RegisterUserRequest(BaseModel):
    """Thông tin tạo tài khoản mới hoặc lấy phiên tài khoản Wazo đã tồn tại theo email cho Web và Android."""
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)
    firstname: str = Field(default="", max_length=128)
    lastname: str = Field(default="", max_length=128)
    username: str | None = Field(default=None, min_length=1, max_length=256)
    email: str = Field(min_length=3, max_length=256)
    department: str = Field(default="", max_length=256)
    password: str | None = Field(default=None, min_length=1, max_length=128)
    client_id: str = Field(default="smartcall-app", min_length=3, max_length=100, pattern=r"^[a-zA-Z0-9_-]+$")


class WazoSessionRequest(BaseModel):
    """Chỉ nhận mã client; không nhận email/quyền/UUID tin tưởng từ trình duyệt."""
    client_id: str = Field(min_length=3, max_length=100, pattern=r"^[a-zA-Z0-9_-]+$")


class AdminLoginRequest(BaseModel):
    """Thông tin đăng nhập cổng quản trị độc lập với phiên Single ID."""
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)
    username: str = Field(min_length=1, max_length=128)
    password: str = Field(min_length=1, max_length=256)


class AdminApprovalEmailRequest(BaseModel):
    """Email nhân viên cho thao tác phê duyệt hoặc từ chối tài khoản SSO."""
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)
    email: str = Field(min_length=3, max_length=256)

    @field_validator("email")
    @classmethod
    def clean_email(cls, value):
        cleaned = str(value or "").strip().casefold()
        if not cleaned or "@" not in cleaned or any(ch.isspace() or ord(ch) < 32 for ch in cleaned):
            raise ValueError("Email không hợp lệ.")
        return cleaned


wrapper_register_router = APIRouter(tags=["wrapper_register"])
auth_router = APIRouter(prefix="/api/auth", tags=["auth"])
admin_router = APIRouter(prefix="/api/admin", tags=["admin"])
directory_router = APIRouter(prefix="/api/directory", tags=["directory"])
app_directory_router = APIRouter(prefix="/api", tags=["app_directory"])
call_groups_router = APIRouter(prefix="/api/call-groups", tags=["call_groups"])
avatar_router = APIRouter(tags=["avatar"])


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
                # Chỉ mở pool PostgreSQL khi bật nguồn danh bạ SQL; ứng dụng vẫn lên dù DB tạm ngưng.
                if settings.directory_source == "postgres":
                    if settings.wazo_directory_source_uuid:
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
    origin = request.headers.get("origin")
    # Client native (Android/Postman) xác thực bằng key hoặc X-Auth-Token nên không gửi Origin;
    # trình duyệt gửi Origin khác public_origin vẫn phải bị từ chối để ngăn CSRF.
    native_client_route = (
        (
            request.method == "POST"
            and request.url.path in (
                "/api/wrapper",
                "/api/register",
                "/api/register/check-email",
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
        and request.url.path == "/api/avatar"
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


# Không phản chiếu URL/token upstream trong lỗi gửi về trình duyệt.
async def upstream_failure(request: Request, error: httpx.HTTPError):
    return JSONResponse(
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
    return JSONResponse(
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


# Kiểm tra hạn phiên server mỗi request, kể cả profile đã được cache.
async def require_session(request: Request, csrf: bool = False):
    session = await request.app.state.store.get("sessions", request.cookies.get("smartcall_session"))
    # Từ chối ngay khi thiếu phiên hoặc đã quá hạn, tránh kéo dài hiệu lực cookie cũ.
    if not session or session["expires_at"] <= time.time():
        fail("SESSION_EXPIRED", "Phiên Single ID không tồn tại hoặc đã hết hạn. Vui lòng đăng nhập lại.", 401)
    # Các thao tác ghi bằng cookie phiên bắt buộc đối chiếu CSRF token để chặn giả mạo từ tab khác.
    if csrf and not secrets.compare_digest(request.headers.get("x-csrf-token", ""), session["csrf_token"]):
        fail("CSRF_INVALID", "Yêu cầu không thuộc phiên hiện tại.", 403)
    return session


# Kiểm tra cookie phiên quản trị trong Redis và CSRF cho thao tác ghi.
async def require_admin_session(request: Request, csrf: bool = False):
    session = await request.app.state.store.get("admin_sessions", request.cookies.get("smartcall_admin_session"))
    if not session or session.get("expires_at", 0) <= time.time():
        fail("ADMIN_SESSION_EXPIRED", "Phiên quản trị không tồn tại hoặc đã hết hạn. Vui lòng đăng nhập lại.", 401)
    if csrf:
        supplied_csrf = request.headers.get("x-csrf-token", "")
        expected_csrf = str(session.get("csrf_token") or "")
        if not expected_csrf or not secrets.compare_digest(supplied_csrf.encode("utf-8"), expected_csrf.encode("utf-8")):
            fail("CSRF_INVALID", "Yêu cầu không thuộc phiên quản trị hiện tại.", 403)
    return session


# Xác thực key trước khi thực hiện bất kỳ request quản trị nào sang Wazo.
def require_wrapper_key(request: Request, supplied_key: str):
    configured_key = request.app.state.settings.wazo_wrapper_test_key
    # Chặn toàn bộ endpoint wrapper/register khi key chưa bật để tránh lộ bề mặt quản trị.
    if not configured_key:
        fail("WRAPPER_DISABLED", "API wrapper thử nghiệm chưa được bật.", 404)
    # So sánh theo byte để từ chối an toàn cả khi client gửi ký tự ngoài ASCII.
    if not secrets.compare_digest(supplied_key.encode(), configured_key.encode()):
        fail("WRAPPER_KEY_INVALID", "Key thử nghiệm không hợp lệ.", 401)


# Kiểm tra tiến trình; không tiết lộ cấu hình/credential.
async def health():
    return {"status": "ok"}


# Proxy ảnh đại diện nội bộ theo idKnox (tách từ email) và size cho Web/App không qua Mixed Content.
@avatar_router.get("/api/avatar")
async def read_avatar(
    request: Request,
    id: str = Query("", max_length=256),
    size: str = Query("sm", max_length=16),
):
    return await fetch_avatar(request.app.state.avatar_client, request.app.state.settings, id, size)


# Tương thích với phép thử đọc context qua GET.
@wrapper_register_router.get("/api/wrapper/contexts")
async def wrapper_contexts(
    request: Request,
    x_smartcall_test_key: str = Header("", max_length=256),
    limit: int = Query(30, ge=1, le=50),
    offset: int = Query(0, ge=0, le=10000),
):
    require_wrapper_key(request, x_smartcall_test_key)
    return await request.app.state.wazo.list_wrapper_contexts(limit, offset)


# Điều phối lệnh đã kiểm tra. Backend tự chọn token admin, tenant, host và URL gọi Wazo.
@wrapper_register_router.post("/api/wrapper")
async def wrapper_command(
    command: WazoWrapperCommand,
    request: Request,
    x_smartcall_test_key: str = Header("", max_length=256),
):
    require_wrapper_key(request, x_smartcall_test_key)
    method = command.method.strip().upper()
    if (method, command.path) == ("GET", "/api/confd/1.1/contexts"):
        if command.body is not None:
            fail("WRAPPER_INVALID_BODY", "Yêu cầu GET không nhận body JSON.", 422)
        try:
            page_query = WazoWrapperQuery.model_validate(command.query)
        except ValidationError as error:
            raise HTTPException(422, detail=error.errors()) from None
        return await request.app.state.wazo.list_wrapper_contexts(page_query.limit, page_query.offset)
    status_code, payload = await request.app.state.wazo.execute_wrapper(
        method, command.path, command.query, command.body,
    )
    return JSONResponse(payload, status_code=status_code)


# Kiểm tra email đã tồn tại trên Wazo chưa (hỗ trợ cả GET query và POST JSON cho App/Web/Postman).
@wrapper_register_router.get("/api/register/check-email")
async def check_register_email_query(
    request: Request,
    email: str = Query(..., min_length=3, max_length=256),
    client_id: str = Query("smartcall-app", min_length=3, max_length=100, pattern=r"^[a-zA-Z0-9_-]+$"),
    x_smartcall_test_key: str = Header("", max_length=256),
):
    require_wrapper_key(request, x_smartcall_test_key)
    return await request.app.state.wazo.check_register_email(email, client_id=client_id)


# Biến thể POST JSON của check-email để không đưa địa chỉ email lên query URL log.
@wrapper_register_router.post("/api/register/check-email")
async def check_register_email_body(
    body: CheckRegisterEmailRequest,
    request: Request,
    x_smartcall_test_key: str = Header("", max_length=256),
):
    require_wrapper_key(request, x_smartcall_test_key)
    return await request.app.state.wazo.check_register_email(
        body.email, password=body.password, client_id=body.client_id,
    )


# Tìm theo email hoặc tạo tài khoản mới cho Web/Android bằng quyền quản trị rồi trả thông tin và token khi đăng nhập được.
@wrapper_register_router.post("/api/register")
async def register_account(
    body: RegisterUserRequest,
    request: Request,
    x_smartcall_test_key: str = Header("", max_length=256),
):
    require_wrapper_key(request, x_smartcall_test_key)
    return await request.app.state.wazo.register_user(body)


# Chuyển cửa sổ tới authorization endpoint, gắn cookie giao dịch riêng cho browser.
@auth_router.get("/login")
async def login(request: Request):
    settings = request.app.state.settings
    state, transaction, location = await request.app.state.oidc.begin()
    await request.app.state.store.put("transactions", state, transaction, 300)
    response = RedirectResponse(location, status_code=302)
    response.set_cookie(
        "smartcall_oidc_state",
        state,
        httponly=True,
        secure=settings.secure_cookie,
        samesite="lax",
        max_age=300,
        path="/api/auth",
    )
    return response


# Chỉ nhận callback đúng browser/state, hoàn tất OIDC rồi cấp cookie phiên Web.
@auth_router.get("/callback")
async def callback(request: Request):
    settings = request.app.state.settings
    # Dùng mã đối chiếu do server sinh, tách khỏi code/state để có thể gửi mã này khi báo lỗi.
    request_id = secrets.token_hex(12)
    request.state.oidc_request_id = request_id
    state = request.query_params.get("state", "")
    cookie_state = request.cookies.get("smartcall_oidc_state", "")
    # Ràng buộc state query với cookie HttpOnly của đúng trình duyệt bắt đầu đăng nhập để chặn login CSRF.
    if not state or not cookie_state or not secrets.compare_digest(state.encode(), cookie_state.encode()):
        log_oidc_failure(request_id, "callback", "state_invalid")
        fail("STATE_INVALID", "Callback không thuộc trình duyệt bắt đầu đăng nhập.", 400)
    transaction = await request.app.state.store.get("transactions", state, consume=True)
    # Mỗi transaction OIDC chỉ dùng một lần; bỏ qua kiểm tra này sẽ cho phép replay callback.
    if not transaction:
        log_oidc_failure(request_id, "callback", "state_expired")
        fail("STATE_EXPIRED", "Giao dịch đăng nhập hết hạn hoặc đã sử dụng.", 400)
    if request.query_params.get("error"):
        log_oidc_failure(request_id, "callback", "idp_denied")
        response = RedirectResponse(settings.public_origin + "/callback?error=idp_denied", status_code=302)
        response.delete_cookie("smartcall_oidc_state", path="/api/auth")
        return response
    code = request.query_params.get("code")
    if not code:
        log_oidc_failure(request_id, "callback", "code_missing")
        fail("CODE_MISSING", "IdP chưa trả authorization code.", 400)
    session, ttl = await request.app.state.oidc.finish(code, transaction, request_id=request_id)
    session_id = secrets.token_urlsafe(48)
    await request.app.state.store.put("sessions", session_id, session, ttl)
    # Xoay phiên ứng dụng khi đổi tài khoản; không dùng session_state của IdP làm cookie.
    await request.app.state.store.delete("sessions", request.cookies.get("smartcall_session"))
    response = RedirectResponse(settings.public_origin + "/callback", status_code=302)
    response.delete_cookie("smartcall_oidc_state", path="/api/auth")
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


# Chỉ trả profile và CSRF token; không trả access/refresh/ID token của IdP.
@auth_router.get("/user_info")
async def user_info(request: Request):
    settings = request.app.state.settings
    session = await require_session(request)
    mapping = None
    if settings.wazo_tenant_uuid:
        mapping = await request.app.state.store.mapping(session["identity"], settings.wazo_tenant_uuid)
    return {
        "profile": session["profile"],
        "csrf_token": session["csrf_token"],
        "wazo_user_uuid": mapping["user_uuid"] if mapping else None,
        "expires_at": session["expires_at"],
    }


# Tìm/tạo tài khoản và trả token người dùng Wazo sau xác thực cookie + CSRF.
@auth_router.post("/wazo-session")
async def wazo_session(body: WazoSessionRequest, request: Request):
    settings = request.app.state.settings
    session = await require_session(request, csrf=True)
    result = await request.app.state.wazo.provision(session, body.client_id)
    # Cấp phát có thể mất thời gian; phiên bị logout/hết hạn không được nhận token mới.
    try:
        current_session = await require_session(request, csrf=True)
        if current_session["identity"] != session["identity"]:
            fail("SESSION_CHANGED", "Phiên đã thay đổi trong lúc cấp tài khoản.", 401)
        if current_session["expires_at"] <= time.time():
            fail("SESSION_EXPIRED", "Phiên Single ID đã hết hạn. Vui lòng đăng nhập lại.", 401)
        employee_id = str(session["profile"].get("employee_id") or "").strip()
        if employee_id:
            await request.app.state.store.remember_employee_id(settings.wazo_tenant_uuid, result["user_uuid"], employee_id)
    except Exception:
        try:
            await request.app.state.wazo.revoke_session(result, body.client_id)
        except Exception as error:
            # Không giao credential ra ngoài; token vẫn có thời hạn phía Wazo nếu thu hồi thất bại.
            logger.warning("Không thu hồi được phiên Wazo sau khi phiên backend thay đổi (%s).", type(error).__name__)
        raise
    return result


# CSRF xác nhận logout; handoff chỉ chứa ticket, không trả ID token trong JSON.
@auth_router.post("/idp-logout")
async def prepare_idp_logout(request: Request):
    settings = request.app.state.settings
    session = await require_session(request, csrf=True)
    location = await request.app.state.oidc.logout_location(session)
    ticket = secrets.token_urlsafe(48)
    await request.app.state.store.put("logout", ticket, {"location": location}, 60)
    await request.app.state.store.delete("sessions", request.cookies.get("smartcall_session"))
    response = JSONResponse({"redirect_url": "/api/auth/idp-logout/continue"})
    response.delete_cookie("smartcall_session", path="/api/auth")
    response.set_cookie(
        "smartcall_logout",
        ticket,
        httponly=True,
        secure=settings.secure_cookie,
        samesite="lax",
        max_age=60,
        path="/api/auth/idp-logout",
    )
    return response


# Điều hướng cửa sổ tới IdP qua handoff GETDEL; không logout IdP bằng fetch.
@auth_router.get("/idp-logout/continue")
async def continue_idp_logout(request: Request):
    handoff = await request.app.state.store.get("logout", request.cookies.get("smartcall_logout"), consume=True)
    if not handoff:
        fail("IDP_LOGOUT_EXPIRED", "Yêu cầu logout hết hạn hoặc đã sử dụng. Vui lòng thử lại.", 400)
    response = RedirectResponse(handoff["location"], status_code=302)
    response.delete_cookie("smartcall_logout", path="/api/auth/idp-logout")
    return response


# Hủy phiên SmartCall backend; SDK frontend phụ trách thu hồi phiên Wazo của nó.
@auth_router.post("/logout")
async def logout(request: Request):
    await require_session(request, csrf=True)
    await request.app.state.store.delete("sessions", request.cookies.get("smartcall_session"))
    response = JSONResponse({"status": "logged_out"})
    response.delete_cookie("smartcall_session", path="/api/auth")
    return response


# Đăng nhập tài khoản quản trị cổng /admin bằng cấu hình riêng, độc lập phiên Single ID.
@admin_router.post("/login")
async def admin_login(body: AdminLoginRequest, request: Request):
    settings = request.app.state.settings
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


# Trả trạng thái phiên quản trị và CSRF token hiện hành.
@admin_router.get("/me")
async def admin_me(request: Request):
    session = await require_admin_session(request)
    return {
        "authenticated": True,
        "username": session["username"],
        "csrf_token": session["csrf_token"],
        "expires_at": session["expires_at"],
    }


# Đăng xuất phiên quản trị và xóa cookie phạm vi /api/admin.
@admin_router.post("/logout")
async def admin_logout(request: Request):
    await require_admin_session(request, csrf=True)
    await request.app.state.store.delete("admin_sessions", request.cookies.get("smartcall_admin_session"))
    response = JSONResponse({"status": "logged_out"})
    response.delete_cookie("smartcall_admin_session", path="/api/admin")
    return response


# Liệt kê danh sách yêu cầu phê duyệt đăng nhập Single ID thuộc tenant hiện tại.
@admin_router.get("/approvals")
async def admin_list_approvals(request: Request):
    await require_admin_session(request)
    settings = request.app.state.settings
    items = await request.app.state.store.list_registration_approvals(settings.wazo_tenant_uuid)
    return {"items": items}


# Phê duyệt yêu cầu theo email để lần đăng nhập Single ID tiếp theo được cấp phát tài khoản Wazo.
@admin_router.post("/approvals/approve")
async def admin_approve_registration(body: AdminApprovalEmailRequest, request: Request):
    session = await require_admin_session(request, csrf=True)
    settings = request.app.state.settings
    updated = await request.app.state.store.set_registration_approved(
        settings.wazo_tenant_uuid, body.email, session["username"], approved=True,
    )
    if not updated:
        fail("APPROVAL_REQUEST_NOT_FOUND", "Không tìm thấy yêu cầu phê duyệt cho email này.", 404)
    return {"item": updated}


# Từ chối/xóa yêu cầu phê duyệt theo email khỏi bảng SQLite.
@admin_router.post("/approvals/reject")
async def admin_reject_registration(body: AdminApprovalEmailRequest, request: Request):
    await require_admin_session(request, csrf=True)
    settings = request.app.state.settings
    deleted = await request.app.state.store.delete_registration_approval(settings.wazo_tenant_uuid, body.email)
    if not deleted:
        fail("APPROVAL_REQUEST_NOT_FOUND", "Không tìm thấy yêu cầu phê duyệt cho email này.", 404)
    return {"deleted": True, "email": body.email}


# Tra cứu danh bạ cho quản trị viên (chỉ đọc, không cần Wazo user token).
@admin_router.get("/directory/contacts")
async def admin_directory_contacts(
    request: Request,
    term: str = Query("", max_length=160),
    department: str = Query("", max_length=160),
    field: str = Query("", pattern="^(name|extension|employee_id|email|department)?$"),
    offset: int = Query(0, ge=0, le=10000),
    limit: int = Query(30, ge=1, le=50),
    refresh: bool = False,
):
    await require_admin_session(request)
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
    snapshot, refresh_state = await directory.admin_contacts(refresh=refresh)
    if field:
        page_result = search_contacts(snapshot.rows, field, term, department, "")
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
    states = await directory.admin_presences([item["uuid"] for item in items if item.get("uuid")])
    for item in items:
        item["presence"] = states.get(item.get("uuid"), "unknown")
    return {
        "items": items,
        "total": total,
        "offset": result_offset,
        "limited": limited,
        "notice": snapshot.notice,
        "fetched_at": snapshot.fetched_at,
        "refresh_state": refresh_state,
    }


# Lấy danh mục bộ phận cho tab tra cứu danh bạ của quản trị viên.
@admin_router.get("/directory/departments")
async def admin_directory_departments(
    request: Request,
    refresh: bool = False,
):
    await require_admin_session(request)
    snapshot, refresh_state = await request.app.state.directory.admin_contacts(refresh=refresh)
    labels = {}
    for row in snapshot.rows:
        label = department_name(row)
        if label:
            labels.setdefault(normalize(label), label)
    return {
        "items": sorted(labels.values(), key=normalize),
        "has_unassigned": any(row.get("department_state") == "empty" for row in snapshot.rows),
        "notice": snapshot.notice,
        "fetched_at": snapshot.fetched_at,
        "refresh_state": refresh_state,
    }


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
    directory = request.app.state.directory
    owner, token, key = await directory.actor(x_auth_token)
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
            await directory.authorize_source(str(source) if source else None, token, key)
            return {"items": [], "limited": False}
    snapshot, refresh_state = await directory.contacts(
        str(source) if source else None,
        token,
        key,
        refresh,
        use_dird=bool(presence and not field),
    )
    if field:
        return dict(
            search_contacts(snapshot.rows, field, term, department, owner),
            notice=snapshot.notice,
            fetched_at=snapshot.fetched_at,
            refresh_state=refresh_state,
        )
    states = await directory.status(snapshot.source, owner, token, key, snapshot) if presence else {}
    return dict(
        search_page(snapshot.rows, term, department, presence, states, offset, limit, owner),
        notice=snapshot.notice,
        fetched_at=snapshot.fetched_at,
        refresh_state=refresh_state,
    )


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
    _, token, key = await directory.actor(x_auth_token)
    # Entry ID chỉ có ý nghĩa trong nguồn Dird đã tạo nó; tra UUID thuần có thể bỏ source.
    if entry_ids and source is None:
        raise HTTPException(422, "Cần source khi tra entry_ids của Dird.")
    return await directory.members(
        str(source) if source else None,
        token,
        key,
        [str(user) for user in ids],
        entry_ids,
    )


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
    _, token, key = await directory.actor(x_auth_token)
    snapshot, refresh_state = await directory.contacts(str(source) if source else None, token, key, refresh)
    labels = {}
    for row in snapshot.rows:
        label = department_name(row)
        if label:
            labels.setdefault(normalize(label), label)
    return {
        "items": sorted(labels.values(), key=normalize),
        "notice": snapshot.notice,
        "has_unassigned": any(row.get("department_state") == "empty" for row in snapshot.rows),
        "fetched_at": snapshot.fetched_at,
        "refresh_state": refresh_state,
    }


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
    owner, token, key = await directory.actor(x_auth_token)
    department = department.strip()
    # Từ chối bộ phận trống để truy vấn luôn có phạm vi rõ ràng.
    if not normalize(department):
        raise HTTPException(422, "Cần tên bộ phận.")
    snapshot, refresh_state = await directory.contacts(str(source) if source else None, token, key, refresh)
    return dict(
        search_contacts(snapshot.rows, "department", "", department, owner),
        notice=snapshot.notice,
        fetched_at=snapshot.fetched_at,
        refresh_state=refresh_state,
    )


# Đọc mục Yêu thích theo chủ token đã xác thực, dùng token đó khi gọi Wazo Dird.
@app_directory_router.get("/favorite/user")
async def app_favorite_users(request: Request, x_auth_token: str = Header("")):
    directory = request.app.state.directory
    _, token, key = await directory.actor(x_auth_token)
    return {"items": await directory.favorites(token, key)}


# Đọc nhóm gọi của tài khoản đã xác thực.
@call_groups_router.get("")
async def list_call_groups(request: Request, x_auth_token: str = Header("")):
    settings = request.app.state.settings
    owner, _, _ = await request.app.state.directory.actor(x_auth_token)
    return await call_groups(request.app.state.store, owner, settings.wazo_tenant_uuid, "list")


# Tạo nhóm mới và trả snapshot sau commit.
@call_groups_router.post("")
async def create_call_group(body: CallGroupInput, request: Request, x_auth_token: str = Header("")):
    settings = request.app.state.settings
    owner, _, _ = await request.app.state.directory.actor(x_auth_token)
    return await call_groups(request.app.state.store, owner, settings.wazo_tenant_uuid, "save", value=body)


# Chỉ chỉnh sửa nhóm thuộc chủ và tenant hiện tại.
@call_groups_router.put("/{group}")
async def update_call_group(group: UUID, body: CallGroupInput, request: Request, x_auth_token: str = Header("")):
    settings = request.app.state.settings
    owner, _, _ = await request.app.state.directory.actor(x_auth_token)
    return await call_groups(request.app.state.store, owner, settings.wazo_tenant_uuid, "save", str(group), body)


# Xóa cấu hình nhóm lưu của chủ, không gửi lệnh kết thúc cuộc gọi.
@call_groups_router.delete("/{group}")
async def delete_call_group(group: UUID, request: Request, x_auth_token: str = Header("")):
    settings = request.app.state.settings
    owner, _, _ = await request.app.state.directory.actor(x_auth_token)
    return await call_groups(request.app.state.store, owner, settings.wazo_tenant_uuid, "delete", str(group))


# Lắp ghép cấu hình/adapter; cho phép test thay HTTP/Redis mà không gọi hạ tầng thật.
def create_app(settings=None):
    app = FastAPI(title="SmartCall Backend", lifespan=lifespan)
    app.state.settings = settings or Settings()
    app.middleware("http")(protect_response)
    app.add_exception_handler(httpx.HTTPError, upstream_failure)
    app.add_exception_handler(RedisError, redis_failure)
    app.add_exception_handler(StorageConflictError, identity_conflict)
    app.add_exception_handler(StorageDatabaseUnavailable, storage_db_failure)
    app.add_exception_handler(DirectoryDatabaseUnavailable, directory_db_failure)
    app.get("/api/health")(health)
    app.include_router(wrapper_register_router)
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
