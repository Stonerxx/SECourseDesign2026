"""M7 配置与审计：参数读取（带缓存语义）、变更留痕、审计查询（《详细设计》3.7）。"""
from sqlalchemy import select
from sqlalchemy.orm import Session

from ... import models
from ...audit import BizError, audit
from ...config import DEFAULT_CONFIGS
from ...serializers import audit_to_dict, config_to_dict


def get_config_value(db: Session, key: str, default: str | None = None) -> str:
    row = db.execute(select(models.SystemConfig).where(models.SystemConfig.config_key == key)).scalar_one_or_none()
    if row is None:
        if key in DEFAULT_CONFIGS:
            row = models.SystemConfig(config_key=key, config_value=DEFAULT_CONFIGS[key],
                                      value_type="integer" if DEFAULT_CONFIGS[key].isdigit() else "string",
                                      description="系统默认")
            db.add(row)
            db.commit()
            return DEFAULT_CONFIGS[key]
        if default is None:
            raise BizError("CONFIG_NOT_FOUND", f"配置键不存在：{key}", 404)
        return default
    return row.config_value


def read_positive_int(db: Session, key: str) -> int:
    """读看板与取件页共用的整数配置。旧库缺少配置时只读默认值。"""
    value = db.scalar(select(models.SystemConfig.config_value).where(models.SystemConfig.config_key == key))
    if not value or not value.isdecimal() or len(value) > 7 or not 1 <= int(value) <= 1000000:
        return int(DEFAULT_CONFIGS[key])
    return int(value)


def list_configs(db: Session) -> list[dict]:
    rows = db.execute(select(models.SystemConfig).order_by(models.SystemConfig.config_key)).scalars().all()
    return [config_to_dict(c) for c in rows]


def put_config(db: Session, operator: models.SysUser, key: str, value: str,
               value_type: str = "string", description: str | None = None) -> dict:
    if key in ("dashboard.stock_threshold", "dashboard.queue_threshold", "dashboard.refresh_seconds",
               "station.normal_from"):
        limit = 40 if key == "dashboard.refresh_seconds" else 1000000
        if not value.isdecimal() or len(value) > 7 or not 1 <= int(value) <= limit:
            raise BizError("INVALID_THRESHOLD", f"请输入 1 至 {limit} 的整数", 400)
        value_type = "integer"
    if any(part in key.lower() for part in ("password", "secret", "token", "data_key")):
        raise BizError("SECRET_CONFIG_FORBIDDEN", "密钥与口令请通过部署环境配置", 400)
    row = db.execute(select(models.SystemConfig).where(models.SystemConfig.config_key == key)).scalar_one_or_none()
    if row is None:
        row = models.SystemConfig(config_key=key, config_value=value,
                                  value_type=value_type,
                                  description=description or "自定义", updated_by=operator.user_id)
        db.add(row)
    else:
        row.config_value = value
        row.value_type = value_type
        if description is not None:
            row.description = description
        row.updated_by = operator.user_id
        row.version += 1
    db.commit()
    audit(db, operator.user_id, None, "配置变更", "SUCCESS", object_type="system_config", object_id=key,
          detail=f"配置版本 {row.version}")
    return config_to_dict(row)


def query_audit(db: Session, page: int, size: int, action: str | None = None,
                object_id: str | None = None, actor_id: str | None = None,
                from_: str | None = None, to: str | None = None) -> dict:
    from sqlalchemy import true
    cond = true()
    if action:
        cond = cond & (models.AuditLog.action == action)
    if object_id:
        cond = cond & (models.AuditLog.object_id == object_id)
    if actor_id:
        cond = cond & (models.AuditLog.actor_id == actor_id)
    if from_:
        cond = cond & (models.AuditLog.occurred_at >= from_)
    if to:
        cond = cond & (models.AuditLog.occurred_at <= to)
    from sqlalchemy import func
    total = db.execute(select(func.count()).select_from(models.AuditLog).where(cond)).scalar()
    rows = db.execute(
        select(models.AuditLog).where(cond).order_by(models.AuditLog.occurred_at.desc())
        .offset((page - 1) * size).limit(size)
    ).scalars().all()
    return {"total": total, "items": [audit_to_dict(a) for a in rows], "page": page, "size": size}
