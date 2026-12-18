"""Xử lý lưu trữ, băm SHA-256, tải xuống an toàn và tạo payload check-update cho APK Android."""
import asyncio
import hashlib
import logging
import os
from pathlib import Path
import re
import subprocess
import tempfile
import time
from urllib.parse import quote, urlsplit

from fastapi import Request

from oidc import fail
from postgres_store import clean_pg_text

logger = logging.getLogger(__name__)

APK_MEDIA_TYPE = "application/vnd.android.package-archive"
_PG_INT32_MAX = 2_147_483_647
_MAX_VERSION_NAME_LENGTH = 64
_MAX_RELEASE_NOTES_LENGTH = 4000
_HOST_HEADER_RE = re.compile(r"^[A-Za-z0-9.\-:[\]]+$")
_TRUE_FLAGS = frozenset({"true", "1", "yes", "on"})
_FALSE_FLAGS = frozenset({"", "false", "0", "no", "off"})


# Lấy scheme/host ưu tiên theo proxy (x-forwarded-proto/host) hoặc host của request, fallback về public_origin.
def resolve_release_base_url(request: Request, settings) -> str:
    fallback = str(getattr(settings, "public_origin", "") or "").strip().rstrip("/")
    raw_proto = (request.headers.get("x-forwarded-proto") or "").split(",", 1)[0].strip().lower()
    if raw_proto not in ("http", "https"):
        url_scheme = str(getattr(request.url, "scheme", "") or "").lower()
        raw_proto = url_scheme if url_scheme in ("http", "https") else (urlsplit(fallback).scheme or "http")

    forwarded_host = (request.headers.get("x-forwarded-host") or "").split(",", 1)[0].strip()
    direct_host = (request.headers.get("host") or "").split(",", 1)[0].strip()
    url_host = str(getattr(request.url, "netloc", "") or "").strip()
    raw_host = forwarded_host or direct_host or url_host
    # Chỉ ghép host hợp lệ (không chứa '/', '?', '@', khoảng trắng) để tránh header injection vào link tải APK.
    if raw_host and _HOST_HEADER_RE.fullmatch(raw_host):
        return f"{raw_proto}://{raw_host}".rstrip("/")
    return fallback


# Tạo đường dẫn tải file APK chuẩn dưới /api/v1/apk/ để hoạt động thống nhất qua Vite proxy, Nginx và gọi trực tiếp.
def build_apk_url(base_url: str, file_name: str) -> str:
    clean_base = str(base_url or "").strip().rstrip("/")
    encoded_name = quote(str(file_name or ""), safe="")
    return f"{clean_base}/api/v1/apk/{encoded_name}"


# Đóng gói đúng 10 trường JSON mà App Android và trang /download yêu cầu từ /api/v1/check-update.
def build_check_update_payload(latest: dict | None, base_url: str) -> dict:
    if not latest:
        return {
            "hasRelease": False,
            "versionCode": 0,
            "versionName": "",
            "apkUrl": "",
            "fileName": "",
            "fileSize": 0,
            "sha256": "",
            "releaseNotes": "",
            "forceUpdate": False,
            "updatedAt": None,
        }
    file_name = str(latest.get("file_name") or "")
    return {
        "hasRelease": True,
        "versionCode": int(latest.get("version_code") or 0),
        "versionName": str(latest.get("version_name") or ""),
        "apkUrl": build_apk_url(base_url, file_name),
        "fileName": file_name,
        "fileSize": int(latest.get("file_size") or 0),
        "sha256": str(latest.get("sha256") or ""),
        "releaseNotes": str(latest.get("release_notes") or ""),
        "forceUpdate": bool(latest.get("force_update")),
        "updatedAt": latest.get("created_at"),
    }


# Chuyển một bản ghi app_releases sang định dạng camelCase đầy đủ cho giao diện quản trị Web Admin.
def serialize_admin_release(item: dict, base_url: str) -> dict:
    file_name = str(item.get("file_name") or "")
    return {
        "id": str(item.get("id") or ""),
        "versionCode": int(item.get("version_code") or 0),
        "versionName": str(item.get("version_name") or ""),
        "fileName": file_name,
        "originalName": str(item.get("original_name") or ""),
        "fileSize": int(item.get("file_size") or 0),
        "sha256": str(item.get("sha256") or ""),
        "releaseNotes": str(item.get("release_notes") or ""),
        "forceUpdate": bool(item.get("force_update")),
        "updatedAt": item.get("created_at"),
        "createdBy": str(item.get("created_by") or ""),
        "apkUrl": build_apk_url(base_url, file_name),
    }


# Tạo payload cho GET /api/admin/releases gồm endpoint check-update, bản mới nhất và toàn bộ lịch sử.
def build_admin_releases_payload(items: list[dict], base_url: str) -> dict:
    clean_base = str(base_url or "").strip().rstrip("/")
    history = [serialize_admin_release(item, clean_base) for item in items]
    return {
        "apiEndpoint": f"{clean_base}/api/v1/check-update",
        "latest": history[0] if history else None,
        "history": history,
    }


# Kiểm tra và chuẩn hóa các tham số query metadata khi Admin phát hành phiên bản APK mới.
def parse_release_upload_params(
    version_code_raw: str,
    version_name_raw: str,
    release_notes_raw: str = "",
    force_update_raw: str = "false",
) -> dict:
    clean_code_text = clean_pg_text(version_code_raw).strip()
    try:
        version_code = int(clean_code_text)
    except ValueError:
        version_code = 0
    # Giới hạn versionCode trong khoảng INTEGER 32-bit dương để khớp schema PostgreSQL và chuẩn Android.
    if version_code <= 0 or version_code > _PG_INT32_MAX:
        fail("RELEASE_VERSION_CODE_INVALID", "versionCode phải là số nguyên dương (ví dụ: 2).", 400)

    version_name = clean_pg_text(version_name_raw).strip()
    if not version_name or len(version_name) > _MAX_VERSION_NAME_LENGTH:
        fail("RELEASE_VERSION_NAME_INVALID", "Vui lòng nhập versionName hợp lệ (ví dụ: 2.0.1).", 400)

    release_notes = clean_pg_text(release_notes_raw).strip()
    if len(release_notes) > _MAX_RELEASE_NOTES_LENGTH:
        fail("RELEASE_NOTES_TOO_LONG", f"Ghi chú phát hành tối đa {_MAX_RELEASE_NOTES_LENGTH} ký tự.", 400)

    clean_force = clean_pg_text(force_update_raw).strip().lower()
    if clean_force in _TRUE_FLAGS:
        force_update = True
    elif clean_force in _FALSE_FLAGS:
        force_update = False
    else:
        fail("RELEASE_FORCE_UPDATE_INVALID", "Giá trị forceUpdate không hợp lệ.", 400)

    return {
        "version_code": version_code,
        "version_name": version_name,
        "release_notes": release_notes,
        "force_update": force_update,
    }


# Định dạng thông báo giới hạn dung lượng APK dễ đọc (MB hoặc bytes nếu cấu hình ngưỡng nhỏ trong test).
def _format_size_limit(max_bytes: int) -> str:
    if max_bytes >= 1024 * 1024 and max_bytes % (1024 * 1024) == 0:
        return f"{max_bytes // (1024 * 1024)} MB"
    return f"{max_bytes} bytes"


# Làm sạch tên file gốc từ query param và bắt buộc đúng định dạng .apk trước khi mở file tạm.
def _sanitize_apk_original_name(original_name: str) -> str:
    raw = str(original_name or "")
    if "\x00" in raw or any(ord(ch) < 32 for ch in raw):
        fail("RELEASE_INVALID_FILE_TYPE", "Tên file .apk chứa ký tự điều khiển không hợp lệ.", 400)
    # Cắt bỏ đường dẫn kiểu Windows hoặc POSIX nếu trình duyệt cũ gửi kèm thư mục.
    clean_name = Path(raw.replace("\\", "/")).name.strip()
    if (
        not clean_name
        or len(clean_name) > 255
        or clean_name in (".", "..", ".apk")
        or not clean_name.lower().endswith(".apk")
    ):
        fail("RELEASE_INVALID_FILE_TYPE", "Chỉ chấp nhận file định dạng .apk.", 400)
    return clean_name


# Tạo tên file lưu trữ duy nhất smartcall_v{safeVersion}_c{versionCode}_{timestamp_ms}.apk, tránh trùng trong cùng millisecond.
def _allocate_apk_target_path(target_dir: Path, version_code: int, version_name: str) -> tuple[str, Path]:
    safe_version = re.sub(r"[^a-zA-Z0-9._-]", "_", str(version_name or "unknown").strip())
    safe_version = safe_version.strip(".") or "unknown"
    safe_code = re.sub(r"[^0-9]", "", str(version_code)) or "0"
    timestamp_ms = int(time.time() * 1000)
    while True:
        file_name = f"smartcall_v{safe_version}_c{safe_code}_{timestamp_ms}.apk"
        candidate = target_dir / file_name
        if not candidate.exists():
            return file_name, candidate
        timestamp_ms += 1


# Ghi một chunk ra đĩa và cập nhật băm SHA-256 trong thread nền để không chặn event loop.
def _write_and_hash_chunk(file_handle, hasher, chunk: bytes) -> None:
    file_handle.write(chunk)
    hasher.update(chunk)


# Xóa file trên đĩa nếu tồn tại; dùng để dọn file tạm hoặc file APK vừa ghi khi thao tác DB thất bại.
def remove_file_if_exists(file_path: Path | str | None) -> None:
    if not file_path:
        return
    try:
        Path(file_path).unlink(missing_ok=True)
    except OSError as error:
        logger.warning("Không thể xóa file APK tạm/cũ (%s).", type(error).__name__)


# Xóa file APK trong thư mục lưu trữ theo tên đã kiểm tra nằm gọn trong storage_dir (best-effort sau khi xóa DB).
def remove_apk_file_best_effort(storage_dir: Path | str, file_name: str) -> None:
    clean_name = str(file_name or "").strip()
    if not clean_name or any(sep in clean_name for sep in ("/", "\\", "\x00")) or clean_name in (".", ".."):
        return
    if Path(clean_name).name != clean_name:
        return
    base_dir = Path(storage_dir).resolve()
    candidate = (base_dir / clean_name).resolve()
    if candidate.parent != base_dir:
        return
    remove_file_if_exists(candidate)


# Stream dữ liệu APK nhị phân từ request.stream() ra file tạm, tính SHA-256 và chỉ đổi tên khi hợp lệ hoàn toàn.
async def stream_apk_upload(
    request: Request,
    storage_dir: Path | str,
    max_bytes: int,
    *,
    version_code: int,
    version_name: str,
    original_name: str,
    settings,
) -> dict:
    clean_original = _sanitize_apk_original_name(original_name)
    if max_bytes <= 0:
        raise ValueError("Giới hạn dung lượng APK phải lớn hơn 0.")

    # Kiểm tra sớm Content-Length (nếu client gửi) để từ chối ngay file rỗng hoặc vượt ngưỡng trước khi mở file tạm.
    raw_content_length = request.headers.get("content-length")
    if raw_content_length is not None and raw_content_length.strip():
        try:
            declared_size = int(raw_content_length.strip())
        except ValueError:
            fail("RELEASE_INVALID_CONTENT_LENGTH", "Header Content-Length không hợp lệ.", 400)
        if declared_size <= 0:
            fail("RELEASE_EMPTY_FILE", "File .apk không được rỗng.", 400)
        if declared_size > max_bytes:
            fail(
                "RELEASE_FILE_TOO_LARGE",
                f"File .apk vượt quá giới hạn tối đa ({_format_size_limit(max_bytes)}).",
                413,
            )

    target_dir = Path(storage_dir).resolve()
    await asyncio.to_thread(target_dir.mkdir, parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".upload_", suffix=".apk", dir=str(target_dir))
    tmp_path = Path(tmp_name)
    file_handle = os.fdopen(fd, "wb")
    hasher = hashlib.sha256()
    total_size = 0

    try:
        async for chunk in request.stream():
            if not chunk:
                continue
            total_size += len(chunk)
            # Luôn kiểm tra tổng byte thực tế nhận được phòng trường hợp client dùng chunked encoding hoặc khai sai header.
            if total_size > max_bytes:
                fail(
                    "RELEASE_FILE_TOO_LARGE",
                    f"File .apk vượt quá giới hạn tối đa ({_format_size_limit(max_bytes)}).",
                    413,
                )
            await asyncio.to_thread(_write_and_hash_chunk, file_handle, hasher, chunk)
        if total_size <= 0:
            fail("RELEASE_EMPTY_FILE", "File .apk không được rỗng.", 400)
        await asyncio.to_thread(file_handle.flush)
    except BaseException:
        # Đóng handle trước khi xóa file tạm vì Windows không cho phép unlink file đang mở.
        try:
            file_handle.close()
        finally:
            remove_file_if_exists(tmp_path)
        raise

    file_handle.close()
    try:
        await verify_apk(tmp_path, settings, version_code, version_name)
        final_name, final_path = await asyncio.to_thread(
            _allocate_apk_target_path, target_dir, version_code, version_name,
        )
        await asyncio.to_thread(tmp_path.replace, final_path)
    except BaseException:
        remove_file_if_exists(tmp_path)
        raise

    return {
        "file_name": final_name,
        "original_name": clean_original,
        "file_size": total_size,
        "sha256": hasher.hexdigest(),
        "file_path": final_path,
    }


# Chạy công cụ được vận hành cấu hình, truyền argv trực tiếp và hạn chế thời gian xử lý.
def _run_apk_check(command, *arguments, scan=False):
    try:
        result = subprocess.run(
            [command, *map(str, arguments)], capture_output=True, text=True,
            encoding="utf-8", errors="replace", timeout=120 if scan else 25, check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        fail("RELEASE_VERIFICATION_UNAVAILABLE", "Công cụ kiểm tra APK chưa sẵn sàng.", 503)
    if result.returncode:
        fail("RELEASE_VERIFICATION_FAILED", "APK không vượt qua bước kiểm tra trước phát hành.", 422)
    return result.stdout.strip()


# Chỉ công bố APK có chữ ký, package, phiên bản và kết quả quét hợp lệ.
async def verify_apk(path, settings, version_code, version_name):
    digest = settings.apk_signer_sha256.lower().replace(":", "").strip()
    package = settings.apk_allowed_package.strip()
    if not package or not re.fullmatch(r"[0-9a-f]{64}", digest) or not settings.apk_scan_command:
        fail("RELEASE_VERIFICATION_UNAVAILABLE", "Chưa cấu hình chữ ký, package hoặc công cụ quét APK.", 503)
    signature = await asyncio.to_thread(_run_apk_check, settings.apk_apksigner, "verify", "--print-certs", path)
    signers = set(re.findall(
        r"^signer #\d+ certificate sha-256 digest:[ \t]*([0-9a-f]{64})[ \t]*$",
        signature.casefold(), re.MULTILINE,
    ))
    # Bất kỳ signer thứ hai ngoài chứng thư được duyệt đều chặn công bố.
    if signers != {digest}:
        fail("RELEASE_SIGNER_INVALID", "Chứng thư ký APK không thuộc cấu hình được duyệt.", 422)
    expected = {"application-id": package, "version-code": str(version_code), "version-name": version_name}
    for field, value in expected.items():
        actual = await asyncio.to_thread(_run_apk_check, settings.apk_apkanalyzer, "manifest", field, path)
        if actual != value:
            fail("RELEASE_MANIFEST_MISMATCH", "Package hoặc phiên bản APK không khớp thông tin phát hành.", 422)
    # Lệnh quét do vận hành lắp ghép: exit 0 nghĩa là đã quét sạch, mọi mã khác đều dừng phát hành.
    await asyncio.to_thread(_run_apk_check, settings.apk_scan_command, path, scan=True)


# Xác thực tên file tải về, chặn mọi dạng path traversal và trả về Path thực tế nếu file .apk tồn tại.
def resolve_apk_download_path(storage_dir: Path | str, file_name: str) -> Path:
    clean_name = str(file_name or "").strip()
    # Chặn cả dấu '/' và '\' vì trên Linux '\' không nằm trong Path.name nhưng vẫn gây nguy cơ đường dẫn sai lệch.
    if (
        not clean_name
        or clean_name.startswith(".")
        or clean_name in (".", "..")
        or any(sep in clean_name for sep in ("/", "\\", "\x00"))
        or Path(clean_name).name != clean_name
        or not clean_name.lower().endswith(".apk")
        or len(clean_name) <= 4
    ):
        fail("RELEASE_INVALID_FILE_NAME", "Tên file APK không hợp lệ.", 400)

    base_dir = Path(storage_dir).resolve()
    candidate = (base_dir / clean_name).resolve()
    # Kiểm tra lại đường dẫn sau resolve() để ngăn symlink trỏ ra ngoài thư mục APK cấu hình.
    if candidate.parent != base_dir:
        fail("RELEASE_INVALID_FILE_NAME", "Tên file APK không hợp lệ.", 400)
    if not candidate.is_file():
        fail("RELEASE_FILE_NOT_FOUND", "Không tìm thấy file APK.", 404)
    return candidate
