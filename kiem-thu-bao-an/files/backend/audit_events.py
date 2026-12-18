"""Sự kiện kiểm toán có cấu trúc để chuyển tới kho log của vận hành."""

from datetime import datetime, timezone
import json
import logging
from uuid import UUID


# Ghi sự kiện theo mẫu route đã khớp, không lấy body, query string, header hoặc bí mật của phiên.
def record_audit_event(request, status, metadata):
    route = getattr(request.scope.get("route"), "path", "")
    if not route.startswith(("/api/admin/", "/api/directory/")) and route not in (
        "/api/auth/login", "/api/auth/callback", "/api/auth/logout", "/api/auth/wazo-session", "/api/v1/auth",
    ):
        return
    target = {}
    if request.path_params.get("user_uuid"):
        try:
            target["user_uuid"] = str(UUID(str(request.path_params["user_uuid"])))
        except ValueError:
            pass
    target.update(metadata.get("audit_target") or {})
    event = {
        "time": datetime.now(timezone.utc).isoformat(),
        "request_id": request.state.request_id,
        "actor": metadata.get("actor_email") or metadata.get("actor_uuid"),
        "client_ip": request.client.host if request.client else None,
        "action": f"{request.method} {route}",
        "site": metadata.get("site"),
        "target": target,
        "status": status,
        "code": metadata.get("code"),
    }
    logging.getLogger("uvicorn.error").info("[AUDIT] %s", json.dumps(event, ensure_ascii=True, default=str))
