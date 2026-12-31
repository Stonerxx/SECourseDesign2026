"""数据库引擎与会话（SQLAlchemy 2.0；SQLite 开发/演示，MySQL 生产预留，ADR-0003）。"""
from sqlalchemy import create_engine, String, Text, TypeDecorator, text
from sqlalchemy.orm import DeclarativeBase, sessionmaker
from sqlalchemy.pool import StaticPool

from . import security


class EncryptedText(TypeDecorator):
    """只在 ORM 边界加解密，比较相等时 SQLAlchemy 同样会加密查询参数。"""
    impl = Text
    cache_ok = True

    def __init__(self, field: str, size: int | None = None):
        super().__init__()
        self.field, self.size = field, size

    def load_dialect_impl(self, dialect):
        return String(self.size) if self.size else Text()

    def process_bind_param(self, value, dialect):
        return security.encrypt_field(self.field, value) if value is not None else None

    def process_result_value(self, value, dialect):
        return security.decrypt_field(self.field, value) if value is not None else None


class Base(DeclarativeBase):
    pass


def check_data_key(engine):
    """写入前核对已有账号，避免密钥错误时把不同版本数据混写在一起。"""
    from cryptography.exceptions import InvalidTag
    with engine.connect() as conn:
        account = conn.scalar(text("SELECT account FROM sys_user LIMIT 1"))
    if account is not None:
        try:
            security.decrypt_field("account", account)
        except (ValueError, InvalidTag) as exc:
            raise RuntimeError("请核对 CPSMS_DATA_KEY。旧版 SQLite 库需先运行 scripts/migrate_privacy.py") from exc


def make_engine(url: str):
    if url.startswith("sqlite"):
        if ":memory:" in url:
            return create_engine(url, connect_args={"check_same_thread": False}, poolclass=StaticPool, hide_parameters=True)
        return create_engine(url, connect_args={"check_same_thread": False}, hide_parameters=True)
    return create_engine(url, pool_pre_ping=True, hide_parameters=True)


def make_session_factory(engine):
    return sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
