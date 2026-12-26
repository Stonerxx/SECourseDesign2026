"""US-09 多件出库剩余件数提示 + 幂等（NFR-AVL-03：同一幂等键只产生一条出库记录）。"""
from tests.conftest import checkout, h, intake, shelve


def _three_shelved(client, staff):
    out = []
    for i, phone in [(1, "13700003333"), (2, "13700003333"), (3, "13600004444")]:
        p = intake(client, staff, f"SF2026122505{i}", phone)
        out.append(shelve(client, staff, p["parcelId"]))
    return out


def test_remaining_count_after_each_checkout(client, staff, stu1):
    parcels = _three_shelved(client, staff)
    mine = [p for p in parcels if p["recipientPhoneMasked"].startswith("137")]
    assert len(mine) == 2
    r1 = checkout(client, stu1, mine[0]["parcelId"], mine[0]["pickupCode"])
    assert r1.json()["data"]["remainingCount"] == 1
    assert "还剩 1 件" in r1.json()["data"]["message"]
    r2 = checkout(client, stu1, mine[1]["parcelId"], mine[1]["pickupCode"])
    assert r2.json()["data"]["remainingCount"] == 0
    assert r2.json()["data"]["message"] == "全部出库完成"
    rem = client.get("/api/v1/my/remaining-count", headers=h(stu1))
    assert rem.json()["data"]["remainingCount"] == 0


def test_same_idempotency_key_returns_first_result(client, staff, stu1, db):
    p = intake(client, staff, "SF20261225059", "13700003333")
    d = shelve(client, staff, p["parcelId"])
    key = "idem-0001"
    r1 = checkout(client, stu1, d["parcelId"], d["pickupCode"], key=key)
    assert r1.status_code == 200
    assert "Idempotent-Replayed" not in r1.headers
    r2 = checkout(client, stu1, d["parcelId"], d["pickupCode"], key=key)
    assert r2.status_code == 200
    assert r2.headers.get("Idempotent-Replayed") == "true"
    assert r2.json()["data"]["outboundId"] == r1.json()["data"]["outboundId"]
    # 只有一条出库记录（唯一约束兜底）
    from sqlalchemy import func, select
    from app import models
    count = db.execute(select(func.count()).select_from(models.OutboundRecord)).scalar()
    assert count == 1


def test_idempotency_key_bound_to_request(client, staff, stu1, db):
    p1 = intake(client, staff, "SF20261225060", "13700003333")
    d1 = shelve(client, staff, p1["parcelId"])
    p2 = intake(client, staff, "SF20261225061", "13700003333")
    d2 = shelve(client, staff, p2["parcelId"])
    key = "idem-bound-0001"
    r1 = checkout(client, stu1, d1["parcelId"], d1["pickupCode"], key=key)
    assert r1.status_code == 200
    r2 = checkout(client, stu1, d2["parcelId"], d2["pickupCode"], key=key)
    assert r2.status_code == 409 and r2.json()["code"] == "IDEMPOTENCY_CONFLICT"
    r3 = checkout(client, stu1, d1["parcelId"], "WRONG-CODE", key=key)
    assert r3.status_code == 403 and r3.json()["code"] == "CREDENTIAL_MISMATCH"
    r4 = checkout(client, stu1, d1["parcelId"], d1["pickupCode"], key=key)
    assert r4.status_code == 200 and r4.headers.get("Idempotent-Replayed") == "true"
