"""导出侧的新图表分支（spec §5.2 / R-11；AC-D-17）。

四个新 `ChartKind`（`calibration` / `reliability` / `elasticity` / `coverage`）如果落到
`render_series_table()`，导出的 PDF / Markdown 里就**没有图**，而报告页面上有。这种
「页面有、导出没有」的差异不会让任何既有测试变红，所以这里逐 kind 断言：必须出 `<svg>`，
且不得出现降级文案。
"""

from __future__ import annotations

import pytest

from app.services import exporter as E
from app.services.report_evidence.common import chart

NEW_KINDS = ("calibration", "reliability", "elasticity", "coverage")


def _block(kind: str) -> dict:
    return chart(
        kind,
        f"测试图-{kind}",
        ["A", "B", "C"],
        [{"name": "名义", "data": [90.0, 80.0, 50.0]},
         {"name": "实际", "data": [88.0, 71.0, 46.0]}],
        "测试备注",
    )


@pytest.mark.parametrize("kind", NEW_KINDS)
def test_new_chart_kind_renders_svg_not_degraded_table(kind: str) -> None:
    html = E.render_block(_block(kind), {})
    assert "<svg" in html, f"{kind} 没有画出曲线"
    assert "降级为数据表" not in html
    assert "cannot draw" not in html


@pytest.mark.parametrize("kind", NEW_KINDS)
def test_new_chart_kind_keeps_its_title(kind: str) -> None:
    """标题必须原样出现：导出侧丢了标题，读者就分不清这张图在说什么。"""
    html = E.render_block(_block(kind), {})
    assert f"测试图-{kind}" in html


def test_legacy_equity_kind_still_renders_svg() -> None:
    """回归护栏：`equity` 上一轮才从数据表改到折线，不能被本轮的改动打回去。"""
    html = E.render_block(_block("equity"), {})
    assert "<svg" in html
    assert "降级为数据表" not in html
