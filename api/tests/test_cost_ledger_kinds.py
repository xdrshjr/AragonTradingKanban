"""账本 `kind` 全集守卫（spec G-R1-12 / P2-11）。

`models/cost.py::LEDGER_KINDS` 不参与任何运行时校验（列是普通字符串、没有 CHECK），但它自称
"账本 kind 全集"。本项目已经**两次**踩到同款漂移：`workflow_assist`、`workflow_trial` 都是
先写进账本、很久之后才补进元组。人工维护的清单迟早会漂，
所以这里用 AST 扫 `cost_service.record(kind=…)` 的**全部**调用点，断言每个字面量都在元组里。

反方向也要守：元组里列了却没人写的 kind 说明它是一个不存在的账目（同样会让成本面板出现
空白分类），所以两条方向一起断言。
"""

from __future__ import annotations

import ast
import json
from pathlib import Path

from app.models import LEDGER_KINDS

APP = Path(__file__).resolve().parents[1] / "app"


def _module_constants(tree: ast.Module) -> dict[str, str]:
    """模块级的 `NAME = "literal"` 常量（调用点常用它们而不是裸字面量）。"""
    found: dict[str, str] = {}
    for node in tree.body:
        if not isinstance(node, ast.Assign) or len(node.targets) != 1:
            continue
        target = node.targets[0]
        if (
            isinstance(target, ast.Name)
            and isinstance(node.value, ast.Constant)
            and isinstance(node.value.value, str)
        ):
            found[target.id] = node.value.value
    return found


def _app_constants() -> dict[str, str]:
    """`app/` 里所有模块级字符串常量的并集（含 `X.TRIAL_COST_KIND` 这种跨模块引用）。

    调用点有三种写法：裸字面量、本模块常量、`C.TRIAL_COST_KIND`（从别处 import 的常量）。
    第三种无法静态确定"哪个模块的哪个属性"，所以按**属性名**在所有候选值里找——只要该常量名
    在 `app/` 里有唯一字符串取值，就能解析出来。找不到就当未知，由正向断言兜底。
    """
    by_name: dict[str, set[str]] = {}
    for path in sorted(APP.rglob("*.py")):
        for name, value in _module_constants(ast.parse(path.read_text(encoding="utf-8"))).items():
            by_name.setdefault(name, set()).add(value)
    return {name: next(iter(values)) for name, values in by_name.items() if len(values) == 1}


def _contract_kinds() -> dict[str, str]:
    """数据驱动的 kind：`workflow_contract.TRIAL_COST_KIND: str = _T["costKind"]`。

    这类值不写在 Python 字面量里，而是从 `contracts/workflow.json` 读。静态扫描因此解析不到
    它——**但"解析不到"不等于"不存在"**，不补这一步就会把 `workflow_trial` 误判成幽灵条目，
    而那条断言本来正是为了防"清单与真实写入漂移"。这里按契约文件的真值把它补回来。
    """
    contract = json.loads(
        (Path(__file__).resolve().parents[2] / "contracts" / "workflow.json").read_text(
            encoding="utf-8"
        )
    )
    trial = contract.get("trial") or {}
    return {"TRIAL_COST_KIND": str(trial["costKind"])} if "costKind" in trial else {}


def _record_calls(path: Path, app_constants: dict[str, str] | None = None) -> list[str]:
    """返回该文件里 `cost_service.record(kind=...)` 的全部 kind 值（字面量或常量引用）。"""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    constants = _contract_kinds()
    constants.update(_module_constants(tree))
    constants.update(app_constants or {})
    found: list[str] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        name = node.func
        if not isinstance(name, ast.Attribute) or name.attr != "record":
            continue
        owner = getattr(name.value, "id", getattr(name.value, "attr", ""))
        if "cost" not in owner:
            continue
        for keyword in node.keywords:
            if keyword.arg != "kind":
                continue
            if isinstance(keyword.value, ast.Constant) and isinstance(keyword.value.value, str):
                found.append(keyword.value.value)
            elif isinstance(keyword.value, ast.Name) and keyword.value.id in constants:
                found.append(constants[keyword.value.id])
            elif isinstance(keyword.value, ast.Attribute) and keyword.value.attr in constants:
                found.append(constants[keyword.value.attr])
    return found


def test_every_recorded_kind_is_declared_in_ledger_kinds() -> None:
    """每个写进账本的 `kind` 字面量都必须在 `LEDGER_KINDS` 里。"""
    declared = set(LEDGER_KINDS)
    constants = _app_constants()
    offenders: list[str] = []
    seen: set[str] = set()
    for path in sorted(APP.rglob("*.py")):
        for kind in _record_calls(path, constants):
            seen.add(kind)
            if kind not in declared:
                offenders.append(f"{path.relative_to(APP)} → {kind}")
    assert not offenders, "账本 kind 未登记进 LEDGER_KINDS：" + "; ".join(offenders)
    assert seen, "一条 record(kind=…) 都没扫到——这条守卫在守空"


def test_ledger_kinds_has_no_phantom_entry() -> None:
    """反方向：元组里列出的每个 kind 都必须真的有调用点（否则成本面板会出现空白分类）。"""
    constants = _app_constants()
    written: set[str] = set()
    for path in sorted(APP.rglob("*.py")):
        written.update(_record_calls(path, constants))
    phantom = sorted(set(LEDGER_KINDS) - written)
    assert not phantom, f"LEDGER_KINDS 里有没人写入的 kind：{phantom}"
