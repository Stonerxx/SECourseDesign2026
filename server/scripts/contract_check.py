"""契约一致性检查（ADR-0002 / 评审要求）：实现 app.openapi() 与 docs/api/openapi.yaml 逐操作比对。

检查范围：
- path / method；
- query / header 参数名与是否必填（路径参数名按 {p} 归一化）；
- JSON requestBody 的字段名与必填字段。
- 成功响应状态码（2xx）。

响应体由接口测试按业务字段断言。契约中标记 x-status: planned 的操作为迭代二/三规划范围，
不要求已实现。用法：python scripts/contract_check.py（CI 中在 server/ 目录执行）。
"""
import re
import sys
from pathlib import Path

import yaml

METHODS = ("get", "post", "put", "patch", "delete")
CONTRACT = Path(__file__).resolve().parent.parent.parent / "docs" / "api" / "openapi.yaml"


def normalize(path: str) -> str:
    """路径参数名归一化：/parcels/{parcel_id} → /parcels/{p}；并去掉实现侧 /api/v1 前缀。"""
    path = path.removeprefix("/api/v1")
    return re.sub(r"\{[^}]+\}", "{p}", path)


def resolve(obj, doc):
    """解析本地 JSON Reference（#/components/...）。"""
    while isinstance(obj, dict) and "$ref" in obj:
        target = doc
        for part in obj["$ref"].lstrip("#/").split("/"):
            target = target[part]
        obj = target
    return obj


def operation_map(spec, skip_planned=False):
    ops = {}
    for path, item in spec["paths"].items():
        for method, op in item.items():
            if method not in METHODS or not isinstance(op, dict):
                continue
            if skip_planned and op.get("x-status") == "planned":
                continue
            ops[(method.upper(), normalize(path))] = op
    return ops


def parameters(op, doc):
    """返回非路径参数的 (位置, 名称) -> 是否必填。"""
    result = {}
    for raw in op.get("parameters", []):
        p = resolve(raw, doc)
        if p.get("in") == "path":
            continue
        result[(p.get("in"), p.get("name"))] = bool(p.get("required", False))
    return result


def request_schema(op, doc):
    raw = op.get("requestBody", {}).get("content", {}).get("application/json", {}).get("schema")
    if raw is None:
        return None
    return resolve(raw, doc)


def request_fields(schema):
    if not schema:
        return set(), set()
    return set(schema.get("properties", {})), set(schema.get("required", []))


def success_codes(op):
    return sorted(code for code in op.get("responses", {}) if code.startswith("2"))


def app_spec():
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    from app.main import create_app
    return create_app().openapi()


def main() -> int:
    contract_spec = yaml.safe_load(CONTRACT.read_text(encoding="utf-8"))
    implementation_spec = app_spec()
    contract = operation_map(contract_spec, skip_planned=True)
    implementation = operation_map(implementation_spec)

    missing = sorted(f"{m} {p}" for m, p in (contract.keys() - implementation.keys()))
    extra = sorted(f"{m} {p}" for m, p in (implementation.keys() - contract.keys()))
    issues = []
    for method, path in sorted(contract.keys() & implementation.keys()):
        cop, aop = contract[(method, path)], implementation[(method, path)]
        cp, ap = parameters(cop, contract_spec), parameters(aop, implementation_spec)
        if cp != ap:
            issues.append(f"{method} {path}: query/header 参数不一致（契约 {cp}，实现 {ap}）")
        if success_codes(cop) != success_codes(aop):
            issues.append(
                f"{method} {path}: 成功响应状态码不一致（契约 {success_codes(cop)}，"
                f"实现 {success_codes(aop)}）"
            )
        cs, as_ = request_schema(cop, contract_spec), request_schema(aop, implementation_spec)
        if (cs is None) != (as_ is None):
            issues.append(f"{method} {path}: 是否有 JSON 请求体不一致")
        elif cs is not None:
            cprops, creq = request_fields(cs)
            aprops, areq = request_fields(as_)
            if cprops != aprops or creq != areq:
                issues.append(
                    f"{method} {path}: 请求体字段不一致（契约 {sorted(cprops)} / 必填 {sorted(creq)}；"
                    f"实现 {sorted(aprops)} / 必填 {sorted(areq)}）"
                )

    print(f"契约操作（已实现范围）: {len(contract)}，实现操作: {len(implementation)}")
    if not missing and not extra and not issues:
        print("契约一致性检查通过 [OK]（path/method + query/header 参数 + JSON 请求体字段 + 成功状态码）")
        return 0
    for line in missing:
        print(f"  [缺失实现] {line}")
    for line in extra:
        print(f"  [契约未定义] {line}")
    for line in issues:
        print(f"  [参数/请求体不一致] {line}")
    print("契约一致性检查失败 [X]（实现与契约不一致：修实现、改契约或将该操作标记 x-status: planned）")
    return 1


if __name__ == "__main__":
    sys.exit(main())
