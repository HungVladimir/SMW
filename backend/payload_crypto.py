"""Đọc payload AES-GCM từ Android và kiểm tra thời hạn trước khi tạo phiên."""
import base64
from hashlib import sha256
import json
from math import ceil
import time

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from pydantic import AliasChoices, BaseModel, ConfigDict, Field

from oidc import fail

AUTH_AAD = b"smartcall:auth:v1"
NONCE_LENGTH = 12
TAG_LENGTH = 16
CLOCK_LEEWAY_SECONDS = 15


class EncryptedPayloadRequest(BaseModel):
    """Phần thân HTTP chỉ nhận một chuỗi Base64."""
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)
    payload: str = Field(min_length=1, max_length=8192)


class MobileProfile(BaseModel):
    """Thông tin được App đọc từ điện thoại đã cấp, sau khi xác minh toàn vẹn."""
    model_config = ConfigDict(strict=True, str_strip_whitespace=True, hide_input_in_errors=True)
    first_name: str = Field(min_length=1, max_length=128)
    last_name: str = Field(min_length=1, max_length=128)
    email: str = Field(min_length=3, max_length=254)
    package_name: str = Field(min_length=1, max_length=255)
    client_id: str = Field(min_length=3, max_length=100, pattern=r"^[a-zA-Z0-9_-]+$")
    department_name: str = Field(default="", max_length=256, validation_alias=AliasChoices("department_name", "deptName"))
    iat: int
    exp: int


# Giải mã đúng định dạng phía App, trả hồ sơ và khóa chống phát lại chỉ chứa hash nonce.
def decode_mobile_payload(payload, settings) -> tuple[MobileProfile, str, int]:
    try:
        key = base64.b64decode(settings.auth_aes_key_base64.get_secret_value().strip(), validate=True)
        if len(key) != 32:
            raise ValueError("AES-256 cần khóa 32 byte.")
    except ValueError:
        fail("APP_AUTH_UNAVAILABLE", "Chưa cấu hình khóa xác thực ứng dụng.", 503)

    try:
        encrypted = base64.b64decode(payload.strip(), validate=True)
    except ValueError:
        fail("APP_PAYLOAD_INVALID", "Payload không đúng định dạng.", 400)
    if len(encrypted) <= NONCE_LENGTH + TAG_LENGTH:
        fail("APP_PAYLOAD_INVALID", "Payload không đúng định dạng.", 400)
    nonce = encrypted[:NONCE_LENGTH]
    try:
        data = AESGCM(key).decrypt(nonce, encrypted[NONCE_LENGTH:], AUTH_AAD)
    except InvalidTag:
        fail("APP_PAYLOAD_UNVERIFIED", "Không xác minh được payload.", 401)

    try:
        profile = MobileProfile.model_validate(json.loads(data.decode("utf-8")))
    except ValueError:
        fail("APP_PAYLOAD_INVALID", "Payload thiếu trường hoặc có dữ liệu không hợp lệ.", 400)
    now = time.time()
    if (
        not 0 < profile.exp - profile.iat <= settings.auth_payload_max_ttl_seconds
        or profile.iat > now + CLOCK_LEEWAY_SECONDS
        or profile.exp <= now - CLOCK_LEEWAY_SECONDS
    ):
        fail("APP_PAYLOAD_EXPIRED", "Payload đã hết hạn hoặc có thời gian không hợp lệ.", 401)

    replay_key = sha256(key + nonce).hexdigest()
    replay_ttl = max(1, ceil(profile.exp + CLOCK_LEEWAY_SECONDS - now))
    return profile, replay_key, replay_ttl
