"""测试夹具：内存 SQLite + 种子（角色/账号/库位/配置/模板），工作进程关闭（确定性）。"""
import os
import secrets
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))  # server/
os.environ["CPSMS_DATA_KEY"] = secrets.token_hex(64)
os.environ["CPSMS_JWT_SECRET"] = secrets.token_hex(48)
os.environ["CPSMS_ENV"] = "test"
os.environ.setdefault("CPSMS_BCRYPT_ROUNDS", "4")   # 测试提速（口令哈希轮数，与安全性无关的纯成本参数）

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app import models, security
from app.db import make_engine
from app.main import create_app


def seed_roles(db):
    for code, name in [("student", "学生"), ("proxy", "代取人"), ("staff", "员工"), ("manager", "站长")]:
        if not db.execute(select(models.SysRole).where(models.SysRole.role_code == code)).scalar_one_or_none():
            db.add(models.SysRole(role_code=code, role_name=name))
    db.commit()


def add_user(db, account, name, phone, pwd, role_code):
    u = models.SysUser(account=account, display_name=name, phone_enc=security.enc_phone(phone),
                       password_hash=security.hash_password(pwd))
    db.add(u)
    db.flush()
    r = db.execute(select(models.SysRole).where(models.SysRole.role_code == role_code)).scalar_one()
    db.add(models.SysUserRole(user_id=u.user_id, role_id=r.role_id))
    db.commit()
    return u


def seed_locations(db):
    if db.execute(select(models.Location)).scalars().first():
        return
    for zone in ("A", "B"):
        for s in range(1, 3):
            for layer in range(1, 3):
                db.add(models.Location(location_code=f"{zone}-{s:02d}-{layer}", zone=zone, shelf=f"{s:02d}",
                                       layer=str(layer), segment=f"{layer}层号段", location_type="SHELF",
                                       capacity=20))
    db.add(models.Location(location_code="大件区-01", zone="大件区", shelf="-", layer="-",
                           segment=None, location_type="BULKY", capacity=10))
    db.add(models.Location(location_code="滞留区-01", zone="滞留区", shelf="-", layer="-",
                           segment=None, location_type="HOLD", capacity=30))
    db.commit()


def seed_configs(db):
    from app.config import DEFAULT_CONFIGS
    for key, value in DEFAULT_CONFIGS.items():
        if not db.execute(select(models.SystemConfig).where(models.SystemConfig.config_key == key)).scalar_one_or_none():
            db.add(models.SystemConfig(config_key=key, config_value=value,
                                       value_type="integer" if value.isdigit() else "string",
                                       description="系统默认"))
    db.commit()


@pytest.fixture()
def app():
    engine = make_engine("sqlite:///:memory:")
    return create_app(engine, enable_worker=False)


@pytest.fixture()
def db(app):
    with app.state.session_factory() as s:
        yield s


@pytest.fixture()
def client(app, db):
    with TestClient(app, base_url="https://testserver") as c:
        seed_roles(db)
        seed_locations(db)
        seed_configs(db)
        add_user(db, "stu20260001", "张同学", "13700003333", "stu123", "student")
        add_user(db, "stu20260002", "刘同学", "13600004444", "stu123", "student")
        add_user(db, "staff01", "王师傅", "13800001111", "staff123", "staff")
        add_user(db, "manager01", "李站长", "13900002222", "manager123", "manager")
        add_user(db, "proxy01", "王代取", "13500005555", "proxy123", "proxy")
        yield c


def login(client, account, password):
    r = client.post("/api/v1/auth/login", json={"account": account, "password": password})
    assert r.status_code == 200, r.text
    return r.json()["data"]["token"]


def h(token):
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture()
def stu1(client):
    return login(client, "stu20260001", "stu123")


@pytest.fixture()
def stu2(client):
    return login(client, "stu20260002", "stu123")


@pytest.fixture()
def staff(client):
    return login(client, "staff01", "staff123")


@pytest.fixture()
def manager(client):
    return login(client, "manager01", "manager123")


def intake(client, staff_token, waybill, phone, size="SMALL", company="顺丰", courier_code=None):
    body = {"waybillNo": waybill, "company": company,
            "recipientPhone": phone, "sizeType": size}
    if courier_code is not None:
        body["courierCode"] = courier_code
    r = client.post("/api/v1/parcels", json=body, headers=h(staff_token))
    assert r.status_code == 201, r.text
    return r.json()["data"]


def shelve(client, staff_token, parcel_id, location_id=None):
    if location_id is None:
        r = client.get("/api/v1/locations/recommendations?sizeType=SMALL", headers=h(staff_token))
        location_id = r.json()["data"][0]["locationId"]
    r = client.post(f"/api/v1/parcels/{parcel_id}/shelve", json={"locationId": location_id}, headers=h(staff_token))
    assert r.status_code == 200, r.text
    return r.json()["data"]


def checkout(client, token, parcel_id, credential, credential_type="PERSONAL", key=None):
    import uuid
    r = client.post("/api/v1/outbound/checkout",
                    json={"parcelId": parcel_id, "credentialType": credential_type, "credential": credential},
                    headers={**h(token), "Idempotency-Key": key or uuid.uuid4().hex})
    return r
