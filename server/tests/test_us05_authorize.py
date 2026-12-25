"""US-05 线上发起代取授权（限时动态码）。"""
from tests.conftest import h, intake, shelve


def _shelved(client, staff, waybill):
    p = intake(client, staff, waybill, "13700003333")
    return shelve(client, staff, p["parcelId"])


def test_authorize_returns_code_once(client, staff, stu1):
    d = _shelved(client, staff, "SF20261225070")
    r = client.post(f"/api/v1/parcels/{d['parcelId']}/authorizations",
                    json={"proxyId": None, "validHours": 24}, headers=h(stu1))
    assert r.status_code == 201
    data = r.json()["data"]
    assert data["code"] and len(data["code"]) == 6
    assert data["status"] == "VALID"
    # 再次读取授权详情不返回明文码（只存摘要）
    r2 = client.get(f"/api/v1/authorizations/{data['authorizationId']}", headers=h(stu1))
    assert r2.json()["data"].get("code") is None


def test_only_one_valid_authorization_per_parcel(client, staff, stu1):
    d = _shelved(client, staff, "SF20261225071")
    client.post(f"/api/v1/parcels/{d['parcelId']}/authorizations", json={"validHours": 24}, headers=h(stu1))
    r = client.post(f"/api/v1/parcels/{d['parcelId']}/authorizations", json={"validHours": 24}, headers=h(stu1))
    assert r.status_code == 409
    assert r.json()["code"] == "AUTHORIZATION_EXISTS"


def test_cannot_authorize_others_parcel(client, staff, stu1, stu2):
    d = _shelved(client, staff, "SF20261225072")
    r = client.post(f"/api/v1/parcels/{d['parcelId']}/authorizations", json={"validHours": 24}, headers=h(stu2))
    assert r.status_code == 403


def test_authorization_detail_cross_user_forbidden(client, staff, stu1, stu2):
    d = _shelved(client, staff, "SF20261225074")
    a = client.post(f"/api/v1/parcels/{d['parcelId']}/authorizations",
                    json={"proxyId": None, "validHours": 24}, headers=h(stu1)).json()["data"]
    # 非授权人/非代取人/非员工不可查看授权详情
    r = client.get(f"/api/v1/authorizations/{a['authorizationId']}", headers=h(stu2))
    assert r.status_code == 403
    assert r.json()["code"] == "OWNERSHIP_MISMATCH"
    assert client.get(f"/api/v1/authorizations/{a['authorizationId']}", headers=h(stu1)).status_code == 200
    assert client.get(f"/api/v1/authorizations/{a['authorizationId']}", headers=h(staff)).status_code == 200


def test_expired_authorization_rejected(client, staff, stu1, stu2, db):
    from datetime import datetime, timedelta
    from sqlalchemy import select
    from app import models
    d = _shelved(client, staff, "SF20261225073")
    r = client.post(f"/api/v1/parcels/{d['parcelId']}/authorizations",
                    json={"proxyId": None, "validHours": 24}, headers=h(stu1))
    auth_id = r.json()["data"]["authorizationId"]
    a = db.execute(select(models.PickupAuthorization)
                   .where(models.PickupAuthorization.authorization_id == auth_id)).scalar_one()
    a.valid_to = datetime.utcnow() - timedelta(minutes=1)
    db.commit()
    r2 = client.get(f"/api/v1/authorizations/{auth_id}/pickup-info", headers=h(stu2))
    assert r2.status_code == 403        # 过期后不显示任何包裹信息（US-15）
