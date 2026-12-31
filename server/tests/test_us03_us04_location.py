"""US-03 大件暂存区位置指引 + US-04 层内找件指引。"""
import pytest
from sqlalchemy import select

from app.models import Location
from tests.conftest import h, intake, shelve


def test_large_parcel_shows_bulky_hint(client, staff, stu1):
    p = intake(client, staff, "YT20261225030", "13700003333", size="LARGE")
    rec = client.get("/api/v1/locations/recommendations?sizeType=LARGE", headers=h(staff))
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


@pytest.mark.parametrize("segment", [None, "", "   "])
def test_unmarked_layer_gives_sort_order_without_inventing_segment(client, staff, stu1, db, segment):
    loc = db.scalar(select(Location).where(Location.location_code == "A-01-1"))
    loc.segment = segment
    db.commit()
    parcel = intake(client, staff, "US04-01", "13700003333")
    assert parcel["locationHint"] is None
    item = shelve(client, staff, parcel["parcelId"], loc.location_id)
    hint = item["locationHint"]
    assert "A区-01架-1层" in hint and "按四位号段排序" in hint and "分区" not in hint
    note = client.get("/api/v1/notifications", headers=h(stu1)).json()["data"]["items"][0]
    assert note["params"]["location"] == hint


def test_lookup_and_student_view_follow_current_physical_label_after_move(client, staff, stu1, db):
    src = db.scalar(select(Location).where(Location.location_code == "A-01-1"))
    dst = db.scalar(select(Location).where(Location.location_code == "B-02-2"))
    src.segment, dst.segment = "  左侧分区  ", None
    db.commit()
    pid = intake(client, staff, "US04-02", "13700003333")["parcelId"]
    item = shelve(client, staff, pid, src.location_id)
    assert item["locationHint"].endswith("分区标识：左侧分区")
    moved = client.post(f"/api/v1/parcels/{pid}/move", headers=h(staff), json={"locationId": dst.location_id})
    assert moved.status_code == 200
    mine = client.get("/api/v1/my/parcels", headers=h(stu1)).json()["data"]["items"][0]
    lookup = client.get("/api/v1/parcels/lookup?waybillNo=US04-02", headers=h(stu1)).json()["data"]
    assert mine["locationHint"] == lookup["locationHint"]
    assert "B区-02架-2层" in mine["locationHint"] and "左侧" not in mine["locationHint"]
    assert "按四位号段排序" in mine["locationHint"]


def test_hold_area_never_shows_shelf_or_sort_order(client, staff, stu1, db):
    hold = db.scalar(select(Location).where(Location.location_type == "HOLD"))
    pid = intake(client, staff, "US04-03", "13700003333")["parcelId"]
    shelve(client, staff, pid)
    moved = client.post(f"/api/v1/parcels/{pid}/move", headers=h(staff), json={"locationId": hold.location_id})
    assert moved.status_code == 200
    mine = client.get("/api/v1/my/parcels", headers=h(stu1)).json()["data"]["items"][0]
    assert mine["locationHint"] == hold.location_code
