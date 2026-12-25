"""US-16 入库扫码绑定精确库位（含大件暂存位）。"""
from tests.conftest import h, intake, shelve


def test_register_creates_arrived_parcel_without_pickup_code(client, staff):
    p = intake(client, staff, "SF20261225001", "13700003333")
    assert p["status"] == "ARRIVED"
    assert p["pickupCode"] is None          # BR-03：未上架不展示取件码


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
    r = client.post("/api/v1/outbound/checkout", params={"Idempotency-Key": "k-1"},
                    json={"parcelId": p["parcelId"], "credentialType": "PERSONAL", "credential": d["pickupCode"]},
                    headers=h(stu1))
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
    rec = client.get("/api/v1/locations/recommendations?size_type=LARGE", headers=h(staff))
    locs = rec.json()["data"]
    assert locs and all(l["locationType"] == "BULKY" for l in locs)
    d = shelve(client, staff, p["parcelId"], locs[0]["locationId"])
    assert "大件区" in d["locationHint"]
