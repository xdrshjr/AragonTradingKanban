"""降级成因码表的三方对照（`contracts/report_quality.json` 是唯一真源）。

三边必须同时成立，少一条就会出现"后端说话了、前端不认识"或反之的静默降级：

1. **契约 ↔ 后端**：`DEGRADE_REASON_CODES` 直接由 JSON 读入，
   `set()` 必须与文件逐字相等（多了就是散落的字面量，少了就是没被读进来）。
2. **契约 ↔ 前端**：`web/lib/copy.trust.ts` 的 `CODES` 必须覆盖全部码
   （否则界面上会出现一个既没有标签也没有解释的成因）。
3. **契约 ↔ 实际产出**：`_degrade_reasons()` 在各分支产出的码都必须在契约里
   （否则前端只能显示原始 code —— 可接受但不该是常态）。

读取方式是**文本解析 TS 常量**而不是跑 Node：`api/` 的测试不应该依赖 `web/`
的构建产物，也不该为了一个键集合去起一个 npm 进程。
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from app.services import report_validator as rv

ROOT = Path(__file__).resolve().parents[2]
CONTRACT = ROOT / "contracts" / "report_quality.json"
#: 码表本体（`copy.ts` 只做 `degrade: trustDegrade` 的转发，正文在这里）。
COPY_TRUST_TS = ROOT / "web" / "lib" / "copy.trust.ts"


def _contract() -> dict[str, Any]:
    return json.loads(CONTRACT.read_text(encoding="utf-8"))


def test_contract_file_exists_and_is_versioned() -> None:
    payload = _contract()
    assert payload["version"] == 1
    codes = payload["degradeReasons"]
    assert isinstance(codes, list) and len(codes) == len(set(codes)), "码表不得有重复"


def test_backend_and_contract_agree() -> None:
    """`DEGRADE_REASON_CODES` 是**读进来的**，不是抄进来的。"""
    codes = _contract()["degradeReasons"]
    assert list(rv.DEGRADE_REASON_CODES) == codes, "后端码表与契约漂移"
    assert rv.DEGRADE_REASON_CONTRACT.name == CONTRACT.name


def test_no_plural_singular_typo() -> None:
    """评审 R-05：码表里只有复数 `assembly_errors`（`errors` 分支实际产出的那个）。"""
    codes = set(_contract()["degradeReasons"])
    assert "assembly_errors" in codes
    assert "assembly_error" not in codes


def test_frontend_copy_covers_every_code() -> None:
    """`copy.trust.ts` 的 `CODES` 键集合必须与契约逐字相等（双向）。

    `CODES` 的形状是 `const CODES: Record<DegradeReason, DegradeCodeText> = { code: {…} }`，
    这里只取键名；解析失败会直接红，不会静默通过。
    """
    source = COPY_TRUST_TS.read_text(encoding="utf-8")
    start = source.find("const CODES")
    assert start >= 0, "copy.trust.ts 里找不到 CODES 码表"

    open_brace = source.find("{", start)
    depth = 0
    end = open_brace
    for index in range(open_brace, len(source)):
        char = source[index]
        if char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                end = index
                break
    block = source[open_brace:end]

    # 只认"顶层"条目：两空格缩进、值以 `{`（对象）或引号（字符串）开头。
    keys = set(
        re.findall(r"^  ([a-z_]+):\s*(?:\{|'|\")", block, flags=re.MULTILINE)
    )
    assert keys, f"没在 copy.trust.ts 的 CODES 段里解析出任何键：{block[:200]}"
    expected = set(_contract()["degradeReasons"])
    assert keys == expected, keys ^ expected


def test_every_produced_code_is_declared() -> None:
    """实际产出 ⊆ 契约（判据与 `test_degrade_reasons.py` 的同一组分支，这里只对照码表）。"""
    produced: set[str] = set()
    base = dict(
        provisional=False,
        mock=False,
        errors=[],
        signal_quality_degraded=False,
        guard_degraded=False,
        clamp={"count": 0, "fields": []},
        salvaged=False,
        ratio=1.0,
        missing=[],
        coverage=None,
    )
    for override in (
        {"errors": [f"{rv.ASSEMBLY_PREFIX}boom"]},
        {"errors": ["x: bad"]},
        {"signal_quality_degraded": True},
        {"guard_degraded": True},
        {"clamp": {"count": 1, "fields": ["summary"]}},
        {"salvaged": True},
        {"ratio": 0.5},
        {"ratio": 0.5, "missing": ["valuation"]},
        {"ratio": 0.5, "coverage": {"score": 0.5}},
    ):
        produced |= set(rv._degrade_reasons(**{**base, **override}))

    declared = set(_contract()["degradeReasons"])
    assert produced <= declared, produced - declared
