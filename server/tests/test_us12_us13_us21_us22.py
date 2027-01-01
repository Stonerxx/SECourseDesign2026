"""US-12 错峰取件提示 + US-13 非驿站取件码自助换查 + US-21 实时运营看板 + US-22 员工统计与排班。"""
from datetime import datetime, timedelta

import pytest
from sqlalchemy import select

from app import models
from tests.conftest import h, intake, shelve


def test_station_load_level_and_hint(client, db):
    db.add(models.StationLoadSnapshot(snapshot_at=datetime.utcnow(), on_site_count=20,
                                      queue_estimate=20, source="auto"))
    db.commit()
    r = client.get("/api/v1/station/load", headers=h(""))
    # 未登录不可访问
    assert r.status_code == 401


def test_load_hint_when_busy(client, staff, db):
    db.add(models.StationLoadSnapshot(snapshot_at=datetime.utcnow(), on_site_count=20,
                                      queue_estimate=20, source="auto"))
    db.commit()
    r = client.get("/api/v1/station/load", headers=h(staff))
    d = r.json()["data"]
    assert d["level"] == "繁忙"
    assert d["hint"] == "建议错峰取件"


@pytest.mark.parametrize("count,level", [
    (0, "空闲"), (4, "空闲"), (5, "一般"), (15, "一般"), (16, "繁忙"),
])
def test_student_load_and_dashboard_use_same_threshold(client, manager, stu1, count, level):
    observed = client.post("/api/v1/dashboard/queue", json={"queueCount": count}, headers=h(manager))
    assert observed.status_code == 201
    load = client.get("/api/v1/station/load", headers=h(stu1)).json()["data"]
    board = client.get("/api/v1/dashboard/metrics", headers=h(manager)).json()["data"]
    assert load["queueEstimate"] == board["queueEstimate"] == count
    assert load["snapshotAt"] == observed.json()["data"]["queueObservedAt"]
    assert load["source"] == "manual" and load["onSiteCount"] is None
    assert load["level"] == level
    assert board["queueWarning"] == (level == "繁忙")
    assert load.get("hint") == ("建议错峰取件" if level == "繁忙" else None)


def test_student_load_reacts_to_config_without_new_sample(client, manager, stu1, db):
    db.add(models.StationLoadSnapshot(on_site_count=12, queue_estimate=8, source="auto"))
    db.commit()

    def configure(key, value):
        return client.put(f"/api/v1/config/{key}", headers=h(manager),
                          json={"configValue": str(value), "valueType": "integer"})

    def load():
        return client.get("/api/v1/station/load", headers=h(stu1)).json()["data"]

    assert load()["level"] == "一般" and load()["onSiteCount"] == 12
    assert configure("station.normal_from", 0).status_code == 400
    assert configure("station.normal_from", 9).status_code == 200
    assert load()["level"] == "空闲"
    assert configure("dashboard.queue_threshold", 8).status_code == 200
    assert load()["level"] == "一般" and "hint" not in load()
    assert configure("dashboard.queue_threshold", 7).status_code == 200
    assert load()["level"] == "繁忙" and load()["hint"] == "建议错峰取件"


def test_missing_stale_future_and_inventory_rows_are_not_traffic(client, stu1, db):
    def assert_no_estimate():
        data = client.get("/api/v1/station/load", headers=h(stu1)).json()["data"]
        assert data["level"] == "暂无数据" and data["source"] == "unavailable"
        assert data["queueEstimate"] is data["onSiteCount"] is data["snapshotAt"] is None
        assert "hint" not in data

    assert_no_estimate()
    now = datetime.utcnow()
    db.add_all([
        models.StationLoadSnapshot(snapshot_at=now - timedelta(seconds=60), queue_estimate=30),
        models.StationLoadSnapshot(snapshot_at=now + timedelta(minutes=1), queue_estimate=30),
        models.StationLoadSnapshot(snapshot_at=now, queue_estimate=30, in_stock_count=30),
        models.StationLoadSnapshot(snapshot_at=now, source="dashboard", queue_estimate=30),
        models.StationLoadSnapshot(snapshot_at=now, queue_estimate=-1),
    ])
    db.commit()
    assert_no_estimate()


def test_lookup_own_waybill(client, staff, stu1):
    p = intake(client, staff, "SF20261225130", "13700003333")
    d = shelve(client, staff, p["parcelId"])
    r = client.get("/api/v1/parcels/lookup?query=SF20261225130", headers=h(stu1))
    assert r.status_code == 200
    assert r.json()["data"]["pickupCode"] == d["pickupCode"]
    assert r.json()["data"]["locationCode"]


def test_lookup_by_courier_code(client, staff, stu1):
    """US-13：快递公司只发自有码（如顺丰四位码）时，可按自有码换查本人包裹。"""
    p = intake(client, staff, "SF20261225130", "13700003333", courier_code="4821")
    d = shelve(client, staff, p["parcelId"])
    r = client.get("/api/v1/parcels/lookup?query=4821", headers=h(stu1))
    assert r.status_code == 200
    assert r.json()["data"]["pickupCode"] == d["pickupCode"]
    # 自有码未上架时给出提示（AC1 命中但未上架）
    p2 = intake(client, staff, "SF20261225130B", "13700003333", courier_code="4822")
    r2 = client.get("/api/v1/parcels/lookup?query=4822", headers=h(stu1))
    assert r2.status_code == 200
    assert r2.json()["data"]["hint"] == "包裹尚未上架，请稍后再查"


def test_lookup_not_own_or_missing(client, staff, stu1, stu2):
    intake(client, staff, "SF20261225131", "13700003333")
    r = client.get("/api/v1/parcels/lookup?query=SF20261225131", headers=h(stu2))
    assert r.status_code == 404      # 只返回本人包裹（越权不泄露他人信息）
    r2 = client.get("/api/v1/parcels/lookup?query=NOTEXIST", headers=h(stu1))
    assert r2.status_code == 404
    assert "尚未上架或已退回" in r2.json()["message"]
    assert "建议" in r2.json()["message"]        # AC2：未命中给出下一步建议


def test_lookup_empty_query_rejected(client, stu1):
    r = client.get("/api/v1/parcels/lookup?query=", headers=h(stu1))
    assert r.status_code in (400, 422)


def test_lookup_failure_audited(client, db, staff, stu1, stu2):
    """FR-09：越权/未命中查询被拒绝并留痕（ADR-0007 审计只追加）。"""
    intake(client, staff, "SF20261225139", "13700003333")
    client.get("/api/v1/parcels/lookup?query=SF20261225139", headers=h(stu2))  # 越权：他人包裹
    client.get("/api/v1/parcels/lookup?query=NOTEXIST", headers=h(stu1))       # 未命中
    rows = db.execute(select(models.AuditLog).where(models.AuditLog.action == "换查")).scalars().all()
    assert len(rows) == 2
    assert all(row.result == "FAILED" for row in rows)


def test_dashboard_metrics_refresh(client, staff, stu1, manager):
    p = intake(client, staff, "SF20261225132", "13700003333")
    shelve(client, staff, p["parcelId"])
    r = client.get("/api/v1/dashboard/metrics", headers=h(manager))
    d = r.json()["data"]
    assert d["inStockCount"] >= 1
    assert d["todayInboundCount"] >= 1
    assert d["snapshotAt"] and d["overdueRate"] is not None


def test_shift_create_and_publish(client, manager, db):
    from sqlalchemy import select
    from app import models
    staff_user = db.execute(select(models.SysUser).where(models.SysUser.account == "staff01")).scalar_one()
    r = client.post("/api/v1/shifts", json={"workDate": "2026-12-26", "timeSlot": "早班 8:00-12:00",
                                            "staffId": staff_user.user_id, "post": "入库"}, headers=h(manager))
    assert r.status_code == 201
    s = r.json()["data"]
    assert s["publishStatus"] == "DRAFT"
    r2 = client.post(f"/api/v1/shifts/{s['shiftId']}/publish", headers=h(manager))
    assert r2.json()["data"]["publishStatus"] == "PUBLISHED"
    lst = client.get("/api/v1/shifts", headers=h(manager)).json()["data"]["items"]
    assert len(lst) == 1
    # 空员工 ID 必须拒绝（Pydantic 校验 422 或业务校验 400）
    r3 = client.post("/api/v1/shifts", json={"workDate": "2026-12-27", "timeSlot": "晚班",
                                             "staffId": "", "post": "入库"}, headers=h(manager))
    assert r3.status_code in (400, 422)


def test_staff_stats_counts_operations(client, staff, manager):
    intake(client, staff, "SF20261225133", "13700003333")
    r = client.get("/api/v1/dashboard/staff", headers=h(manager))
    row = next(s for s in r.json()["data"]["items"] if s["displayName"] == "王师傅")
    assert row["today"]["inbound"] >= 1
