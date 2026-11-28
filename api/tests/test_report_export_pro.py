"""导出层渲染 `matrix` / `execSummary` / `equity`（spec §16.2 / AC-PR-39 / AC-PR-43）。

背景：v1 设计漏了导出侧（PR-P2-9 只提到两个文件），但 `render_block` 的旧实现
对未知块返回空字符串——于是新块在 HTML / Markdown 里**静默消失**。
「报告里有、导出里没有」是最难被发现的一类缺陷，所以这一组用例逐项钉住。
"""

from __future__ import annotations

from typing import Any

from app.services import exporter

MATRIX_BLOCK: dict[str, Any] = {
    "type": "matrix",
    "title": "目标价敏感性（EPS × PE）",
    "rowLabel": "EPS 偏离",
    "colLabel": "PE",
    "rows": ["-10%", "0%", "+10%"],
    "cols": ["15", "20", "25"],
    "cells": [
        {"row": "0%", "col": "20", "value": 35.0, "highlight": True},
        {"row": "0%", "col": "15", "value": 26.25},
        {"row": "+10%", "col": "25", "value": 48.12},
    ],
    "valueFormat": "price",
    "footnote": "目标价 = EPS ×(1+偏离)× PE。",
}

EXEC_BLOCK: dict[str, Any] = {
    "type": "execSummary",
    "rating": "buy",
    "targetPrice": 35.0,
    "horizonDays": 21,
    "upside": 0.117,
    "confidence": 0.68,
    "confidenceBasis": "证据覆盖 80%、区间校准 77%、样本外稳定 58%",
    "reasons": ["综合评分偏多", "技术面共振向上", "资讯情绪转正"],
    "risks": ["跌破支撑位", "样本外夏普偏低", "预测区间可能失效"],
    "asOf": "2026-11-28T15:00:00+08:00",
    "depthLevel": 2,
}

EQUITY_BLOCK: dict[str, Any] = {
    "type": "chart",
    "chart": {
        "kind": "equity",
        "title": "系统计算｜资金曲线与回撤",
        "xAxis": {"type": "category", "labels": ["2026-01", "2026-02", "2026-03"]},
        "series": [
            {"name": "权益曲线", "data": [1.0, 1.08, 1.05]},
            {"name": "回撤", "data": [0.0, -0.01, -0.03]},
        ],
        "variant": "drawdown",
    },
}


def test_html_matrix_keeps_every_label_and_value() -> None:
    """矩阵必须渲染成真表格：行列表头都在，数值一个不丢（不靠颜色传达）。"""
    html = exporter.render_block(MATRIX_BLOCK, {})
    assert "matrix" in html
    for label in ("-10%", "0%", "+10%", "15", "20", "25"):
        assert label in html
    assert "35.00" in html and "26.25" in html and "48.12" in html
    assert "hl" in html, "highlight 必须留下可辨识的类名（打印时用描边）"
    assert "目标价 = EPS" in html


def test_html_matrix_placeholder_for_missing_cell() -> None:
    """缺失单元格显示 `—`，绝不填空值或 0（0 会被读成真实数值）。"""
    html = exporter.render_block(MATRIX_BLOCK, {})
    assert "—" in html


def test_html_matrix_percent_format() -> None:
    block = dict(MATRIX_BLOCK, valueFormat="percent")
    html = exporter.render_block(block, {})
    assert "3500.0%" in html or "3500.00%" in html


def test_html_exec_summary_has_all_six_items() -> None:
    html = exporter.render_block(EXEC_BLOCK, {})
    assert "增持" in html
    assert "35.00" in html
    assert "+11.7%" in html
    assert "68%" in html
    for text in EXEC_BLOCK["reasons"] + EXEC_BLOCK["risks"]:
        assert text in html


def test_html_exec_summary_tolerates_null_target() -> None:
    block = dict(EXEC_BLOCK, targetPrice=None, upside=None)
    html = exporter.render_block(block, {})
    assert "目标价 —" in html


def test_html_equity_chart_renders_svg() -> None:
    html = exporter.render_block(EQUITY_BLOCK, {})
    assert "<svg" in html


def test_markdown_matrix_is_a_table() -> None:
    md = exporter.render_markdown(
        {"instrument": {"symbol": "600519.SH", "name": "贵州茅台", "market": "CN"},
         "sections": [{"id": "valuation", "title": "估值", "blocks": [MATRIX_BLOCK]}]},
        title="t",
        generated_at="2026-11-28",
    )
    assert "| | 15 | 20 | 25 |" in md
    assert "35.00" in md


def test_markdown_exec_summary_lists_three_and_three() -> None:
    md = exporter.render_markdown(
        {"instrument": {"symbol": "600519.SH", "name": "贵州茅台", "market": "CN"},
         "sections": [{"id": "thesis", "title": "投资结论", "blocks": [EXEC_BLOCK]}]},
        title="t",
        generated_at="2026-11-28",
    )
    assert "结论：增持" in md
    assert "1. 综合评分偏多" in md
    assert "3. 资讯情绪转正" in md
    assert "3. 预测区间可能失效" in md


def test_unknown_block_is_visible_not_silent() -> None:
    """未知块类型必须留下痕迹：静默丢内容让导出看起来"更干净"，实际是缺页。"""
    html = exporter.render_block({"type": "totally_unknown"}, {})
    assert "totally_unknown" in html


def test_disclosure_texts_come_from_one_source() -> None:
    """AC-PR-39：报告、HTML、Markdown 三处读同一份契约文案。"""
    from app.services.report_evidence.disclosure import disclosure_texts

    texts = disclosure_texts()
    assert texts["disclaimer"] and texts["aiDisclosure"] and texts["reproducibility"]
    assert "不构成" in texts["disclaimer"]
