"""应用配置（对应《详细设计》2.1；密钥经环境变量注入，ADR-0004/ADR-0010）。"""
import os
import secrets
from pathlib import Path

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))  # server/
DATA_DIR = os.path.join(BASE_DIR, "data")

DB_URL = os.environ.get("CPSMS_DB_URL", f"sqlite:///{os.path.join(DATA_DIR, 'app.db')}")
PRODUCTION = os.environ.get("CPSMS_ENV", "development").lower() == "production"
if PRODUCTION and (len(os.environ.get("CPSMS_JWT_SECRET", "")) < 32 or not os.environ.get("CPSMS_DATA_KEY")):
    raise RuntimeError("生产环境必须分别配置 CPSMS_JWT_SECRET 和 CPSMS_DATA_KEY")


def _secret(name: str, filename: str) -> str:
    """生产由部署环境注入。开发首次使用生成本机密钥，重启后沿用。"""
    value = os.environ.get(name)
    if not value:
        path = Path(DATA_DIR) / filename
        path.parent.mkdir(exist_ok=True)
        try:
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        except FileExistsError:
            value = path.read_text(encoding="ascii")
        else:
            value = secrets.token_hex(64)
            with os.fdopen(fd, "w", encoding="ascii") as key_file:
                key_file.write(value)
    return value


JWT_SECRET = _secret("CPSMS_JWT_SECRET", ".jwt-secret")
DATA_KEY = bytes.fromhex(_secret("CPSMS_DATA_KEY", ".data-key"))
if len(DATA_KEY) != 64 or DATA_KEY.hex() == JWT_SECRET.lower():
    raise RuntimeError("CPSMS_DATA_KEY 需为独立的 128 个十六进制字符")
DEFAULT_PASSWORD = os.environ.get("CPSMS_DEFAULT_PASSWORD") or (None if PRODUCTION else "123456")
JWT_ALGORITHM = "HS256"
JWT_EXPIRE_MINUTES = 30
LOCK_THRESHOLD = 5          # 连续失败锁定次数（NFR-SEC-03）
LOCK_MINUTES = 15
WORKER_ENABLED = os.environ.get("CPSMS_WORKER_ENABLED", "1") == "1"
BCRYPT_ROUNDS = int(os.environ.get("CPSMS_BCRYPT_ROUNDS", "12"))  # 测试环境调低加速

# 系统默认参数（种子 system_config，可被站长修改；键定义见《数据库设计》4.6.3）
DEFAULT_CONFIGS = {
    "storage.period_hours": "72",                    # 免费保管期
    "storage.near_threshold_hours": "24",            # 临期提醒阈值
    "authorization.default_valid_hours": "24",       # 授权默认有效期
    "overdue.remind_interval_hours": "24",           # 催取频控
    "dashboard.refresh_seconds": "30",               # 另预留客户端轮询和网络时间
    "dashboard.stock_threshold": "100",
    "dashboard.queue_threshold": "15",
    "station.normal_from": "5",                      # 排队人数从此值起显示“一般”
    "notification.retry_max": "3",                   # 通知重试上限
}
