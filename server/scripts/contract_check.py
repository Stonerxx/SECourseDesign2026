"""契约一致性检查（ADR-0002 / 评审要求）：实现 app.openapi() 与 docs/api/openapi.yaml 逐操作比对。

- 契约中标记 x-status: planned 的操作为迭代二/三规划范围，不要求已实现；
- 路径参数命名归一化（{parcel_id} 与 {parcelId} 视为一致）；
- 用法：python scripts/contract_check.py（CI 中在 server/ 目录执行）。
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


def contract_ops() -> set[tuple[str, str]]:
    spec = yaml.safe_load(CONTRACT.read_text(encoding="utf-8"))
    ops = set()
    for path, item in spec["paths"].items():
        for method, op in item.items():
            if method not in METHODS:
                continue
            if isinstance(op, dict) and op.get("x-status") == "planned":
                continue
            ops.add((method.upper(), normalize(path)))
    return ops


def app_ops() -> set[tuple[str, str]]:
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    from app.main import create_app
    app = create_app()
    spec = app.openapi()
    ops = set()
    for path, item in spec["paths"].items():
        for method in item:
            if method in METHODS:
                ops.add((method.upper(), normalize(path)))
    return ops


def main() -> int:
    c, a = contract_ops(), app_ops()
    missing = sorted(f"{m} {p}" for m, p in (c - a))     # 契约有、实现无
    extra = sorted(f"{m} {p}" for m, p in (a - c))       # 实现有、契约无
    print(f"契约操作（已实现范围）: {len(c)}，实现操作: {len(a)}")
    if not missing and not extra:
        print("契约一致性检查通过 [OK]")
        return 0
    for line in missing:
        print(f"  [缺失实现] {line}")
    for line in extra:
        print(f"  [契约未定义] {line}")
    print("契约一致性检查失败 [X]（实现与契约不一致：修实现、改契约或将该操作标记 x-status: planned）")
    return 1


if __name__ == "__main__":
    sys.exit(main())
