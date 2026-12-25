"""US-02 包裹状态实时查看（待上架不显示库位/取件码；已上架显示；滞留显示新状态）。"""
from datetime import datetime, timedelta

from sqlalchemy import select

from app import models
from tests.conftest import h, intake, shelve


def test_arrived_parcel_hides_location_and_code(client, staff, stu1):
    intake(client, staff, "SF20261225020", "13700003333")
    r = client.get("/api/v1/my/parcels", headers=h(stu1))
    p = r.json()["data"]["items"][0]
    assert p["status"] == "ARRIVED"
    assert p["pickupCode"] is None and p["locationCode"] is None


def test_shelved_parcel_shows_location_and_code(client, staff, stu1):
    p = intake(client, staff, "SF20261225021", "13700003333")
    d = shelve(client, staff, p["parcelId"])
    r = client.get("/api/v1/my/parcels", headers=h(stu1))
    mine = r.json()["data"]["items"][0]
    assert mine["status"] == "SHELVED"
    assert mine["pickupCode"] == d["pickupCode"]
    assert mine["locationHint"]


def test_overdue_parcel_shows_new_status(client, staff, stu1, db):
    p = intake(client, staff, "SF20261225022", "13700003333")
    shelve(client, staff, p["parcelId"])
    parcel = db.execute(select(models.Parcel).where(models.Parcel.parcel_id == p["parcelId"])).scalar_one()
    parcel.storage_deadline = datetime.utcnow() - timedelta(hours=1)
    db.commit()
    from app.modules.m6_ops.service import ensure_overdue
    ensure_overdue(db)
    r = client.get("/api/v1/my/parcels", headers=h(stu1))
    mine = r.json()["data"]["items"][0]
    assert mine["status"] == "OVERDUE"


def test_student_sees_only_own_parcels(client, staff, stu1, stu2):
    intake(client, staff, "SF20261225023", "13700003333")
    intake(client, staff, "SF20261225024", "13600004444")
    r = client.get("/api/v1/my/parcels", headers=h(stu1))
    assert all(p["recipientId"] != "13600004444" for p in r.json()["data"]["items"])
    assert r.json()["data"]["total"] == 1
