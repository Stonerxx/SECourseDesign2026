"""旧版 SQLite -> 新文件。只读打开原库，在内存中转换，禁止覆盖任何已有文件。"""
import argparse
import base64
import hashlib
import os
import sqlite3
import sys
from contextlib import closing
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app import security  # noqa: E402


def migrate(source: Path, target: Path, old_secret: str):
    # 兼容旧版 enc_phone，仅供使用原配置密钥迁移已知格式的本地数据。
    key = hashlib.sha256(old_secret.encode()).digest()

    def phone(value):
        raw = base64.urlsafe_b64decode(value)
        number = bytes(c ^ key[i % len(key)] for i, c in enumerate(raw)).decode()
        if len(number) != 11 or not number.isdigit():
            raise ValueError("原密钥或旧手机号格式不正确")
        return security.enc_phone(number)

    with closing(sqlite3.connect(":memory:")) as db:
        with closing(sqlite3.connect(source.resolve().as_uri() + "?mode=ro", uri=True)) as old:
            old.backup(db)
        if db.execute("SELECT 1 FROM sys_user WHERE phone_enc LIKE 'v1:%'").fetchone():
            raise ValueError("数据库已经迁移")
        db.create_function("protect", 2, lambda field, x: security.encrypt_field(field, x) if x is not None else None)
        db.create_function("mask", 1, lambda x: security.redact_text(x) if x else x)
        db.create_function("phone", 1, phone)
        db.executescript("""
            PRAGMA secure_delete=ON;
            UPDATE sys_user SET account=protect('account', account), display_name=mask(display_name),
                phone_enc=phone(phone_enc), token_version=token_version+1;
            UPDATE parcel SET recipient_phone_enc=phone(recipient_phone_enc),
                pickup_code=protect('pickup_code', pickup_code), return_reason=mask(return_reason);
            UPDATE notification SET template_params=protect('template_params', template_params),
                fail_reason=CASE WHEN fail_reason IS NOT NULL THEN '历史发送失败' END;
            UPDATE exception_record SET related_credential=protect('related_credential', related_credential),
                measures=mask(measures), result=mask(result);
            UPDATE appeal_ticket SET description=mask(description), conclusion=mask(conclusion);
            UPDATE location_change SET reason=mask(reason);
            UPDATE audit_log SET detail=CASE WHEN action IN ('上架','配置变更','登录','账号变更')
                AND detail IS NOT NULL THEN '历史详情已脱敏' ELSE mask(detail) END;
            DELETE FROM system_config WHERE config_key='demo.default_password';
            UPDATE pickup_authorization SET status='REVOKED', revoked_at=CURRENT_TIMESTAMP WHERE status='VALID';
            VACUUM;
        """)
        if db.execute("PRAGMA integrity_check").fetchone() != ("ok",):
            raise ValueError("迁移后完整性检查失败")
        with target.open("xb") as out:
            out.write(db.serialize())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("target", type=Path)
    args = parser.parse_args()
    migrate(args.source, args.target, os.environ["CPSMS_LEGACY_JWT_SECRET"])
    print("已生成迁移副本。旧库未变，新库需重新登录并重新授权。")
