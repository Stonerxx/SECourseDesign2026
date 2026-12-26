"""应用配置和系统默认参数。"""
import os

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))  # server/
DATA_DIR = os.path.join(BASE_DIR, "data")

DB_URL = os.environ.get("CPSMS_DB_URL", f"sqlite:///{os.path.join(DATA_DIR, 'app.db')}")
JWT_SECRET = os.environ.get("CPSMS_JWT_SECRET", "dev-secret-change-me")
JWT_ALGORITHM = "HS256"
JWT_EXPIRE_MINUTES = 30
LOCK_THRESHOLD = 5          # 连续失败锁定次数
LOCK_MINUTES = 15
WORKER_ENABLED = os.environ.get("CPSMS_WORKER_ENABLED", "1") == "1"
BCRYPT_ROUNDS = int(os.environ.get("CPSMS_BCRYPT_ROUNDS", "12"))  # 测试环境调低加速

# 默认参数，可在系统配置中修改
DEFAULT_CONFIGS = {
    "storage.period_hours": "72",                    # 免费保管期
    "storage.near_threshold_hours": "24",            # 临期提醒阈值
    "authorization.default_valid_hours": "24",       # 授权默认有效期
    "overdue.remind_interval_hours": "24",           # 催取频控
    "dashboard.refresh_seconds": "60",               # 看板快照刷新
    "notification.retry_max": "3",                   # 通知重试上限
    "demo.default_password": "123456",               # 演示环境学生默认口令（部署说明已声明）
}
