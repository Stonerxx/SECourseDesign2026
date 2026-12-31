"""US-15 代取最小信息展示 + NFR-02 数据与凭证加密脱敏。"""
from datetime import datetime, timedelta

import pytest
from app import models
from tests.conftest import checkout, h, intake, login, shelve


def test_pickup_info_minimal_disclosure(client, staff, stu1, stu2, db):
    from sqlalchemy import select
    from app import models
    u2 = db.execute(select(models.SysUser).where(models.SysUser.account == "stu20260002")).scalar_one()
    p = intake(client, staff, "SF20261225090", "13700003333")
    d = shelve(client, staff, p["parcelId"])
    r = client.post(f"/api/v1/parcels/{d['parcelId']}/authorizations",
                    json={"proxyId": u2.user_id, "validHours": 24}, headers=h(stu1))
    a = r.json()["data"]
    info = client.get(f"/api/v1/authorizations/{a['authorizationId']}/pickup-info", headers=h(stu2)).json()["data"]
    assert set(info) == {"authorizationId", "parcelId", "parcelNo", "locationCode",
                         "locationHint", "verifyCode", "validTo", "status"}
    assert info["parcelNo"] == "5090"
    assert info["locationCode"]                          # 找件所需库位
    assert "商品" not in str(info)                        # 无商品名等明细
    assert info["verifyCode"] != d["pickupCode"]          # 核验码脱敏，非完整取件码
    # 数据库只存摘要，无明文动态码
    row = db.execute(select(models.PickupAuthorization)
                     .where(models.PickupAuthorization.authorization_id == a["authorizationId"])).scalar_one()
    assert row.code_digest != a["code"]


@pytest.mark.parametrize("reason", ["expired", "future", "revoked", "used", "picked", "returned"])
def test_proxy_loses_access_when_authorization_or_parcel_invalid(client, staff, stu1, stu2, db, reason):
    pid = intake(client, staff, "US15-01", "13700003333")["parcelId"]
    parcel = shelve(client, staff, pid)
    auth = client.post(f"/api/v1/parcels/{pid}/authorizations", headers=h(stu1),
                       json={"proxyId": "proxy01", "validHours": 1}).json()["data"]
    proxy = login(client, "proxy01", "proxy123")
    url = f"/api/v1/authorizations/{auth['authorizationId']}"
    assert client.get(url, headers=h(proxy)).status_code == 403
    assert client.get(url + "/pickup-info", headers=h(stu2)).status_code == 403
    assert client.get(url + "/pickup-info", headers=h(proxy)).status_code == 200
    if reason == "revoked":
        assert client.post(url + "/revoke", headers=h(stu1)).status_code == 200
    elif reason == "used":
        intake(client, staff, "US15-02", "13700003333")
        for _ in range(2):
            result = checkout(client, proxy, pid, auth["code"], "AUTHORIZATION", key="proxy-check")
            assert result.status_code == 200
            assert result.json()["data"]["remainingCount"] is None and "还剩" not in result.text
    elif reason == "picked":
        assert checkout(client, stu1, pid, parcel["pickupCode"]).status_code == 200
    else:
        row = db.get(models.PickupAuthorization, auth["authorizationId"])
        if reason == "expired":
            row.valid_to = datetime.utcnow() - timedelta(seconds=1)
        elif reason == "future":
            row.valid_from = datetime.utcnow() + timedelta(minutes=1)
        else:
            db.get(models.Parcel, pid).status = "RETURNED"
        db.commit()
    denied = client.get(url + "/pickup-info", headers=h(proxy))
    assert denied.status_code == 403 and denied.json()["code"] == "AUTHORIZATION_INVALID"
    assert denied.json()["data"] is None
    assert all(value not in denied.text for value in [pid, parcel["locationCode"], parcel["waybillNo"]])


def test_phone_masked_and_encrypted_at_rest(client, staff, db):
    from sqlalchemy import select
    from app import models
    intake(client, staff, "SF20261225091", "13700003333")
    r = client.get("/api/v1/parcels?keyword=SF20261225091", headers=h(staff))
    p = r.json()["data"]["items"][0]
    assert p["recipientPhoneMasked"] == "137****3333"     # 中间四位脱敏
    assert "13700003333" not in p["recipientPhoneMasked"]
    row = db.execute(select(models.Parcel).where(models.Parcel.parcel_id == p["parcelId"])).scalar_one()
    assert row.recipient_phone_enc != "13700003333"        # 落库非明文
    from app import security
    u = db.execute(select(models.SysUser).where(models.SysUser.phone_enc == security.enc_phone("13700003333"))).scalar_one()
    assert u.account == "stu20260001"                      # 入库按密文匹配到已注册学生
    assert u.phone_enc != "13700003333"


def test_non_owner_cannot_view_parcel_detail(client, staff, stu1, stu2):
    p = intake(client, staff, "SF20261225092", "13700003333")
    shelve(client, staff, p["parcelId"])
    # 学生只能查看本人包裹（SRS 5.3）：非本人直接拒绝
    r = client.get(f"/api/v1/parcels/{p['parcelId']}", headers=h(stu2))
    assert r.status_code == 403
    assert r.json()["code"] == "OWNERSHIP_MISMATCH"
    # 本人与员工可正常查看
    assert client.get(f"/api/v1/parcels/{p['parcelId']}", headers=h(stu1)).status_code == 200
    assert client.get(f"/api/v1/parcels/{p['parcelId']}", headers=h(staff)).status_code == 200
