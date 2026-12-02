"""Redis giữ phiên ngắn hạn; PostgreSQL lưu liên kết danh tính và dữ liệu bền vững, không lưu mật khẩu."""
from datetime import datetime, timezone
import json

from redis.asyncio import Redis

from postgres_store import (
    PostgresAppDB,
    StorageConflictError,
    StorageDatabaseUnavailable,
    affected_rows,
    clean_pg_text,
    normalize_pg_identity,
    split_identity,
)


# Chuẩn hóa email về chữ thường không khoảng trắng để làm khóa tra cứu thống nhất.
def _normalize_email(email) -> str:
    return clean_pg_text(email).strip().casefold()


# Chuẩn hóa bản ghi liên kết danh tính từ PostgreSQL/pool giả lập về dict thuần Python.
def _serialize_identity_row(row):
    if row is None:
        return None
    record = dict(row)
    record["managed"] = bool(record.get("managed"))
    return record


# Chuẩn hóa bản ghi phê duyệt đăng ký Single ID với cờ approved kiểu bool.
def _serialize_approval_row(row):
    if row is None:
        return None
    record = dict(row)
    record["approved"] = bool(record.get("approved"))
    return record


class Store:
    """Đóng gói dữ liệu phiên Redis và mapping bền vững PostgreSQL theo issuer/sub/tenant."""

    # Khởi tạo client Redis và pool PostgreSQL nghiệp vụ; chưa mở kết nối mạng khi import module.
    def __init__(self, settings, *, pg_db=None, pg_pool_factory=None):
        self.settings = settings
        self.redis = Redis.from_url(
            settings.redis_url,
            decode_responses=True,
            socket_timeout=5,
            socket_connect_timeout=5,
        )
        self.pg = pg_db or PostgresAppDB(settings, pool_factory=pg_pool_factory)

    # Mở pool PostgreSQL và đảm bảo 4 bảng nghiệp vụ sẵn sàng khi khởi động ứng dụng.
    async def start(self) -> None:
        await self.pg.start()

    # Đóng pool PostgreSQL trước rồi đóng client Redis khi tắt ứng dụng hoặc kết thúc CLI.
    async def close(self) -> None:
        try:
            await self.pg.close()
        finally:
            await self.redis.aclose()

    # Tạo khóa Redis theo namespace ứng dụng, nhóm dữ liệu và mã bản ghi.
    def key(self, resource, identifier):
        return f"{self.settings.redis_prefix}:{resource}:{identifier}"

    # Đọc JSON; giao dịch OIDC được lấy và xóa nguyên tử để chống replay.
    async def get(self, resource, identifier, consume=False):
        if not identifier:
            return None
        key = self.key(resource, identifier)
        # Giao dịch xác thực chỉ được dùng một lần, kể cả khi hai request đến đồng thời.
        if consume:
            stored_json = await self.redis.getdel(key)
        else:
            stored_json = await self.redis.get(key)
        if not stored_json:
            return None
        return json.loads(stored_json)

    # Mọi dữ liệu phiên đều có thời hạn; không tạo key sống vô hạn.
    async def put(self, resource, identifier, value, ttl):
        await self.redis.set(self.key(resource, identifier), json.dumps(value), ex=max(1, int(ttl)))

    # Xóa phiên server khi đăng xuất; không đụng mapping tài khoản.
    async def delete(self, resource, identifier):
        if identifier:
            await self.redis.delete(self.key(resource, identifier))

    # Đọc toàn bộ mã nhân viên theo tenant để ghép với UUID danh bạ đã xác minh quyền.
    async def employee_ids(self, tenant) -> dict[str, str]:
        schema = self.pg.schema
        clean_tenant = clean_pg_text(tenant)
        rows = await self.pg.fetch(
            f"""SELECT user_uuid, employee_id
            FROM {schema}.directory_employee_ids
            WHERE tenant = $1""",
            clean_tenant,
        )
        return {row["user_uuid"]: row["employee_id"] for row in rows}

    # Giữ mã nhân viên dưới dạng chuỗi để không mất các số 0 ở đầu.
    async def remember_employee_id(self, tenant, user, employee_id) -> None:
        await self.remember_employee_ids(tenant, [(user, employee_id)])

    # Nhập lô mã nhân viên đã xác minh trong một giao dịch upsert nguyên tử.
    async def remember_employee_ids(self, tenant, updates) -> None:
        clean_tenant = clean_pg_text(tenant)
        records = [
            (clean_tenant, clean_pg_text(user), clean_pg_text(employee_id))
            for user, employee_id in (updates or ())
        ]
        if not records:
            return
        schema = self.pg.schema
        await self.pg.executemany(
            f"""INSERT INTO {schema}.directory_employee_ids (tenant, user_uuid, employee_id)
            VALUES ($1, $2, $3)
            ON CONFLICT (tenant, user_uuid) DO UPDATE
            SET employee_id = EXCLUDED.employee_id""",
            records,
        )

    # Đọc hoặc chèn mapping danh tính trong PostgreSQL; trùng khóa duy nhất sẽ ném StorageConflictError.
    async def mapping(self, identity, tenant, value=None):
        schema = self.pg.schema
        clean_identity = normalize_pg_identity(identity)
        clean_tenant = clean_pg_text(tenant)
        select_query = f"""SELECT identity, tenant, user_uuid, username, managed
            FROM {schema}.identities
            WHERE identity = $1 AND tenant = $2"""
        if not value:
            row = await self.pg.fetchrow(select_query, clean_identity, clean_tenant)
            return _serialize_identity_row(row)
        clean_user_uuid = clean_pg_text(value["user_uuid"])
        clean_username = clean_pg_text(value["username"])
        async with self.pg.transaction() as conn:
            await conn.execute(
                f"""INSERT INTO {schema}.identities (identity, tenant, user_uuid, username, managed)
                VALUES ($1, $2, $3, $4, $5)""",
                clean_identity,
                clean_tenant,
                clean_user_uuid,
                clean_username,
                bool(value["managed"]),
            )
            row = await conn.fetchrow(select_query, clean_identity, clean_tenant)
            return _serialize_identity_row(row)

    # Tự chuyển liên kết sang issuer mới (vd dev.idp -> ssodev.idp) nếu trùng user_uuid và khác issuer; chặn 2 sub cùng issuer.
    async def migrate_issuer_mapping(self, identity, tenant, value):
        schema = self.pg.schema
        clean_identity = normalize_pg_identity(identity)
        clean_tenant = clean_pg_text(tenant)
        clean_user_uuid = clean_pg_text(value["user_uuid"])
        clean_username = clean_pg_text(value["username"])
        new_issuer = split_identity(clean_identity)[0]
        select_by_identity = f"""SELECT identity, tenant, user_uuid, username, managed
            FROM {schema}.identities
            WHERE identity = $1 AND tenant = $2"""
        async with self.pg.transaction() as conn:
            by_identity = await conn.fetchrow(select_by_identity + " FOR UPDATE", clean_identity, clean_tenant)
            if by_identity is not None:
                if by_identity["user_uuid"] != clean_user_uuid:
                    raise StorageConflictError("identity already linked to another user_uuid")
                if (
                    bool(by_identity["managed"]) != bool(value["managed"])
                    or by_identity["username"] != clean_username
                ):
                    await conn.execute(
                        f"""UPDATE {schema}.identities
                        SET username = $1, managed = $2
                        WHERE identity = $3 AND tenant = $4 AND user_uuid = $5""",
                        clean_username,
                        bool(value["managed"]),
                        clean_identity,
                        clean_tenant,
                        clean_user_uuid,
                    )
                row = await conn.fetchrow(select_by_identity, clean_identity, clean_tenant)
                return _serialize_identity_row(row)

            by_user = await conn.fetchrow(
                f"""SELECT identity, tenant, user_uuid, username, managed
                FROM {schema}.identities
                WHERE tenant = $1 AND user_uuid = $2 FOR UPDATE""",
                clean_tenant,
                clean_user_uuid,
            )
            if by_user is None:
                await conn.execute(
                    f"""INSERT INTO {schema}.identities (identity, tenant, user_uuid, username, managed)
                    VALUES ($1, $2, $3, $4, $5)""",
                    clean_identity,
                    clean_tenant,
                    clean_user_uuid,
                    clean_username,
                    bool(value["managed"]),
                )
            else:
                old_issuer = split_identity(by_user["identity"])[0]
                # Hai subject khác nhau thuộc cùng một issuer tuyệt đối không được chiếm cùng user_uuid.
                if old_issuer == new_issuer:
                    raise StorageConflictError("same issuer subject conflict for user_uuid")
                status = await conn.execute(
                    f"""UPDATE {schema}.identities
                    SET identity = $1, username = $2, managed = $3
                    WHERE tenant = $4 AND user_uuid = $5 AND identity = $6""",
                    clean_identity,
                    clean_username,
                    bool(value["managed"]),
                    clean_tenant,
                    clean_user_uuid,
                    by_user["identity"],
                )
                if affected_rows(status) != 1:
                    raise StorageConflictError("failed to migrate issuer mapping")
            row = await conn.fetchrow(select_by_identity, clean_identity, clean_tenant)
            return _serialize_identity_row(row)

    # Tra liên kết hiện có theo user_uuid trong tenant để phát hiện xung đột cùng issuer trước khi đổi mật khẩu.
    async def user_mapping(self, tenant, user_uuid):
        schema = self.pg.schema
        row = await self.pg.fetchrow(
            f"""SELECT identity, tenant, user_uuid, username, managed
            FROM {schema}.identities
            WHERE tenant = $1 AND user_uuid = $2""",
            clean_pg_text(tenant),
            clean_pg_text(user_uuid),
        )
        return _serialize_identity_row(row)

    # Thay binding cũ theo UUID kỳ vọng với điều kiện khớp dòng để không ghi đè sửa đổi đồng thời.
    async def replace_mapping(self, identity, tenant, expected_user_uuid, value) -> None:
        schema = self.pg.schema
        status = await self.pg.execute(
            f"""UPDATE {schema}.identities
            SET user_uuid = $1, username = $2, managed = $3
            WHERE identity = $4 AND tenant = $5 AND user_uuid = $6""",
            clean_pg_text(value["user_uuid"]),
            clean_pg_text(value["username"]),
            bool(value["managed"]),
            normalize_pg_identity(identity),
            clean_pg_text(tenant),
            clean_pg_text(expected_user_uuid),
        )
        if affected_rows(status) != 1:
            from oidc import fail
            fail("WAZO_MAPPING_CHANGED", "Liên kết tài khoản vừa thay đổi; vui lòng đăng nhập lại.", 409)

    # Đọc yêu cầu phê duyệt đăng nhập Single ID theo tenant và email đã chuẩn hóa.
    async def get_registration_approval(self, tenant, email):
        clean_tenant = clean_pg_text(tenant)
        clean_email = _normalize_email(email)
        if not clean_tenant or not clean_email:
            return None
        schema = self.pg.schema
        row = await self.pg.fetchrow(
            f"""SELECT *
            FROM {schema}.sso_registration_requests
            WHERE tenant = $1 AND email = $2""",
            clean_tenant,
            clean_email,
        )
        return _serialize_approval_row(row)

    # Tạo hoặc cập nhật hồ sơ chờ duyệt mà không ghi đè trạng thái đã phê duyệt trước đó.
    async def upsert_pending_approval(self, tenant, email, profile, identity):
        clean_tenant = clean_pg_text(tenant)
        clean_email = _normalize_email(email)
        if not clean_tenant or not clean_email:
            raise ValueError("Cần tenant và email hợp lệ để lưu yêu cầu phê duyệt.")
        info = profile or {}
        name = clean_pg_text(info.get("name")).strip() or clean_email
        firstname = clean_pg_text(info.get("firstname")).strip()
        lastname = clean_pg_text(info.get("lastname")).strip()
        department = clean_pg_text(info.get("department")).strip()
        employee_id = clean_pg_text(info.get("employee_id")).strip()
        clean_identity = normalize_pg_identity(identity)
        now = datetime.now(timezone.utc).isoformat()
        schema = self.pg.schema
        async with self.pg.transaction() as conn:
            await conn.execute(
                f"""INSERT INTO {schema}.sso_registration_requests (
                    email, tenant, name, firstname, lastname, department, employee_id,
                    identity, approved, created_at, updated_at, approved_at, approved_by
                ) VALUES ($1, $2, $3, $4, $5, $6, $7, $8, FALSE, $9, $10, '', '')
                ON CONFLICT (tenant, email) DO UPDATE SET
                    name = EXCLUDED.name,
                    firstname = EXCLUDED.firstname,
                    lastname = EXCLUDED.lastname,
                    department = EXCLUDED.department,
                    employee_id = EXCLUDED.employee_id,
                    identity = EXCLUDED.identity,
                    updated_at = EXCLUDED.updated_at""",
                clean_email,
                clean_tenant,
                name,
                firstname,
                lastname,
                department,
                employee_id,
                clean_identity,
                now,
                now,
            )
            row = await conn.fetchrow(
                f"""SELECT *
                FROM {schema}.sso_registration_requests
                WHERE tenant = $1 AND email = $2""",
                clean_tenant,
                clean_email,
            )
            return _serialize_approval_row(row)

    # Liệt kê các yêu cầu theo tenant, ưu tiên hàng chờ duyệt mới cập nhật lên đầu.
    async def list_registration_approvals(self, tenant):
        clean_tenant = clean_pg_text(tenant)
        if not clean_tenant:
            return []
        schema = self.pg.schema
        rows = await self.pg.fetch(
            f"""SELECT *
            FROM {schema}.sso_registration_requests
            WHERE tenant = $1
            ORDER BY approved ASC, updated_at DESC, created_at DESC, email ASC""",
            clean_tenant,
        )
        return [_serialize_approval_row(row) for row in rows]

    # Đánh dấu phê duyệt (hoặc hoàn tác duyệt) cho yêu cầu đã tồn tại.
    async def set_registration_approved(self, tenant, email, approved_by, approved=True):
        clean_tenant = clean_pg_text(tenant)
        clean_email = _normalize_email(email)
        if not clean_tenant or not clean_email:
            return None
        now = datetime.now(timezone.utc).isoformat()
        approved_flag = bool(approved)
        approved_at = now if approved_flag else ""
        actor = clean_pg_text(approved_by).strip() if approved_flag else ""
        schema = self.pg.schema
        async with self.pg.transaction() as conn:
            status = await conn.execute(
                f"""UPDATE {schema}.sso_registration_requests
                SET approved = $1, approved_by = $2, approved_at = $3, updated_at = $4
                WHERE tenant = $5 AND email = $6""",
                approved_flag,
                actor,
                approved_at,
                now,
                clean_tenant,
                clean_email,
            )
            if affected_rows(status) != 1:
                return None
            row = await conn.fetchrow(
                f"""SELECT *
                FROM {schema}.sso_registration_requests
                WHERE tenant = $1 AND email = $2""",
                clean_tenant,
                clean_email,
            )
            return _serialize_approval_row(row)

    # Xóa yêu cầu phê duyệt theo tenant và email; trả về True nếu có dòng bị xóa.
    async def delete_registration_approval(self, tenant, email) -> bool:
        clean_tenant = clean_pg_text(tenant)
        clean_email = _normalize_email(email)
        if not clean_tenant or not clean_email:
            return False
        schema = self.pg.schema
        status = await self.pg.execute(
            f"""DELETE FROM {schema}.sso_registration_requests
            WHERE tenant = $1 AND email = $2""",
            clean_tenant,
            clean_email,
        )
        return affected_rows(status) > 0
