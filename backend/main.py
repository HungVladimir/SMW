"""API Single ID của SmartCall. Chạy: uvicorn main:app --host 127.0.0.1 --port 8801."""
from contextlib import asynccontextmanager
import logging
import secrets
import ssl
import time
from urllib.parse import urlencode
from uuid import UUID
import httpx
from fastapi import APIRouter, FastAPI, Header, HTTPException, Query, Request
from fastapi.exception_handlers import http_exception_handler
from fastapi.responses import JSONResponse, RedirectResponse
from pydantic import BaseModel, ConfigDict, Field, field_validator
from redis.exceptions import RedisError
from starlette.exceptions import HTTPException as StarletteHTTPException
from avatar import fetch_avatar
from call_groups import CallGroupInput, call_groups
from config import Settings
from directory import Directory, department_name, normalize, search_contacts, search_page
from oidc import OidcClient, fail, log_oidc_failure
from postgres_store import StorageConflictError, StorageDatabaseUnavailable
from store import Store
from wazo import WazoClient, owns_site_assignment
from wazo_directory_db import DirectoryDatabaseUnavailable, WazoDirectoryDB

logger = logging.getLogger(__name__)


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


class SiteLoginRequest(CheckRegisterEmailRequest):
    """Mở rộng đầu vào App bằng khóa site tùy chọn cho API đa site."""
    site: str = Field(default="", max_length=64)


class SiteRegisterUserRequest(RegisterUserRequest):
    """Mở rộng đầu vào cấp tài khoản bằng khóa site tùy chọn cho API đa site."""
    site: str = Field(default="", max_length=64)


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
app_sites_router = APIRouter(prefix="/api/v2/me", tags=["app_sites"])
register_router = APIRouter(tags=["register"])
auth_router = APIRouter(prefix="/api/auth", tags=["auth"])
admin_router = APIRouter(prefix="/api/admin", tags=["admin"])
directory_router = APIRouter(prefix="/api/directory", tags=["directory"])
app_directory_router = APIRouter(prefix="/api", tags=["app_directory"])
call_groups_router = APIRouter(prefix="/api/call-groups", tags=["call_groups"])
avatar_router = APIRouter(tags=["avatar"])


# Tạo bản tóm tắt site công khai cho Web/App chọn site trước khi kết nối Wazo.
def _site_public_summary(site) -> dict:
    return {
        "key": site.key,
        "label": site.label,
        "wazo_url": site.wazo_url,
        "extension_digits": site.extension_digits,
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


# Phân giải khóa site tùy chọn cho API App; giữ chuỗi rỗng khi client không truyền để WazoClient tự dò site.
def _optional_site_key(settings, raw_site: str = "") -> str:
    if not str(raw_site or "").strip():
        return ""
    return _resolve_requested_site(settings, raw_site, allow_empty_default=False).key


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


# Bổ sung site_key và site_label theo tenant cho từng bản ghi hàng chờ phê duyệt.
def _enrich_approval_item(settings, item: dict) -> dict:
    matched_site = settings.site_by_tenant(item.get("tenant"))
    return {
        **item,
        "site_key": matched_site.key if matched_site else "",
        "site_label": matched_site.label if matched_site else "",
    }


# Bổ sung nhãn hiển thị site nguồn/đích cho bản ghi yêu cầu chuyển site.
def _enrich_site_change_item(settings, item: dict) -> dict:
    from_site = settings.site_by_key(item.get("from_site"))
    to_site = settings.site_by_key(item.get("to_site"))
    return {
        **item,
        "from_site_label": from_site.label if from_site else str(item.get("from_site") or ""),
        "to_site_label": to_site.label if to_site else str(item.get("to_site") or ""),
    }


# Chỉ trả phần trạng thái cần cho App, giữ hồ sơ và chi tiết vận hành ở API Admin.
def _app_site_change_item(settings, item: dict) -> dict:
    enriched = _enrich_site_change_item(settings, item)
    return {
        field: enriched[field]
        for field in (
            "id", "from_site", "from_site_label", "to_site", "to_site_label",
            "status", "created_at", "updated_at",
        )
    }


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
    # Client native (Android/Postman) xác thực bằng key hoặc X-Auth-Token nên không gửi Origin;
    # trình duyệt gửi Origin khác public_origin vẫn phải bị từ chối để ngăn CSRF.
    native_client_route = (
        (
            request.method == "POST"
            and request.url.path in (
                "/api/register",
                "/api/register/check-email",
                "/api/v1/register",
                "/api/v1/login",
                "/api/v2/login",
                "/api/v2/register",
                "/api/v2/register/check-email",
                "/api/call-groups",
                "/api/v2/me/site-change-requests",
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


# Chuyển lỗi bắt đầu hoặc hoàn tất Single ID sang màn Vue để dịch theo ngôn ngữ đã chọn.
def redirect_browser_sign_in_error(request: Request, code: str):
    accept = request.headers.get("accept", "")
    # Client API vẫn cần mã HTTP và JSON hiện tại. Chỉ đổi cách hiển thị khi trình duyệt yêu cầu HTML.
    if request.url.path not in ("/api/auth/login", "/api/auth/callback") or "text/html" not in accept.lower():
        return None
    settings = request.app.state.settings
    query = urlencode({
        "error": code,
        "request_id": getattr(request.state, "oidc_request_id", ""),
    })
    response = RedirectResponse(settings.public_origin + "/callback?" + query, status_code=303)
    # Chỉ dọn cookie khi xử lý callback lỗi để giữ giao dịch trước nếu bước khởi tạo mới thất bại.
    if request.url.path == "/api/auth/callback":
        response.delete_cookie("smartcall_oidc_state", path="/api/auth")
    return response


# Giữ hợp đồng HTTP của API và đưa lỗi điều hướng HTML về màn đăng nhập.
async def handle_http_failure(request: Request, error: StarletteHTTPException):
    detail = error.detail
    code = detail.get("code") if isinstance(detail, dict) else None
    return redirect_browser_sign_in_error(request, code or "SIGN_IN_FAILED") or await http_exception_handler(
        request, error,
    )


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


# Xác thực key trước khi thực hiện các endpoint đăng ký App (/api/register*) sang Wazo.
def require_register_key(request: Request, supplied_key: str):
    configured_key = request.app.state.settings.wazo_wrapper_test_key
    # Chặn toàn bộ endpoint đăng ký App khi key chưa bật để tránh lộ bề mặt cấp phát không xác thực.
    if not configured_key:
        fail("WRAPPER_DISABLED", "API đăng ký thử nghiệm chưa được bật.", 404)
    # So sánh theo byte UTF-8 để từ chối an toàn cả khi client gửi ký tự ngoài ASCII.
    if not secrets.compare_digest(supplied_key.encode("utf-8"), configured_key.encode("utf-8")):
        fail("WRAPPER_KEY_INVALID", "Key thử nghiệm không hợp lệ.", 401)


# Kiểm tra tiến trình; không tiết lộ cấu hình/credential.
async def health():
    return {"status": "ok"}


# Công bố danh mục site và site mặc định để Web/App chọn tổng đài trước khi đăng nhập.
@sites_router.get("/api/sites")
@sites_router.get("/api/v2/sites")
async def list_public_sites(request: Request):
    settings = request.app.state.settings
    return {
        "items": [_site_public_summary(site) for site in settings.get_sites()],
        "default_site": settings.default_site_config().key,
    }


# Đọc site hiện tại trực tiếp từ tenant của token người dùng đã xác minh.
@app_sites_router.get("/site")
async def read_app_current_site(request: Request, x_auth_token: str = Header("")):
    _, _, _, site = await request.app.state.directory.actor_with_site(x_auth_token)
    return {"site": {"key": site.key, "label": site.label, "extension_digits": site.extension_digits}}


# Gửi yêu cầu của chủ token vào hàng chờ chuyển site chung với Web.
@app_sites_router.post("/site-change-requests")
async def create_app_site_change(body: SiteChangeRequestBody, request: Request, x_auth_token: str = Header("")):
    user_uuid, _, _, current_site = await request.app.state.directory.actor_with_site(x_auth_token)
    settings = request.app.state.settings
    target_site = _resolve_requested_site(settings, body.to_site, allow_empty_default=False)
    if current_site.key == target_site.key:
        fail("SITE_ALREADY_ASSIGNED", f"Tài khoản hiện đã thuộc site {target_site.label}.", 409)
    try:
        item, created = await request.app.state.wazo.request_app_site_change(
            user_uuid, current_site, target_site, body.reason,
        )
    except StorageConflictError:
        fail("SITE_CHANGE_CONFLICT", "Tài khoản đã có yêu cầu chuyển site đang xử lý.", 409)
    return {"request": _app_site_change_item(settings, item), "created": created}


# Chỉ trả trạng thái cho chủ yêu cầu, kiểm tra UUID mới sau khi chuyển site hoàn tất.
@app_sites_router.get("/site-change-requests/{request_id}")
async def read_app_site_change(request_id: UUID, request: Request, x_auth_token: str = Header("")):
    user_uuid, _, _, site = await request.app.state.directory.actor_with_site(x_auth_token)
    store = request.app.state.store
    item = await store.get_site_change_request(str(request_id))
    assignment = await store.get_site_assignment(item["identity"]) if item else None
    # Trả cùng lỗi cho mã không tồn tại và mã của người khác để không tiết lộ yêu cầu.
    if not owns_site_assignment(assignment, user_uuid, site):
        fail("SITE_CHANGE_NOT_FOUND", "Không tìm thấy yêu cầu chuyển site.", 404)
    return {"request": _app_site_change_item(request.app.state.settings, item)}


# Proxy ảnh đại diện nội bộ theo idKnox (tách từ email) và size cho Web/App không qua Mixed Content.
@avatar_router.get("/api/avatar")
@avatar_router.get("/api/v1/avatar", name="app_avatar_v1")
async def read_avatar(
    request: Request,
    id: str = Query("", max_length=256),
    size: str = Query("sm", max_length=16),
):
    return await fetch_avatar(request.app.state.avatar_client, request.app.state.settings, id, size)


# Kiểm tra email đã tồn tại trên Wazo chưa (hỗ trợ cả GET query không tự đổi mật khẩu và POST JSON cho App/Web/Postman).
@register_router.get("/api/register/check-email")
@register_router.get("/api/v2/register/check-email")
async def check_register_email_query(
    request: Request,
    email: str = Query(..., min_length=3, max_length=256),
    client_id: str = Query("smartcall-app", min_length=3, max_length=100, pattern=r"^[a-zA-Z0-9_-]+$"),
    site: str = Query("", max_length=64),
    x_smartcall_test_key: str = Header("", max_length=256),
):
    require_register_key(request, x_smartcall_test_key)
    site_key = _optional_site_key(request.app.state.settings, site)
    # Request GET chỉ đọc, tuyệt đối không tự động reset mật khẩu trên Wazo.
    return await request.app.state.wazo.check_register_email(
        email, client_id=client_id, allow_reset=False, site_key=site_key,
    )


# Biến thể POST JSON của check-email để không đưa địa chỉ email lên query URL log.
@register_router.post("/api/register/check-email")
@register_router.post("/api/v2/register/check-email")
async def check_register_email_body(
    body: SiteLoginRequest,
    request: Request,
    x_smartcall_test_key: str = Header("", max_length=256),
):
    require_register_key(request, x_smartcall_test_key)
    site_key = _optional_site_key(request.app.state.settings, body.site)
    return await request.app.state.wazo.check_register_email(
        body.email, password=body.password, client_id=body.client_id, allow_reset=True, site_key=site_key,
    )


# Đăng nhập Android v1 theo cấu hình tenant cũ và giữ JSON gốc của App.
@register_router.post("/api/v1/login")
async def login_account_v1(
    body: CheckRegisterEmailRequest,
    request: Request,
    x_smartcall_test_key: str = Header("", max_length=256),
):
    require_register_key(request, x_smartcall_test_key)
    return await request.app.state.wazo.login_user_v1(
        body.email, password=body.password, client_id=body.client_id,
    )


# Đăng nhập đa site cho Android v2 bằng khóa thử nghiệm hiện có.
@register_router.post("/api/v2/login")
async def login_account_v2(
    body: SiteLoginRequest,
    request: Request,
    x_smartcall_test_key: str = Header("", max_length=256),
):
    require_register_key(request, x_smartcall_test_key)
    site_key = _optional_site_key(request.app.state.settings, body.site)
    return await request.app.state.wazo.login_user(
        body.email, password=body.password, client_id=body.client_id, site_key=site_key,
    )


# Tìm theo email hoặc tạo tài khoản mới cho Web/Android bằng quyền quản trị rồi trả thông tin và token khi đăng nhập được.
@register_router.post("/api/register")
async def register_account(
    body: SiteRegisterUserRequest,
    request: Request,
    x_smartcall_test_key: str = Header("", max_length=256),
):
    require_register_key(request, x_smartcall_test_key)
    site_key = _optional_site_key(request.app.state.settings, body.site)
    return await request.app.state.wazo.register_user(body, site_key=site_key)


# Android v1 đọc cờ created để phân biệt tài khoản có sẵn qua trường exists.
@register_router.post("/api/v1/register")
async def register_account_v1(
    body: RegisterUserRequest,
    request: Request,
    x_smartcall_test_key: str = Header("", max_length=256),
):
    require_register_key(request, x_smartcall_test_key)
    return await request.app.state.wazo.register_user_v1(body)


# Giữ cách đọc cờ created của Android khi dùng đăng ký đa site v2.
@register_router.post("/api/v2/register")
async def register_account_v2(
    body: SiteRegisterUserRequest,
    request: Request,
    x_smartcall_test_key: str = Header("", max_length=256),
):
    result = await register_account(body, request, x_smartcall_test_key)
    return {**result, "created": True}


# Chuyển cửa sổ tới authorization endpoint, gắn cookie giao dịch và site đã chọn cho browser.
@auth_router.get("/login")
async def login(request: Request, site: str = Query("", max_length=64)):
    settings = request.app.state.settings
    target_site = _resolve_requested_site(settings, site)
    state, transaction, location = await request.app.state.oidc.begin()
    await request.app.state.store.put(
        "transactions", state, {**transaction, "selected_site": target_site.key}, 300,
    )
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


# Chỉ nhận callback đúng browser/state, hoàn tất OIDC rồi cấp cookie phiên Web kèm site đã chọn.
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


# Liệt kê danh sách site đã cấu hình cho cổng quản trị.
@admin_router.get("/sites")
async def admin_list_sites(request: Request):
    await require_admin_session(request)
    settings = request.app.state.settings
    return {
        "items": [_site_admin_summary(site) for site in settings.get_sites()],
        "default_site": settings.default_site_config().key,
    }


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


# Lọc nguồn mà user được đọc trước khi cắt trang cố định.
@directory_router.get("/contacts")
@app_directory_router.get("/user", name="app_users")
@app_directory_router.get("/v2/users", name="app_users_v2")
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
    owner, token, key, site = await directory.actor_with_site(x_auth_token)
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
            await directory.authorize_source(str(source) if source else None, token, key, site=site)
            return {"items": [], "limited": False}
    snapshot, refresh_state = await directory.contacts(
        str(source) if source else None,
        token,
        key,
        refresh,
        use_dird=bool(presence and not field),
        site=site,
    )
    if field:
        return dict(
            search_contacts(
                snapshot.rows,
                field,
                term,
                department,
                owner,
                allowed_email_domains=request.app.state.settings.allowed_email_domains,
            ),
            notice=snapshot.notice,
            notice_code=getattr(snapshot, "notice_code", ""),
            fetched_at=snapshot.fetched_at,
            refresh_state=refresh_state,
        )
    states = await directory.status(snapshot.source, owner, token, key, snapshot, site=site) if presence else {}
    return dict(
        search_page(snapshot.rows, term, department, presence, states, offset, limit, owner),
        notice=snapshot.notice,
        notice_code=getattr(snapshot, "notice_code", ""),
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


# Đọc mục Yêu thích theo chủ token đã xác thực, dùng token đó khi gọi Wazo Dird.
@app_directory_router.get("/favorite/user")
async def app_favorite_users(request: Request, x_auth_token: str = Header("")):
    directory = request.app.state.directory
    _, token, key, site = await directory.actor_with_site(x_auth_token)
    return {"items": await directory.favorites(token, key, site=site)}


# Đọc toàn bộ danh bạ tenant cũ theo hợp đồng Android v1, chỉ khi có khóa thử nghiệm hợp lệ.
@app_directory_router.get("/v1/users", name="app_users_v1")
async def app_users_v1(request: Request, x_smartcall_test_key: str = Header("", max_length=256)):
    if not request.app.state.settings.wazo_wrapper_test_key:
        fail("WRAPPER_DISABLED", "API danh bạ thử nghiệm chưa được bật.", 404)
    require_register_key(request, x_smartcall_test_key)
    users = await request.app.state.directory_db.get_all_users()
    return {"status": "ok", "count": len(users), "data": users}


# Tìm kiếm theo query v1 của Android, chỉ dùng tenant tổng đài cũ từ cấu hình server.
@app_directory_router.get("/v1/search", name="app_search_v1")
async def app_search_v1(request: Request, keyword: str = Query(..., min_length=1, max_length=100)):
    tenant = request.app.state.settings.wazo_tenant_uuid
    results = await request.app.state.directory_db.search_users(tenant, keyword) if tenant else []
    return {"status": "ok", "count": len(results), "query": keyword, "data": results}


# Xác minh quyền đọc nguồn nội bộ trước khi tìm trên PostgreSQL theo tenant của site token.
@app_directory_router.get("/v2/search", name="app_search_v2")
async def app_search_v2(
    request: Request,
    keyword: str = Query(..., min_length=1, max_length=100),
    x_auth_token: str = Header(""),
):
    directory = request.app.state.directory
    _, token, key, site = await directory.actor_with_site(x_auth_token)
    # UUID nguồn nội bộ của site là điều kiện để dùng SQL toàn tenant trong phạm vi được phép.
    if not site.directory_source_uuid:
        raise DirectoryDatabaseUnavailable("Chưa cấu hình nguồn danh bạ nội bộ cho tìm kiếm.")
    _, source_name, is_internal, _ = await directory.authorize_source(None, token, key, site=site)
    if not is_internal:
        fail("DIRECTORY_SOURCE_FORBIDDEN", "Không có quyền đọc nguồn danh bạ nội bộ.", 403)
    results = await request.app.state.directory_db.search_users(
        site.tenant_uuid, keyword, source_name=source_name,
    )
    return {"status": "ok", "count": len(results), "query": keyword, "data": results}


# Đọc mục yêu thích v1 của chủ phiên trên đúng host và tenant tổng đài cũ.
@app_directory_router.get("/v1/favorite/user")
async def app_favorite_users_v1(request: Request, x_auth_token: str = Header("")):
    site = request.app.state.settings.legacy_site_config()
    directory = request.app.state.directory
    _, token, key = await directory.actor(x_auth_token, site=site)
    favorites = await directory.favorites(token, key, site=site)
    return {"status": "ok", "count": len(favorites), "data": favorites}


# Đọc mục yêu thích của chủ phiên từ site đã xác minh theo token Android v2.
@app_directory_router.get("/v2/favorite/user")
async def app_favorite_users_v2(request: Request, x_auth_token: str = Header("")):
    result = await app_favorite_users(request, x_auth_token)
    favorites = result["items"]
    return {"status": "ok", "count": len(favorites), "data": favorites}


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


# Lắp ghép cấu hình/adapter; cho phép test thay HTTP/Redis mà không gọi hạ tầng thật.
def create_app(settings=None):
    app = FastAPI(title="SmartCall Backend", lifespan=lifespan)
    app.state.settings = settings or Settings()
    app.middleware("http")(protect_response)
    app.add_exception_handler(StarletteHTTPException, handle_http_failure)
    app.add_exception_handler(httpx.HTTPError, upstream_failure)
    app.add_exception_handler(RedisError, redis_failure)
    app.add_exception_handler(StorageConflictError, identity_conflict)
    app.add_exception_handler(StorageDatabaseUnavailable, storage_db_failure)
    app.add_exception_handler(DirectoryDatabaseUnavailable, directory_db_failure)
    app.get("/api/health")(health)
    app.include_router(sites_router)
    app.include_router(app_sites_router)
    app.include_router(register_router)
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
