"""US-06 代取授权可撤销 + US-14 代取人凭授权码出库核销 + NFR-03 授权码防重放。"""
from tests.conftest import checkout, h, intake, shelve


def _issue(client, staff, stu1, waybill, proxy_id=None):
    p = intake(client, staff, waybill, "13700003333")
    d = shelve(client, staff, p["parcelId"])
    r = client.post(f"/api/v1/parcels/{d['parcelId']}/authorizations",
                    json={"proxyId": proxy_id, "validHours": 24}, headers=h(stu1))
    return d, r.json()["data"]


def test_revoke_then_use_rejected(client, staff, stu1, stu2):
    d, a = _issue(client, staff, stu1, "SF20261225080")
    r = client.post(f"/api/v1/authorizations/{a['authorizationId']}/revoke", headers=h(stu1))
    assert r.status_code == 200 and r.json()["data"]["status"] == "REVOKED"
    r2 = checkout(client, stu2, d["parcelId"], a["code"], credential_type="AUTHORIZATION")
    assert r2.status_code == 403
    assert r2.json()["code"] == "AUTHORIZATION_INVALID"    # 授权已撤销
    notes = client.get("/api/v1/notifications", headers=h(stu1)).json()["data"]["items"]
    assert not any(n["templateCode"] == "picked_by_proxy" for n in notes)
    # 撤销后可重新发起
    r3 = client.post(f"/api/v1/parcels/{d['parcelId']}/authorizations", json={"validHours": 24}, headers=h(stu1))
    assert r3.status_code == 201


def test_proxy_checkout_success_and_notify_owner(client, staff, stu1, stu2, db):
    from sqlalchemy import select
    from app import models
    template = db.execute(select(models.NotificationTemplate)
                          .where(models.NotificationTemplate.template_code == "picked_by_proxy")).scalar_one_or_none()
    if template is None:
        db.add(models.NotificationTemplate(template_code="picked_by_proxy", channel="inapp",
                                           title="代取完成", content="您的包裹已由 {{proxy}} 代取，时间 {{time}}"))
        db.commit()
    d, a = _issue(client, staff, stu1, "SF20261225081", proxy_id=None)
    r = checkout(client, stu2, d["parcelId"], a["code"], credential_type="AUTHORIZATION")
    assert r.status_code == 200
    assert r.json()["data"]["status"] == "PICKED_UP"
    notes = client.get("/api/v1/notifications", headers=h(stu1)).json()["data"]["items"]
    note = next(n for n in notes if n["templateCode"] == "picked_by_proxy")   # US-07 代取完成通知收件人
    assert note["params"]["proxy"] == "刘同学"
    assert note["templateTitle"] == "代取完成"
    assert "刘同学" in note["content"] and "{{" not in note["content"]


def test_code_reuse_rejected(client, staff, stu1, stu2):
    d, a = _issue(client, staff, stu1, "SF20261225082", proxy_id=None)
    r1 = checkout(client, stu2, d["parcelId"], a["code"], credential_type="AUTHORIZATION")
    assert r1.status_code == 200
    r2 = checkout(client, stu2, d["parcelId"], a["code"], credential_type="AUTHORIZATION")
    assert r2.status_code == 403
    assert r2.json()["code"] == "AUTHORIZATION_INVALID"    # 码已使用（NFR-03 验收标准 1）


def test_code_wrong_parcel_rejected(client, staff, stu1, stu2):
    d1, a1 = _issue(client, staff, stu1, "SF20261225083")
    d2, _ = _issue(client, staff, stu1, "SF20261225084")
    r = checkout(client, stu2, d2["parcelId"], a1["code"], credential_type="AUTHORIZATION")
    assert r.status_code == 403
    assert r.json()["code"] == "AUTHORIZATION_MISMATCH"    # 码与包裹不匹配（US-14 验收标准 2）


def test_code_bound_to_proxy(client, staff, stu1, stu2, db):
    from sqlalchemy import select
    from app import models
    u2 = db.execute(select(models.SysUser).where(models.SysUser.account == "stu20260002")).scalar_one()
    d, a = _issue(client, staff, stu1, "SF20261225085", proxy_id=u2.user_id)
    # 授权绑定代取人 stu2：第三人（stu1 自己冒用）不可用
    r = checkout(client, stu1, d["parcelId"], a["code"], credential_type="AUTHORIZATION")
    assert r.status_code == 403


def test_staff_checkout_notifies_authorized_proxy_name(client, staff, stu1, stu2, db):
    from sqlalchemy import select
    from app import models
    u2 = db.execute(select(models.SysUser).where(models.SysUser.account == "stu20260002")).scalar_one()
    d, a = _issue(client, staff, stu1, "SF20261225086", proxy_id=u2.user_id)
    r = checkout(client, staff, d["parcelId"], a["code"], credential_type="AUTHORIZATION")
    assert r.status_code == 200
    notes = client.get("/api/v1/notifications", headers=h(stu1)).json()["data"]["items"]
    note = next(n for n in notes if n["templateCode"] == "picked_by_proxy")
    assert note["params"]["proxy"] == "刘同学"
