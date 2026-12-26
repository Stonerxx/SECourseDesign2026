"""US-11 滞留临期提醒与退回通知 + US-19 滞留清单与批量催取退回（BR-16 频控）。"""
from datetime import datetime, timedelta

from sqlalchemy import select

from app import models
from tests.conftest import h, intake, shelve


def _make_overdue(client, staff, stu1, waybill, db):
    p = intake(client, staff, waybill, "13700003333")
    d = shelve(client, staff, p["parcelId"])
    parcel = db.execute(select(models.Parcel).where(models.Parcel.parcel_id == p["parcelId"])).scalar_one()
    parcel.storage_deadline = datetime.utcnow() - timedelta(days=2)
    db.commit()
    from app.modules.m6_ops.service import ensure_overdue
    ensure_overdue(db)
    return p["parcelId"], d["pickupCode"]


def test_overdue_list_marks_days(client, staff, stu1, db):
    pid, _ = _make_overdue(client, staff, stu1, "SF20261225120", db)
    r = client.get("/api/v1/overdue", headers=h(staff))
    item = next(i for i in r.json()["data"]["items"] if i["parcelId"] == pid)
    assert item["status"] == "OVERDUE"
    assert item["overdueDays"] >= 1


def test_batch_remind_with_frequency_limit(client, staff, stu1, db):
    pid, _ = _make_overdue(client, staff, stu1, "SF20261225121", db)
    r = client.post("/api/v1/overdue/remind", json={"parcelIds": [pid]}, headers=h(staff))
    assert r.json()["data"]["results"][0]["success"] is True
    r2 = client.post("/api/v1/overdue/remind", json={"parcelIds": [pid]}, headers=h(staff))
    assert r2.json()["data"]["results"][0]["code"] == "FREQ_LIMITED"   # 24 小时频控（BR-16）
    notes = client.get("/api/v1/notifications", headers=h(stu1)).json()["data"]["items"]
    assert any(n["templateCode"] == "overdue_remind" for n in notes)


def test_auto_near_reminder_once_and_shares_frequency_limit(client, staff, stu1, db):
    from app.modules.m6_ops.service import auto_remind_overdue
    db.add(models.NotificationTemplate(template_code="overdue_near", channel="inapp", title="临期提醒",
                                       content="您的包裹保管期将于 {{deadline}} 结束，请及时领取"))
    p = intake(client, staff, "SF20261225123", "13700003333")
    shelve(client, staff, p["parcelId"])
    parcel = db.execute(select(models.Parcel).where(models.Parcel.parcel_id == p["parcelId"])).scalar_one()
    parcel.storage_deadline = datetime.utcnow() + timedelta(hours=12)
    db.commit()
    other = intake(client, staff, "SF20261225124", "13700003333")
    shelve(client, staff, other["parcelId"])
    first = auto_remind_overdue(db)
    assert first["sent"] == 1 and first["checked"] == 1
    notes = client.get("/api/v1/notifications", headers=h(stu1)).json()["data"]["items"]
    near = next(n for n in notes if n["templateCode"] == "overdue_near")
    assert "保管期" in near["content"] and "{{" not in near["content"]
    second = auto_remind_overdue(db)
    assert second["sent"] == 0 and second["skipped"] == 1
    manual = client.post("/api/v1/overdue/remind", json={"parcelIds": [p["parcelId"]]}, headers=h(staff))
    assert manual.json()["data"]["results"][0]["code"] == "FREQ_LIMITED"


def test_return_registers_terminal_state(client, staff, stu1, db):
    pid, code = _make_overdue(client, staff, stu1, "SF20261225122", db)
    r = client.post(f"/api/v1/parcels/{pid}/return",
                    json={"reason": "超期未取", "carrier": "中通", "handoverNo": "H001"}, headers=h(staff))
    assert r.status_code == 200
    assert r.json()["data"]["status"] == "RETURNED"
    notes = client.get("/api/v1/notifications", headers=h(stu1)).json()["data"]["items"]
    ret = next(n for n in notes if n["templateCode"] == "parcel_returned")
    assert "中通" in str(ret["params"])
    # 退回后不可核销（BR-18）
    import uuid
    r2 = client.post("/api/v1/outbound/checkout",
                     json={"parcelId": pid, "credentialType": "PERSONAL", "credential": code},
                     headers={**h(stu1), "Idempotency-Key": uuid.uuid4().hex})
    assert r2.status_code == 409
