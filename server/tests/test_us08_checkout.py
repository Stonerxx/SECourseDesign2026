"""US-08 出库核验校验包裹归属（防错取）：凭证与收件人不匹配拒绝且包裹保持已上架。"""
from tests.conftest import checkout, h, intake, shelve


def _shelved(client, staff, stu, waybill):
    p = intake(client, staff, waybill, "13700003333")
    return shelve(client, staff, p["parcelId"])


def test_wrong_pickup_code_rejected(client, staff, stu1):
    d = _shelved(client, staff, stu1, "SF20261225040")
    r = checkout(client, stu1, d["parcelId"], "WRONG-CODE")
    assert r.status_code == 403
    assert r.json()["code"] == "CREDENTIAL_MISMATCH"
    assert "包裹与凭证不符" in r.json()["message"]
    mine = client.get("/api/v1/my/parcels", headers=h(stu1)).json()["data"]["items"][0]
    assert mine["status"] == "SHELVED"     # 包裹保持已上架（US-08 验收标准 1）


def test_non_owner_with_valid_code_rejected(client, staff, stu1, stu2):
    d = _shelved(client, staff, stu1, "SF20261225041")
    r = checkout(client, stu2, d["parcelId"], d["pickupCode"])
    assert r.status_code == 403
    assert r.json()["code"] == "OWNERSHIP_MISMATCH"


def test_owner_checkout_success(client, staff, stu1):
    d = _shelved(client, staff, stu1, "SF20261225042")
    r = checkout(client, stu1, d["parcelId"], d["pickupCode"])
    assert r.status_code == 200
    assert r.json()["data"]["status"] == "PICKED_UP"


def test_staff_can_checkout_on_behalf(client, staff, stu1):
    d = _shelved(client, staff, stu1, "SF20261225043")
    r = checkout(client, staff, d["parcelId"], d["pickupCode"])
    assert r.status_code == 200


def test_already_picked_up_rejected(client, staff, stu1):
    d = _shelved(client, staff, stu1, "SF20261225044")
    checkout(client, stu1, d["parcelId"], d["pickupCode"])
    r = checkout(client, stu1, d["parcelId"], d["pickupCode"])
    assert r.status_code == 409
    assert r.json()["code"] == "STATUS_CONFLICT"


def test_mismatch_preserves_stock_and_success_links_record(client, db, staff, stu1, stu2):
    from sqlalchemy import select
    from app import models

    one = _shelved(client, staff, stu1, "SF-P0-01")
    other = shelve(client, staff, intake(client, staff, "SF-P0-02", "13600004444")["parcelId"])
    pid = one["parcelId"]
    for token, code in [(stu2, other["pickupCode"]), (stu2, one["pickupCode"])]:
        denied = checkout(client, token, pid, code)
        assert denied.status_code == 403 and "包裹与凭证不符" in denied.json()["message"]
        assert db.get(models.Parcel, pid).status == "SHELVED"
        assert db.get(models.Location, one["currentLocationId"]).occupancy == 1
        assert not db.scalar(select(models.OutboundRecord))

    accepted = checkout(client, stu1, pid, one["pickupCode"], key="owner-only")
    assert accepted.status_code == 200
    db.expire_all()
    record = db.get(models.OutboundRecord, accepted.json()["data"]["outboundId"])
    assert record.parcel_id == pid and record.occurred_at
    assert record.credential_type == "PERSONAL" and record.credential_id == f"pickup:{pid}"
    assert record.operator_id == db.get(models.Parcel, pid).recipient_id
    assert db.get(models.Location, one["currentLocationId"]).occupancy == 0
    assert checkout(client, stu2, pid, one["pickupCode"], key="owner-only").status_code == 409
