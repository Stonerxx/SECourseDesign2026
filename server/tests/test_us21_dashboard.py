"""US-21 / #29 运营指标对账、数据时效、排队采样和预警。"""
from datetime import datetime, timedelta

import pytest
from sqlalchemy import select
from sqlalchemy.exc import OperationalError

from app import models
from app.modules.m6_ops import service
from tests.conftest import checkout, h, intake, shelve


def metrics(client, manager):
    response = client.get("/api/v1/dashboard/metrics", headers=h(manager))
    assert response.status_code == 200
    return response.json()["data"]


def test_only_manager_can_view_and_register_queue(client, staff, stu1, manager):
    for user in (staff, stu1):
        assert client.get("/api/v1/dashboard/metrics", headers=h(user)).status_code == 403
        assert client.post("/api/v1/dashboard/queue", json={"queueCount": 1}, headers=h(user)).status_code == 403
    for invalid in (-1, 1.5, True):
        assert client.post("/api/v1/dashboard/queue", json={"queueCount": invalid}, headers=h(manager)).status_code == 422


def test_dashboard_matches_intake_checkout_overdue_and_exceptions(client, db, manager, staff, stu1):
    pid = intake(client, staff, "US21-01", "13700003333")["parcelId"]
    result = shelve(client, staff, pid)
    assert checkout(client, stu1, pid, result["pickupCode"]).status_code == 200
    other = intake(client, staff, "US21-02", "13700003333")["parcelId"]
    shelve(client, staff, other)
    db.get(models.Parcel, other).status = "OVERDUE"
    db.commit()
    intake(client, staff, "US21-03", "13700003333")
    assert client.post("/api/v1/exceptions", headers=h(staff),
                       json={"parcelId": other, "exceptionType": "DAMAGED"}).status_code == 201
    data = metrics(client, manager)
    assert (data["inStockCount"], data["todayInboundCount"], data["todayOutboundCount"]) == (2, 3, 1)
    assert (data["overdueCount"], data["overdueRate"], data["exceptionCount"]) == (1, 0.5, 1)
    assert not data["stale"] and not data["peakWarning"]
    assert data["queueEstimate"] is None and data["onSiteCount"] is None
    assert "13700003333" not in str(data) and result["pickupCode"] not in str(data)


def test_expired_storage_is_counted_without_mutating_parcel(client, manager, staff, db):
    pid = intake(client, staff, "US21-06", "13700003333")["parcelId"]
    shelve(client, staff, pid)
    db.get(models.Parcel, pid).storage_deadline = datetime.utcnow() - timedelta(minutes=2)
    db.commit()
    assert metrics(client, manager)["overdueRate"] == 1
    db.expire_all()
    assert db.get(models.Parcel, pid).status == "SHELVED"


def test_queue_warning_uses_only_current_observation_even_on_cached_board(client, manager, staff, db):
    empty = metrics(client, manager)
    assert empty["overdueRate"] == 0 and empty["queueEstimate"] is None
    for count, expected in [(0, False), (15, False), (16, True)]:
        response = client.post("/api/v1/dashboard/queue", json={"queueCount": count}, headers=h(manager))
        assert response.status_code == 201
        m = metrics(client, manager)
        assert m["queueEstimate"] == count and m["queueObservedAt"]
        assert m["peakWarning"] is expected and m["queueWarning"] is expected
        assert not m["stockWarning"] and m["onSiteCount"] is None
        assert client.get("/api/v1/station/load", headers=h(staff)).json()["data"]["queueEstimate"] == count
    for row in db.scalars(select(models.StationLoadSnapshot).where(models.StationLoadSnapshot.source == "manual")):
        row.snapshot_at = datetime.utcnow() - timedelta(seconds=61)
    db.commit()
    stale = metrics(client, manager)
    assert stale["queueEstimate"] is None and not stale["peakWarning"]


def test_inventory_warning_and_refresh_limit(client, db, manager, staff):
    for value, status in [("0", 400), ("oops", 400), ("1", 200)]:
        response = client.put("/api/v1/config/dashboard.stock_threshold", headers=h(manager),
                              json={"configValue": value, "valueType": "integer"})
        assert response.status_code == status
    intake(client, staff, "US21-04", "13700003333")
    before = metrics(client, manager)
    assert not before["stockWarning"]
    intake(client, staff, "US21-05", "13700003333")
    assert metrics(client, manager)["snapshotAt"] == before["snapshotAt"]
    snap = db.scalar(select(models.StationLoadSnapshot).where(models.StationLoadSnapshot.source == "dashboard"))
    snap.snapshot_at = datetime.utcnow() - timedelta(seconds=45)
    db.commit()
    after = metrics(client, manager)
    assert after["inStockCount"] == 2 and after["stockWarning"] and after["peakWarning"]
    assert not after["queueWarning"] and after["queueEstimate"] is None
    assert after["snapshotAt"] != before["snapshotAt"] and not after["stale"]


def test_failed_aggregation_reports_last_snapshot_age(client, db, manager, monkeypatch):
    metrics(client, manager)
    snap = db.scalar(select(models.StationLoadSnapshot))
    snap.snapshot_at = datetime.utcnow() - timedelta(seconds=65)
    db.commit()

    def unavailable(*args, **kwargs):
        raise OperationalError("aggregate", {}, RuntimeError())

    monkeypatch.setattr(service, "refresh_snapshot", unavailable)
    result = metrics(client, manager)
    assert result["stale"] and result["snapshotAt"] == models.to_iso(snap.snapshot_at)


@pytest.mark.parametrize("utc_hour,day", [(15, 1), (16, 2)])
def test_beijing_day_boundary(utc_hour, day):
    now = datetime(2027, 1, 2, utc_hour)
    assert service._station_midnight(now) == datetime(2027, 1, day, 16)
