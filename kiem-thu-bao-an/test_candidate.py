"""Thử bản đề xuất trên fixture cục bộ, không đọc .env hay kết nối dịch vụ công ty."""

import asyncio
import base64
from contextlib import asynccontextmanager
import json
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, patch


bundle = Path(__file__).resolve().parent
sys.dont_write_bytecode = True
sys.path[:0] = [str(bundle / "files" / "backend"), str(bundle.parent / "backend")]

import httpx
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from fastapi import HTTPException
from pydantic import SecretStr

from config import Settings
from main import create_app
from payload_crypto import AUTH_AAD, decode_mobile_payload
from releases import verify_apk
from wazo import WazoClient


class CandidateTests(unittest.IsolatedAsyncioTestCase):
    # Xác nhận exp và iat được kiểm tra khi chưa gọi Redis và TTL chống phát lại bao gồm độ lệch.
    def test_payload_time_window(self):
        key = AESGCM.generate_key(bit_length=256)
        settings = SimpleNamespace(auth_aes_key_base64=SecretStr(base64.b64encode(key).decode()),
                                   auth_payload_max_ttl_seconds=60)
        profile = {"first_name": "Test", "last_name": "Fixture", "email": "fixture@example.test",
                   "package_name": "com.example.fixture", "client_id": "fixture"}
        now = 100000
        cases = [(now - 5, now + 55, 70), (now + 16, now + 50, None),
                 (now - 70, now - 16, None), (now - 55, now - 15, None), (now - 1, now + 60, None)]
        with patch("payload_crypto.time.time", return_value=now):
            for seed, (issued, expires, ttl) in enumerate(cases, 1):
                nonce = seed.to_bytes(12, "big")
                plain = json.dumps(dict(profile, iat=issued, exp=expires)).encode()
                payload = base64.b64encode(nonce + AESGCM(key).encrypt(nonce, plain, AUTH_AAD)).decode()
                if ttl is None:
                    with self.assertRaises(HTTPException) as caught:
                        decode_mobile_payload(payload, settings)
                    self.assertEqual(caught.exception.detail["code"], "APP_PAYLOAD_EXPIRED")
                else:
                    self.assertEqual(decode_mobile_payload(payload, settings)[2], ttl)

    # Kiểm tra mật khẩu khác người, khác site và giữ ổn định qua lần khởi tạo client.
    def test_account_credentials_are_separated(self):
        key = SecretStr(base64.b64encode(AESGCM.generate_key(bit_length=256)).decode())
        client = WazoClient(SimpleNamespace(wazo_account_password_key=key), None, None)
        first, second = SimpleNamespace(tenant_uuid="v1"), SimpleNamespace(tenant_uuid="v3")
        password = client.account_password("alice", first)
        self.assertEqual(password, client.account_password("alice", first))
        self.assertNotEqual(password, client.account_password("bob", first))
        self.assertNotEqual(password, client.account_password("alice", second))
        self.assertGreaterEqual(len(password), 32)

    # Chặn hồ sơ chưa duyệt và ghi hàng chờ trong phạm vi đúng tenant.
    async def test_shared_approval_gate(self):
        store = SimpleNamespace(get_registration_approval=AsyncMock(return_value=None),
                                upsert_pending_approval=AsyncMock())
        client = WazoClient(SimpleNamespace(approval_contact_text=""), None, store)
        with self.assertRaises(HTTPException) as caught:
            await client._require_registration_approval("tenant", "alice@example.test", {}, "identity")
        self.assertEqual(caught.exception.detail["code"], "WAZO_APPROVAL_REQUIRED")
        store.upsert_pending_approval.assert_awaited_once_with("tenant", "alice@example.test", {}, "identity")
        store.get_registration_approval.return_value = {"approved": True}
        await client._require_registration_approval("tenant", "alice@example.test", {}, "identity")

    # Khi Android yêu cầu site khác, chỉ tạo yêu cầu và trả 409, giữ nguyên user hiện hành.
    async def test_android_transfer_requires_admin(self):
        source = SimpleNamespace(key="v1", label="V1", tenant_uuid="tenant-1", extension_digits=5,
                                 wazo_url="https://v1.example.test")
        target = SimpleNamespace(key="v3", label="V3", tenant_uuid="tenant-3", extension_digits=5,
                                 wazo_url="https://v3.example.test")
        store = SimpleNamespace(get_site_assignment_by_email=AsyncMock(return_value=None))
        client = WazoClient(SimpleNamespace(), None, store)

        # Giả lập token quản trị trong vòng đời tra cứu, không gọi mạng.
        @asynccontextmanager
        async def service_token(_purpose, *, site):
            self.assertEqual(site.key, "v3")
            yield "fixture-token"

        client.admin_token_scope = service_token
        client.find_email_across_sites = AsyncMock(return_value=(source, {"uuid": "fixture-user"}, None))
        client._prepare_mobile_transfer = AsyncMock(return_value={"id": "fixture", "to_site": "v3", "status": "pending"})
        client.execute_site_change = AsyncMock()
        with self.assertRaises(HTTPException) as caught:
            await client._authenticate_mobile_account({"email": "fixture@example.test"}, "fixture", target, None)
        self.assertEqual(caught.exception.detail["code"], "SITE_CHANGE_REQUIRED")
        client.execute_site_change.assert_not_awaited()

    # Từ chối khi thiếu token, token hết hạn, khác tenant và giữ no-store khi đọc đúng phạm vi.
    async def test_avatar_policy(self):
        settings = Settings(_env_file=None, public_origin="https://smartcall.fixture")
        app = create_app(settings)
        site = SimpleNamespace(label="fixture")

        # Mô phỏng kết quả xác minh token ở tổng đài bằng hai trạng thái ổn định.
        async def verify_token(token):
            if token != "fixture-token":
                raise HTTPException(401)
            return ("fixture", "unused", "key", site)

        app.state.directory = SimpleNamespace(actor_with_site=verify_token,
            admin_contacts=AsyncMock(return_value=(SimpleNamespace(rows=[{"email": "alice@example.test"}]), "cached")))
        app.state.avatar_client = AsyncMock()
        app.state.avatar_client.get.return_value = httpx.Response(200, content=b"fixture", headers={"Content-Type": "image/png"})
        async with httpx.AsyncClient(base_url=settings.public_origin, transport=httpx.ASGITransport(app=app)) as client:
            for token in ("", "expired"):
                response = await client.get("/api/v1/avatar", params={"id": "alice"}, headers={"X-Auth-Token": token})
                self.assertEqual(response.status_code, 401)
            headers = {"X-Auth-Token": "fixture-token"}
            self.assertEqual((await client.get("/api/v1/avatar?id=other", headers=headers)).status_code, 404)
            response = await client.get("/api/v1/avatar?id=alice", headers=headers)
            self.assertEqual((response.status_code, response.headers["cache-control"]), (200, "no-store"))
            app.state.avatar_client.get.assert_awaited_once()

    # Mô phỏng đầu ra công cụ kiểm APK, kiểm tra chính sách trước khi gọi bước quét.
    async def test_apk_policy(self):
        digest = "a" * 64
        settings = SimpleNamespace(apk_signer_sha256=digest, apk_allowed_package="com.example.test",
                                   apk_scan_command="scan", apk_apksigner="signer", apk_apkanalyzer="analyzer")
        apk = Path("fixture.apk")
        with patch("releases._run_apk_check", side_effect=[f"Signer #1 certificate SHA-256 digest: {digest}",
            "com.example.test", "5", "1.0", "clean"]) as command:
            await verify_apk(apk, settings, 5, "1.0")
            command.assert_called_with("scan", apk, scan=True)
        for output, expected in [(["unexpected signer"], "RELEASE_SIGNER_INVALID"),
                ([f"Signer #1 certificate SHA-256 digest: {digest}", "com.example.other"], "RELEASE_MANIFEST_MISMATCH")]:
            with patch("releases._run_apk_check", side_effect=output):
                with self.assertRaises(HTTPException) as caught:
                    await verify_apk(apk, settings, 5, "1.0")
                self.assertEqual(caught.exception.detail["code"], expected)


if __name__ == "__main__":
    unittest.main()
