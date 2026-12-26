"""M1 认证与权限（ADR-0004：JWT、锁定、停用失效、角色隔离）。"""
from tests.conftest import h, login


def test_login_ok_and_me(client, stu1):
    r = client.get("/api/v1/auth/me", headers=h(stu1))
    assert r.status_code == 200
    assert r.json()["data"]["account"] == "stu20260001"
    assert "student" in r.json()["data"]["roles"]


def test_login_wrong_password(client):
    r = client.post("/api/v1/auth/login", json={"account": "stu20260001", "password": "bad"})
    assert r.status_code == 401
    assert r.json()["code"] == "LOGIN_FAILED"


def test_lock_after_5_failures(client):
    for _ in range(5):
        client.post("/api/v1/auth/login", json={"account": "stu20260002", "password": "bad"})
    r = client.post("/api/v1/auth/login", json={"account": "stu20260002", "password": "stu123"})
    assert r.status_code == 423
    assert r.json()["code"] == "ACCOUNT_LOCKED"


def test_disabled_user_immediately_invalid(client, stu1, manager, db):
    from sqlalchemy import select
    from app import models
    u = db.execute(select(models.SysUser).where(models.SysUser.account == "stu20260001")).scalar_one()
    u.status = "DISABLED"
    db.commit()
    r = client.get("/api/v1/auth/me", headers=h(stu1))
    assert r.status_code == 401


def test_role_isolation_student_cannot_register_parcel(client, stu1):
    r = client.post("/api/v1/parcels", json={"waybillNo": "X1", "recipientPhone": "13700003333",
                                             "sizeType": "SMALL"}, headers=h(stu1))
    assert r.status_code == 403


def test_unauthorized_no_token(client):
    assert client.get("/api/v1/auth/me").status_code == 401


def test_logout_invalidates_token(client, stu1):
    r = client.post("/api/v1/auth/logout", headers=h(stu1))
    assert r.status_code == 200
    r2 = client.get("/api/v1/auth/me", headers=h(stu1))
    assert r2.status_code == 401     # 注销后旧令牌立即失效，不再可用
