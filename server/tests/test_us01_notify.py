"""US-01 到件即时通知（发件箱：上架后生成通知记录，工作进程回写送达状态；未上架不通知）。"""
from tests.conftest import h, intake, shelve


def test_shelve_creates_notification_then_dispatched(client, staff, stu1):
    p = intake(client, staff, "SF20261225010", "13700003333")
    # 未上架 → 无通知（BR-03）
    r = client.get("/api/v1/notifications", headers=h(stu1))
    assert not any(n["templateCode"] == "parcel_shelved" for n in r.json()["data"]["items"])
    shelve(client, staff, p["parcelId"])
    # 上架 → 发件箱有记录（待发送）
    r = client.get("/api/v1/notifications", headers=h(stu1))
    notes = [n for n in r.json()["data"]["items"] if n["templateCode"] == "parcel_shelved"]
    assert len(notes) == 1
    assert notes[0]["status"] == "PENDING"
    # 工作进程扫描发送 → 送达（ADR-0005）
    from app.modules.m3_notify.service import dispatch_pending
    with client.app.state.session_factory() as db:
        dispatch_pending(db)
    r = client.get("/api/v1/notifications", headers=h(stu1))
    notes = [n for n in r.json()["data"]["items"] if n["templateCode"] == "parcel_shelved"]
    assert notes[0]["status"] == "DELIVERED"


def test_dispatch_marks_undelivered_after_retries(client, staff, stu1):
    p = intake(client, staff, "SF20261225011", "13700003333")
    shelve(client, staff, p["parcelId"])
    from app.modules.m3_notify import service as m3

    def boom(n):
        raise RuntimeError("channel down: 13700003333 A-01-1-1234")
    m3.ADAPTERS["inapp"].send = boom
    try:
        with client.app.state.session_factory() as db:
            for _ in range(3):
                m3.dispatch_pending(db)
        r = client.get("/api/v1/notifications", headers=h(stu1))
        notes = [n for n in r.json()["data"]["items"] if n["templateCode"] == "parcel_shelved"]
        assert notes[0]["status"] == "UNDELIVERED"
        assert notes[0]["failReason"] == "通知渠道发送失败（RuntimeError）"
        # 员工手动重试（渠道恢复）→ 送达
        m3.ADAPTERS["inapp"].send = lambda n: "DELIVERED"
        staff_r = client.post(f"/api/v1/notifications/{notes[0]['notificationId']}/retry", headers=h(staff))
        assert staff_r.status_code == 200
        assert staff_r.json()["data"]["status"] == "DELIVERED"
        assert staff_r.json()["data"]["params"] == {} and not staff_r.json()["data"]["content"]
    finally:
        m3.ADAPTERS["inapp"].send = m3.InAppAdapter().send
