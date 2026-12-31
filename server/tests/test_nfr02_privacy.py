"""#32：使用虚构数据核对原始数据库、授权响应、导出及访问日志。"""
import logging

from sqlalchemy import text

from app import config
from app.main import SafeAccessLog
from tests.conftest import checkout, h, intake, shelve


def test_auto_account_masking_storage_and_logins(client, staff, manager, db, monkeypatch):
    from app.modules.m1_account import service
    monkeypatch.setattr(service, "DEFAULT_PASSWORD", "only-in-this-test")
    phone = "13987654321"
    p = intake(client, staff, "NFR02-01", phone)
    result = client.post("/api/v1/auth/login", json={"account": phone, "password": "only-in-this-test"})
    assert result.status_code == 200 and phone not in result.text
    user = result.json()["data"]["user"]
    assert user["account"] == user["displayName"] == user["phoneMasked"] == "139****4321"
    users = client.get("/api/v1/users", params={"keyword": phone}, headers=h(manager))
    assert users.json()["data"]["total"] == 1 and phone not in users.text
    row = db.execute(text("SELECT account, display_name, phone_enc, password_hash FROM sys_user "
                          "WHERE user_id=:uid"), {"uid": p["recipientId"]}).one()
    assert phone not in str(row) and "only-in-this-test" not in str(row)
    assert row.account.startswith("v1:") and row.phone_enc.startswith("v1:")
    assert row.account != row.phone_enc
    assert not db.scalar(text("SELECT count(*) FROM system_config WHERE config_key='demo.default_password'"))


def test_code_protected_in_storage_logs_and_export(client, staff, manager, stu1, db):
    phone = "13700003333"
    pid = intake(client, staff, "NFR02-02", phone)["parcelId"]
    code = shelve(client, staff, pid)["pickupCode"]
    parcel = db.execute(text("SELECT pickup_code, recipient_phone_enc FROM parcel")).one()
    params = db.scalar(text("SELECT template_params FROM notification"))
    assert parcel.pickup_code.startswith("v1:") and params.startswith("v1:")
    assert code not in parcel.pickup_code and code not in params and phone not in parcel.recipient_phone_enc
    assert code in client.get("/api/v1/notifications", headers=h(stu1)).text
    search = client.get("/api/v1/parcels", params={"keyword": code}, headers=h(staff))
    assert search.json()["data"]["items"][0]["parcelId"] == pid and code not in search.text
    assert code not in client.get(f"/api/v1/parcels/{pid}", headers=h(staff)).text
    response = client.post("/api/v1/exceptions", headers=h(staff), json={
        "parcelId": pid, "exceptionType": "DAMAGED", "relatedCredential": code,
        "measures": f"联系 {phone}，取件码 {code}"})
    assert response.status_code == 201
    assert code not in db.scalar(text("SELECT related_credential FROM exception_record"))
    exported = client.get("/api/v1/exceptions/export", headers=h(staff))
    assert exported.status_code == 200
    assert checkout(client, stu1, pid, code).status_code == 200
    client.post("/api/v1/auth/login", json={"account": "13911112222", "password": "bad-secret"})
    logs = client.get("/api/v1/audit-logs", headers=h(manager))
    assert logs.status_code == 200
    for value in (logs.text, str(db.execute(text("SELECT detail FROM audit_log")).all()),
                  response.text, exported.text):
        assert all(secret not in value for secret in (code, phone, "bad-secret", "13911112222"))


def test_invalid_input_and_access_log_do_not_echo_secrets(client, staff):
    invalid = client.post("/api/v1/auth/login", json={"account": "13911112222", "password": ["bad-secret"]})
    assert invalid.status_code == 422
    assert "13911112222" not in invalid.text and "bad-secret" not in invalid.text
    record = logging.LogRecord("uvicorn.access", logging.INFO, "", 0, "%s %s %s %s %s",
                               ("local", "GET", "/api/v1/parcels?keyword=A-01-1-1234", "1.1", 200), None)
    SafeAccessLog().filter(record)
    assert "/api/v1/parcels" in record.getMessage() and "1234" not in record.getMessage()


def test_production_requires_https(client, monkeypatch):
    monkeypatch.setattr(config, "PRODUCTION", True)
    body = {"account": "stu20260001", "password": "stu123"}
    denied = client.post("http://testserver/api/v1/auth/login", json=body)
    assert denied.status_code == 403 and denied.json()["code"] == "HTTPS_REQUIRED"
    secure = client.post("https://testserver/api/v1/auth/login", json=body)
    assert secure.status_code == 200
    assert secure.headers["cache-control"] == "no-store"
    assert "max-age=" in secure.headers["strict-transport-security"]


def test_production_seed_skips_demo_accounts(app, db, monkeypatch):
    from scripts.init_db import seed
    from app import models
    from sqlalchemy import select

    monkeypatch.setattr(config, "PRODUCTION", True)
    monkeypatch.setenv("CPSMS_MANAGER_PHONE", "13911112222")
    monkeypatch.setenv("CPSMS_MANAGER_PASSWORD", "only-in-this-test")
    models.Base.metadata.create_all(db.get_bind())
    seed(db)
    assert db.scalars(select(models.SysUser.account)).all() == ["manager01"]


def test_sqlite_migration_preserves_source_and_can_read_new_copy(tmp_path):
    import base64
    import hashlib
    import sqlite3
    from contextlib import closing

    import pytest
    from app import security
    from app.db import Base, make_engine
    from scripts.init_db import seed
    from scripts.migrate_privacy import migrate
    from sqlalchemy.orm import Session

    source, target = tmp_path / "old.db", tmp_path / "new.db"
    engine = make_engine(f"sqlite:///{source}")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        seed(session)
    engine.dispose()
    old_secret = "fixture-only"
    key = hashlib.sha256(old_secret.encode()).digest()
    with closing(sqlite3.connect(source)) as db:
        for uid, account, phone in db.execute("SELECT user_id, account, phone_enc FROM sys_user").fetchall():
            raw = security.dec_phone(phone).encode()
            old_phone = base64.urlsafe_b64encode(bytes(a ^ b for a, b in zip(raw, key))).decode()
            db.execute("UPDATE sys_user SET account=?, phone_enc=? WHERE user_id=?",
                       (security.decrypt_field("account", account), old_phone, uid))
        db.commit()
    snapshot = source.read_bytes()
    migrate(source, target, old_secret)
    assert source.read_bytes() == snapshot
    with closing(sqlite3.connect(target)) as db:
        row = db.execute("SELECT phone_enc FROM sys_user WHERE account=?",
                         (security.encrypt_field("account", "stu20260001"),)).fetchone()
        assert security.dec_phone(row[0]) == "13700003333"
    with pytest.raises(FileExistsError):
        migrate(source, target, old_secret)
    with pytest.raises(ValueError):
        migrate(target, tmp_path / "other.db", old_secret)
