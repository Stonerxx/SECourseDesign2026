"""US-03 大件暂存区位置指引 + US-04 层内找件指引。"""
from tests.conftest import h, intake, shelve


def test_large_parcel_shows_bulky_hint(client, staff, stu1):
    p = intake(client, staff, "YT20261225030", "13700003333", size="LARGE")
    rec = client.get("/api/v1/locations/recommendations?size_type=LARGE", headers=h(staff))
    shelve(client, staff, p["parcelId"], rec.json()["data"][0]["locationId"])
    r = client.get("/api/v1/my/parcels", headers=h(stu1))
    mine = r.json()["data"]["items"][0]
    assert "大件区" in mine["locationHint"]


def test_shelf_parcel_shows_zone_segment_hint(client, staff, stu1):
    p = intake(client, staff, "YT20261225031", "13700003333", size="SMALL")
    d = shelve(client, staff, p["parcelId"])
    r = client.get("/api/v1/my/parcels", headers=h(stu1))
    mine = r.json()["data"]["items"][0]
    assert mine["locationCode"] == d["locationCode"]
    assert "层号段" in mine["locationHint"] or "分区" in mine["locationHint"]
