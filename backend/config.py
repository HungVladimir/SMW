"""Cấu hình backend; bí mật chỉ đọc từ môi trường hoặc backend/.env."""
import math
from pathlib import Path
import re
from urllib.parse import urlsplit
from uuid import UUID
from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parent


class Settings(BaseSettings):
    """Nạp và kiểm tra cấu hình IdP, Wazo, Redis và PostgreSQL của backend."""
    model_config = SettingsConfigDict(env_prefix="SMARTCALL_", env_file=ROOT / ".env", extra="ignore", hide_input_in_errors=True)
    public_origin: str = "http://localhost:8800"
    idp_issuer: str = ""
    idp_client_id: str = ""
    idp_client_secret: str = ""
    idp_discovery_url: str = ""
    idp_jwks_uri: str = ""
    idp_logout_redirect: str = ""
    idp_scope: str = "openid"
    idp_pkce_enabled: bool = True
    idp_require_verified_email: bool = False
    idp_log_claim_schema: bool = False
    allowed_email_domains: str = "samsung.com"
    redis_url: str = "redis://localhost:6379/0"
    redis_prefix: str = "smartcall"
    session_ttl: int = 3600
    # Chỉ giữ mặc định CLI --sqlite cho script migrate_sqlite_to_postgres.py; runtime dùng PostgreSQL.
    database_path: Path = ROOT / "data" / "identity.sqlite3"
    tls_ca_file: str = ""
    wazo_url: str = "https://107.126.11.126:9443"
    wazo_wrapper_test_key: str = ""
    wazo_admin_username: str = ""
    wazo_admin_password: str = ""
    wazo_tenant_uuid: str = ""
    wazo_auth_tenant_uuid: str = ""
    wazo_provisioning_enabled: bool = True
    wazo_default_password: str = "12345"
    wazo_context: str = "internal"
    wazo_template_labels: str = "global,webrtc"
    wazo_extension_min: int = 1000
    wazo_extension_max: int = 9999
    wazo_existing_password_login: bool = False
    wazo_sso_auto_link_old_issuer: bool = False
    wazo_sso_reset_password: bool = False
    sso_approval_required: bool = False
    approval_contact_text: str = "quản trị viên hệ thống"
    admin_login_username: str = ""
    admin_login_password: str = ""
    avatar_base_url: str = "http://oneai.sdv.com"
    avatar_tls_verify: bool = True
    directory_source: str = "dird"
    wazo_directory_source_uuid: str = ""
    wazo_pg_host: str = ""
    wazo_pg_port: int = 5432
    wazo_pg_db: str = "asterisk"
    wazo_pg_user: str = ""
    wazo_pg_password: str = ""
    wazo_pg_sslmode: str = "prefer"
    wazo_pg_pool_min: int = 1
    wazo_pg_pool_max: int = 5
    wazo_pg_timeout_seconds: float = 5.0
    pg_schema: str = "smartcall"

    # Chặn URL/số máy lẻ cấu hình sai trước khi có request cấp phát.
    @model_validator(mode="after")
    def validate_configuration(self):
        origin = urlsplit(self.public_origin)
        if origin.scheme not in ("http", "https") or not origin.netloc or origin.path not in ("", "/"):
            raise ValueError("PUBLIC_ORIGIN phải là origin, không kèm đường dẫn.")
        if origin.scheme == "http" and origin.hostname not in ("localhost", "127.0.0.1"):
            raise ValueError("Web trên IP/hostname công ty cần HTTPS để sử dụng microphone.")
        if urlsplit(self.wazo_url).scheme != "https":
            raise ValueError("WAZO_URL phải dùng HTTPS.")
        if self.avatar_base_url:
            avatar = urlsplit(self.avatar_base_url)
            if avatar.scheme not in ("http", "https") or not avatar.netloc or avatar.query or avatar.fragment:
                raise ValueError("AVATAR_BASE_URL phải là URL HTTP/HTTPS hợp lệ.")
            self.avatar_base_url = self.avatar_base_url.rstrip("/")
        if not 1 <= self.wazo_extension_min <= self.wazo_extension_max <= 999999:
            raise ValueError("Dải máy lẻ không hợp lệ.")
        self.directory_source = str(self.directory_source or "").strip().lower()
        if self.directory_source not in ("dird", "postgres"):
            raise ValueError("DIRECTORY_SOURCE chỉ hỗ trợ 'dird' hoặc 'postgres'.")
        source_uuid = str(self.wazo_directory_source_uuid or "").strip()
        if source_uuid:
            try:
                source_uuid = str(UUID(source_uuid))
            except ValueError as error:
                raise ValueError("WAZO_DIRECTORY_SOURCE_UUID phải trống hoặc là UUID hợp lệ.") from error
        self.wazo_directory_source_uuid = source_uuid
        self.wazo_pg_host = str(self.wazo_pg_host or "").strip()
        self.wazo_pg_db = str(self.wazo_pg_db or "").strip()
        self.wazo_pg_user = str(self.wazo_pg_user or "").strip()
        if not 1 <= self.wazo_pg_port <= 65535:
            raise ValueError("WAZO_PG_PORT phải nằm trong khoảng 1..65535.")
        self.wazo_pg_sslmode = str(self.wazo_pg_sslmode or "").strip().lower()
        if self.wazo_pg_sslmode not in ("disable", "allow", "prefer", "require", "verify-ca", "verify-full"):
            raise ValueError("WAZO_PG_SSLMODE không hợp lệ.")
        if not (1 <= self.wazo_pg_pool_max <= 100 and 0 <= self.wazo_pg_pool_min <= self.wazo_pg_pool_max):
            raise ValueError("Giới hạn pool PostgreSQL không hợp lệ.")
        if not math.isfinite(self.wazo_pg_timeout_seconds) or not (0.5 <= self.wazo_pg_timeout_seconds <= 60.0):
            raise ValueError("WAZO_PG_TIMEOUT_SECONDS phải nằm trong khoảng 0.5..60.0.")
        self.pg_schema = str(self.pg_schema or "").strip()
        if not re.fullmatch(r"[a-zA-Z_][a-zA-Z0-9_]*", self.pg_schema):
            raise ValueError("PG_SCHEMA chỉ được chứa chữ cái, chữ số và dấu gạch dưới, không bắt đầu bằng chữ số.")
        if self.idp_logout_redirect:
            target = urlsplit(self.idp_logout_redirect)
            if (target.scheme, target.netloc) != (origin.scheme, origin.netloc):
                raise ValueError("IDP_LOGOUT_REDIRECT phải cùng origin với Web.")
        self.approval_contact_text = str(self.approval_contact_text or "").strip() or "quản trị viên hệ thống"
        self.admin_login_username = str(self.admin_login_username or "").strip()
        self.admin_login_password = str(self.admin_login_password or "")
        self.public_origin = self.public_origin.rstrip("/")
        self.wazo_url = self.wazo_url.rstrip("/")
        return self

    # URL backend nhận code; phải đăng ký chính xác giá trị này ở IdP.
    @property
    def callback_uri(self):
        return self.public_origin + "/api/auth/callback"

    # Cookie HTTPS được bật Secure; localhost HTTP là môi trường thử riêng.
    @property
    def secure_cookie(self):
        return self.public_origin.startswith("https://")
