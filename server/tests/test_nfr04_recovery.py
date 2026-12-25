"""NFR-04 故障恢复与出库记录不丢：离线批量补传幂等，不产生重复出库（ADR-0006）。"""
import uuid

from tests.conftest import h, intake, shelve


def test_offline_sync_and_idempotent_replay(client, staff, stu1):
    p = intake(client, staff, "SF20261225100", "13700003333")
    shelve(client, staff, p["parcelId"])
    record = {"parcelId": p["parcelId"], "clientRecordId": "kiosk-rec-001"}
    headers = {**h(staff), "X-Device-Key": "demo-kiosk-key"}
    r = client.post("/api/v1/kiosk/offline-batches", json={"deviceId": "KIOSK-01", "records": [record]},
                    headers=headers)
    assert r.status_code == 200
    res = r.json()["data"]["results"][0]
    assert res["success"] is True
    # 补传重放：幂等跳过，不产生第二条出库记录
    r2 = client.post("/api/v1/kiosk/offline-batches", json={"deviceId": "KIOSK-01", "records": [record]},
                     headers=headers)
    res2 = r2.json()["data"]["results"][0]
    assert res2["success"] is True and "幂等" in res2["message"]
    mine = client.get("/api/v1/my/parcels", headers=h(stu1)).json()["data"]["items"][0]
    assert mine["status"] == "PICKED_UP"
    from sqlalchemy import func, select
    with client.app.state.session_factory() as db:
        from app import models
        count = db.execute(select(func.count()).select_from(models.OutboundRecord)).scalar()
        assert count == 1


def test_offline_sync_requires_device_key(client, staff, stu1):
    p = intake(client, staff, "SF20261225101", "13700003333")
    shelve(client, staff, p["parcelId"])
    r = client.post("/api/v1/kiosk/offline-batches",
                    json={"deviceId": "KIOSK-01",
                          "records": [{"parcelId": p["parcelId"], "clientRecordId": "r1"}]},
                    headers={**h(staff), "X-Device-Key": "wrong-key"})
    assert r.status_code == 403
    assert r.json()["code"] == "DEVICE_UNAUTHORIZED"


def test_offline_batch_partial_failure(client, staff):
    r = client.post("/api/v1/kiosk/offline-batches",
                    json={"deviceId": "KIOSK-01",
                          "records": [{"parcelId": "not-exist", "clientRecordId": uuid.uuid4().hex}]},
                    headers={**h(staff), "X-Device-Key": "demo-kiosk-key"})
    res = r.json()["data"]["results"][0]
    assert res["success"] is False and res["code"] == "PARCEL_NOT_FOUND"   # 逐条返回结果（ADR-0006）
