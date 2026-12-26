"""安全工具：口令慢哈希、JWT 签发/校验、脱敏、动态码摘要（ADR-0004、NFR-SEC-01/02/04）。"""
import base64
import hashlib
import hmac
import secrets
import string
from datetime import datetime, timedelta

import bcrypt
import jwt

from . import config


# ---------------------------------------------------------------- 口令

def hash_password(plain: str) -> str:
    return bcrypt.hashpw(plain.encode("utf-8"), bcrypt.gensalt(rounds=config.BCRYPT_ROUNDS)).decode("utf-8")


def verify_password(plain: str, hashed: str) -> bool:
    try:
        return bcrypt.checkpw(plain.encode("utf-8"), hashed.encode("utf-8"))
    except ValueError:
        return False


# ---------------------------------------------------------------- JWT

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


# ---------------------------------------------------------------- 手机号存储加密（NFR-SEC-01）

def enc_phone(phone: str) -> str:
    """可逆存储加密（演示级：密钥混淆 + base64；生产切换 AES-GCM，见《部署图》/ADR 说明）。"""
    key = hashlib.sha256(config.JWT_SECRET.encode("utf-8")).digest()
    data = bytes(c ^ key[i % len(key)] for i, c in enumerate(phone.encode("utf-8")))
    return base64.urlsafe_b64encode(data).decode("utf-8")


def dec_phone(enc: str) -> str:
    key = hashlib.sha256(config.JWT_SECRET.encode("utf-8")).digest()
    data = base64.urlsafe_b64decode(enc.encode("utf-8"))
    return bytes(c ^ key[i % len(key)] for i, c in enumerate(data)).decode("utf-8")


# ---------------------------------------------------------------- 脱敏（NFR-SEC-02）

def mask_phone(phone_enc_plain: str) -> str:
    """手机号中间四位脱敏：138****1234。输入密文原文，输出脱敏值。"""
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


# ---------------------------------------------------------------- 动态授权码（NFR-SEC-04）

def generate_auth_code() -> str:
    return "".join(secrets.choice(string.digits) for _ in range(6))


def digest_auth_code(code: str) -> str:
    salt = config.JWT_SECRET.encode("utf-8")[:16]
    return hmac.new(salt, code.encode("utf-8"), hashlib.sha256).hexdigest()


# ---------------------------------------------------------------- 取件码（《详细设计》4.1）

def generate_pickup_code(location_code: str) -> str:
    """库位码 + 4 位随机数字：A-03-2-4821；库内查重由调用方执行。"""
    digits = "".join(secrets.choice(string.digits) for _ in range(4))
    return f"{location_code}-{digits}"


def random_ticket_no() -> str:
    return "AP" + datetime.utcnow().strftime("%Y%m%d") + "-" + "".join(
        secrets.choice(string.digits) for _ in range(6))
