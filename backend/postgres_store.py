"""Quản lý pool PostgreSQL đọc-ghi và schema nghiệp vụ SmartCall qua asyncpg."""
import asyncio
from contextlib import asynccontextmanager
import json
import logging
import re
import secrets

import asyncpg

from wazo_directory_db import (
    _DB_ERRORS,
    _RESET_POOL_ERRORS,
    _AsyncpgPoolLifecycle,
    _accepts_timeout_kwarg,
    _clean_text,
)

logger = logging.getLogger(__name__)

_SCHEMA_NAME_RE = re.compile(r"^[a-zA-Z_][a-zA-Z0-9_]*$")


class StorageDatabaseUnavailable(Exception):
    """Ngoại lệ khi PostgreSQL lưu trữ nghiệp vụ chưa sẵn sàng hoặc truy vấn thất bại."""


class StorageConflictError(Exception):
    """Ngoại lệ khi thao tác ghi vi phạm ràng buộc duy nhất hoặc xung đột danh tính."""


_QUERY_FAILURE_ERRORS = (
    asyncpg.DataError,
    asyncpg.InsufficientPrivilegeError,
    asyncpg.PostgresSyntaxError,
)


# Phân biệt lỗi dữ liệu/truy vấn SQL với lỗi mất kết nối thực sự tới PostgreSQL.
def _db_error_message(error: Exception) -> str:
    if isinstance(error, _QUERY_FAILURE_ERRORS):
        return f"Truy vấn PostgreSQL SmartCall thất bại ({type(error).__name__})."
    return "Không kết nối được cơ sở dữ liệu SmartCall PostgreSQL."


# Loại bỏ byte NUL (0x00) trước khi truyền chuỗi vào truy vấn/lưu trữ PostgreSQL UTF8.
def clean_pg_text(value: object) -> str:
    if value is None:
        return ""
    return str(value).replace("\x00", "")


# Tách chuỗi identity dạng JSON mới hoặc dạng cũ chứa NUL thành (issuer, subject, has_pair).
def _parse_identity_pair(identity: object) -> tuple[str, str, bool]:
    text = "" if identity is None else str(identity)
    if not text:
        return "", "", False
    if text.startswith("["):
        try:
            parsed = json.loads(text)
        except (TypeError, ValueError):
            parsed = None
        if isinstance(parsed, list) and len(parsed) == 2 and all(isinstance(part, str) for part in parsed):
            return clean_pg_text(parsed[0]), clean_pg_text(parsed[1]), True
    if "\x00" in text:
        issuer, _, subject = text.partition("\x00")
        return clean_pg_text(issuer), clean_pg_text(subject), True
    return clean_pg_text(text), "", False


# Mã hóa cặp (issuer, subject) thành chuỗi JSON ASCII an toàn cho PostgreSQL, không chứa byte NUL.
def encode_identity(issuer: object, subject: object) -> str:
    return json.dumps(
        [clean_pg_text(issuer), clean_pg_text(subject)],
        separators=(",", ":"),
        ensure_ascii=True,
    )


# Tách chuỗi identity (JSON hoặc dạng cũ iss\0sub) thành cặp (issuer, subject).
def split_identity(identity: object) -> tuple[str, str]:
    issuer, subject, _ = _parse_identity_pair(identity)
    return issuer, subject


# Chuẩn hóa mọi định dạng identity thành chuỗi không chứa NUL trước khi lưu hoặc truy vấn PostgreSQL.
def normalize_pg_identity(identity: object) -> str:
    issuer, subject, has_pair = _parse_identity_pair(identity)
    if has_pair:
        return encode_identity(issuer, subject)
    return issuer


# Kiểm tra chặt tên schema trước khi ghép vào câu SQL cố định để chặn SQL injection.
def validate_pg_schema(schema: str) -> str:
    clean_schema = _clean_text(schema)
    if not _SCHEMA_NAME_RE.fullmatch(clean_schema):
        raise ValueError("PG_SCHEMA chỉ được chứa chữ cái, chữ số và dấu gạch dưới, không bắt đầu bằng chữ số.")
    return clean_schema


# Tách số dòng bị tác động từ chuỗi command tag của asyncpg (vd. 'UPDATE 1', 'DELETE 1').
def affected_rows(command_status) -> int:
    if isinstance(command_status, int):
        return command_status
    if not isinstance(command_status, str):
        return 0
    parts = command_status.strip().split()
    if not parts:
        return 0
    try:
        return int(parts[-1])
    except ValueError:
        return 0


# Tạo danh sách câu DDL cố định theo schema đã xác thực cho các bảng nghiệp vụ bắt buộc.
def _build_schema_statements(schema: str) -> tuple[str, ...]:
    valid_schema = validate_pg_schema(schema)
    return (
        f"""CREATE TABLE IF NOT EXISTS {valid_schema}.identities (
            identity TEXT NOT NULL,
            tenant TEXT NOT NULL,
            user_uuid TEXT NOT NULL,
            username TEXT NOT NULL,
            managed BOOLEAN NOT NULL DEFAULT FALSE,
            PRIMARY KEY(identity, tenant),
            UNIQUE(tenant, user_uuid)
        )""".strip(),
        f"""CREATE TABLE IF NOT EXISTS {valid_schema}.directory_employee_ids (
            tenant TEXT NOT NULL,
            user_uuid TEXT NOT NULL,
            employee_id TEXT NOT NULL,
            PRIMARY KEY(tenant, user_uuid)
        )""".strip(),
        f"""CREATE TABLE IF NOT EXISTS {valid_schema}.sso_registration_requests (
            email TEXT NOT NULL,
            tenant TEXT NOT NULL,
            name TEXT NOT NULL,
            firstname TEXT NOT NULL DEFAULT '',
            lastname TEXT NOT NULL DEFAULT '',
            department TEXT NOT NULL DEFAULT '',
            employee_id TEXT NOT NULL DEFAULT '',
            identity TEXT NOT NULL DEFAULT '',
            approved BOOLEAN NOT NULL DEFAULT FALSE,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            approved_at TEXT NOT NULL DEFAULT '',
            approved_by TEXT NOT NULL DEFAULT '',
            PRIMARY KEY(tenant, email)
        )""".strip(),
        f"""CREATE TABLE IF NOT EXISTS {valid_schema}.sso_registration_rejections (
            id TEXT PRIMARY KEY,
            tenant TEXT NOT NULL,
            email TEXT NOT NULL,
            name TEXT NOT NULL,
            department TEXT NOT NULL DEFAULT '',
            employee_id TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL,
            rejected_at TEXT NOT NULL,
            rejected_by TEXT NOT NULL
        )""".strip(),
        f"CREATE INDEX IF NOT EXISTS registration_rejections_tenant_time ON {valid_schema}.sso_registration_rejections (tenant, rejected_at DESC, id)",
        f"""CREATE TABLE IF NOT EXISTS {valid_schema}.saved_call_groups (
            id TEXT PRIMARY KEY,
            tenant TEXT NOT NULL,
            owner TEXT NOT NULL,
            name TEXT NOT NULL,
            members TEXT NOT NULL
        )""".strip(),
        f"CREATE INDEX IF NOT EXISTS call_groups_owner ON {valid_schema}.saved_call_groups(tenant, owner)",
        f"""CREATE TABLE IF NOT EXISTS {valid_schema}.user_site_assignments (
            identity TEXT PRIMARY KEY,
            email TEXT NOT NULL DEFAULT '',
            site_key TEXT NOT NULL,
            tenant_uuid TEXT NOT NULL,
            user_uuid TEXT NOT NULL DEFAULT '',
            status TEXT NOT NULL DEFAULT 'active',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )""".strip(),
        f"CREATE INDEX IF NOT EXISTS user_site_assignments_tenant_email ON {valid_schema}.user_site_assignments (tenant_uuid, email)",
        f"CREATE INDEX IF NOT EXISTS user_site_assignments_site_key ON {valid_schema}.user_site_assignments (site_key)",
        f"""CREATE TABLE IF NOT EXISTS {valid_schema}.app_package_sites (
            package_name TEXT PRIMARY KEY,
            site_key TEXT NOT NULL
        )""".strip(),
        f"""INSERT INTO {valid_schema}.app_package_sites (package_name, site_key)
            VALUES ('com.display.launchv1', 'v1')
            ON CONFLICT (package_name) DO NOTHING""".strip(),
        f"""INSERT INTO {valid_schema}.app_package_sites (package_name, site_key)
            VALUES ('com.display.launchv3', 'v3')
            ON CONFLICT (package_name) DO NOTHING""".strip(),
        f"""CREATE TABLE IF NOT EXISTS {valid_schema}.site_change_requests (
            id TEXT PRIMARY KEY,
            identity TEXT NOT NULL,
            email TEXT NOT NULL,
            name TEXT NOT NULL DEFAULT '',
            firstname TEXT NOT NULL DEFAULT '',
            lastname TEXT NOT NULL DEFAULT '',
            department TEXT NOT NULL DEFAULT '',
            employee_id TEXT NOT NULL DEFAULT '',
            from_site TEXT NOT NULL,
            to_site TEXT NOT NULL,
            reason TEXT NOT NULL DEFAULT '',
            status TEXT NOT NULL DEFAULT 'pending',
            error_detail TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            reviewed_at TEXT NOT NULL DEFAULT '',
            reviewed_by TEXT NOT NULL DEFAULT ''
        )""".strip(),
        f"CREATE UNIQUE INDEX IF NOT EXISTS site_change_open_identity ON {valid_schema}.site_change_requests (identity) WHERE status IN ('pending', 'migration_partial')",
        f"""CREATE TABLE IF NOT EXISTS {valid_schema}.admin_users (
            email TEXT PRIMARY KEY,
            role TEXT NOT NULL DEFAULT 'admin' CHECK (role IN ('admin', 'super_admin')),
            grant_id TEXT NOT NULL DEFAULT md5(random()::text || clock_timestamp()::text),
            created_by TEXT NOT NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
        )""".strip(),
        # Dọn các cột dư từ thiết kế liên kết subject cũ; cột enabled được xử lý trong _initialize_schema sau khi xóa dòng đã thu hồi.
        f"ALTER TABLE {valid_schema}.admin_users DROP COLUMN IF EXISTS issuer",
        f"ALTER TABLE {valid_schema}.admin_users DROP COLUMN IF EXISTS subject",
        # Bổ sung mã đợt cấp quyền để vô hiệu hóa cookie cũ nếu tài khoản bị xóa rồi tạo lại ngay sau đó.
        f"ALTER TABLE {valid_schema}.admin_users ADD COLUMN IF NOT EXISTS grant_id TEXT NOT NULL DEFAULT md5(random()::text || clock_timestamp()::text)",
        f"""CREATE TABLE IF NOT EXISTS {valid_schema}.app_releases (
            id TEXT PRIMARY KEY,
            version_code INTEGER NOT NULL,
            version_name TEXT NOT NULL,
            file_name TEXT NOT NULL,
            original_name TEXT NOT NULL DEFAULT '',
            file_size BIGINT NOT NULL,
            sha256 TEXT NOT NULL,
            release_notes TEXT NOT NULL DEFAULT '',
            force_update BOOLEAN NOT NULL DEFAULT FALSE,
            created_by TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL
        )""".strip(),
        f"CREATE INDEX IF NOT EXISTS app_releases_created_at ON {valid_schema}.app_releases (created_at DESC, id DESC)",
        f"""CREATE TABLE IF NOT EXISTS {valid_schema}.web_usage_events (
            event_date DATE NOT NULL,
            site_key TEXT NOT NULL,
            actor_hash TEXT NOT NULL,
            event_kind TEXT NOT NULL CHECK (event_kind IN ('visit', 'online')),
            visit_id TEXT NOT NULL,
            PRIMARY KEY (event_date, site_key, actor_hash, event_kind, visit_id)
        )""".strip(),
        f"""CREATE UNIQUE INDEX IF NOT EXISTS web_usage_visit_once
            ON {valid_schema}.web_usage_events (site_key, actor_hash, visit_id)
            WHERE event_kind = 'visit'""".strip(),
        # Bổ sung nguồn và mã tài khoản chung, giữ nguyên các lượt Web đã ghi.
        f"""ALTER TABLE {valid_schema}.web_usage_events
            ADD COLUMN IF NOT EXISTS platform TEXT NOT NULL DEFAULT 'web'""".strip(),
        f"ALTER TABLE {valid_schema}.web_usage_events ADD COLUMN IF NOT EXISTS account_hash TEXT",
        f"ALTER TABLE {valid_schema}.web_usage_events ADD COLUMN IF NOT EXISTS web_seen BOOLEAN NOT NULL DEFAULT FALSE",
        f"""CREATE TABLE IF NOT EXISTS {valid_schema}.usage_account_slots (
            account_key TEXT PRIMARY KEY,
            slot INTEGER GENERATED ALWAYS AS IDENTITY UNIQUE
        )""".strip(),
        f"""CREATE TABLE IF NOT EXISTS {valid_schema}.usage_daily (
            event_date DATE NOT NULL,
            site_key TEXT NOT NULL,
            web_visits BIGINT NOT NULL,
            android_logins BIGINT NOT NULL,
            online_bitmap BYTEA NOT NULL,
            web_bitmap BYTEA NOT NULL,
            PRIMARY KEY (event_date, site_key)
        )""".strip(),
        f"""ALTER TABLE {valid_schema}.usage_daily
            ADD COLUMN IF NOT EXISTS total_accounts BIGINT,
            ADD COLUMN IF NOT EXISTS accounts_sampled_at TIMESTAMPTZ""".strip(),
        f"""CREATE TABLE IF NOT EXISTS {valid_schema}.usage_web_visit_receipts (
            visit_key BYTEA PRIMARY KEY,
            event_date DATE NOT NULL
        )""".strip(),
        f"CREATE INDEX IF NOT EXISTS usage_web_visit_receipts_date ON {valid_schema}.usage_web_visit_receipts (event_date)",
    )


# Thực thi phương thức asyncpg/fake pool có truyền timeout nếu chữ ký hỗ trợ và ép hạn chờ tổng.
async def _invoke_with_timeout(method_fn, *args, timeout: float):
    kwargs = {"timeout": timeout} if _accepts_timeout_kwarg(method_fn) else {}
    return await asyncio.wait_for(method_fn(*args, **kwargs), timeout=timeout)


class _QueryExecutor:
    """Bọc Connection hoặc pool giả lập để thống nhất timeout và các helper truy vấn."""

    # Giữ target thực thi và ngưỡng timeout của một thao tác hoặc giao dịch.
    def __init__(self, target, timeout: float):
        self._target = target
        self._timeout = timeout

    # Trả về toàn bộ các dòng khớp câu SELECT tham số hóa.
    async def fetch(self, query: str, *args) -> list:
        return await _invoke_with_timeout(self._target.fetch, query, *args, timeout=self._timeout)

    # Trả về dòng đầu tiên hoặc None; tương thích cả pool giả lập chỉ có fetch().
    async def fetchrow(self, query: str, *args):
        fetchrow_fn = getattr(self._target, "fetchrow", None)
        if callable(fetchrow_fn):
            return await _invoke_with_timeout(fetchrow_fn, query, *args, timeout=self._timeout)
        rows = await self.fetch(query, *args)
        return rows[0] if rows else None

    # Thực thi câu INSERT/UPDATE/DELETE/DDL và trả command tag của PostgreSQL.
    async def execute(self, query: str, *args) -> str:
        return await _invoke_with_timeout(self._target.execute, query, *args, timeout=self._timeout)

    # Chạy hàng loạt tham số qua executemany hoặc tuần tự trong giao dịch nếu fake pool chưa hỗ trợ.
    async def executemany(self, query: str, args_seq) -> None:
        items = list(args_seq or ())
        if not items:
            return
        executemany_fn = getattr(self._target, "executemany", None)
        if callable(executemany_fn):
            await _invoke_with_timeout(executemany_fn, query, items, timeout=self._timeout)
            return
        for params in items:
            await self.execute(query, *params)


class PostgresAppDB(_AsyncpgPoolLifecycle):
    """Quản lý pool asyncpg đọc-ghi trên schema riêng của SmartCall và đảm bảo bảng tồn tại."""

    _pool_error_cls = StorageDatabaseUnavailable
    _pool_logger = logger
    _pool_target_label = "SmartCall"
    _pool_read_only = False
    _pool_unavailable_message = "Không kết nối được cơ sở dữ liệu SmartCall PostgreSQL."

    # Khởi tạo cấu hình schema, khóa đồng bộ pool/schema và tùy chọn pool_factory cho kiểm thử.
    def __init__(self, settings, *, pool_factory=None):
        super().__init__(settings, pool_factory=pool_factory or asyncpg.create_pool)
        self.schema = validate_pg_schema(getattr(settings, "pg_schema", "smartcall"))
        self._schema_statements = _build_schema_statements(self.schema)
        self._bootstrap_admins = []
        if getattr(settings, "super_admin_emails", ""):
            self._bootstrap_admins = [(email,) for email in settings.super_admin_emails.split(",") if email]
        self._schema_lock = asyncio.Lock()
        self._schema_ready = False

    # Đặt lại cờ sẵn sàng schema khi pool đóng hoặc bị reset để lần nối lại tạo/kiểm tra lại bảng.
    def _on_pool_cleared(self) -> None:
        self._schema_ready = False

    # Mở pool và khởi tạo schema khi backend lên; ghi cảnh báo an toàn nếu DB tạm chưa kết nối được.
    async def start(self) -> None:
        try:
            await self.ensure_schema()
        except StorageDatabaseUnavailable as error:
            reason = self._last_error or type(error).__name__
            logger.warning(
                "Chưa kết nối được PostgreSQL SmartCall khi khởi động; sẽ kết nối lại khi có yêu cầu (%s).",
                reason,
            )

    # Trả thông tin chẩn đoán kết nối hiện tại mà tuyệt đối không lộ mật khẩu DB.
    def pool_status(self) -> dict:
        base = self._base_pool_status()
        return {
            "schema": self.schema,
            "configured": base["configured"],
            "connected": base["connected"],
            "schema_ready": self._schema_ready,
            **{key: value for key, value in base.items() if key not in ("configured", "connected")},
        }

    # Tạo bảng, chỉ mục và cấp danh sách quản trị ban đầu trong cùng bước khởi tạo pool.
    async def _initialize_schema(self, target, timeout: float) -> None:
        executor = _QueryExecutor(target, timeout)
        for statement in self._schema_statements:
            await executor.execute(statement)
        # Ghi nhận và xóa các tài khoản từng bị thu hồi (enabled = FALSE) trước khi bỏ cột enabled để không làm sống lại quyền khi nâng cấp DB cũ.
        enabled_columns = await executor.fetch(
            """SELECT column_name
               FROM information_schema.columns
               WHERE table_schema = $1
                 AND table_name = 'admin_users'
                 AND column_name = 'enabled'""",
            self.schema.lower(),
        )
        revoked_emails: set[str] = set()
        if enabled_columns:
            # Đọc trước email bị thu hồi để bước bootstrap từ .env ngay bên dưới không cấp lại đúng người vừa xóa nếu bảng hết super_admin.
            revoked_rows = await executor.fetch(
                f"""SELECT email
                    FROM {self.schema}.admin_users
                    WHERE enabled = FALSE"""
            )
            revoked_emails = {
                str(row["email"]).strip().casefold()
                for row in revoked_rows
                if row and row["email"]
            }
            await executor.execute(
                f"""DELETE FROM {self.schema}.admin_users
                    WHERE enabled = FALSE"""
            )
            await executor.execute(
                f"ALTER TABLE {self.schema}.admin_users DROP COLUMN IF EXISTS enabled"
            )
        # Chỉ seed danh sách siêu quản trị ban đầu từ .env khi bảng chưa có bất kỳ super_admin nào (và bỏ qua email vừa thu hồi khi nâng cấp).
        # Nhờ vậy, tài khoản .env bị xóa trên giao diện (khi vẫn còn super_admin khác) không bị tự động tạo lại khi backend khởi động lại.
        if self._bootstrap_admins:
            existing_supers = await executor.fetch(
                f"""SELECT email
                    FROM {self.schema}.admin_users
                    WHERE role = 'super_admin'"""
            )
            if not existing_supers:
                bootstrap_rows = [
                    (email, secrets.token_urlsafe(24))
                    for (email,) in self._bootstrap_admins
                    if str(email).strip().casefold() not in revoked_emails
                ]
                if bootstrap_rows:
                    await executor.executemany(
                        f"""INSERT INTO {self.schema}.admin_users (email, role, grant_id, created_by)
                            VALUES ($1, 'super_admin', $2, 'env')
                            ON CONFLICT (email) DO NOTHING""",
                        bootstrap_rows,
                    )

    # Đảm bảo schema và quyền khởi tạo sẵn sàng một lần cho vòng đời pool hiện tại.
    async def ensure_schema(self) -> None:
        if self._schema_ready and self._pool is not None:
            return
        async with self._schema_lock:
            if self._schema_ready and self._pool is not None:
                return
            pool = await self._acquire_pool()
            timeout = self._pg_timeout_seconds()
            try:
                if callable(getattr(pool, "acquire", None)):
                    acquire_kwargs = {"timeout": timeout} if _accepts_timeout_kwarg(pool.acquire) else {}
                    async with pool.acquire(**acquire_kwargs) as conn:
                        if callable(getattr(conn, "transaction", None)):
                            async with conn.transaction():
                                await self._initialize_schema(conn, timeout)
                        else:
                            await self._initialize_schema(conn, timeout)
                else:
                    await self._initialize_schema(pool, timeout)
            except _DB_ERRORS as error:
                self._last_error = type(error).__name__
                logger.warning("Khởi tạo schema PostgreSQL SmartCall thất bại (%s).", self._last_error)
                if isinstance(error, _RESET_POOL_ERRORS):
                    await self._reset_pool(pool)
                raise StorageDatabaseUnavailable("Không khởi tạo được schema PostgreSQL SmartCall.") from None
            self._last_error = ""
            self._schema_ready = True

    # Mở giao dịch nguyên tử; tự chuẩn hóa UniqueViolationError thành StorageConflictError và lỗi kết nối thành 503.
    @asynccontextmanager
    async def transaction(self):
        await self.ensure_schema()
        pool = await self._acquire_pool()
        timeout = self._pg_timeout_seconds()
        try:
            if callable(getattr(pool, "acquire", None)):
                acquire_kwargs = {"timeout": timeout} if _accepts_timeout_kwarg(pool.acquire) else {}
                async with pool.acquire(**acquire_kwargs) as conn:
                    if callable(getattr(conn, "transaction", None)):
                        async with conn.transaction():
                            yield _QueryExecutor(conn, timeout)
                    else:
                        yield _QueryExecutor(conn, timeout)
            else:
                yield _QueryExecutor(pool, timeout)
        except asyncpg.UniqueViolationError as error:
            self._last_error = type(error).__name__
            raise StorageConflictError("Dữ liệu bị trùng ràng buộc duy nhất trong cơ sở dữ liệu.") from None
        except _DB_ERRORS as error:
            self._last_error = type(error).__name__
            logger.warning("Giao dịch PostgreSQL SmartCall thất bại (%s).", self._last_error)
            if isinstance(error, _RESET_POOL_ERRORS) and not isinstance(error, _QUERY_FAILURE_ERRORS):
                await self._reset_pool(pool)
            raise StorageDatabaseUnavailable(_db_error_message(error)) from None
        self._last_error = ""

    # Chạy một thao tác đơn lẻ trên pool (hoặc connection mượn từ pool) và chuẩn hóa lỗi PostgreSQL.
    async def _run_on_pool(self, method_name: str, query: str, *args):
        await self.ensure_schema()
        pool = await self._acquire_pool()
        timeout = self._pg_timeout_seconds()
        try:
            direct_method = getattr(pool, method_name, None)
            # Ưu tiên gọi thẳng trên pool nếu có; fallback sang acquire() cho fake pool chỉ cài trên connection.
            if callable(direct_method) or (
                method_name == "fetchrow" and callable(getattr(pool, "fetch", None))
            ):
                executor = _QueryExecutor(pool, timeout)
                result = await getattr(executor, method_name)(query, *args)
            elif callable(getattr(pool, "acquire", None)):
                acquire_kwargs = {"timeout": timeout} if _accepts_timeout_kwarg(pool.acquire) else {}
                async with pool.acquire(**acquire_kwargs) as conn:
                    executor = _QueryExecutor(conn, timeout)
                    result = await getattr(executor, method_name)(query, *args)
            else:
                raise StorageDatabaseUnavailable("Pool PostgreSQL không hỗ trợ thao tác truy vấn yêu cầu.")
        except asyncpg.UniqueViolationError as error:
            self._last_error = type(error).__name__
            raise StorageConflictError("Dữ liệu bị trùng ràng buộc duy nhất trong cơ sở dữ liệu.") from None
        except _DB_ERRORS as error:
            self._last_error = type(error).__name__
            logger.warning("Truy vấn PostgreSQL SmartCall thất bại (%s).", self._last_error)
            if isinstance(error, _RESET_POOL_ERRORS) and not isinstance(error, _QUERY_FAILURE_ERRORS):
                await self._reset_pool(pool)
            raise StorageDatabaseUnavailable(_db_error_message(error)) from None
        self._last_error = ""
        return result

    # Trả về toàn bộ các bản ghi khớp truy vấn SELECT tham số hóa.
    async def fetch(self, query: str, *args) -> list:
        return await self._run_on_pool("fetch", query, *args)

    # Trả về bản ghi đầu tiên khớp truy vấn SELECT tham số hóa hoặc None.
    async def fetchrow(self, query: str, *args):
        return await self._run_on_pool("fetchrow", query, *args)

    # Thực thi câu INSERT/UPDATE/DELETE/DDL tham số hóa và trả command tag.
    async def execute(self, query: str, *args) -> str:
        return await self._run_on_pool("execute", query, *args)

    # Thực thi hàng loạt bản ghi nguyên tử trong một giao dịch.
    async def executemany(self, query: str, args_seq) -> None:
        items = list(args_seq or ())
        if not items:
            return
        async with self.transaction() as conn:
            await conn.executemany(query, items)
