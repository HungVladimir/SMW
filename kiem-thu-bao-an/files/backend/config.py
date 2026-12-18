"""Cấu hình backend; bí mật chỉ đọc từ môi trường hoặc backend/.env."""
import json
import math
from pathlib import Path
import re
from urllib.parse import urlsplit
from uuid import UUID
from pydantic import BaseModel, ConfigDict, Field, PrivateAttr, SecretStr, ValidationInfo, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parent


# Chuẩn hóa email quản trị; chấp nhận tài khoản không kèm @domain khi hệ thống chỉ cấu hình một domain Single ID.
def normalize_admin_email(value: str, allowed_domains: str) -> str:
    raw = str(value or "").strip().casefold()
    domains = list(dict.fromkeys(domain.strip().casefold() for domain in allowed_domains.split(",") if domain.strip()))
    if "@" not in raw:
        # Cho phép nhập phần tên trước @ (ví dụ vhung99.nguyen) khi chỉ có duy nhất một domain hợp lệ.
        if len(domains) != 1 or not raw or not re.fullmatch(r"[^@\s\x00-\x1f\x7f]+", raw):
            raise ValueError("Email quản trị phải là địa chỉ email đầy đủ hoặc tên tài khoản hợp lệ khi chỉ có một domain.")
        email = f"{raw}@{domains[0]}"
    else:
        email = raw
    if len(email) > 254 or not re.fullmatch(r"[^@\s\x00-\x1f\x7f]+@[^@\s\x00-\x1f\x7f]+", email):
        raise ValueError("Email quản trị phải là địa chỉ email hợp lệ.")
    if domains and email.rsplit("@", 1)[1] not in domains:
        raise ValueError("Email quản trị không thuộc domain Single ID được phép.")
    return email

_SITE_KEY_RE = re.compile(r"^[a-z0-9_-]{1,32}$")
_SINGLE_SITE_KWARGS = frozenset({
    "wazo_url",
    "wazo_tenant_uuid",
    "wazo_auth_tenant_uuid",
    "wazo_context",
    "wazo_extension_min",
    "wazo_extension_max",
    "wazo_template_labels",
    "wazo_directory_source_uuid",
})


# Chuẩn hóa và kiểm tra giá trị UUID cho cấu hình site; hỗ trợ giá trị rỗng hoặc tenant test cũ khi bật allow_legacy.
def _normalize_uuid_text(
    value: object,
    *,
    field_name: str,
    allow_empty: bool = False,
    allow_legacy: bool = False,
) -> str:
    cleaned = str(value or "").strip()
    if not cleaned:
        # Chặn tenant trống ở cấu hình multi-site thật để tránh định tuyến nhầm vào tenant không xác định.
        if allow_empty or allow_legacy:
            return ""
        raise ValueError(f"{field_name} phải là UUID hợp lệ.")
    try:
        return str(UUID(cleaned))
    except ValueError as error:
        # Chỉ cho phép chuỗi tenant không phải UUID (vd 'tenant' trong test cũ) ở chế độ fallback đơn site.
        if allow_legacy:
            return cleaned
        raise ValueError(f"{field_name} phải là UUID hợp lệ.") from error


# Kiểm tra và bỏ dấu '/' cuối của HTTPS origin dùng cho máy chủ Wazo của một site.
def _validate_https_origin(value: object, *, field_name: str) -> str:
    cleaned = str(value or "").strip().rstrip("/")
    parsed = urlsplit(cleaned)
    # Bắt buộc HTTPS origin sạch không kèm path/query/fragment để ghép URL API Wazo nhất quán và an toàn WebRTC.
    if parsed.scheme != "https" or not parsed.netloc or parsed.path not in ("", "/") or parsed.query or parsed.fragment:
        raise ValueError(f"{field_name} phải là HTTPS origin hợp lệ, không kèm đường dẫn.")
    return cleaned


# Chặn giá trị boolean lọt vào trường số nguyên (vì trong Python bool kế thừa từ int).
def _reject_bool_int(value: object) -> object:
    if isinstance(value, bool):
        raise ValueError("Giá trị số nguyên không được là kiểu boolean.")
    return value


class SiteConfig(BaseModel):
    """Cấu hình độc lập cho từng site/tenant Wazo trong chế độ multi-site."""

    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)

    key: str
    label: str
    wazo_url: str
    tenant_uuid: str
    auth_tenant_uuid: str = ""
    context: str
    extension_min: int
    extension_max: int
    extension_digits: int | None = None
    template_labels: str = "global,webrtc"
    directory_source_uuid: str = ""
    default_for_app: bool = False

    # Kiểm tra khóa định danh site chỉ gồm chữ thường, chữ số, '_' hoặc '-' (1..32 ký tự).
    @field_validator("key")
    @classmethod
    def validate_key(cls, value: object) -> str:
        if not isinstance(value, str) or not _SITE_KEY_RE.fullmatch(value):
            raise ValueError("key của site phải khớp ^[a-z0-9_-]{1,32}$ (chữ thường).")
        return value

    # Kiểm tra nhãn hiển thị và tên context không được để trống sau khi cắt khoảng trắng.
    @field_validator("label", "context")
    @classmethod
    def validate_non_empty_text(cls, value: object, info: ValidationInfo) -> str:
        cleaned = str(value or "").strip()
        if not cleaned:
            raise ValueError(f"{info.field_name} của site không được để trống.")
        return cleaned

    # Xác nhận URL Wazo của site là HTTPS origin hợp lệ và loại bỏ dấu '/' dư ở cuối.
    @field_validator("wazo_url")
    @classmethod
    def validate_wazo_url(cls, value: object) -> str:
        return _validate_https_origin(value, field_name="wazo_url")

    # Kiểm tra tenant_uuid là UUID chuẩn; chỉ nới lỏng cho site fallback kế thừa cấu hình đơn site hoặc test cũ.
    @field_validator("tenant_uuid")
    @classmethod
    def validate_tenant_uuid(cls, value: object, info: ValidationInfo) -> str:
        allow_legacy = bool((info.context or {}).get("allow_legacy_tenant"))
        return _normalize_uuid_text(
            value,
            field_name="tenant_uuid",
            allow_empty=False,
            allow_legacy=allow_legacy,
        )

    # Kiểm tra auth_tenant_uuid và directory_source_uuid rỗng hoặc là UUID hợp lệ.
    @field_validator("auth_tenant_uuid", "directory_source_uuid")
    @classmethod
    def validate_optional_uuid(cls, value: object, info: ValidationInfo) -> str:
        allow_legacy = info.field_name == "auth_tenant_uuid" and bool((info.context or {}).get("allow_legacy_tenant"))
        return _normalize_uuid_text(
            value,
            field_name=info.field_name,
            allow_empty=True,
            allow_legacy=allow_legacy,
        )

    # Từ chối boolean trước khi Pydantic ép kiểu số cho dải máy lẻ và độ dài số máy lẻ.
    @field_validator("extension_min", "extension_max", "extension_digits", mode="before")
    @classmethod
    def reject_boolean_ints(cls, value: object) -> object:
        return _reject_bool_int(value)

    # Chuẩn hóa chuỗi danh sách template SIP của site.
    @field_validator("template_labels")
    @classmethod
    def validate_template_labels(cls, value: object) -> str:
        return str(value or "").strip()

    # Kiểm tra dải máy lẻ 1 <= min <= max <= 999999 và suy luận extension_digits (4 hoặc 5) nếu chưa chỉ định.
    @model_validator(mode="after")
    def validate_ranges_and_digits(self):
        if not 1 <= self.extension_min <= self.extension_max <= 999999:
            raise ValueError("Dải máy lẻ của site không hợp lệ (1 <= min <= max <= 999999).")
        if self.extension_digits is None:
            self.extension_digits = 5 if (self.extension_min >= 10000 or self.extension_max >= 10000) else 4
        elif self.extension_digits not in (4, 5):
            raise ValueError("extension_digits của site chỉ hỗ trợ 4 hoặc 5.")
        return self


class Settings(BaseSettings):
    """Nạp và kiểm tra cấu hình IdP, Wazo, Redis và PostgreSQL của backend."""
    model_config = SettingsConfigDict(env_prefix="SMARTCALL_", env_file=ROOT / ".env", extra="ignore", hide_input_in_errors=True)
    public_origin: str = "http://localhost:8800"
    idp_issuer: str = ""
    idp_client_id: str = ""
    idp_client_secret: str = ""
    idp_discovery_url: str = ""
    idp_jwks_uri: str = ""
    idp_scope: str = "openid"
    idp_pkce_enabled: bool = True
    idp_require_verified_email: bool = False
    idp_log_claim_schema: bool = False
    allowed_email_domains: str = "samsung.com"
    redis_url: str = "redis://localhost:6379/0"
    redis_prefix: str = "smartcall"
    session_ttl: int = 3600
    admin_session_ttl: int = Field(default=43200, ge=60, le=86400)
    tls_ca_file: str = ""
    wazo_tls_ca_file: str = ""
    wazo_account_password_key: SecretStr = SecretStr("")
    wazo_url: str = "https://107.126.11.126:9443"
    auth_aes_key_base64: SecretStr = SecretStr("")
    auth_payload_max_ttl_seconds: int = Field(default=60, ge=1, le=300)
    wazo_admin_username: str = ""
    wazo_admin_password: str = ""
    wazo_tenant_uuid: str = ""
    wazo_auth_tenant_uuid: str = ""
    wazo_provisioning_enabled: bool = True
    wazo_context: str = "internal"
    wazo_template_labels: str = "global,webrtc"
    wazo_extension_min: int = 1000
    wazo_extension_max: int = 9999
    wazo_existing_password_login: bool = False
    wazo_sso_auto_link_old_issuer: bool = False
    sso_approval_required: bool = False
    approval_contact_text: str = "quản trị viên hệ thống"
    super_admin_emails: str = ""
    avatar_base_url: str = "http://oneai.sdv.com"
    avatar_tls_verify: bool = True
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
    sites_json: str = ""
    default_site: str = ""
    host: str = "127.0.0.1"
    port: int = Field(default=8801, ge=1, le=65535)
    reload: bool = True
    apk_storage_dir: Path = ROOT / "data" / "apk"
    apk_allowed_package: str = ""
    apk_signer_sha256: str = ""
    apk_apksigner: str = "apksigner"
    apk_apkanalyzer: str = "apkanalyzer"
    apk_scan_command: str = ""
    apk_max_size_bytes: int = Field(default=200 * 1024 * 1024, ge=1)

    _cached_sites_raw: str | None = PrivateAttr(default=None)
    _cached_sites: tuple[SiteConfig, ...] | None = PrivateAttr(default=None)

    # Chặn giá trị boolean lọt vào SMARTCALL_ADMIN_SESSION_TTL và fallback về 43200 giây (12 giờ) khi bỏ trống.
    @field_validator("admin_session_ttl", mode="before")
    @classmethod
    def validate_admin_session_ttl(cls, value: object) -> object:
        # Biến môi trường để trống vẫn phải khởi động được bằng mặc định 12 giờ thay vì lỗi parse int; bool bị chặn vì isinstance(True, int).
        if value is None or (isinstance(value, str) and not value.strip()):
            return 43200
        return _reject_bool_int(value)

    # Chuẩn hóa địa chỉ bind Uvicorn; fallback về 127.0.0.1 nếu để trống và chặn khoảng trắng/ký tự điều khiển.
    @field_validator("host", mode="before")
    @classmethod
    def validate_host(cls, value: object) -> str:
        if value is None or (isinstance(value, str) and not value.strip()):
            return "127.0.0.1"
        candidate = str(value).strip()
        if any(char.isspace() or ord(char) < 32 for char in candidate):
            raise ValueError("SMARTCALL_HOST không được chứa khoảng trắng hoặc ký tự điều khiển.")
        return candidate

    # Chặn giá trị boolean lọt vào SMARTCALL_PORT và fallback về 8801 khi biến môi trường bỏ trống.
    @field_validator("port", mode="before")
    @classmethod
    def validate_port(cls, value: object) -> object:
        if isinstance(value, str) and not value.strip():
            return 8801
        return _reject_bool_int(value)

    # Giữ mặc định reload=True khi SMARTCALL_RELOAD để trống; các giá trị boolean hợp lệ để Pydantic xử lý.
    @field_validator("reload", mode="before")
    @classmethod
    def validate_reload(cls, value: object) -> object:
        if value is None or (isinstance(value, str) and not value.strip()):
            return True
        return value

    # Chuẩn hóa thư mục lưu APK; nếu biến môi trường để trống thì dùng mặc định backend/data/apk.
    @field_validator("apk_storage_dir", mode="before")
    @classmethod
    def validate_apk_storage_dir(cls, value: object) -> Path:
        if value is None or (isinstance(value, str) and not value.strip()):
            return (ROOT / "data" / "apk").resolve()
        candidate = Path(str(value).strip()).expanduser()
        # Đường dẫn tương đối được neo theo thư mục backend/ để không phụ thuộc cwd lúc chạy uvicorn.
        if not candidate.is_absolute():
            candidate = ROOT / candidate
        return candidate.resolve()

    # Chặn giá trị boolean và fallback mặc định 200 MB nếu biến môi trường giới hạn APK bị bỏ trống.
    @field_validator("apk_max_size_bytes", mode="before")
    @classmethod
    def validate_apk_max_size_bytes(cls, value: object) -> object:
        if isinstance(value, str) and not value.strip():
            return 200 * 1024 * 1024
        return _reject_bool_int(value)

    # Xóa sites_json mặc định từ .env khi caller truyền trực tiếp wazo_* qua Python kwargs để giữ cô lập cho unit test đơn site.
    def __init__(self, **values):
        # Nếu bỏ qua guard này, lời gọi như Settings(wazo_tenant_uuid="...") sẽ vô tình nạp SMARTCALL_SITES_JSON trong backend/.env.
        if "sites_json" not in values and any(field in values for field in _SINGLE_SITE_KWARGS):
            values["sites_json"] = ""
            if "default_site" not in values:
                values["default_site"] = ""
        elif "sites_json" in values and "default_site" not in values:
            values["default_site"] = ""
        super().__init__(**values)

    # Chặn URL/số máy lẻ/cấu hình multi-site sai trước khi có request cấp phát.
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
        self.approval_contact_text = str(self.approval_contact_text or "").strip() or "quản trị viên hệ thống"
        bootstrap_emails = (part for part in self.super_admin_emails.split(",") if part.strip())
        self.super_admin_emails = ",".join(dict.fromkeys(
            normalize_admin_email(email, self.allowed_email_domains) for email in bootstrap_emails
        ))
        self.public_origin = self.public_origin.rstrip("/")
        self.wazo_url = self.wazo_url.rstrip("/")

        self.default_site = str(self.default_site or "").strip().lower()
        if self.default_site and not _SITE_KEY_RE.fullmatch(self.default_site):
            raise ValueError("SMARTCALL_DEFAULT_SITE phải khớp ^[a-z0-9_-]{1,32}$.")
        self.sites_json = str(self.sites_json or "").strip()
        if self.sites_json:
            parsed_sites = self._parse_sites_json()
            if self.default_site and not any(site.key == self.default_site for site in parsed_sites):
                raise ValueError("SMARTCALL_DEFAULT_SITE không khớp site nào trong SMARTCALL_SITES_JSON.")
            self._cached_sites_raw = self.sites_json
            self._cached_sites = parsed_sites
        else:
            self._cached_sites_raw = None
            self._cached_sites = None
        return self

    # Giải mã và kiểm định danh sách site từ SMARTCALL_SITES_JSON (khác rỗng, không trùng key và không trùng tenant_uuid).
    def _parse_sites_json(self) -> tuple[SiteConfig, ...]:
        try:
            raw_list = json.loads(self.sites_json)
        except (TypeError, ValueError) as error:
            raise ValueError("SMARTCALL_SITES_JSON phải là chuỗi JSON hợp lệ.") from error
        if not isinstance(raw_list, list) or not raw_list:
            raise ValueError("SMARTCALL_SITES_JSON phải là mảng JSON chứa ít nhất một site.")
        sites = []
        seen_keys = set()
        seen_tenants = set()
        for item in raw_list:
            if not isinstance(item, dict):
                raise ValueError("Mỗi phần tử trong SMARTCALL_SITES_JSON phải là object JSON.")
            site = SiteConfig.model_validate(item)
            if site.key in seen_keys:
                raise ValueError(f"Trùng khóa site '{site.key}' trong SMARTCALL_SITES_JSON.")
            if site.tenant_uuid in seen_tenants:
                raise ValueError(f"Trùng tenant_uuid '{site.tenant_uuid}' trong SMARTCALL_SITES_JSON.")
            seen_keys.add(site.key)
            seen_tenants.add(site.tenant_uuid)
            sites.append(site)
        return tuple(sites)

    # Dựng site từ cấu hình tổng đài đơn cũ để dùng cho API v1 và triển khai chưa khai báo nhiều site.
    def legacy_site_config(self) -> SiteConfig:
        clean_default = str(self.default_site or "").strip().lower()
        key = clean_default if clean_default and _SITE_KEY_RE.fullmatch(clean_default) else "default"
        label = clean_default.upper() if clean_default else "Mặc định"
        return SiteConfig.model_validate(
            {
                "key": key,
                "label": label,
                "wazo_url": self.wazo_url,
                "tenant_uuid": self.wazo_tenant_uuid,
                "auth_tenant_uuid": self.wazo_auth_tenant_uuid,
                "context": self.wazo_context or "internal",
                "extension_min": self.wazo_extension_min,
                "extension_max": self.wazo_extension_max,
                "extension_digits": None,
                "template_labels": self.wazo_template_labels,
                "directory_source_uuid": self.wazo_directory_source_uuid,
                "default_for_app": True,
            },
            context={"allow_legacy_tenant": True},
        )

    # Trả tuple các SiteConfig đang hoạt động: dùng SMARTCALL_SITES_JSON nếu có, ngược lại dựng động site fallback từ wazo_*.
    def get_sites(self) -> tuple[SiteConfig, ...]:
        raw = str(self.sites_json or "").strip()
        if raw:
            if self._cached_sites is not None and self._cached_sites_raw == raw:
                return self._cached_sites
            parsed = self._parse_sites_json()
            self._cached_sites_raw = raw
            self._cached_sites = parsed
            return parsed
        return (self.legacy_site_config(),)

    # Tìm cấu hình site theo key (không phân biệt hoa thường và khoảng trắng); trả None nếu không có hoặc key rỗng.
    def site_by_key(self, key: str) -> SiteConfig | None:
        clean_key = str(key or "").strip().lower()
        if not clean_key:
            return None
        for site in self.get_sites():
            if site.key == clean_key:
                return site
        return None

    # Tìm cấu hình site theo tenant_uuid (không phân biệt hoa thường); trả None nếu tenant_uuid rỗng hoặc không khớp.
    def site_by_tenant(self, tenant_uuid: str) -> SiteConfig | None:
        clean_tenant = str(tenant_uuid or "").strip().lower()
        # Không đối chiếu tenant rỗng để tránh khớp nhầm vào site fallback khi wazo_tenant_uuid chưa thiết lập.
        if not clean_tenant:
            return None
        for site in self.get_sites():
            if site.tenant_uuid.lower() == clean_tenant:
                return site
        return None

    # Chọn site mặc định theo SMARTCALL_DEFAULT_SITE, kế tiếp site có default_for_app=True, cuối cùng là site đầu tiên.
    def default_site_config(self) -> SiteConfig:
        sites = self.get_sites()
        if self.default_site:
            matched = self.site_by_key(self.default_site)
            if matched is not None:
                return matched
        for site in sites:
            if site.default_for_app:
                return site
        return sites[0]

    # Kiểm tra xem có ít nhất một site cấu hình nguồn danh bạ nội bộ PostgreSQL qua directory_source_uuid hay không.
    def has_postgres_directory_site(self) -> bool:
        return any(bool(site.directory_source_uuid) for site in self.get_sites())

    # URL backend nhận code; phải đăng ký chính xác giá trị này ở IdP.
    @property
    def callback_uri(self):
        return self.public_origin + "/api/auth/callback"

    # Cookie HTTPS được bật Secure; localhost HTTP là môi trường thử riêng.
    @property
    def secure_cookie(self):
        return self.public_origin.startswith("https://")
