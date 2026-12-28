"""Truy vấn chỉ đọc danh bạ Wazo trực tiếp từ PostgreSQL qua asyncpg."""
import asyncio
import inspect
import logging
import ssl
import asyncpg

logger = logging.getLogger(__name__)

# Tải danh bạ có máy lẻ hoạt động để phục vụ tìm kiếm và lọc bộ phận. $1 là UUID tenant.
# Dùng DISTINCT ON (u.id) kèm ORDER BY u.id ASC, l.id ASC, e.id ASC để mỗi user có >= 2 line/extension chỉ trả về đúng 1 dòng xác định.
TENANT_DIRECTORY_SQL = """
SELECT DISTINCT ON (u.id)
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
ORDER BY u.id ASC, l.id ASC, e.id ASC;
""".strip()

# Giữ máy lẻ đầu tiên của từng user trước khi tìm kiếm, như danh bạ Web dùng snapshot.
# Schema SmartCall lấy từ cấu hình đã kiểm tra tên định danh, mọi giá trị tìm kiếm đi qua tham số.
# Lọc mã bộ phận trước khi sắp xếp máy lẻ và chuẩn hóa các trường tìm kiếm còn lại.
# Wazo lưu UUID dạng varchar. Để PostgreSQL suy kiểu tham số từ cột Wazo, chỉ đổi sang text khi ghép bảng SmartCall.
WEB_CONTACTS_SQL = r"""
WITH contacts AS (
    SELECT DISTINCT ON (u.id)
        u.uuid AS user_uuid,
        u.firstname,
        u.lastname,
        u.email,
        u.description,
        e.exten,
        department_key.value AS department_key,
        profile.employee_id
    FROM userfeatures u
    JOIN user_line ul ON u.id = ul.user_id
    JOIN linefeatures l ON ul.line_id = l.id AND l.commented = 0
    JOIN line_extension le ON l.id = le.line_id
    JOIN extensions e ON le.extension_id = e.id
        AND e.commented = 0
        AND BTRIM(e.exten) <> ''
    CROSS JOIN LATERAL (
        SELECT LOWER(TRANSLATE(
            REGEXP_REPLACE(
                NORMALIZE(BTRIM(REGEXP_REPLACE(COALESCE(u.description, ''), '[[:space:]]+', ' ', 'g')), NFD),
                U&'[\0300-\036F\1AB0-\1AFF\1DC0-\1DFF\20D0-\20FF\FE20-\FE2F]', '', 'g'
            ), 'Đđ', 'dd'
        )) AS value
    ) department_key
    LEFT JOIN {schema}.directory_employee_ids profile
        ON profile.tenant = u.tenant_uuid::text AND profile.user_uuid = u.uuid::text
    WHERE u.tenant_uuid = $1 AND u.commented = 0 AND u.uuid <> $2
      AND (
          $5 NOT IN ('', 'department')
          OR ($5 = '' AND $4 = '' AND NOT $9::boolean)
          OR department_key.value = $4
      )
    ORDER BY u.id, l.id, e.id
), normalized AS (
    SELECT contacts.*,
        search_keys[1] AS name_key,
        search_keys[2] AS email_key,
        search_keys[3] AS extension_key,
        search_keys[4] AS employee_key
    FROM contacts
    CROSS JOIN LATERAL (
        SELECT ARRAY(
            SELECT LOWER(TRANSLATE(
                REGEXP_REPLACE(
                    NORMALIZE(BTRIM(REGEXP_REPLACE(COALESCE(value, ''), '[[:space:]]+', ' ', 'g')), NFD),
                    U&'[\0300-\036F\1AB0-\1AFF\1DC0-\1DFF\20D0-\20FF\FE20-\FE2F]', '', 'g'
                ), 'Đđ', 'dd'
            ))
            FROM UNNEST(ARRAY[CONCAT_WS(' ', lastname, firstname), email, exten, employee_id])
                WITH ORDINALITY AS fields(value, ordinal)
            ORDER BY ordinal
        ) AS search_keys
    ) keys
), matched AS (
    SELECT normalized.*,
        CASE
            WHEN $5 <> '' OR $3 = '' OR $3 IN (extension_key, email_key) THEN 0
            WHEN $3 IN (name_key, employee_key, department_key, SPLIT_PART(email_key, '@', 1)) THEN 1
            ELSE 2
        END AS search_rank
    FROM normalized
    WHERE CASE $5
        WHEN 'department' THEN TRUE
        WHEN 'extension' THEN extension_key = $3
        WHEN 'extension_contains' THEN STRPOS(extension_key, $3) > 0
        WHEN 'name' THEN $3 <> '' AND STRPOS(name_key, $3) > 0
        WHEN 'employee_id' THEN $3 <> '' AND STRPOS(employee_key, $3) > 0
        WHEN 'email' THEN $3 <> '' AND LEFT($3, 1) <> '@' AND (
            STRPOS(email_key, $3) > 0
            OR ($8 <> '' AND STRPOS(email_key, '@') = 0 AND STRPOS(email_key, $8) > 0)
        )
        ELSE (
            $3 = ''
            OR STRPOS(name_key, $3) > 0
            OR STRPOS(email_key, $3) > 0
            OR STRPOS(department_key, $3) > 0
            OR STRPOS(extension_key, $3) > 0
            OR STRPOS(employee_key, $3) > 0
        )
    END
), result_count AS (
    SELECT COUNT(*)::integer AS total FROM matched
)
SELECT user_uuid, firstname, lastname, email, description, exten, employee_id, total
FROM matched CROSS JOIN result_count
ORDER BY search_rank, name_key COLLATE "C", user_uuid
LIMIT $6::integer
OFFSET (
    SELECT CASE WHEN total > 0 AND $6::integer IS NOT NULL
        THEN LEAST($7::integer, ((total - 1) / $6::integer) * $6::integer)
        ELSE 0
    END
    FROM result_count
);
""".strip()

# Tìm danh bạ Android trong tenant đã xác minh, loại chủ token và chọn một máy lẻ hoạt động cho mỗi user.
# Tham số UUID chủ token dùng kiểu của cột Wazo để hỗ trợ schema lưu định danh dạng varchar.
# Chuẩn hóa tên và bộ phận theo cùng quy tắc tiếng Việt với Web. Email đối chiếu nguyên văn sau khi bỏ hoa thường.
SEARCH_USERS_SQL = r"""
WITH search_keyword AS (
    SELECT LOWER(TRANSLATE(
        REGEXP_REPLACE(
            NORMALIZE(BTRIM(REGEXP_REPLACE($3::text, '[[:space:]]+', ' ', 'g')), NFD),
            U&'[\0300-\036F\1AB0-\1AFF\1DC0-\1DFF\20D0-\20FF\FE20-\FE2F]', '', 'g'
        ), 'Đđ', 'dd'
    )) AS normalized_term
)
SELECT DISTINCT ON (u.id)
    u.id,
    u.uuid::text AS uuid,
    u.firstname,
    u.lastname,
    u.email,
    u.description,
    e.exten AS extension
FROM userfeatures u
JOIN user_line ul ON u.id = ul.user_id
JOIN linefeatures l ON ul.line_id = l.id AND l.commented = 0
JOIN line_extension le ON l.id = le.line_id
JOIN extensions e ON le.extension_id = e.id
    AND e.commented = 0
    AND BTRIM(e.exten) <> ''
CROSS JOIN search_keyword
WHERE u.tenant_uuid = $1
    AND u.commented = 0
    AND u.uuid <> $4
    AND (
        LOWER(SPLIT_PART(BTRIM(u.email), '@', 1)) = LOWER($3)
        OR LOWER(BTRIM(u.email)) = LOWER($3)
        OR e.exten ILIKE $2
        -- Từ khóa chỉ có dấu kết hợp có thể thành rỗng sau chuẩn hóa; STRPOS sẽ khớp mọi tên nếu bỏ guard.
        OR (search_keyword.normalized_term <> '' AND EXISTS (
            SELECT 1
            FROM (VALUES
                (CONCAT_WS(' ', u.firstname, u.lastname)),
                (CONCAT_WS(' ', u.lastname, u.firstname)),
                (u.description)
            ) AS search_fields(value)
            WHERE STRPOS(
                LOWER(TRANSLATE(
                    REGEXP_REPLACE(
                        NORMALIZE(BTRIM(REGEXP_REPLACE(COALESCE(search_fields.value, ''), '[[:space:]]+', ' ', 'g')), NFD),
                        U&'[\0300-\036F\1AB0-\1AFF\1DC0-\1DFF\20D0-\20FF\FE20-\FE2F]', '', 'g'
                    ), 'Đđ', 'dd'
                )),
                search_keyword.normalized_term
            ) > 0
        ))
    )
ORDER BY u.id ASC, l.id ASC, e.id ASC;
""".strip()

# Lấy một lô thành viên. $1 là UUID tenant, $2 là danh sách UUID cần đọc.
# Dùng DISTINCT ON (u.id) kèm ORDER BY u.id ASC, l.id ASC, e.id ASC để tránh nhân đôi dòng khi user có nhiều line hoặc extension.
TENANT_MEMBERS_SQL = """
SELECT DISTINCT ON (u.id)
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
ORDER BY u.id ASC, l.id ASC, e.id ASC;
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


# Xác định độ ưu tiên dòng khi đầu vào chứa nhiều bản ghi cho cùng một user_uuid.
def _directory_row_priority(record) -> tuple[bool, bool]:
    return (
        bool(record.get("main_line")),
        bool(record.get("main_extension")),
    )


# Ánh xạ dòng JOIN sang hồ sơ công khai và khử trùng theo user_uuid để mỗi người chỉ có một máy lẻ xác định.
def resolve_directory_rows(records, source_name: str = "wazo_user") -> list[dict]:
    source_label = _clean_text(source_name) or "wazo_user"
    contacts_by_uuid = {}
    priorities_by_uuid = {}
    for record in records or ():
        user_uuid = _clean_text(record.get("user_uuid"))
        number = _clean_text(record.get("exten"))
        # Bỏ qua bản ghi thiếu UUID hoặc thiếu số máy lẻ để không công bố liên hệ rỗng ra danh bạ.
        if not user_uuid or not number:
            continue
        priority = _directory_row_priority(record)
        # Giữ dòng đầu tiên theo thứ tự xác định từ SQL, chỉ thay thế nếu bản ghi sau mang cờ line/extension chính cao hơn.
        if user_uuid in contacts_by_uuid and priority <= priorities_by_uuid[user_uuid]:
            continue
        description = _clean_text(record.get("description"))
        contacts_by_uuid[user_uuid] = {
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
        if employee_id := _clean_text(record.get("employee_id")):
            contacts_by_uuid[user_uuid]["employee_id"] = employee_id
        priorities_by_uuid[user_uuid] = priority
    return list(contacts_by_uuid.values())


class _AsyncpgPoolLifecycle:
    """Quản lý vòng đời pool asyncpg dùng chung giữa danh bạ chỉ đọc và lưu trữ nghiệp vụ."""

    _pool_error_cls = DirectoryDatabaseUnavailable
    _pool_logger = logger
    _pool_target_label = "danh bạ"
    _pool_read_only = True
    _pool_unavailable_message = "Không kết nối được cơ sở dữ liệu danh bạ Wazo."

    # Giữ cấu hình, factory tạo pool và khóa đồng bộ để các coroutine dùng chung một pool.
    def __init__(self, settings, *, pool_factory):
        self.settings = settings
        self._pool_factory = pool_factory
        self._pool = None
        self._lock = asyncio.Lock()
        self._last_error = ""

    # Hook chạy bên trong lock mỗi khi pool bị đóng hoặc đặt lại do mất kết nối.
    def _on_pool_cleared(self) -> None:
        return None

    # Đọc ngưỡng timeout kết nối/truy vấn PostgreSQL an toàn từ cấu hình.
    def _pg_timeout_seconds(self) -> float:
        return float(getattr(self.settings, "wazo_pg_timeout_seconds", 5.0))

    # Đóng pool hiện tại sạch sẽ khi tắt ứng dụng hoặc giải phóng tài nguyên.
    async def close(self) -> None:
        pool_to_close = None
        async with self._lock:
            self._on_pool_cleared()
            if self._pool is not None:
                pool_to_close = self._pool
                self._pool = None
        if pool_to_close is not None:
            await self._close_pool_instance(pool_to_close)

    # Trả thông tin chẩn đoán kết nối chung mà không bao gồm mật khẩu hay thông tin nhạy cảm.
    def _base_pool_status(self) -> dict:
        pool = self._pool
        host = _clean_text(getattr(self.settings, "wazo_pg_host", ""))
        user = _clean_text(getattr(self.settings, "wazo_pg_user", ""))
        database = _clean_text(getattr(self.settings, "wazo_pg_db", ""))
        status = {
            "configured": bool(host and user and database),
            "connected": pool is not None,
            "host": host,
            "port": int(getattr(self.settings, "wazo_pg_port", 5432)),
            "database": database,
            "sslmode": _clean_text(getattr(self.settings, "wazo_pg_sslmode", "prefer")) or "prefer",
            "pool_min": int(getattr(self.settings, "wazo_pg_pool_min", 1)),
            "pool_max": int(getattr(self.settings, "wazo_pg_pool_max", 5)),
            "timeout_seconds": self._pg_timeout_seconds(),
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

    # Mở pool lười khi chưa có kết nối, kiểm tra kép dưới lock để tránh tạo nhiều pool song song.
    async def _acquire_pool(self):
        if self._pool is not None:
            return self._pool
        async with self._lock:
            if self._pool is not None:
                return self._pool
            kwargs = self._build_pool_kwargs()
            timeout = self._pg_timeout_seconds()
            budget = timeout if kwargs["min_size"] <= 1 else timeout * 2
            try:
                pool = await asyncio.wait_for(self._pool_factory(**kwargs), timeout=budget)
            except (*_DB_ERRORS, ValueError) as error:
                self._last_error = type(error).__name__
                self._pool_logger.warning(
                    "Không khởi tạo được pool PostgreSQL %s (%s).",
                    self._pool_target_label,
                    self._last_error,
                )
                raise self._pool_error_cls(self._pool_unavailable_message) from None
            if pool is None:
                self._last_error = "EmptyPool"
                raise self._pool_error_cls(f"Không khởi tạo được pool PostgreSQL {self._pool_target_label}.")
            self._pool = pool
            self._last_error = ""
            return pool

    # Đọc thông số cấu hình kết nối và chặn sớm khi thiếu host/user/database.
    def _build_pg_kwargs_values(self) -> tuple[str, int, str, str]:
        host = _clean_text(getattr(self.settings, "wazo_pg_host", ""))
        user = _clean_text(getattr(self.settings, "wazo_pg_user", ""))
        database = _clean_text(getattr(self.settings, "wazo_pg_db", ""))
        port = int(getattr(self.settings, "wazo_pg_port", 5432))
        if not host or not user or not database:
            self._last_error = "ConfigurationMissing"
            raise self._pool_error_cls(f"Chưa cấu hình đầy đủ thông số kết nối PostgreSQL {self._pool_target_label}.")
        return host, port, database, user

    # Gom tham số kết nối cho asyncpg, áp dụng giới hạn timeout và tùy chọn chỉ đọc nếu được bật.
    def _build_pool_kwargs(self) -> dict:
        host, port, database, user = self._build_pg_kwargs_values()
        min_size = int(getattr(self.settings, "wazo_pg_pool_min", 1))
        max_size = int(getattr(self.settings, "wazo_pg_pool_max", 5))
        if max_size < 1 or min_size < 0 or min_size > max_size:
            self._last_error = "InvalidPoolBounds"
            raise self._pool_error_cls("Kích thước pool PostgreSQL không hợp lệ.")
        timeout = self._pg_timeout_seconds()
        try:
            ssl_option = _build_pg_ssl(
                getattr(self.settings, "wazo_pg_sslmode", "prefer"),
                getattr(self.settings, "tls_ca_file", ""),
            )
        except (DirectoryDatabaseUnavailable, OSError) as error:
            self._last_error = type(error).__name__
            self._pool_logger.warning(
                "Không nạp được cấu hình TLS cho PostgreSQL %s (%s).",
                self._pool_target_label,
                self._last_error,
            )
            raise self._pool_error_cls(f"Cấu hình TLS cho PostgreSQL {self._pool_target_label} không hợp lệ.") from None
        server_settings = {"statement_timeout": str(int(timeout * 1000))}
        if self._pool_read_only:
            server_settings["default_transaction_read_only"] = "on"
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
            "server_settings": server_settings,
        }

    # Đóng an toàn một instance pool cụ thể khi thay thế hoặc shutdown, fallback sang terminate nếu treo.
    async def _close_pool_instance(self, pool) -> None:
        close_fn = getattr(pool, "close", None)
        if not callable(close_fn):
            return
        try:
            result = close_fn()
            if inspect.isawaitable(result):
                await asyncio.wait_for(result, timeout=self._pg_timeout_seconds())
        except Exception as error:
            terminate_fn = getattr(pool, "terminate", None)
            if callable(terminate_fn):
                try:
                    terminate_fn()
                except Exception:
                    pass
            self._pool_logger.warning(
                "Đóng pool PostgreSQL %s gặp lỗi (%s).",
                self._pool_target_label,
                type(error).__name__,
            )

    # Hủy tham chiếu pool bị hỏng dưới lock để lượt gọi sau có thể kết nối lại.
    async def _reset_pool(self, broken_pool) -> None:
        pool_to_close = None
        async with self._lock:
            if self._pool is broken_pool:
                self._pool = None
                self._on_pool_cleared()
                pool_to_close = broken_pool
        if pool_to_close is not None:
            await self._close_pool_instance(pool_to_close)


class WazoDirectoryDB(_AsyncpgPoolLifecycle):
    """Quản lý pool kết nối asyncpg chỉ đọc và truy vấn danh bạ theo tenant."""

    _pool_error_cls = DirectoryDatabaseUnavailable
    _pool_logger = logger
    _pool_target_label = "danh bạ"
    _pool_read_only = True
    _pool_unavailable_message = "Không kết nối được cơ sở dữ liệu danh bạ Wazo."

    # Giữ cấu hình và factory tạo pool (mặc định dùng asyncpg.create_pool của module này).
    def __init__(self, settings, *, pool_factory=None):
        super().__init__(settings, pool_factory=pool_factory or asyncpg.create_pool)

    # Tạo pool khi khởi động; nếu DB tạm ngưng thì ghi cảnh báo an toàn để ứng dụng vẫn lên.
    async def start(self) -> None:
        try:
            await self._acquire_pool()
        except DirectoryDatabaseUnavailable as error:
            reason = self._last_error or type(error).__name__
            logger.warning("Chưa kết nối được PostgreSQL danh bạ khi khởi động; sẽ kết nối lại khi có yêu cầu (%s).", reason)

    # Trả thông tin chẩn đoán kết nối danh bạ mà không đụng /api/health và không lộ mật khẩu.
    def pool_status(self) -> dict:
        return self._base_pool_status()

    # Đếm mỗi cuộc nội bộ có máy lẻ nguồn một lần, kể cả khi CDR thiếu participant nguồn.
    # Lượt nghe và nhỡ được tính theo từng người nhận trong mỗi cuộc, theo ngày Việt Nam.
    async def call_statistics(self, tenant_uuids, starts_at, ends_at):
        rows = await self._fetch_records(
            """WITH calls AS (
                SELECT id, tenant_uuid, direction, source_exten,
                       ("date" AT TIME ZONE 'Asia/Ho_Chi_Minh')::date AS date, COALESCE(
                    'conversation:' || NULLIF(BTRIM(conversation_id), ''), 'cdr:' || id::text
                ) AS call_key
                FROM public.call_logd_call_log
                WHERE tenant_uuid = ANY($1::uuid[]) AND "date" >= $2 AND "date" < $3
                  AND blocked IS NOT TRUE
            ), call_counts AS (
                SELECT date, COUNT(DISTINCT (tenant_uuid, call_key)) AS total_calls,
                       COUNT(DISTINCT (tenant_uuid, call_key)) FILTER (
                           WHERE direction = 'internal' AND NULLIF(BTRIM(source_exten), '') IS NOT NULL
                       ) AS outgoing_calls
                FROM calls GROUP BY date
            ), participants AS (
                SELECT c.date, c.tenant_uuid, c.call_key, p.user_uuid,
                       BOOL_OR(p.answered IS TRUE) AS answered,
                       BOOL_OR(p.answered IS FALSE) AS unanswered
                FROM calls AS c
                JOIN public.call_logd_call_log_participant AS p ON p.call_log_id = c.id
                WHERE p.user_uuid IS NOT NULL AND p.role = 'destination'
                GROUP BY c.date, c.tenant_uuid, c.call_key, p.user_uuid
            ), participant_counts AS (
                SELECT date, COUNT(*) FILTER (WHERE answered) AS answered_calls,
                       COUNT(*) FILTER (WHERE NOT answered AND unanswered) AS missed_calls
                FROM participants GROUP BY date
            )
            SELECT c.date, c.total_calls, c.outgoing_calls,
                   COALESCE(p.answered_calls, 0) AS answered_calls, COALESCE(p.missed_calls, 0) AS missed_calls
            FROM call_counts AS c LEFT JOIN participant_counts AS p ON p.date = c.date""",
            tenant_uuids, starts_at, ends_at,
        )
        return [dict(row) for row in rows]

    # Đếm số người sử dụng duy nhất theo từng ngày Việt Nam và trên toàn bộ khoảng ngày từ dữ liệu CDR.
    # Tính người gọi đi (mọi kết cục) và người nhận đã nhấc máy; loại bỏ người chỉ bị gọi nhỡ hoặc từ chối cả ngày.
    async def call_active_user_statistics(self, tenant_uuids, starts_at, ends_at):
        # Dùng GROUPING SETS để lấy cả số từng ngày và dòng tổng duy nhất (date IS NULL) trong một lần truy vấn,
        # tránh cộng dồn làm đếm lặp người sử dụng qua nhiều ngày.
        rows = await self._fetch_records(
            """WITH calls AS (
                SELECT id, tenant_uuid,
                       ("date" AT TIME ZONE 'Asia/Ho_Chi_Minh')::date AS date
                FROM public.call_logd_call_log
                WHERE tenant_uuid = ANY($1::uuid[]) AND "date" >= $2 AND "date" < $3
                  AND blocked IS NOT TRUE
            )
            SELECT c.date,
                   COUNT(DISTINCT (c.tenant_uuid, p.user_uuid)) FILTER (
                       WHERE p.role = 'source' OR (p.role = 'destination' AND p.answered IS TRUE)
                   )::bigint AS active_users
            FROM calls AS c
            JOIN public.call_logd_call_log_participant AS p ON p.call_log_id = c.id
            WHERE p.user_uuid IS NOT NULL
            GROUP BY GROUPING SETS ((c.date), ())""",
            tenant_uuids, starts_at, ends_at,
        )
        return [
            {"date": row["date"], "active_users": int(row["active_users"] or 0)}
            for row in rows
        ]

    # Cộng phần thời gian đã kết nối theo ngày Việt Nam, gộp phần chồng lấn của từng hội thoại trong cùng tenant.
    async def call_talk_statistics(self, tenant_uuids, starts_at, ends_at):
        # Lọc theo khoảng kết nối để lấy cả cuộc bắt máy trước đầu kỳ hoặc kéo dài qua cuối kỳ.
        # Cộng giây thực trước rồi mới làm tròn ở tổng ngày để không lệch tích lũy trên hàng nghìn cuộc gọi
        # và giúp số giây dán vào Excel không vướng dấu thập phân theo ngôn ngữ.
        # CDR đã kết nối nhưng thiếu conversation_id hoặc có date_end lỗi làm ngày liên quan trả NULL thay vì đoán trùng/thiếu.
        rows = await self._fetch_records(
            """WITH candidates AS (
                SELECT id, tenant_uuid, NULLIF(BTRIM(conversation_id), '') AS conversation_id,
                       GREATEST(date_answer, $2) AS starts_at, LEAST(date_end, $3) AS ends_at,
                       date_end IS NULL OR date_end < date_answer AS invalid_end
                FROM public.call_logd_call_log
                WHERE tenant_uuid = ANY($1::uuid[]) AND blocked IS NOT TRUE
                  AND date_answer < $3 AND (date_end > $2 OR date_answer >= $2)
            ), connected AS (
                SELECT * FROM candidates WHERE NOT invalid_end AND starts_at < ends_at
            ), previous_coverage AS (
                SELECT starts_at, ends_at, MAX(ends_at) OVER (
                    PARTITION BY tenant_uuid, conversation_id
                    ORDER BY starts_at, ends_at, id
                    ROWS BETWEEN UNBOUNDED PRECEDING AND 1 PRECEDING
                ) AS previous_end
                FROM connected WHERE conversation_id IS NOT NULL
            ), uncovered AS (
                SELECT GREATEST(starts_at, previous_end) AS starts_at, ends_at,
                       TRUE AS complete, 0 AS missing_conversation_count, 0 AS invalid_end_count
                FROM previous_coverage WHERE previous_end IS NULL OR ends_at > previous_end
                UNION ALL
                SELECT starts_at, ends_at,
                       FALSE AS complete, 1 AS missing_conversation_count, 0 AS invalid_end_count
                FROM connected WHERE conversation_id IS NULL
            ), local_intervals AS (
                SELECT starts_at AT TIME ZONE 'Asia/Ho_Chi_Minh' AS starts_at,
                       ends_at AT TIME ZONE 'Asia/Ho_Chi_Minh' AS ends_at,
                       complete, missing_conversation_count, invalid_end_count
                FROM uncovered
            ), daily_parts AS (
                SELECT day.midnight::date AS date, connected.complete,
                       connected.missing_conversation_count, connected.invalid_end_count,
                       EXTRACT(EPOCH FROM LEAST(connected.ends_at, day.midnight + INTERVAL '1 day')
                           - GREATEST(connected.starts_at, day.midnight)) AS seconds
                FROM local_intervals AS connected
                CROSS JOIN LATERAL GENERATE_SERIES(
                    DATE_TRUNC('day', connected.starts_at),
                    DATE_TRUNC('day', connected.ends_at),
                    INTERVAL '1 day'
                ) AS day(midnight)
                WHERE day.midnight < connected.ends_at
                UNION ALL
                SELECT (starts_at AT TIME ZONE 'Asia/Ho_Chi_Minh')::date AS date,
                       FALSE AS complete, 0 AS missing_conversation_count, 1 AS invalid_end_count,
                       0 AS seconds
                FROM candidates WHERE invalid_end
            )
            SELECT date,
                   CASE WHEN BOOL_AND(complete) THEN ROUND(SUM(seconds))::bigint END AS talk_seconds,
                   SUM(missing_conversation_count)::bigint AS missing_conversation_count,
                   SUM(invalid_end_count)::bigint AS invalid_end_count
            FROM daily_parts GROUP BY date""",
            tenant_uuids, starts_at, ends_at,
        )
        incomplete_days = 0
        missing_conversations = 0
        invalid_ends = 0
        results = []
        for row in rows:
            talk_seconds = row["talk_seconds"]
            if talk_seconds is None:
                incomplete_days += 1
                missing_conversations += int(row.get("missing_conversation_count") or 0)
                invalid_ends += int(row.get("invalid_end_count") or 0)
            results.append({
                "date": row["date"],
                "talk_seconds": None if talk_seconds is None else int(talk_seconds),
            })
        if incomplete_days:
            # Chỉ ghi tổng số dòng lỗi để chẩn đoán nguyên nhân trên server, không ghi UUID hay số máy lẻ.
            logger.warning(
                "Chưa tính được thời lượng đàm thoại cho %d ngày (thiếu conversation_id: %d, date_end lỗi: %d).",
                incomplete_days,
                missing_conversations,
                invalid_ends,
            )
        return results

    # Thực thi câu truy vấn tham số hóa trên pool và chuẩn hóa lỗi DB thành DirectoryDatabaseUnavailable.
    async def _fetch_records(self, query: str, *args) -> list:
        timeout = self._pg_timeout_seconds()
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

    # Đếm tài khoản đã tạo theo tenant, kể cả tài khoản chưa có máy lẻ hoặc đã bị khóa.
    async def count_tenant_accounts(self, tenant_uuids) -> int:
        return sum((await self.count_accounts_by_tenant(tenant_uuids)).values())

    # Đếm các tenant cùng một lần đọc để ảnh chụp V1 và V3 dùng chung thời điểm trong DB.
    async def count_accounts_by_tenant(self, tenant_uuids) -> dict[str, int]:
        if not tenant_uuids:
            return {}
        # PostgreSQL suy kiểu mảng từ cột tenant_uuid, tương thích cả bản Wazo dùng VARCHAR và UUID.
        rows = await self._fetch_records(
            """SELECT tenant_uuid::text AS tenant_uuid, COUNT(*) AS total_accounts
            FROM public.userfeatures
            WHERE tenant_uuid = ANY($1) AND uuid IS NOT NULL
            GROUP BY tenant_uuid""",
            tenant_uuids,
        )
        counts = dict.fromkeys(tenant_uuids, 0)
        counts.update((row["tenant_uuid"], row["total_accounts"]) for row in rows)
        return counts

    # Tải toàn bộ danh bạ hoạt động của một tenant từ PostgreSQL Wazo.
    async def fetch_tenant_directory(self, tenant_uuid: str, source_name: str = "wazo_user") -> list[dict]:
        tenant = _clean_text(tenant_uuid)
        if not tenant:
            return []
        records = await self._fetch_records(TENANT_DIRECTORY_SQL, tenant)
        return resolve_directory_rows(records, source_name=source_name)

    # Trả phần kết quả Web đã lọc, tổng số và thứ tự ổn định từ PostgreSQL trong cùng một truy vấn.
    async def fetch_web_contacts(
        self, tenant_uuid, owner_uuid, term, department, field, limit, offset,
        email_local_part, unassigned, *, source_name,
    ):
        # pg_schema được Settings kiểm tra trước khi dùng làm tên schema, không lấy từ request.
        query = WEB_CONTACTS_SQL.format(schema=self.settings.pg_schema)
        records = await self._fetch_records(
            query, tenant_uuid, owner_uuid, term, department, field, limit, offset,
            email_local_part, unassigned,
        )
        total = records[0]["total"] if records else 0
        return resolve_directory_rows(records, source_name=source_name), total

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

    # Tìm tên và bộ phận không dấu trong SQL, giữ từ khóa gốc để so email và máy lẻ.
    async def search_users(self, tenant_uuid: str, keyword: str, *, owner_uuid: str, source_name: str) -> list[dict]:
        tenant = _clean_text(tenant_uuid)
        term = _clean_text(keyword)
        # Từ khóa rỗng không được biến thành truy vấn trả toàn bộ tenant.
        if not tenant or not term:
            return []
        # Giữ %, _ và dấu gạch chéo ở dạng ký tự thường khi dùng ILIKE với máy lẻ.
        escaped_term = term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        records = await self._fetch_records(SEARCH_USERS_SQL, tenant, f"%{escaped_term}%", term, owner_uuid)
        contacts = []
        for record in records:
            department = _clean_text(record.get("description"))
            contacts.append({
                "id": record["id"],
                "uuid": record["uuid"],
                "firstname": _clean_text(record.get("firstname")),
                "lastname": _clean_text(record.get("lastname")),
                "email": _clean_text(record.get("email")),
                "description": department,
                "department": department,
                "number": _clean_text(record.get("extension")),
                "source": source_name,
            })
        return contacts
