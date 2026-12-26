"""审计只追加（ADR-0007）+ 配置变更留痕（NFR-MNT-01）。"""
from tests.conftest import h, intake, shelve


def test_audit_records_key_operations(client, staff, stu1, manager):
    p = intake(client, staff, "SF20261225140", "13700003333")
    d = shelve(client, staff, p["parcelId"])
    import uuid
    client.post("/api/v1/outbound/checkout",
                json={"parcelId": p["parcelId"], "credentialType": "PERSONAL", "credential": d["pickupCode"]},
                headers={**h(stu1), "Idempotency-Key": uuid.uuid4().hex})
    r = client.get("/api/v1/audit-logs?size=100", headers=h(manager))
    actions = {a["action"] for a in r.json()["data"]["items"]}
    assert {"登录", "入库", "上架", "核销"} <= actions


def test_config_change_keeps_version(client, manager):
    r = client.put("/api/v1/config/storage.period_hours",
                   json={"configValue": "96", "valueType": "integer"}, headers=h(manager))
    assert r.json()["data"]["version"] >= 2
    r2 = client.get("/api/v1/config", headers=h(manager))
    row = next(c for c in r2.json()["data"] if c["configKey"] == "storage.period_hours")
    assert row["configValue"] == "96"
    # 变更留痕
    r3 = client.get("/api/v1/audit-logs?action=配置变更", headers=h(manager))
    assert r3.json()["data"]["total"] >= 1
