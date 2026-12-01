"""Redis giữ phiên ngắn hạn; SQLite chỉ lưu liên kết danh tính, không lưu mật khẩu."""
from contextlib import closing
import asyncio
import json
import sqlite3
from redis.asyncio import Redis


class Store:
    """Đóng gói dữ liệu phiên và mapping bền vững theo issuer/sub/tenant."""
    # Khởi tạo client; chưa kết nối Redis khi import module.
    def __init__(self, settings):
        self.settings = settings
        self.redis = Redis.from_url(settings.redis_url, decode_responses=True,
                                    socket_timeout=5, socket_connect_timeout=5)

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

    # Đọc hoặc cập nhật mã từ IdP trong bảng riêng, không sửa schema liên kết đăng nhập.
    def _employee_ids(self, tenant, updates=()):
        self.settings.database_path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(self.settings.database_path, timeout=5)) as database, database:
            database.execute("""CREATE TABLE IF NOT EXISTS directory_employee_ids (
                tenant TEXT NOT NULL, user_uuid TEXT NOT NULL, employee_id TEXT NOT NULL,
                PRIMARY KEY(tenant, user_uuid))""")
            if updates:
                database.executemany("""INSERT INTO directory_employee_ids VALUES(?,?,?)
                    ON CONFLICT(tenant,user_uuid) DO UPDATE SET employee_id=excluded.employee_id""",
                    [(tenant, user, employee_id) for user, employee_id in updates])
                return None
            return dict(database.execute(
                "SELECT user_uuid, employee_id FROM directory_employee_ids WHERE tenant=?", (tenant,)
            ))

    # Đọc mã trong worker, chỉ dùng để ghép với UUID danh bạ đã xác minh quyền.
    async def employee_ids(self, tenant):
        return await asyncio.to_thread(self._employee_ids, tenant)

    # Giữ mã nhân viên dưới dạng chuỗi để không mất các số 0 ở đầu.
    async def remember_employee_id(self, tenant, user, employee_id):
        await self.remember_employee_ids(tenant, [(user, employee_id)])

    # Nhập báo cáo CSV đã xác minh vào một giao dịch, kể cả khi chạy script ở máy khác.
    async def remember_employee_ids(self, tenant, updates):
        if updates:
            await asyncio.to_thread(self._employee_ids, tenant, updates)

    # Thao tác SQLite có unique constraint; chạy trong worker để tránh chặn event loop.
    def _mapping(self, identity, tenant, value=None):
        path = self.settings.database_path
        path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(path, timeout=10)) as db, db:
            db.row_factory = sqlite3.Row
            db.execute("""CREATE TABLE IF NOT EXISTS identities (
                identity TEXT NOT NULL, tenant TEXT NOT NULL, user_uuid TEXT NOT NULL,
                username TEXT NOT NULL, managed INTEGER NOT NULL,
                PRIMARY KEY(identity, tenant), UNIQUE(tenant, user_uuid))""")
            if value:
                db.execute("INSERT INTO identities VALUES (?, ?, ?, ?, ?)",
                           (identity, tenant, value["user_uuid"], value["username"], int(value["managed"])))
            row = db.execute("SELECT * FROM identities WHERE identity=? AND tenant=?",
                             (identity, tenant)).fetchone()
            return dict(row) if row else None

    # Đọc/ghi mapping ngoài event loop; không lưu token hoặc credential vào SQLite.
    async def mapping(self, identity, tenant, value=None):
        return await asyncio.to_thread(self._mapping, identity, tenant, value)

    # Tự chuyển liên kết sang issuer mới (vd dev.idp -> ssodev.idp) nếu trùng user_uuid và khác issuer; chặn 2 sub cùng issuer.
    def _migrate_issuer_mapping(self, identity, tenant, value):
        path = self.settings.database_path
        path.parent.mkdir(parents=True, exist_ok=True)
        new_issuer = identity.partition("\0")[0]
        with closing(sqlite3.connect(path, timeout=10)) as db, db:
            db.row_factory = sqlite3.Row
            db.execute("""CREATE TABLE IF NOT EXISTS identities (
                identity TEXT NOT NULL, tenant TEXT NOT NULL, user_uuid TEXT NOT NULL,
                username TEXT NOT NULL, managed INTEGER NOT NULL,
                PRIMARY KEY(identity, tenant), UNIQUE(tenant, user_uuid))""")
            db.execute("BEGIN IMMEDIATE")
            by_identity = db.execute(
                "SELECT * FROM identities WHERE identity=? AND tenant=?",
                (identity, tenant),
            ).fetchone()
            if by_identity is not None:
                if by_identity["user_uuid"] != value["user_uuid"]:
                    raise sqlite3.IntegrityError("identity already linked to another user_uuid")
                if bool(by_identity["managed"]) != bool(value["managed"]) or by_identity["username"] != value["username"]:
                    db.execute(
                        "UPDATE identities SET username=?, managed=? WHERE identity=? AND tenant=? AND user_uuid=?",
                        (value["username"], int(value["managed"]), identity, tenant, value["user_uuid"]),
                    )
                row = db.execute("SELECT * FROM identities WHERE identity=? AND tenant=?", (identity, tenant)).fetchone()
                return dict(row) if row else None

            by_user = db.execute(
                "SELECT * FROM identities WHERE tenant=? AND user_uuid=?",
                (tenant, value["user_uuid"]),
            ).fetchone()
            if by_user is None:
                db.execute(
                    "INSERT INTO identities VALUES (?, ?, ?, ?, ?)",
                    (identity, tenant, value["user_uuid"], value["username"], int(value["managed"])),
                )
            else:
                old_issuer = by_user["identity"].partition("\0")[0]
                # Hai subject khác nhau thuộc cùng một issuer tuyệt đối không được chiếm cùng user_uuid.
                if old_issuer == new_issuer:
                    raise sqlite3.IntegrityError("same issuer subject conflict for user_uuid")
                updated = db.execute(
                    "UPDATE identities SET identity=?, username=?, managed=? WHERE tenant=? AND user_uuid=? AND identity=?",
                    (identity, value["username"], int(value["managed"]), tenant, value["user_uuid"], by_user["identity"]),
                )
                if updated.rowcount != 1:
                    raise sqlite3.IntegrityError("failed to migrate issuer mapping")
            row = db.execute("SELECT * FROM identities WHERE identity=? AND tenant=?", (identity, tenant)).fetchone()
            return dict(row) if row else None

    # Chuyển/cập nhật mapping an toàn giữa các issuer khi được phép trong giai đoạn chuyển đổi.
    async def migrate_issuer_mapping(self, identity, tenant, value):
        return await asyncio.to_thread(self._migrate_issuer_mapping, identity, tenant, value)

    # Tra liên kết hiện có theo user_uuid trong tenant để phát hiện xung đột cùng issuer trước khi đổi mật khẩu.
    def _user_mapping(self, tenant, user_uuid):
        path = self.settings.database_path
        if not path.is_file():
            return None
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=10)) as db:
            db.row_factory = sqlite3.Row
            try:
                row = db.execute(
                    "SELECT * FROM identities WHERE tenant=? AND user_uuid=?",
                    (tenant, user_uuid),
                ).fetchone()
            except sqlite3.OperationalError:
                return None
            return dict(row) if row else None

    async def user_mapping(self, tenant, user_uuid):
        return await asyncio.to_thread(self._user_mapping, tenant, user_uuid)

    # Thay binding cũ theo UUID kỳ vọng trong một transaction; không ghi đè sửa đổi khác.
    def _replace_mapping(self, identity, tenant, expected_user_uuid, value):
        with closing(sqlite3.connect(self.settings.database_path, timeout=10)) as database, database:
            result = database.execute(
                "UPDATE identities SET user_uuid=?, username=?, managed=? "
                "WHERE identity=? AND tenant=? AND user_uuid=?",
                (value["user_uuid"], value["username"], int(value["managed"]),
                 identity, tenant, expected_user_uuid),
            )
            if result.rowcount != 1:
                from oidc import fail
                fail("WAZO_MAPPING_CHANGED", "Liên kết tài khoản vừa thay đổi; vui lòng đăng nhập lại.", 409)

    # Cập nhật UUID mới sau khi Wazo xác nhận UUID đã liên kết không còn tồn tại.
    async def replace_mapping(self, identity, tenant, expected_user_uuid, value):
        await asyncio.to_thread(self._replace_mapping, identity, tenant, expected_user_uuid, value)
