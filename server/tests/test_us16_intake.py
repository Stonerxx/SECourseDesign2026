"""US-16 入库扫码绑定精确库位（含大件暂存位）。"""
import pytest
from tests.conftest import h, intake, shelve


def test_register_creates_arrived_parcel_without_pickup_code(client, staff):
    p = intake(client, staff, "SF20261225001", "13700003333")
    assert p["status"] == "ARRIVED"
    assert p["pickupCode"] is None          # BR-03：未上架不展示取件码


def test_explicit_recipient_must_match_phone(client, staff, stu1):
    uid = client.get("/api/v1/auth/me", headers=h(stu1)).json()["data"]["userId"]
    r = client.post("/api/v1/parcels", headers=h(staff), json={
        "waybillNo": "SF-P0-04", "recipientId": uid, "recipientPhone": "13600004444", "sizeType": "SMALL"})
    assert r.status_code == 409 and r.json()["code"] == "RECIPIENT_MISMATCH"
    assert not client.get("/api/v1/my/parcels", headers=h(stu1)).json()["data"]["items"]


def test_duplicate_waybill_rejected(client, staff):
    intake(client, staff, "SF20261225001", "13700003333")
    r = client.post("/api/v1/parcels", json={"waybillNo": "SF20261225001", "recipientPhone": "13600004444",
                                             "sizeType": "SMALL"}, headers=h(staff))
    assert r.status_code == 409
    assert r.json()["code"] == "DUPLICATE_WAYBILL"
    dup = client.get("/api/v1/parcels/duplicate-check?waybillNo=SF20261225001", headers=h(staff))
    assert dup.json()["data"]["inStock"] is True


def test_waybill_reusable_after_picked_up(client, staff, stu1):
    p = intake(client, staff, "SF20261225001", "13700003333")
    d = shelve(client, staff, p["parcelId"])
    r = client.post("/api/v1/outbound/checkout",
                    json={"parcelId": p["parcelId"], "credentialType": "PERSONAL", "credential": d["pickupCode"]},
                    headers={**h(stu1), "Idempotency-Key": "k-1"})
    assert r.status_code == 200
    r2 = client.post("/api/v1/parcels", json={"waybillNo": "SF20261225001", "recipientPhone": "13600004444",
                                              "sizeType": "SMALL"}, headers=h(staff))
    assert r2.status_code == 201           # 已取件后运单号释放，可重新使用（DB 设计 5.1）


def test_shelve_binds_pickup_code_with_location(client, staff):
    p = intake(client, staff, "SF20261225002", "13700003333")
    d = shelve(client, staff, p["parcelId"])
    assert d["status"] == "SHELVED"
    assert d["pickupCode"] and d["locationCode"] in d["pickupCode"]   # 取件码 = 库位码 + 随机数（详细设计 4.1）
    assert d["locationHint"]


def test_large_parcel_goes_to_bulky_zone(client, staff):
    p = intake(client, staff, "YT20261225001", "13700003333", size="LARGE")
    rec = client.get("/api/v1/locations/recommendations?sizeType=LARGE", headers=h(staff))
    locs = rec.json()["data"]
    assert locs and all(l["locationType"] == "BULKY" for l in locs)
    d = shelve(client, staff, p["parcelId"], locs[0]["locationId"])
    assert "大件区" in d["locationHint"]


@pytest.mark.parametrize("size,wrong", [("SMALL", "LARGE"), ("LARGE", "SMALL")])
def test_location_must_match_size_and_notification(client, db, staff, stu1, size, wrong):
    from app import models

    def locations(kind):
        return client.get("/api/v1/locations/recommendations", params={"sizeType": kind},
                          headers=h(staff)).json()["data"]

    pid = intake(client, staff, "SF-P0-03", "13700003333", size=size)["parcelId"]
    invalid = locations(wrong)[0]["locationId"]
    denied = client.post(f"/api/v1/parcels/{pid}/shelve", json={"locationId": invalid}, headers=h(staff))
    assert denied.status_code == 409 and denied.json()["code"] == "LOCATION_TYPE_MISMATCH"
    assert db.get(models.Parcel, pid).status == "ARRIVED"
    assert db.get(models.Location, invalid).occupancy == 0
    assert not client.get("/api/v1/notifications", headers=h(stu1)).json()["data"]["items"]

    choice = locations(size)[-1]
    result = shelve(client, staff, pid, choice["locationId"])
    mine = client.get("/api/v1/my/parcels", headers=h(stu1)).json()["data"]["items"][0]
    notification = client.get("/api/v1/notifications", headers=h(stu1)).json()["data"]["items"][0]
    assert result["currentLocationId"] == choice["locationId"]
    assert result["pickupCode"].startswith(choice["locationCode"] + "-")
    assert notification["params"]["pickupCode"] == mine["pickupCode"] == result["pickupCode"]
    assert notification["params"]["location"] == mine["locationHint"] == choice["locationHint"]
    if size == "LARGE":
        assert mine["locationHint"] == "大件区·地面-01"
    else:
        assert f'{choice["zone"]}区-{choice["shelf"]}架-{choice["layer"]}层' in mine["locationHint"]
