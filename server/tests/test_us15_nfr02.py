"""US-15 代取最小信息展示 + NFR-02 数据与凭证加密脱敏。"""
from tests.conftest import h, intake, shelve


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
    assert info["parcelNo"] != "SF20261225090"          # 运单号仅末四位（最小披露）
    assert info["locationCode"]                          # 找件所需库位
    assert "商品" not in str(info)                        # 无商品名等明细
    assert info["verifyCode"] != d["pickupCode"]          # 核验码脱敏，非完整取件码
    # 数据库只存摘要，无明文动态码
    row = db.execute(select(models.PickupAuthorization)
                     .where(models.PickupAuthorization.authorization_id == a["authorizationId"])).scalar_one()
    assert row.code_digest != a["code"]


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
