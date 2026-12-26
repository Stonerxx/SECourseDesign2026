"""US-17 位置变更登记并同步取件端 + US-18 包裹全流程记录统一查询。"""
from tests.conftest import h, intake, shelve


def test_move_updates_location_and_keeps_history(client, staff, stu1):
    p = intake(client, staff, "SF20261225060", "13700003333")
    d = shelve(client, staff, p["parcelId"])
    rec = client.get("/api/v1/locations/recommendations?sizeType=SMALL", headers=h(staff))
    new_loc = next(l for l in rec.json()["data"] if l["locationCode"] != d["locationCode"])
    r = client.post(f"/api/v1/parcels/{p['parcelId']}/move",
                    json={"locationId": new_loc["locationId"], "reason": "大件挪动"}, headers=h(staff))
    assert r.status_code == 200
    mine = client.get("/api/v1/my/parcels", headers=h(stu1)).json()["data"]["items"][0]
    assert mine["locationCode"] == new_loc["locationCode"]   # 取件端同步新位置
    tl = client.get(f"/api/v1/parcels/{p['parcelId']}/timeline", headers=h(stu1)).json()["data"]
    moves = [i for i in tl["items"] if i["type"] == "LOCATION" and i["title"] == "移位"]
    assert len(moves) == 1 and "大件挪动" in moves[0]["detail"]
    assert moves[0]["occurredAt"] is not None


def test_timeline_merges_all_records(client, staff, stu1):
    p = intake(client, staff, "SF20261225061", "13700003333")
    d = shelve(client, staff, p["parcelId"])
    r = client.post("/api/v1/outbound/checkout",
                    json={"parcelId": p["parcelId"], "credentialType": "PERSONAL", "credential": d["pickupCode"]},
                    headers={**h(stu1), "Idempotency-Key": "k-tl"})
    assert r.status_code == 200
    tl = client.get(f"/api/v1/parcels/{p['parcelId']}/timeline", headers=h(staff)).json()["data"]
    kinds = {i["type"] for i in tl["items"]}
    assert {"INBOUND", "SHELVE", "OUTBOUND", "NOTIFY"} <= kinds   # 入库/上架/出库/通知 全在一条时间线
    times = [i["occurredAt"] for i in tl["items"] if i["occurredAt"]]
    assert times == sorted(times)                                  # 按时间升序
    # 时间线不泄露完整取件码（NFR-SEC-02）
    for i in tl["items"]:
        assert d["pickupCode"] not in (i.get("detail") or "")


def test_timeline_cross_user_forbidden(client, staff, stu1, stu2):
    p = intake(client, staff, "SF20261225062", "13700003333")
    shelve(client, staff, p["parcelId"])
    r = client.get(f"/api/v1/parcels/{p['parcelId']}/timeline", headers=h(stu2))
    assert r.status_code == 403
    assert r.json()["code"] == "OWNERSHIP_MISMATCH"
    assert client.get(f"/api/v1/parcels/{p['parcelId']}/timeline", headers=h(stu1)).status_code == 200
