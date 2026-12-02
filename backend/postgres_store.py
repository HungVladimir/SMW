"""Quản lý pool PostgreSQL đọc-ghi và schema nghiệp vụ SmartCall qua asyncpg."""
import asyncio
from contextlib import asynccontextmanager
import inspect
import json
import logging
import re

import asyncpg

from wazo_directory_db import (
    DirectoryDatabaseUnavailable,
    _accepts_timeout_kwarg,
    _build_pg_ssl,
    _clean_text,
)

logger = logging.getLogger(__name__)

_SCHEMA_NAME_RE = re.compile(r"^[a-zA-Z_][a-zA-Z0-9_]*$")

_DB_ERRORS = (
    asyncpg.PostgresError,
    asyncpg.InterfaceError,
    asyncpg.InternalClientError,
    OSError,
    TimeoutError,
)
_RESET_POOL_ERRORS = (
    asyncpg.InterfaceError,
    asyncpg.PostgresConnectionError,
    OSError,
)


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


# Tạo danh sách câu DDL cố định theo schema đã xác thực cho 4 bảng nghiệp vụ và chỉ mục nhóm gọi.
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
        f"""CREATE TABLE IF NOT EXISTS {valid_schema}.saved_call_groups (
            id TEXT PRIMARY KEY,
            tenant TEXT NOT NULL,
            owner TEXT NOT NULL,
            name TEXT NOT NULL,
            members TEXT NOT NULL
        )""".strip(),
        f"CREATE INDEX IF NOT EXISTS call_groups_owner ON {valid_schema}.saved_call_groups(tenant, owner)",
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

    # Trả về giá trị cột đầu tiên của dòng đầu tiên hoặc None.
    async def fetchval(self, query: str, *args):
        fetchval_fn = getattr(self._target, "fetchval", None)
        if callable(fetchval_fn):
            return await _invoke_with_timeout(fetchval_fn, query, *args, timeout=self._timeout)
        row = await self.fetchrow(query, *args)
        if row is None:
            return None
        if isinstance(row, dict):
            return next(iter(row.values()), None)
        try:
            return row[0]
        except (IndexError, KeyError, TypeError):
            return None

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


class PostgresAppDB:
    """Quản lý pool asyncpg đọc-ghi trên schema riêng của SmartCall và đảm bảo bảng tồn tại."""

    # Khởi tạo cấu hình schema, khóa đồng bộ pool/schema và tùy chọn pool_factory cho kiểm thử.
    def __init__(self, settings, *, pool_factory=None):
        self.settings = settings
        self.schema = validate_pg_schema(getattr(settings, "pg_schema", "smartcall"))
        self._schema_statements = _build_schema_statements(self.schema)
        self._pool_factory = pool_factory or asyncpg.create_pool
        self._pool = None
        self._lock = asyncio.Lock()
        self._schema_lock = asyncio.Lock()
        self._schema_ready = False
        self._last_error = ""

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

    # Đóng pool và đặt lại cờ schema để lần dùng sau khởi tạo lại sạch sẽ.
    async def close(self) -> None:
        pool_to_close = None
        async with self._lock:
            self._schema_ready = False
            if self._pool is not None:
                pool_to_close = self._pool
                self._pool = None
        if pool_to_close is not None:
            await self._close_pool_instance(pool_to_close)

    # Trả thông tin chẩn đoán kết nối hiện tại mà tuyệt đối không lộ mật khẩu DB.
    def pool_status(self) -> dict:
        pool = self._pool
        host = _clean_text(getattr(self.settings, "wazo_pg_host", ""))
        user = _clean_text(getattr(self.settings, "wazo_pg_user", ""))
        database = _clean_text(getattr(self.settings, "wazo_pg_db", ""))
        status = {
            "schema": self.schema,
            "configured": bool(host and user and database),
            "connected": pool is not None,
            "schema_ready": self._schema_ready,
            "host": host,
            "port": int(getattr(self.settings, "wazo_pg_port", 5432)),
            "database": database,
            "sslmode": _clean_text(getattr(self.settings, "wazo_pg_sslmode", "prefer")) or "prefer",
            "pool_min": int(getattr(self.settings, "wazo_pg_pool_min", 1)),
            "pool_max": int(getattr(self.settings, "wazo_pg_pool_max", 5)),
            "timeout_seconds": float(getattr(self.settings, "wazo_pg_timeout_seconds", 5.0)),
            "last_error": self._last_error,
        }
        if pool is not None:
            get_size = getattr(pool, "get_size", None)
            get_idle = getattr(pool, "get_idle_size", None)
            if callable(get_size):
                status["pool_size"] = get_size()
            if callable(get_idle):
                status["idle_size"] = get_idle()
        return status

    # Tạo pool lười khi chưa có kết nối, luôn đảm bảo quyền ghi trên schema và giới hạn statement_timeout.
    async def _acquire_pool(self):
        if self._pool is not None:
            return self._pool
        async with self._lock:
            if self._pool is not None:
                return self._pool
            kwargs = self._build_pool_kwargs()
            timeout = float(getattr(self.settings, "wazo_pg_timeout_seconds", 5.0))
            budget = timeout if kwargs["min_size"] <= 1 else timeout * 2
            try:
                pool = await asyncio.wait_for(self._pool_factory(**kwargs), timeout=budget)
            except (*_DB_ERRORS, ValueError) as error:
                self._last_error = type(error).__name__
                logger.warning("Không khởi tạo được pool PostgreSQL SmartCall (%s).", self._last_error)
                raise StorageDatabaseUnavailable("Không kết nối được cơ sở dữ liệu SmartCall PostgreSQL.") from None
            if pool is None:
                self._last_error = "EmptyPool"
                raise StorageDatabaseUnavailable("Không khởi tạo được pool PostgreSQL SmartCall.")
            self._pool = pool
            self._last_error = ""
            return pool

    # Kiểm tra các tham số kết nối bắt buộc trước khi gọi factory tạo pool.
    def _build_pg_kwargs_values(self) -> tuple[str, int, str, str]:
        host = _clean_text(getattr(self.settings, "wazo_pg_host", ""))
        user = _clean_text(getattr(self.settings, "wazo_pg_user", ""))
        database = _clean_text(getattr(self.settings, "wazo_pg_db", ""))
        port = int(getattr(self.settings, "wazo_pg_port", 5432))
        if not host or not user or not database:
            self._last_error = "ConfigurationMissing"
            raise StorageDatabaseUnavailable("Chưa cấu hình đầy đủ thông số kết nối PostgreSQL SmartCall.")
        return host, port, database, user

    # Gom tham số asyncpg đọc-ghi (không bật default_transaction_read_only như pool danh bạ).
    def _build_pool_kwargs(self) -> dict:
        host, port, database, user = self._build_pg_kwargs_values()
        min_size = int(getattr(self.settings, "wazo_pg_pool_min", 1))
        max_size = int(getattr(self.settings, "wazo_pg_pool_max", 5))
        if max_size < 1 or min_size < 0 or min_size > max_size:
            self._last_error = "InvalidPoolBounds"
            raise StorageDatabaseUnavailable("Kích thước pool PostgreSQL không hợp lệ.")
        timeout = float(getattr(self.settings, "wazo_pg_timeout_seconds", 5.0))
        try:
            ssl_option = _build_pg_ssl(
                getattr(self.settings, "wazo_pg_sslmode", "prefer"),
                getattr(self.settings, "tls_ca_file", ""),
            )
        except (DirectoryDatabaseUnavailable, OSError) as error:
            self._last_error = type(error).__name__
            logger.warning("Không nạp được cấu hình TLS cho PostgreSQL SmartCall (%s).", self._last_error)
            raise StorageDatabaseUnavailable("Cấu hình TLS cho PostgreSQL SmartCall không hợp lệ.") from None
        return {
            "host": host,
            "port": port,
            "database": database,
            "user": user,
            "password": str(getattr(self.settings, "wazo_pg_password", "") or ""),
            "min_size": min_size,
            "max_size": max_size,
            "timeout": timeout,
            "command_timeout": timeout,
            "ssl": ssl_option,
            "server_settings": {
                "statement_timeout": str(int(timeout * 1000)),
            },
        }

    # Đóng an toàn một instance pool cụ thể khi thay thế hoặc shutdown.
    async def _close_pool_instance(self, pool) -> None:
        close_fn = getattr(pool, "close", None)
        if not callable(close_fn):
            return
        try:
            result = close_fn()
            if inspect.isawaitable(result):
                await asyncio.wait_for(result, timeout=float(getattr(self.settings, "wazo_pg_timeout_seconds", 5.0)))
        except Exception as error:
            terminate_fn = getattr(pool, "terminate", None)
            if callable(terminate_fn):
                try:
                    terminate_fn()
                except Exception:
                    pass
            logger.warning("Đóng pool PostgreSQL SmartCall gặp lỗi (%s).", type(error).__name__)

    # Hủy tham chiếu pool bị hỏng và đặt lại cờ schema dưới lock để lượt gọi sau kết nối lại.
    async def _reset_pool(self, broken_pool) -> None:
        pool_to_close = None
        async with self._lock:
            if self._pool is broken_pool:
                self._pool = None
                self._schema_ready = False
                pool_to_close = broken_pool
        if pool_to_close is not None:
            await self._close_pool_instance(pool_to_close)

    # Thực thi danh sách DDL tạo bảng và chỉ mục qua executor thống nhất.
    async def _execute_schema_ddl(self, target, timeout: float) -> None:
        executor = _QueryExecutor(target, timeout)
        for statement in self._schema_statements:
            await executor.execute(statement)

    # Đảm bảo 4 bảng và chỉ mục trong schema tồn tại một lần cho vòng đời pool hiện tại.
    async def ensure_schema(self) -> None:
        if self._schema_ready and self._pool is not None:
            return
        async with self._schema_lock:
            if self._schema_ready and self._pool is not None:
                return
            pool = await self._acquire_pool()
            timeout = float(getattr(self.settings, "wazo_pg_timeout_seconds", 5.0))
            try:
                if callable(getattr(pool, "acquire", None)):
                    acquire_kwargs = {"timeout": timeout} if _accepts_timeout_kwarg(pool.acquire) else {}
                    async with pool.acquire(**acquire_kwargs) as conn:
                        if callable(getattr(conn, "transaction", None)):
                            async with conn.transaction():
                                await self._execute_schema_ddl(conn, timeout)
                        else:
                            await self._execute_schema_ddl(conn, timeout)
                else:
                    await self._execute_schema_ddl(pool, timeout)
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
        timeout = float(getattr(self.settings, "wazo_pg_timeout_seconds", 5.0))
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
        timeout = float(getattr(self.settings, "wazo_pg_timeout_seconds", 5.0))
        try:
            direct_method = getattr(pool, method_name, None)
            # Ưu tiên gọi thẳng trên pool nếu có; fallback sang acquire() cho fake pool chỉ cài trên connection.
            if callable(direct_method) or (
                method_name in ("fetchrow", "fetchval") and callable(getattr(pool, "fetch", None))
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

    # Trả về giá trị cột đầu tiên của dòng đầu tiên hoặc None.
    async def fetchval(self, query: str, *args):
        return await self._run_on_pool("fetchval", query, *args)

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
