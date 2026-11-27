"""研报深度化的提示词体积与逐字节回退（spec §9.3 / §9.4；AC-RD-27 / AC-RD-46）。

三件事被钉死：

1. **模板预算**：`research_system.md ≤ 5,400 B`、`research_task.md.j2 ≤ 4,600 B`（未渲染）；
2. **最坏组合**：满额 `base_digest` + 满额 `workflow_index` + 数据警告 + 八章全开，渲染后
   `schema + system + prompt` 必须 ≤ 31,744 B（32,768 − 1,024 余量）。超了先压缩文案，
   **不许调大 `ARAGON_MAX_PROMPT_BYTES`**，也不许把指令挪进数据文件；
3. **逐字节回退**：`has_*` 全为假（含 `QUANT_ENABLED=0` ⇒ 快照里没有 `quant` / `news`）时，
   渲染结果与深度化之前的模板逐字节相同。
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from jinja2 import Environment, FileSystemLoader, select_autoescape

from app.config import get_settings
from app.services.prompt_flags import depth_flags

FIXTURES = Path(__file__).resolve().parent / "fixtures"
AGENT = Path(__file__).resolve().parents[1] / "app" / "agent"
SYSTEM = AGENT / "prompts" / "research_system.md"
TASK = AGENT / "prompts" / "research_task.md.j2"
SCHEMA = AGENT / "schemas" / "report_doc.schema.json"

SYSTEM_BUDGET = 5_400
TASK_BUDGET = 4_600
WORST_CASE_BUDGET = 31_744
INSTRUMENT = {
    "symbol": "600519", "name": "贵州茅台", "market": "CN", "currency": "CNY", "sector": "白酒", "tz": "Asia/Shanghai",
}
ALL_FALSE = {"has_quant_pack": False, "has_news": False, "has_depth": False}
ALL_TRUE = {"has_quant_pack": True, "has_news": True, "has_depth": True}


def _env(directory: Path) -> Environment:
    return Environment(
        loader=FileSystemLoader(str(directory)),
        autoescape=select_autoescape(enabled_extensions=(), default=False),
        trim_blocks=True,
        lstrip_blocks=True,
    )


def _render(env: Environment, name: str, flags: dict[str, bool] | None = None, **extra: Any) -> str:
    context: dict[str, Any] = {
        "instrument": INSTRUMENT, "as_of": "2026-11-25T00:00:00Z", "as_of_local": "2026-11-25T00:00:00Z",
        "timeframe_label": "日线", "has_market_signals": True, "data_warnings": [],
        "base_digest": "", "workflow_index": "",
    }
    context.update(extra)
    context.update(flags or {})
    return env.get_template(name).render(**context)


def _current(flags: dict[str, bool] | None = None, **extra: Any) -> str:
    return _render(_env(AGENT / "prompts"), "research_task.md.j2", flags, **extra)


def _baseline(**extra: Any) -> str:
    return _render(_env(FIXTURES), "research_task_baseline.md.j2", None, **extra)


def _size(text: str) -> int:
    return len(text.encode("utf-8"))


# ── 模板预算 ────────────────────────────────────────────────────────────────


def test_templates_stay_within_their_byte_budgets() -> None:
    assert SYSTEM.stat().st_size <= SYSTEM_BUDGET
    assert TASK.stat().st_size <= TASK_BUDGET


def test_worst_case_prompt_fits_the_shared_budget() -> None:
    """满额 digest / index + 四条典型警告 + 八章全开：schema + system + prompt ≤ 31,744 B。

    schema 取 `max(真实文件, 18,392 + 14)`：`band` 枚举（+14 B）尚未落盘时也用上界估算。"""
    warnings = ["汉" * 40] * 4
    prompt = _current(ALL_TRUE, data_warnings=warnings, base_digest="汉" * 682, workflow_index="汉" * 682)
    schema = max(SCHEMA.stat().st_size, 18_392 + 14)
    total = schema + SYSTEM.stat().st_size + _size(prompt)
    assert total <= WORST_CASE_BUDGET, f"最坏组合 {total} B > {WORST_CASE_BUDGET} B"
    assert total <= get_settings().aragon_max_prompt_bytes - 1_024


# ── 逐字节回退 ──────────────────────────────────────────────────────────────


@pytest.mark.parametrize("has_market_signals", [True, False])
@pytest.mark.parametrize("with_extras", [True, False])
def test_flags_off_renders_byte_identical_to_the_pre_depth_template(
    has_market_signals: bool, with_extras: bool,
) -> None:
    extra: dict[str, Any] = {"has_market_signals": has_market_signals}
    if with_extras:
        extra.update(data_warnings=["数据陈旧"], base_digest="基于 v3", workflow_index="流程索引")
    assert _current(ALL_FALSE, **extra) == _baseline(**extra)
    assert _current(None, **extra) == _baseline(**extra), "旧调用者不传 has_* 也必须与基线相同"


def test_quant_disabled_snapshot_renders_like_the_baseline() -> None:
    """`QUANT_ENABLED=0` ⇒ 快照没有 `quant` / `news` 两个键 ⇒ 所有开关为假（AC-RD-46）。"""
    flags = depth_flags({"instrument": INSTRUMENT, "marketSignals": {}})
    assert flags == ALL_FALSE
    assert _current(flags) == _baseline()


# ── 开关语义 ────────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("snapshot", "expected"),
    [
        ({}, ALL_FALSE),
        ({"quant": {"version": "quant/v1", "status": "ok"}, "news": {"version": "news/v1", "status": "ok"}}, ALL_TRUE),
        # 资讯失败：仍是八章，但没有 news.md 可读。
        (
            {"quant": {"version": "quant/v1", "status": "ok"}, "news": {"version": "news/v1", "status": "unavailable"}},
            {"has_quant_pack": True, "has_news": False, "has_depth": True},
        ),
        # 量化整体异常：仍是八章（单一闸门），但没有 quant.md。
        (
            {"quant": {"version": "quant/v1", "status": "unavailable"}, "news": {"version": "news/v1", "status": "ok"}},
            {"has_quant_pack": False, "has_news": True, "has_depth": True},
        ),
        ({"quant": {"version": "quant/v1", "status": "partial"}}, ALL_TRUE | {"has_news": False}),
        # 没有 quant 就没有八章，哪怕误带了 news。
        ({"news": {"version": "news/v1", "status": "ok"}}, ALL_FALSE),
        ({"quant": {"version": "quant/v0"}}, ALL_FALSE),
        ({"quant": "garbage", "news": None}, ALL_FALSE),
    ],
)
def test_depth_flags_truth_table(snapshot: dict[str, Any], expected: dict[str, bool]) -> None:
    assert depth_flags(snapshot) == expected


def test_depth_render_announces_eight_sections_and_the_data_files() -> None:
    text = _current(ALL_TRUE)
    for section_id in ("thesis", "news", "fundamentals", "technicals", "valuation", "outlook", "risks", "catalysts"):
        assert f"`{section_id}`" in text
    assert "`quant.md`" in text and "`news.md`" in text
    assert "资讯解读" in text and "回测解读" in text and "证伪条件" in text
    assert "三情景估值" not in text, "估值章不再写三情景（§3.3）"


def test_unavailable_packs_do_not_promise_missing_files() -> None:
    text = _current({"has_quant_pack": False, "has_news": False, "has_depth": True})
    assert "`quant.md`" not in text and "`news.md`" not in text
    assert "这八个 id" in text
    assert "资讯解读" not in text and "回测解读" not in text
