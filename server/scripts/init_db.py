"""初始化数据库：建表 + 种子（角色/账号/库位/配置/通知模板）。部署步骤见 docs/design/部署图.md 3 节。"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import config, models, security  # noqa: E402
from app.db import Base, check_data_key, make_engine, make_session_factory  # noqa: E402

os.makedirs(config.DATA_DIR, exist_ok=True)


def seed(session):
    # 角色（RBAC 四角色）
    roles = {
        "student": "学生/收件人",
        "proxy": "代取人（受限身份）",
        "staff": "驿站员工",
        "manager": "驿站站长",
    }
    from sqlalchemy import select
    for code, name in roles.items():
        if not session.execute(select(models.SysRole).where(models.SysRole.role_code == code)).scalar_one_or_none():
            session.add(models.SysRole(role_code=code, role_name=name))
    session.commit()

    def add_user(account, name, phone, pwd, role_code):
        from sqlalchemy import select
        if session.execute(select(models.SysUser).where(models.SysUser.account == account)).scalar_one_or_none():
            return
        u = models.SysUser(account=account, display_name=name, phone_enc=security.enc_phone(phone),
                           password_hash=security.hash_password(pwd))
        session.add(u)
        session.flush()
        r = session.execute(select(models.SysRole).where(models.SysRole.role_code == role_code)).scalar_one()
        session.add(models.SysUserRole(user_id=u.user_id, role_id=r.role_id))
        session.commit()
        print(f"已创建账号（{role_code}）")

    if config.PRODUCTION:
        if not session.scalar(select(models.SysUser.user_id).limit(1)):
            phone = os.environ.get("CPSMS_MANAGER_PHONE", "")
            password = os.environ.get("CPSMS_MANAGER_PASSWORD", "")
            if len(phone) != 11 or not phone.isdigit() or len(password) < 12:
                raise RuntimeError("首次初始化请提供 CPSMS_MANAGER_PHONE 和至少 12 位的 CPSMS_MANAGER_PASSWORD")
            add_user("manager01", "站长", phone, password, "manager")
    else:
        add_user("staff01", "王师傅", "13800001111", "staff123", "staff")
        add_user("manager01", "李站长", "13900002222", "manager123", "manager")
        add_user("stu20260001", "张同学", "13700003333", "stu123", "student")
        add_user("stu20260002", "刘同学", "13600004444", "stu123", "student")
        add_user("proxy01", "王代取", "13500005555", "proxy123", "proxy")

    # 库位：A/B 区货架 + 大件暂存位 + 滞留区
    from sqlalchemy import select
    if not session.execute(select(models.Location)).scalars().first():
        for zone, shelves in {"A": 3, "B": 2}.items():
            for s in range(1, shelves + 1):
                for layer in range(1, 4):
                    session.add(models.Location(
                        location_code=f"{zone}-{s:02d}-{layer}", zone=zone, shelf=f"{s:02d}",
                        layer=str(layer), segment=("左侧" if s % 2 else "右侧") if zone == "A" else None,
                        location_type="SHELF", capacity=20))
        for i in range(1, 4):
            session.add(models.Location(location_code=f"地面-{i:02d}", zone="大件区", shelf="-", layer="-",
                                        segment=None, location_type="BULKY", capacity=10))
        session.add(models.Location(location_code="滞留区-01", zone="滞留区", shelf="-", layer="-",
                                    segment=None, location_type="HOLD", capacity=30))
        session.commit()
        print("库位已种子：A/B 区货架 15 层 + 大件暂存位 3 + 滞留区 1")

    # 系统配置（键见《数据库设计》4.6.3）
    for key, value in config.DEFAULT_CONFIGS.items():
        if not session.execute(select(models.SystemConfig).where(models.SystemConfig.config_key == key)).scalar_one_or_none():
            session.add(models.SystemConfig(config_key=key, config_value=value,
                                            value_type="integer" if value.isdigit() else "string",
                                            description="系统默认"))
    session.commit()

    # 通知模板
    templates = {
        "parcel_shelved": ("inapp", "包裹已上架", "您的包裹已上架，取件码 {{pickupCode}}，库位 {{location}}，保管至 {{deadline}}"),
        "picked_by_proxy": ("inapp", "代取完成", "您的包裹已由 {{proxy}} 代取，时间 {{time}}"),
        "overdue_remind": ("sms-mock", "滞留催取", "您的包裹已滞留，请于 {{deadline}} 前取件"),
        "overdue_near": ("inapp", "临期提醒", "您的包裹保管期将于 {{deadline}} 结束，请及时领取"),
        "parcel_returned": ("inapp", "退回通知", "您的包裹已退回（{{reason}}，承运方 {{carrier}}）"),
        "appeal_accepted": ("inapp", "申诉受理", "工单 {{ticketNo}} 已受理，处理人 {{staff}}"),
        "appeal_concluded": ("inapp", "申诉进展", "工单 {{ticketNo}} 处理结论：{{conclusion}}"),
        "appeal_closed": ("inapp", "申诉办结", "工单 {{ticketNo}} 已办结：{{conclusion}}"),
        "appeal_rejected": ("inapp", "申诉驳回", "工单 {{ticketNo}} 已驳回：{{conclusion}}"),
    }
    from sqlalchemy import select
    for code, (channel, title, content) in templates.items():
        if not session.execute(select(models.NotificationTemplate).where(models.NotificationTemplate.template_code == code)).scalar_one_or_none():
            session.add(models.NotificationTemplate(template_code=code, channel=channel, title=title, content=content))
    session.commit()
    print("种子完成。")


def main():
    engine = make_engine(config.DB_URL)
    Base.metadata.create_all(engine)
    check_data_key(engine)
    _migrate(engine)
    factory = make_session_factory(engine)
    with factory() as session:
        seed(session)
    print("数据库就绪。")


def _migrate(engine):
    """幂等轻迁移：老库缺列时补列（新库由 create_all 建全表，跳过）。"""
    if not str(engine.url).startswith("sqlite"):
        return
    with engine.begin() as conn:
        cols = [row[1] for row in conn.exec_driver_sql("PRAGMA table_info(parcel)")]
        if cols and "courier_code" not in cols:
            conn.exec_driver_sql("ALTER TABLE parcel ADD COLUMN courier_code VARCHAR(64)")
            conn.exec_driver_sql("CREATE INDEX IF NOT EXISTS ix_parcel_courier_code ON parcel (courier_code)")
            print("迁移：parcel 表已补 courier_code 列（US-13 自有码换查）")


if __name__ == "__main__":
    main()
