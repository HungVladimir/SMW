"""Tạo các sự cố vận hành từ mã và metadata đã lọc, không đọc body HTTP."""
import asyncio
import json
import logging
import re
from contextvars import ContextVar

logger = logging.getLogger("uvicorn.error")
incident_context = ContextVar("smartcall_incident_context", default=None)

INCIDENT_CATEGORIES = (
    "identity", "account", "site_change", "directory", "audio", "release", "storage", "request", "system",
)
CLIENT_INCIDENT_CODES = frozenset({
    "MICROPHONE_MISSING", "MICROPHONE_PERMISSION", "MICROPHONE_UNAVAILABLE",
    "SPEAKER_UNAVAILABLE", "CERTIFICATE_UNTRUSTED", "WEBRTC_CONNECTION_FAILED", "WEBRTC_AUDIO_FAILED",
    "MICROPHONE_UNSUPPORTED", "SPEAKER_PERMISSION", "SPEAKER_UNSUPPORTED",
})

# Các trạng thái chờ hoặc endpoint phụ có thể trả lỗi theo thiết kế, không làm đầy danh sách Sự cố.
_EXPECTED_CODES = frozenset({
    "WAZO_APPROVAL_REQUIRED", "SITE_CHANGE_REQUIRED", "ADMIN_SINGLE_ID_REQUIRED", "SESSION_REQUIRED",
    "ORIGIN_INVALID", "CSRF_INVALID", "STATE_INVALID",
})
_SKIP_ROUTES = frozenset({"/api/health", "/api/admin/incidents", "/api/auth/incidents", "/api/v1/avatar"})
_CODE = re.compile(r"[A-Z][A-Z0-9_]{1,79}")
_SITE = re.compile(r"[a-zA-Z0-9_-]{1,64}")
_REASON = re.compile(r"[a-zA-Z_][a-zA-Z0-9_]{0,79}")
_ACTOR_EMAIL = re.compile(r"[^@\s\x00-\x1f\x7f]+@[^@\s\x00-\x1f\x7f]+")
_ACTOR_UUID = re.compile(r"[a-fA-F0-9]{8}(?:-[a-fA-F0-9]{4}){3}-[a-fA-F0-9]{12}")
_SAFE_UPSTREAM_SEGMENTS = frozenset({
    "api", "auth", "confd", "0.1", "1.1", "users", "token", "tokens", "sessions", "password", "reset",
    "contexts", "endpoints", "sip", "templates", "extensions", "lines", "main", "associated", "oauth2",
})
_VALIDATION_FIELDS = frozenset({
    "payload", "site", "email", "firstname", "lastname", "department", "employee_id", "client_id",
    "keyword", "term", "size", "page", "limit", "offset", "user_uuid", "version_code", "version_name",
    "reason", "to_site", "file", "role", "name", "department_id", "history_page", "history_query",
})


# Chỉ ghi metadata đã biết từ mỗi bước, kể cả khi FastAPI thực thi endpoint ở task con.
def annotate_incident(**fields):
    context = incident_context.get()
    if context is not None:
        context.update(fields)


# Thay mọi đoạn động trong đường dẫn tổng đài bằng placeholder trước khi lưu sự cố.
def safe_upstream_route(path):
    segments = str(path or "").split("?", 1)[0].strip("/").split("/")[:12]
    return "/" + "/".join(part if part in _SAFE_UPSTREAM_SEGMENTS else "{id}" for part in segments)


# Chỉ lưu tên trường tĩnh đã biết; dữ liệu nhập và khóa tùy ý không được lưu.
def incident_validation_fields(errors):
    names = (
        part for item in errors for part in reversed(item.get("loc", ()))
        if isinstance(part, str) and part in _VALIDATION_FIELDS
    )
    return ", ".join(tuple(dict.fromkeys(names))[:5])


# Chọn phần chức năng từ mã nghiệp vụ và tên route đã khai báo, không dùng URL do client gửi.
def classify_incident(code, route):
    if code in CLIENT_INCIDENT_CODES:
        return "audio"
    if code.startswith(("SESSION_STORE_", "STORAGE_DATABASE_", "DIRECTORY_DATABASE_")):
        return "storage"
    if "/site-change" in route or code.startswith("SITE_CHANGE_"):
        return "site_change"
    if code.startswith(("ID_TOKEN_", "OIDC_", "IDP_", "STATE_", "SESSION_", "ADMIN_ACCESS_")) or route.endswith(("/login", "/callback")):
        return "identity"
    if "/releases" in route or code.startswith("RELEASE_"):
        return "release"
    if code.startswith("WAZO_") or route.endswith(("/wazo-session", "/v1/auth", "/admin/users")) or ("/admin/sites/" in route and "/users/" in route):
        return "account"
    if route == "/api/user" or any(part in route for part in ("/directory/", "/search", "/favorite", "/department", "/v1/users")):
        return "directory"
    if code.startswith("HTTP_5") or code in ("INTERNAL_ERROR", "UPSTREAM_UNAVAILABLE"):
        return "system"
    return "request"


# Mã hướng dẫn ưu tiên nguyên nhân riêng; lỗi mới có hướng kiểm tra theo nhóm và mã HTTP.
def incident_guide(code, category, status, reason):
    if reason == "ImmatureSignatureError":
        return "oidcClock"
    if code in CLIENT_INCIDENT_CODES:
        return {
            "MICROPHONE_MISSING": "microphoneMissing",
            "MICROPHONE_PERMISSION": "microphonePermission",
            "MICROPHONE_UNAVAILABLE": "microphoneUnavailable",
            "MICROPHONE_UNSUPPORTED": "microphoneUnsupported",
            "SPEAKER_UNAVAILABLE": "speaker",
            "SPEAKER_PERMISSION": "speakerPermission",
            "SPEAKER_UNSUPPORTED": "speakerUnsupported",
            "CERTIFICATE_UNTRUSTED": "certificate",
            "WEBRTC_CONNECTION_FAILED": "webrtcConnection",
            "WEBRTC_AUDIO_FAILED": "webrtcAudio",
        }[code]
    if code in ("WAZO_CREATE_CONFLICT", "WAZO_EMAIL_CONFLICT", "WAZO_USERNAME_EXISTS", "WAZO_EMAIL_OTHER_TENANT", "IDENTITY_CONFLICT"):
        return "identityConflict"
    if code in ("WAZO_CREDENTIALS_REQUIRED", "WAZO_ACCOUNT_LINK_REQUIRED"):
        return "accountCredentials"
    if code == "SITE_MIGRATION_PARTIAL":
        return "migrationPartial"
    if code in ("WAZO_CONTEXT_NOT_FOUND", "WAZO_CONTEXT_RANGE_INVALID", "WAZO_TEMPLATE_NOT_FOUND", "WAZO_EXTENSION_POOL_EMPTY", "WAZO_SIP_CONFIG_INVALID"):
        return "pbxConfiguration"
    if code.startswith("APP_PAYLOAD_"):
        return "mobilePayload"
    if code == "SESSION_STORE_UNAVAILABLE":
        return "redis"
    if category == "storage":
        return "postgres"
    if status == 429 or code.endswith("_BUSY"):
        return "retry"
    if code == "UPSTREAM_UNAVAILABLE":
        return "upstream"
    if category == "release":
        return "release"
    if status in (401, 403):
        return "oidc" if category == "identity" else "access"
    if status == 404:
        return "missing"
    if status in (400, 422):
        return "input"
    if status == 409:
        return "conflict"
    return category


# Dựng hàng sự cố chỉ từ mã nội bộ, đường dẫn mẫu và thông tin kỹ thuật thuộc danh sách cho phép.
def build_incident(request, status, metadata, *, browser=False):
    route = getattr(request.scope.get("route"), "path", "")
    raw_code = str(metadata.get("code") or "")
    code = raw_code if _CODE.fullmatch(raw_code) else f"HTTP_{status}"
    if not route.startswith("/api/") or (not browser and route in _SKIP_ROUTES) or code in _EXPECTED_CODES:
        return None
    # Route ảnh tương thích vẫn bỏ qua 404 vì người dùng có thể chưa có ảnh.
    if status == 404 and route == "/api/avatar":
        return None
    if code == "SESSION_EXPIRED" and not request.cookies.get("smartcall_session"):
        return None
    if code in ("HTTP_401", "HTTP_403", "HTTP_404", "HTTP_405"):
        return None
    reason = str(metadata.get("reason") or "")
    stage = str(metadata.get("stage") or "")
    site = str(metadata.get("site") or "")
    actor_email = str(metadata.get("actor_email") or "").strip()
    actor_uuid = str(metadata.get("actor_uuid") or "")
    category = "site_change" if stage == "migration_destination" else classify_incident(code, route)
    return {
        "request_id": request.state.request_id,
        "code": code,
        "category": category,
        "guide": incident_guide(code, category, status, reason),
        "site": site if _SITE.fullmatch(site) else "",
        "actor_email": actor_email if len(actor_email) <= 254 and _ACTOR_EMAIL.fullmatch(actor_email) else "",
        "actor_uuid": actor_uuid if _ACTOR_UUID.fullmatch(actor_uuid) else "",
        "origin": "browser" if browser else "android" if route.startswith("/api/v1/") else "backend",
        "method": request.method,
        "route": route,
        "status": status,
        "stage": stage if _REASON.fullmatch(stage) else "",
        "reason": reason if _REASON.fullmatch(reason) else "",
        "fields": metadata.get("fields", ""),
        "upstream_method": metadata.get("upstream_method", ""),
        "upstream_route": metadata.get("upstream_route", ""),
        "upstream_status": metadata.get("upstream_status"),
        "nested_status": metadata.get("nested_status"),
    }


# Log máy chủ giữ mã tra cứu. Chỉ kho sự cố dành cho quản trị lưu email và UUID người thực hiện.
async def save_incident(request, event):
    log_event = {key: value for key, value in event.items() if key not in ("actor_email", "actor_uuid")}
    logger.warning("[INCIDENT] %s", json.dumps(log_event, ensure_ascii=False, default=str))
    record = getattr(getattr(request.app.state, "store", None), "record_incident", None)
    if record is None:
        return
    try:
        await asyncio.wait_for(record(event), timeout=0.5)
    except Exception as error:
        logger.warning("[INCIDENT_STORAGE] request_id=%s reason=%s", event["request_id"], type(error).__name__)


# Bỏ qua trạng thái thành công và lưu lỗi HTTP/điều hướng OIDC bằng status gốc.
async def capture_http_incident(request, status, metadata):
    status = metadata.get("status", status)
    if status < 400:
        return
    try:
        event = build_incident(request, status, metadata)
        if event is not None:
            await save_incident(request, event)
    except Exception as error:
        logger.warning("[INCIDENT_CAPTURE] request_id=%s reason=%s", request.state.request_id, type(error).__name__)
