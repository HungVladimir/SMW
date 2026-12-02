"""Lưu nhóm gọi cá nhân vào PostgreSQL theo tenant và UUID đã xác minh."""
import json
from uuid import UUID, uuid4

from fastapi import HTTPException
from pydantic import BaseModel, Field, field_validator

from postgres_store import StorageDatabaseUnavailable, affected_rows, clean_pg_text


class CallGroupInput(BaseModel):
    """Dữ liệu nhóm gọi hợp lệ từ client sau khi chuẩn hóa tên và danh sách thành viên."""

    name: str = Field(min_length=1, max_length=100)
    members: list[UUID] = Field(min_length=2, max_length=100)

    # Lưu tên sau khi chuẩn hóa khoảng trắng và chặn tên rỗng.
    @field_validator("name")
    @classmethod
    def clean_name(cls, value):
        cleaned = " ".join(clean_pg_text(value).split())
        if not cleaned:
            raise ValueError("Cần nhập tên nhóm.")
        return cleaned


# Tách PostgresAppDB từ Store hoặc nhận trực tiếp PostgresAppDB để tái sử dụng cho cả API lẫn test.
def _resolve_pg_db(storage):
    pg_db = getattr(storage, "pg", None)
    if pg_db is None:
        pg_db = storage
    if pg_db is None or not hasattr(pg_db, "schema"):
        raise StorageDatabaseUnavailable("Chưa cấu hình kho PostgreSQL cho nhóm gọi.")
    return pg_db


# Thực thi thao tác CRUD nhóm gọi trên PostgreSQL theo tenant và owner đã xác thực; UUID chủ không lấy từ body.
async def call_groups(storage, owner, tenant, action, group=None, value=None):
    pg_db = _resolve_pg_db(storage)
    schema = pg_db.schema
    if action == "list":
        rows = await pg_db.fetch(
            f"""SELECT id, name, members
            FROM {schema}.saved_call_groups
            WHERE tenant = $1 AND owner = $2
            ORDER BY LOWER(name), id""",
            tenant,
            owner,
        )
        return {
            "items": [
                {
                    "id": row["id"],
                    "name": row["name"],
                    "members": row["members"] if isinstance(row["members"], list) else json.loads(row["members"]),
                }
                for row in rows
            ]
        }
    if action == "delete":
        status = await pg_db.execute(
            f"""DELETE FROM {schema}.saved_call_groups
            WHERE id = $1 AND tenant = $2 AND owner = $3""",
            group,
            tenant,
            owner,
        )
        if affected_rows(status) != 1:
            raise HTTPException(404, "Không tìm thấy nhóm gọi.")
        return {"deleted": True}
    if action != "save":
        raise ValueError("Hành động nhóm gọi không hợp lệ.")
    members = list(dict.fromkeys(str(member) for member in value.members if str(member) != owner))
    if len(members) < 2:
        raise HTTPException(422, "Chọn ít nhất hai đồng nghiệp khác nhau.")
    serialized = json.dumps(members)
    if group is None:
        group = str(uuid4())
        await pg_db.execute(
            f"""INSERT INTO {schema}.saved_call_groups (id, tenant, owner, name, members)
            VALUES ($1, $2, $3, $4, $5)""",
            group,
            tenant,
            owner,
            value.name,
            serialized,
        )
    else:
        status = await pg_db.execute(
            f"""UPDATE {schema}.saved_call_groups
            SET name = $1, members = $2
            WHERE id = $3 AND tenant = $4 AND owner = $5""",
            value.name,
            serialized,
            group,
            tenant,
            owner,
        )
        if affected_rows(status) != 1:
            raise HTTPException(404, "Không tìm thấy nhóm gọi.")
    return {"id": group, "name": value.name, "members": members}
