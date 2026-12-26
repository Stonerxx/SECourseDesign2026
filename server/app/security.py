"""密码、令牌、加密脱敏和取件码工具。"""
import base64
import hashlib
import hmac
import secrets
import string
from datetime import datetime, timedelta

import bcrypt
import jwt

from . import config


def hash_password(plain: str) -> str:
    return bcrypt.hashpw(plain.encode("utf-8"), bcrypt.gensalt(rounds=config.BCRYPT_ROUNDS)).decode("utf-8")


def verify_password(plain: str, hashed: str) -> bool:
    try:
        return bcrypt.checkpw(plain.encode("utf-8"), hashed.encode("utf-8"))
    except ValueError:
        return False


def create_token(user_id: str, roles: list[str], token_version: int = 0) -> str:
    payload = {
        "sub": user_id,
        "roles": roles,
        "tv": token_version,
        "exp": datetime.utcnow() + timedelta(minutes=config.JWT_EXPIRE_MINUTES),
    }
    return jwt.encode(payload, config.JWT_SECRET, algorithm=config.JWT_ALGORITHM)


def decode_token(token: str) -> dict:
    return jwt.decode(token, config.JWT_SECRET, algorithms=[config.JWT_ALGORITHM])


def enc_phone(phone: str) -> str:
    """演示用的可逆加密；正式部署应换成 AES-GCM。"""
    key = hashlib.sha256(config.JWT_SECRET.encode("utf-8")).digest()
    data = bytes(c ^ key[i % len(key)] for i, c in enumerate(phone.encode("utf-8")))
    return base64.urlsafe_b64encode(data).decode("utf-8")


def dec_phone(enc: str) -> str:
    key = hashlib.sha256(config.JWT_SECRET.encode("utf-8")).digest()
    data = base64.urlsafe_b64decode(enc.encode("utf-8"))
    return bytes(c ^ key[i % len(key)] for i, c in enumerate(data)).decode("utf-8")


def mask_phone(phone_enc_plain: str) -> str:
    """隐藏手机号中间四位，例如 138****1234。"""
    p = phone_enc_plain
    if len(p) >= 7:
        return p[:3] + "****" + p[-4:]
    return p


def mask_pickup_code(code: str) -> str:
    if not code:
        return code
    parts = code.split("-")
    if len(parts) >= 4:
        return "-".join(parts[:3]) + "-" + parts[3][:1] + "***"
    return code[:3] + "***"


def generate_auth_code() -> str:
    return "".join(secrets.choice(string.digits) for _ in range(6))


def digest_auth_code(code: str) -> str:
    salt = config.JWT_SECRET.encode("utf-8")[:16]
    return hmac.new(salt, code.encode("utf-8"), hashlib.sha256).hexdigest()


def generate_pickup_code(location_code: str) -> str:
    """用库位码加 4 位随机数生成取件码，查重由调用方处理。"""
    digits = "".join(secrets.choice(string.digits) for _ in range(4))
    return f"{location_code}-{digits}"


def random_ticket_no() -> str:
    return "AP" + datetime.utcnow().strftime("%Y%m%d") + "-" + "".join(
        secrets.choice(string.digits) for _ in range(6))
