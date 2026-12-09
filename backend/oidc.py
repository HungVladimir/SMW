"""Xử lý OIDC Authorization Code, xác minh ID token và tạo phiên Single ID."""
import base64
from datetime import datetime, timezone
import hashlib
import json
import logging
import secrets
import time
from urllib.parse import urlencode, urlsplit
import httpx
import jwt
from fastapi import HTTPException

from postgres_store import encode_identity

logger = logging.getLogger("uvicorn.error")

# Chỉ cho phép ghi các thuộc tính công việc có thể dùng để chọn dữ liệu hiển thị.
IDP_LOGGABLE_PROFILE_FIELDS = (
    "busiCode", "busiName", "department", "departmentCode", "enDepartment", "enSubOrgName", "enTitle",
    "locale", "organization", "organizationCode", "region", "regionName", "subOrgId", "subOrgName",
    "title", "titleCode",
)


# Thống kê khóa và kiểu của phản hồi mà không ghi giá trị token hay dữ liệu cá nhân.
def field_schema(payload):
    return {key: type(value).__name__ for key, value in payload.items()}


# Trả lỗi có mã ổn định, không trả token/credential hoặc nội dung lỗi upstream.
def fail(code, message, status=400):
    raise HTTPException(status, detail={"code": code, "message": message})


# Ghi lý do dạng mã nội bộ để đối chiếu request, không ghi nội dung lỗi upstream hoặc dữ liệu phiên.
def log_oidc_failure(request_id, stage, reason):
    logger.warning(
        "Single ID stage=%s reason=%s request_id=%s utc=%s",
        stage, reason, request_id, datetime.now(timezone.utc).isoformat(timespec="seconds"),
    )


# Giữ thông báo an toàn cho trình duyệt và log nguyên nhân kỹ thuật đã phân nhóm.
def reject_id_token(request_id, reason, message="ID token không hợp lệ hoặc đã hết hạn."):
    log_oidc_failure(request_id, "id_token", reason)
    fail("ID_TOKEN_INVALID", message, 401)


# Băm verifier theo PKCE S256 để so khớp với challenge mà bên khởi tạo đã gửi.
def s256_challenge(verifier):
    digest = hashlib.sha256(verifier.encode()).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode()


class OidcClient:
    """Trao đổi code và chỉ công bố profile sau khi xác minh ID token."""
    # Nhận HTTP client dùng CA tin cậy và timeout đã cấu hình.
    def __init__(self, settings, client):
        self.settings = settings
        self.client = client
        self.metadata_cache = None
        self.metadata_until = 0
        self.keys = []
        self.keys_until = 0

    # Đọc metadata OIDC từ issuer hoặc từ URL discovery cấu hình riêng.
    async def metadata(self):
        settings = self.settings
        if not settings.idp_issuer or not settings.idp_client_id or not settings.idp_client_secret:
            logger.warning("Single ID metadata skipped: thiếu SMARTCALL_IDP_ISSUER/CLIENT_ID/CLIENT_SECRET.")
            fail("IDP_NOT_CONFIGURED", "Chưa cấu hình issuer/client của Single ID.", 503)
        if self.metadata_cache and time.time() < self.metadata_until:
            return self.metadata_cache
        url = settings.idp_discovery_url or settings.idp_issuer.rstrip("/") + "/.well-known/openid-configuration"
        response = await self.client.get(url)
        response.raise_for_status()
        data = response.json()
        if data.get("issuer") != settings.idp_issuer:
            logger.warning("Single ID issuer trong discovery không khớp SMARTCALL_IDP_ISSUER.")
            fail("ISSUER_MISMATCH", "Issuer trong discovery không khớp cấu hình.", 502)
        for name in ("authorization_endpoint", "token_endpoint", "jwks_uri"):
            endpoint = settings.idp_jwks_uri if name == "jwks_uri" and settings.idp_jwks_uri else data.get(name, "")
            if urlsplit(endpoint).scheme != "https":
                logger.warning("Single ID endpoint %s không dùng HTTPS.", name)
                fail("IDP_METADATA_INVALID", "Endpoint IdP phải dùng HTTPS.", 502)
            data[name] = endpoint
        self.metadata_cache, self.metadata_until = data, time.time() + 3600
        return data

    # Tạo state/nonce riêng cho giao dịch; verifier không ra URL trình duyệt.
    async def begin(self):
        metadata = await self.metadata()
        transaction = {"nonce": secrets.token_urlsafe(32), "verifier": secrets.token_urlsafe(48)}
        state = secrets.token_urlsafe(32)
        params = dict(response_type="code", client_id=self.settings.idp_client_id,
                      redirect_uri=self.settings.callback_uri, scope=self.settings.idp_scope,
                      state=state, nonce=transaction["nonce"])
        if self.settings.idp_pkce_enabled:
            params.update(code_challenge=s256_challenge(transaction["verifier"]), code_challenge_method="S256")
        separator = "&" if "?" in metadata["authorization_endpoint"] else "?"
        return state, transaction, metadata["authorization_endpoint"] + separator + urlencode(params)

    # Chọn khóa theo kid và nạp lại khi IdP rotate; không giữ cố định một khóa.
    async def signing_key(self, kid):
        metadata = await self.metadata()
        if not self.keys or time.time() >= self.keys_until or not any(k.get("kid") == kid for k in self.keys):
            response = await self.client.get(metadata["jwks_uri"])
            response.raise_for_status()
            self.keys = response.json().get("keys", [])
            self.keys_until = time.time() + 3600
        key = next((k for k in self.keys if k.get("kid") == kid and k.get("use", "sig") == "sig"), None)
        if not key:
            logger.warning("Single ID không tìm thấy signing key (kid) phù hợp trong JWKS.")
            fail("IDP_KEY_NOT_FOUND", "Không tìm được khóa ký của IdP.", 401)
        return jwt.PyJWK.from_dict(key, algorithm="RS256").key

    # Gửi authorization code và PKCE verifier tới token endpoint.
    async def exchange_code(self, code, transaction):
        settings = self.settings
        metadata = await self.metadata()
        data = dict(grant_type="authorization_code", code=code, redirect_uri=settings.callback_uri,
                    client_id=settings.idp_client_id, client_secret=settings.idp_client_secret)
        if settings.idp_pkce_enabled:
            data["code_verifier"] = transaction["verifier"]
        response = await self.client.post(metadata["token_endpoint"], data=data)
        response.raise_for_status()
        return response.json()

    # Xác thực chữ ký và ràng buộc token với giao dịch đăng nhập đã bắt đầu.
    async def validate_id_token(self, tokens, transaction, *, request_id):
        settings = self.settings
        if not isinstance(tokens, dict):
            reject_id_token(request_id, "invalid_token_response")
        id_token = tokens.get("id_token")
        if not isinstance(id_token, str) or not id_token:
            reject_id_token(request_id, "missing_id_token")
        try:
            header = jwt.get_unverified_header(id_token)
            # Chỉ chọn khóa sau khi kiểm tra thuật toán được phép và có kid để tra JWKS.
            if header.get("alg") != "RS256" or not header.get("kid"):
                reject_id_token(request_id, "invalid_algorithm_or_key_id", "Thuật toán/kid ID token không hợp lệ.")
            key = await self.signing_key(header["kid"])
            # Cho phép sai lệch đồng hồ tối đa 15 giây giữa máy chủ IdP và backend để tránh lỗi ImmatureSignatureError.
            claims = jwt.decode(
                id_token,
                key,
                algorithms=["RS256"],
                audience=settings.idp_client_id,
                issuer=settings.idp_issuer,
                leeway=15,
                options={"require": ["exp", "iat", "iss", "aud", "sub", "nonce"]},
            )
        except httpx.HTTPError as error:
            log_oidc_failure(request_id, "jwks", type(error).__name__)
            raise
        except HTTPException as error:
            if isinstance(error.detail, dict) and error.detail.get("code") == "IDP_KEY_NOT_FOUND":
                log_oidc_failure(request_id, "jwks", "key_not_found")
            raise
        except (jwt.PyJWTError, KeyError, ValueError, TypeError) as error:
            reject_id_token(request_id, type(error).__name__)

        nonce = claims["nonce"]
        # Nonce backend tạo là ASCII. Từ chối kiểu/giá trị khác trước compare_digest để tránh lỗi 500.
        if not isinstance(nonce, str) or not nonce.isascii() or not secrets.compare_digest(nonce, transaction["nonce"]):
            log_oidc_failure(request_id, "id_token", "nonce_mismatch")
            fail("NONCE_INVALID", "Nonce của phiên đăng nhập không khớp.", 401)
        audience = claims["aud"]
        authorized_party = claims.get("azp")
        multiple_audiences = isinstance(audience, list) and len(audience) > 1
        # Với nhiều audience, azp phải chỉ đúng client đã bắt đầu đăng nhập.
        if (multiple_audiences or authorized_party) and authorized_party != settings.idp_client_id:
            reject_id_token(request_id, "authorized_party_mismatch", "Authorized party không khớp client.")
        access_token_hash = claims.get("at_hash")
        if access_token_hash:
            access_token = tokens.get("access_token")
            if not isinstance(access_token, str) or not access_token:
                reject_id_token(request_id, "missing_access_token")
            if not access_token.isascii():
                reject_id_token(request_id, "invalid_access_token")
            digest = hashlib.sha256(access_token.encode()).digest()
            expected = base64.urlsafe_b64encode(digest[:len(digest)//2]).rstrip(b"=").decode()
            if (not isinstance(access_token_hash, str) or not access_token_hash.isascii()
                or not secrets.compare_digest(expected, access_token_hash)):
                reject_id_token(request_id, "access_token_hash_mismatch", "Access token không khớp ID token.")
        return claims

    # Áp dụng chính sách email và chuẩn hóa các thuộc tính dùng trong SmartCall.
    def build_profile(self, claims):
        settings = self.settings
        email = str(claims.get("email") or "").strip().casefold()
        domains = {domain.strip().casefold() for domain in settings.allowed_email_domains.split(",") if domain.strip()}
        if "@" not in email or (domains and email.rsplit("@", 1)[1] not in domains):
            logger.warning("Single ID từ chối email ngoài danh sách SMARTCALL_ALLOWED_EMAIL_DOMAINS.")
            fail("EMAIL_NOT_ALLOWED", "Email không thuộc phạm vi được cấp tài khoản SmartCall.", 403)
        if claims.get("email_verified") is False or (settings.idp_require_verified_email and claims.get("email_verified") is not True):
            logger.warning("Single ID từ chối tài khoản vì claim email_verified chưa đạt.")
            fail("EMAIL_NOT_VERIFIED", "IdP chưa xác nhận email.", 403)
        # Bỏ tên rỗng để luôn có ít nhất một phần tên cho hồ sơ Wazo.
        name = email
        for field in ("formattedName", "name", "enFormattedName"):
            display_name = str(claims.get(field) or "").strip()
            if display_name:
                name = display_name
                break
        name_parts = name.split()
        return dict(name=name, email=email, department=claims.get("department") or claims.get("enDepartment") or "",
                       employee_id=str(claims.get("employeeNumber") or "").strip(), subject=claims["sub"],
                       firstname=claims.get("given_name") or name_parts[-1],
                       lastname=claims.get("family_name") or " ".join(name_parts[:-1]))

    # Hoàn tất đăng nhập và giới hạn phiên SmartCall theo hạn ID token.
    async def finish(self, code, transaction, *, request_id):
        try:
            tokens = await self.exchange_code(code, transaction)
        except httpx.HTTPError as error:
            log_oidc_failure(request_id, "token_exchange", type(error).__name__)
            raise
        except ValueError:
            reject_id_token(request_id, "invalid_token_response")
        claims = await self.validate_id_token(tokens, transaction, request_id=request_id)
        profile = self.build_profile(claims)
        if self.settings.idp_log_claim_schema:
            logger.info(
                "Single ID field schema: %s",
                json.dumps({
                    "token_response": field_schema(tokens),
                    "verified_id_token_claims": field_schema(claims),
                    "smartcall_profile": field_schema(profile),
                }, sort_keys=True, ensure_ascii=True),
            )
        ttl = min(self.settings.session_ttl, int(claims["exp"] - time.time()))
        if ttl <= 0:
            log_oidc_failure(request_id, "id_token", "session_expired")
            fail("ID_TOKEN_EXPIRED", "Phiên IdP đã hết hạn.", 401)
        # Chỉ ghi giá trị từ ID token đã xác minh và bỏ qua mọi trường ngoài danh sách cho phép.
        if self.settings.idp_log_profile_values:
            profile_values = {
                field: claims[field] for field in IDP_LOGGABLE_PROFILE_FIELDS
                if isinstance(claims.get(field), str)
            }
            logger.info(
                "Single ID profile values request_id=%s entry_point=%s %s",
                request_id,
                "admin" if transaction.get("purpose") == "admin" else "web",
                json.dumps(profile_values, ensure_ascii=False),
            )
        return dict(profile=profile, identity=encode_identity(claims["iss"], claims["sub"]),
                    email_verified=claims.get("email_verified") is True,
                    expires_at=int(time.time()) + ttl, csrf_token=secrets.token_urlsafe(32)), ttl
