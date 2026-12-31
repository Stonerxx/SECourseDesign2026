"""安全工具：口令慢哈希、JWT 签发/校验、脱敏、动态码摘要（ADR-0004、NFR-SEC-01/02/04）。"""
import base64
import hashlib
import hmac
import re
import secrets
import string
from datetime import datetime, timedelta

import bcrypt
import jwt
from cryptography.hazmat.primitives.ciphers.aead import AESSIV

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


# 等值查找与唯一约束需要相同输入产生相同密文。字段名作为关联数据，隔离不同用途。
_cipher = AESSIV(config.DATA_KEY)


def encrypt_field(field: str, value: str) -> str:
    ciphertext = _cipher.encrypt(value.encode(), [field.encode()])
    return "v1:" + base64.urlsafe_b64encode(ciphertext).decode("ascii")


def decrypt_field(field: str, value: str) -> str:
    if not value.startswith("v1:"):
        raise ValueError("检测到旧版未迁移数据，请先执行离线迁移")
    return _cipher.decrypt(base64.urlsafe_b64decode(value[3:]), [field.encode()]).decode()


def enc_phone(phone: str) -> str:
    return encrypt_field("phone", phone)


def dec_phone(enc: str) -> str:
    return decrypt_field("phone", enc)


# ---------------------------------------------------------------- 脱敏（NFR-SEC-02）

def mask_phone(phone_enc_plain: str) -> str:
    """手机号中间四位脱敏：138****1234。输入密文原文，输出脱敏值。"""
    p = phone_enc_plain
    if len(p) == 11 and p.isdigit():
        return p[:3] + "****" + p[-4:]
    return "****"


def redact_text(text: str) -> str:
    """清理姓名、备注、导出与审计中夹带的手机号及站内取件码。"""
    text = re.sub(r"(?<!\d)1[3-9]\d{9}(?!\d)", lambda m: mask_phone(m[0]), text)
    return re.sub(r"(?:[A-Z]-\d{2}-\d+|地面-\d+|大件区-\d+)-\d{4}(?!\d)",
                  lambda m: mask_pickup_code(m[0]), text)


def mask_pickup_code(code: str) -> str:
    if not code:
        return code
    prefix, sep, digits = code.rpartition("-")
    return f"{prefix}-{digits[:1]}***" if sep else "***"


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
