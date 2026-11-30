"""Truy vấn chỉ đọc danh bạ Wazo trực tiếp từ PostgreSQL qua asyncpg."""
import asyncio
import inspect
import logging
import ssl
import asyncpg

logger = logging.getLogger(__name__)

# Tải danh bạ có máy lẻ hoạt động để phục vụ tìm kiếm và lọc bộ phận. $1 là UUID tenant.
TENANT_DIRECTORY_SQL = """
SELECT
    u.uuid AS user_uuid,
    u.firstname,
    u.lastname,
    u.email,
    u.description,
    e.exten
FROM userfeatures u
JOIN user_line ul ON u.id = ul.user_id
JOIN linefeatures l ON ul.line_id = l.id AND l.commented = 0
JOIN line_extension le ON l.id = le.line_id
JOIN extensions e ON le.extension_id = e.id
    AND e.commented = 0
    AND BTRIM(e.exten) <> ''
WHERE u.tenant_uuid = $1
    AND u.commented = 0
ORDER BY u.id ASC;
""".strip()

# Lấy một lô thành viên. $1 là UUID tenant, $2 là danh sách UUID cần đọc.
TENANT_MEMBERS_SQL = """
SELECT
    u.uuid AS user_uuid,
    u.firstname,
    u.lastname,
    u.email,
    u.description,
    e.exten
FROM userfeatures u
JOIN user_line ul ON u.id = ul.user_id
JOIN linefeatures l ON ul.line_id = l.id AND l.commented = 0
JOIN line_extension le ON l.id = le.line_id
JOIN extensions e ON le.extension_id = e.id
    AND e.commented = 0
    AND BTRIM(e.exten) <> ''
WHERE u.tenant_uuid = $1
    AND u.commented = 0
    AND u.uuid::text = ANY($2::text[])
ORDER BY u.id ASC;
""".strip()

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


class DirectoryDatabaseUnavailable(Exception):
    """Ngoại lệ khi PostgreSQL danh bạ chưa sẵn sàng hoặc truy vấn thất bại."""


# Chuẩn hóa chuỗi đầu vào an toàn với giá trị None hoặc kiểu số từ bản ghi SQL.
def _clean_text(value) -> str:
    if value is None:
        return ""
    return str(value).strip()


# Kiểm tra chữ ký hàm fetch để tương thích cả asyncpg.Pool thật lẫn pool giả lập tối giản trong test.
def _accepts_timeout_kwarg(fetch_fn) -> bool:
    try:
        parameters = inspect.signature(fetch_fn).parameters.values()
    except (TypeError, ValueError):
        return True
    return any(
        param.name == "timeout" or param.kind == inspect.Parameter.VAR_KEYWORD
        for param in parameters
    )


# Ánh xạ wazo_pg_sslmode và tls_ca_file sang tùy chọn ssl tương thích asyncpg.
def _build_pg_ssl(sslmode: str, tls_ca_file: str):
    mode = _clean_text(sslmode).lower() or "prefer"
    if mode == "disable":
        return False
    if mode in ("allow", "prefer", "require"):
        return mode
    if mode in ("verify-ca", "verify-full"):
        context = ssl.create_default_context(cafile=_clean_text(tls_ca_file) or None)
        if mode == "verify-ca":
            context.check_hostname = False
        return context
    raise DirectoryDatabaseUnavailable("Chế độ SSL PostgreSQL không hợp lệ.")


# Ánh xạ dòng JOIN sang hồ sơ công khai. Mỗi người trong danh bạ có đúng một máy lẻ.
def resolve_directory_rows(records, source_name: str = "wazo_user") -> list[dict]:
    source_label = _clean_text(source_name) or "wazo_user"
    contacts = []
    for record in records or ():
        user_uuid = _clean_text(record.get("user_uuid"))
        number = _clean_text(record.get("exten"))
        if not user_uuid or not number:
            continue
        description = _clean_text(record.get("description"))
        contacts.append(
            {
                "id": user_uuid,
                "uuid": user_uuid,
                "firstname": _clean_text(record.get("firstname")),
                "lastname": _clean_text(record.get("lastname")),
                "email": _clean_text(record.get("email")),
                "description": description,
                "number": number,
                "department_state": "confirmed" if description else "empty",
                "source": source_label,
            }
        )
    return contacts


class WazoDirectoryDB:
    """Quản lý pool kết nối asyncpg chỉ đọc và truy vấn danh bạ theo tenant."""

    # Giữ cấu hình và khóa khởi tạo chung để các request đồng thời dùng một pool.
    def __init__(self, settings, *, pool_factory=None):
        self.settings = settings
        self._pool_factory = pool_factory or asyncpg.create_pool
        self._pool = None
        self._lock = asyncio.Lock()
        self._last_error = ""

    # Tạo pool khi khởi động; nếu DB tạm ngưng thì ghi cảnh báo an toàn để ứng dụng vẫn lên.
    async def start(self) -> None:
        try:
            await self._acquire_pool()
        except DirectoryDatabaseUnavailable as error:
            reason = self._last_error or type(error).__name__
            logger.warning("Chưa kết nối được PostgreSQL danh bạ khi khởi động; sẽ kết nối lại khi có yêu cầu (%s).", reason)

    # Đóng pool hiện tại sạch sẽ khi tắt ứng dụng.
    async def close(self) -> None:
        pool_to_close = None
        async with self._lock:
            if self._pool is not None:
                pool_to_close = self._pool
                self._pool = None
        if pool_to_close is not None:
            await self._close_pool_instance(pool_to_close)

    # Trả thông tin chẩn đoán kết nối mà không đụng /api/health và không lộ mật khẩu.
    def pool_status(self) -> dict:
        pool = self._pool
        host = _clean_text(getattr(self.settings, "wazo_pg_host", ""))
        user = _clean_text(getattr(self.settings, "wazo_pg_user", ""))
        database = _clean_text(getattr(self.settings, "wazo_pg_db", ""))
        status = {
            "directory_source": _clean_text(getattr(self.settings, "directory_source", "dird")) or "dird",
            "configured": bool(host and user and database),
            "connected": pool is not None,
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

    # Mở pool lười khi chưa có kết nối; luôn ép phiên giao dịch chỉ đọc và timeout truy vấn.
    async def _acquire_pool(self):
        if self._pool is not None:
            return self._pool
        async with self._lock:
            if self._pool is not None:
                return self._pool
            kwargs = self._build_pool_kwargs()
            timeout = float(self.settings.wazo_pg_timeout_seconds)
            budget = timeout if kwargs["min_size"] <= 1 else timeout * 2
            try:
                pool = await asyncio.wait_for(self._pool_factory(**kwargs), timeout=budget)
            except (*_DB_ERRORS, ValueError) as error:
                self._last_error = type(error).__name__
                logger.warning("Không khởi tạo được pool PostgreSQL danh bạ (%s).", self._last_error)
                raise DirectoryDatabaseUnavailable("Không kết nối được cơ sở dữ liệu danh bạ Wazo.") from None
            if pool is None:
                self._last_error = "EmptyPool"
                raise DirectoryDatabaseUnavailable("Không khởi tạo được pool PostgreSQL danh bạ.")
            self._pool = pool
            self._last_error = ""
            return pool

    # Đọc thông số cấu hình kết nối và kiểm tra các trường bắt buộc trước khi tạo pool.
    def _build_pg_kwargs_values(self) -> tuple[str, int, str, str]:
        host = _clean_text(getattr(self.settings, "wazo_pg_host", ""))
        user = _clean_text(getattr(self.settings, "wazo_pg_user", ""))
        database = _clean_text(getattr(self.settings, "wazo_pg_db", ""))
        port = int(getattr(self.settings, "wazo_pg_port", 5432))
        if not host or not user or not database:
            self._last_error = "ConfigurationMissing"
            raise DirectoryDatabaseUnavailable("Chưa cấu hình đầy đủ thông số kết nối PostgreSQL danh bạ.")
        return host, port, database, user

    # Gom tham số kết nối cho asyncpg với giao dịch chỉ đọc và giới hạn thời gian thực thi.
    def _build_pool_kwargs(self) -> dict:
        host, port, database, user = self._build_pg_kwargs_values()
        min_size = int(getattr(self.settings, "wazo_pg_pool_min", 1))
        max_size = int(getattr(self.settings, "wazo_pg_pool_max", 5))
        if max_size < 1 or min_size < 0 or min_size > max_size:
            self._last_error = "InvalidPoolBounds"
            raise DirectoryDatabaseUnavailable("Kích thước pool PostgreSQL không hợp lệ.")
        timeout = float(getattr(self.settings, "wazo_pg_timeout_seconds", 5.0))
        try:
            ssl_option = _build_pg_ssl(
                getattr(self.settings, "wazo_pg_sslmode", "prefer"),
                getattr(self.settings, "tls_ca_file", ""),
            )
        except OSError as error:
            self._last_error = type(error).__name__
            logger.warning("Không nạp được cấu hình TLS cho PostgreSQL danh bạ (%s).", self._last_error)
            raise DirectoryDatabaseUnavailable("Cấu hình TLS cho PostgreSQL danh bạ không hợp lệ.") from None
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
                "default_transaction_read_only": "on",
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
                await asyncio.wait_for(result, timeout=float(self.settings.wazo_pg_timeout_seconds))
        except Exception as error:
            terminate_fn = getattr(pool, "terminate", None)
            if callable(terminate_fn):
                try:
                    terminate_fn()
                except Exception:
                    pass
            logger.warning("Đóng pool PostgreSQL danh bạ gặp lỗi (%s).", type(error).__name__)

    # Hủy tham chiếu pool bị hỏng dưới lock để lượt gọi sau có thể kết nối lại.
    async def _reset_pool(self, broken_pool) -> None:
        pool_to_close = None
        async with self._lock:
            if self._pool is broken_pool:
                self._pool = None
                pool_to_close = broken_pool
        if pool_to_close is not None:
            await self._close_pool_instance(pool_to_close)

    # Thực thi câu truy vấn tham số hóa trên pool và chuẩn hóa lỗi DB thành DirectoryDatabaseUnavailable.
    async def _fetch_records(self, query: str, *args) -> list:
        timeout = float(self.settings.wazo_pg_timeout_seconds)
        pool = await self._acquire_pool()
        try:
            fetch_kwargs = {"timeout": timeout} if _accepts_timeout_kwarg(pool.fetch) else {}
            records = await asyncio.wait_for(pool.fetch(query, *args, **fetch_kwargs), timeout=timeout)
        except _DB_ERRORS as error:
            self._last_error = type(error).__name__
            logger.warning("Truy vấn PostgreSQL danh bạ thất bại (%s).", self._last_error)
            if isinstance(error, _RESET_POOL_ERRORS):
                await self._reset_pool(pool)
            raise DirectoryDatabaseUnavailable("Không kết nối được cơ sở dữ liệu danh bạ Wazo.") from None
        self._last_error = ""
        return records

    # Tải toàn bộ danh bạ hoạt động của một tenant từ PostgreSQL Wazo.
    async def fetch_tenant_directory(self, tenant_uuid: str, source_name: str = "wazo_user") -> list[dict]:
        tenant = _clean_text(tenant_uuid)
        if not tenant:
            return []
        records = await self._fetch_records(TENANT_DIRECTORY_SQL, tenant)
        return resolve_directory_rows(records, source_name=source_name)

    # Tra danh sách thành viên theo tập UUID trong đúng tenant; trả rỗng ngay nếu danh sách UUID trống.
    async def fetch_tenant_members(
        self,
        tenant_uuid: str,
        uuids,
        source_name: str = "wazo_user",
    ) -> list[dict]:
        tenant = _clean_text(tenant_uuid)
        requested = list(dict.fromkeys(_clean_text(item) for item in (uuids or ()) if _clean_text(item)))
        if not tenant or not requested:
            return []
        records = await self._fetch_records(TENANT_MEMBERS_SQL, tenant, requested)
        return resolve_directory_rows(records, source_name=source_name)
