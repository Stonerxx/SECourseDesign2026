"""US-08 出库核验校验包裹归属（防错取）：凭证与收件人不匹配拒绝且包裹保持已上架。"""
from tests.conftest import checkout, h, intake, shelve


def _shelved(client, staff, stu, waybill):
    p = intake(client, staff, waybill, "13700003333")
    return shelve(client, staff, p["parcelId"])


def test_wrong_pickup_code_rejected(client, staff, stu1):
    d = _shelved(client, staff, stu1, "SF20261225040")
    r = checkout(client, stu1, d["parcelId"], "A-01-1-9999")
    assert r.status_code == 403
    assert r.json()["code"] == "CREDENTIAL_MISMATCH"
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
