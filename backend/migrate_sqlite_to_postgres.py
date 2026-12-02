"""Di trú dữ liệu bền vững từ SQLite sang PostgreSQL schema smartcall theo cơ chế idempotent."""
import argparse
import asyncio
from contextlib import closing
import json
import logging
from pathlib import Path
import sqlite3
import sys

from config import Settings
from postgres_store import (
    PostgresAppDB,
    StorageConflictError,
    StorageDatabaseUnavailable,
    affected_rows,
    clean_pg_text,
    normalize_pg_identity,
    validate_pg_schema,
)

logger = logging.getLogger(__name__)

MIGRATION_TABLES = (
    "identities",
    "directory_employee_ids",
    "sso_registration_requests",
    "saved_call_groups",
)


# Khai báo tham số CLI hỗ trợ chọn file SQLite cũ, giữ bảng thử nghiệm hoặc chỉ xóa test_table.
def build_parser():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--sqlite",
        type=Path,
        default=None,
        help="Đường dẫn file SQLite nguồn; mặc định đọc Settings().database_path.",
    )
    parser.add_argument(
        "--schema",
        help="Tên schema PostgreSQL đích; mặc định đọc SMARTCALL_PG_SCHEMA/backend/.env.",
    )
    parser.add_argument(
        "--keep-test-table",
        action="store_true",
        help="Giữ lại bảng {schema}.test_table thay vì xóa khi di trú.",
    )
    parser.add_argument(
        "--drop-test-table-only",
        action="store_true",
        help="Chỉ đảm bảo schema PostgreSQL và xóa {schema}.test_table, không đọc file SQLite.",
    )
    return parser


# Đọc toàn bộ bảng hiện có trong SQLite ở chế độ chỉ đọc để tránh sửa đổi hoặc tạo file nguồn.
def _read_sqlite_snapshot(sqlite_path: Path) -> dict[str, list[dict]]:
    snapshot = {table: [] for table in MIGRATION_TABLES}
    uri = sqlite_path.resolve().as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True, timeout=10)) as db:
        db.row_factory = sqlite3.Row
        existing_tables = {
            row["name"]
            for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")
        }
        for table in MIGRATION_TABLES:
            if table not in existing_tables:
                continue
            rows = db.execute(f"SELECT * FROM {table}").fetchall()
            snapshot[table] = [dict(row) for row in rows]
    return snapshot


# Di trú idempotent 4 bảng từ SQLite sang PostgreSQL, chuẩn hóa kiểu boolean và hỗ trợ xóa test_table.
async def migrate_database(
    pg_db: PostgresAppDB,
    sqlite_path=None,
    drop_test_table: bool = True,
    *,
    drop_test_table_only: bool = False,
) -> dict:
    schema = validate_pg_schema(pg_db.schema)
    await pg_db.ensure_schema()
    if drop_test_table:
        await pg_db.execute(f"DROP TABLE IF EXISTS {schema}.test_table")

    summary = {
        "schema": schema,
        "sqlite_path": str(sqlite_path) if sqlite_path is not None else "",
        "sqlite_found": False,
        "dropped_test_table": bool(drop_test_table),
        "migrated": {table: 0 for table in MIGRATION_TABLES},
        "source_counts": {table: 0 for table in MIGRATION_TABLES},
    }

    if drop_test_table_only:
        return summary
    if sqlite_path is None:
        logger.warning("Chưa chỉ định đường dẫn SQLite nguồn; chỉ đảm bảo schema PostgreSQL.")
        return summary

    source_path = Path(sqlite_path)
    if not source_path.is_file():
        logger.warning("Không tìm thấy file SQLite nguồn %s; bỏ qua bước chép dữ liệu.", source_path)
        return summary

    summary["sqlite_found"] = True
    snapshot = await asyncio.to_thread(_read_sqlite_snapshot, source_path)
    for table in MIGRATION_TABLES:
        summary["source_counts"][table] = len(snapshot[table])

    async with pg_db.transaction() as conn:
        for row in snapshot["identities"]:
            clean_identity = normalize_pg_identity(row["identity"])
            clean_tenant = clean_pg_text(row["tenant"])
            if not clean_identity or not clean_tenant:
                continue
            status = await conn.execute(
                f"""INSERT INTO {schema}.identities (identity, tenant, user_uuid, username, managed)
                VALUES ($1, $2, $3, $4, $5)
                ON CONFLICT DO NOTHING""",
                clean_identity,
                clean_tenant,
                clean_pg_text(row["user_uuid"]),
                clean_pg_text(row["username"]),
                bool(row.get("managed")),
            )
            summary["migrated"]["identities"] += affected_rows(status)

        for row in snapshot["directory_employee_ids"]:
            status = await conn.execute(
                f"""INSERT INTO {schema}.directory_employee_ids (tenant, user_uuid, employee_id)
                VALUES ($1, $2, $3)
                ON CONFLICT (tenant, user_uuid) DO UPDATE
                SET employee_id = EXCLUDED.employee_id""",
                clean_pg_text(row["tenant"]),
                clean_pg_text(row["user_uuid"]),
                clean_pg_text(row["employee_id"]),
            )
            summary["migrated"]["directory_employee_ids"] += affected_rows(status)

        for row in snapshot["sso_registration_requests"]:
            clean_email = clean_pg_text(row.get("email")).strip().casefold()
            clean_tenant = clean_pg_text(row.get("tenant"))
            if not clean_email or not clean_tenant:
                continue
            status = await conn.execute(
                f"""INSERT INTO {schema}.sso_registration_requests (
                    email, tenant, name, firstname, lastname, department, employee_id,
                    identity, approved, created_at, updated_at, approved_at, approved_by
                ) VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11, $12, $13)
                ON CONFLICT (tenant, email) DO NOTHING""",
                clean_email,
                clean_tenant,
                clean_pg_text(row.get("name") or clean_email),
                clean_pg_text(row.get("firstname")),
                clean_pg_text(row.get("lastname")),
                clean_pg_text(row.get("department")),
                clean_pg_text(row.get("employee_id")),
                normalize_pg_identity(row.get("identity") or ""),
                bool(row.get("approved")),
                clean_pg_text(row.get("created_at")),
                clean_pg_text(row.get("updated_at")),
                clean_pg_text(row.get("approved_at")),
                clean_pg_text(row.get("approved_by")),
            )
            summary["migrated"]["sso_registration_requests"] += affected_rows(status)

        for row in snapshot["saved_call_groups"]:
            status = await conn.execute(
                f"""INSERT INTO {schema}.saved_call_groups (id, tenant, owner, name, members)
                VALUES ($1, $2, $3, $4, $5)
                ON CONFLICT (id) DO NOTHING""",
                clean_pg_text(row["id"]),
                clean_pg_text(row["tenant"]),
                clean_pg_text(row["owner"]),
                clean_pg_text(row["name"]),
                clean_pg_text(row["members"]),
            )
            summary["migrated"]["saved_call_groups"] += affected_rows(status)

    return summary


# Nạp cấu hình hiệu lực theo --schema mà không làm lộ mật khẩu DB.
def _resolve_effective_settings(arguments, settings=None, pg_db=None) -> Settings:
    base_settings = settings or getattr(pg_db, "settings", None)
    if base_settings is None:
        if arguments.schema:
            return Settings(pg_schema=arguments.schema)
        return Settings()
    if arguments.schema:
        return base_settings.model_copy(update={"pg_schema": validate_pg_schema(arguments.schema)})
    return base_settings


# Chạy di trú bất đồng bộ từ đối số CLI và in tóm tắt JSON kết quả.
async def run_async(arguments, *, settings=None, pg_db=None) -> int:
    effective_settings = _resolve_effective_settings(arguments, settings=settings, pg_db=pg_db)
    sqlite_path = arguments.sqlite if arguments.sqlite is not None else effective_settings.database_path
    db = pg_db or PostgresAppDB(effective_settings)
    owns_db = pg_db is None
    try:
        summary = await migrate_database(
            db,
            sqlite_path=sqlite_path,
            drop_test_table=not arguments.keep_test_table,
            drop_test_table_only=arguments.drop_test_table_only,
        )
        if not arguments.drop_test_table_only and not summary["sqlite_found"]:
            print(
                f"Cảnh báo: Không tìm thấy file SQLite nguồn ({summary['sqlite_path']}); chỉ đảm bảo schema PostgreSQL.",
                file=sys.stderr,
            )
        print(json.dumps(summary, ensure_ascii=False, indent=2))
        return 0
    finally:
        if owns_db:
            await db.close()


# Điểm vào bất đồng bộ trả mã lỗi sạch nếu thiếu cấu hình hoặc mất kết nối DB.
async def main_async(argv=None, *, settings=None, pg_db=None) -> int:
    arguments = build_parser().parse_args(argv)
    try:
        return await run_async(arguments, settings=settings, pg_db=pg_db)
    except (StorageConflictError, StorageDatabaseUnavailable, sqlite3.Error, OSError, ValueError) as error:
        print("Lỗi: " + str(error), file=sys.stderr)
    return 1


# Điểm vào CLI đồng bộ; luôn kiểm soát lỗi kết nối/SQL và không in credential.
def main(argv=None, *, settings=None, pg_db=None) -> int:
    arguments = build_parser().parse_args(argv)
    try:
        return asyncio.run(run_async(arguments, settings=settings, pg_db=pg_db))
    except (StorageConflictError, StorageDatabaseUnavailable, sqlite3.Error, OSError, ValueError) as error:
        print("Lỗi: " + str(error), file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
