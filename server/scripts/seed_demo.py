"""演示数据：入库上架几件包裹并触发通知，便于答辩演示（可选）。"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import config, models  # noqa: E402
from app.db import Base, check_data_key, make_engine, make_session_factory  # noqa: E402
from app.modules.m2_intake import service as m2  # noqa: E402
from app.modules.m3_notify.service import dispatch_pending  # noqa: E402

os.makedirs(config.DATA_DIR, exist_ok=True)


def main():
    if config.PRODUCTION:
        raise RuntimeError("生产环境禁止创建演示数据")
    engine = make_engine(config.DB_URL)
    Base.metadata.create_all(engine)
    check_data_key(engine)
    factory = make_session_factory(engine)
    with factory() as db:
        from sqlalchemy import select
        staff = db.execute(select(models.SysUser).where(models.SysUser.account == "staff01")).scalar_one()
        manager = db.execute(select(models.SysUser).where(models.SysUser.account == "manager01")).scalar_one()
        student = db.execute(select(models.SysUser).where(models.SysUser.account == "stu20260001")).scalar_one()

        demos = [
            ("SF20261225001", "顺丰", "13700003333", "SMALL", "4821"),
            ("YT20261225002", "圆通", "13700003333", "LARGE", None),
            ("ZT20261225003", "中通", "13600004444", "SMALL", None),
        ]
        for waybill, company, phone, size, courier_code in demos:
            try:
                p = m2.register(db, staff, waybill, company, phone, size, None, courier_code)
                rec = m2.recommend_locations(db, size)
                if rec:
                    m2.shelve(db, staff, p["parcelId"], rec[0]["locationId"])
            except Exception as exc:
                print(f"跳过演示包裹：{type(exc).__name__}")
        dispatch_pending(db)
        print("演示数据就绪：3 件包裹已入库上架并触发通知。")


if __name__ == "__main__":
    main()
