"""三类软失败校验（spec §3.2 / R-12；AC-D-17）。"""

from __future__ import annotations

from app.services.report_evidence import soft_checks as S


def _doc() -> dict:
    return {
        "rating": {"stance": "buy", "targetPrice": 100.0},
        "sections": [
            {"id": "thesis", "blocks": [{"type": "execSummary", "targetPrice": 100.0, "confidence": 0.5}]},
            {"id": "disclosure", "blocks": [{"type": "paragraph", "text": "免责声明"}]},
        ],
    }


def _snapshot(*, calibration=None, inputs=None, forecast=True) -> dict:
    facts = {
        "scenarios": {
            "scenarios": [
                {"key": "bear", "prob": 0.25, "target": 90.0},
                {"key": "base", "prob": 0.5, "target": 100.0},
                {"key": "bull", "prob": 0.25, "target": 115.0},
            ],
            "weightedReturn": 0.02,
        },
        "fusion": {"lean": "buy"},
        "calibrationDepth": calibration if calibration is not None else {
            "available": False, "reason": "样本不足（n=3 < 8）", "samples": 3, "minSamples": 8,
        },
        "forecast": {"s0": 100.0} if forecast else None,
    }
    return {"quant": {"facts": facts, "inputs": inputs if inputs is not None else {
        "symbol": "600000", "lastBar": "2026-11-28", "version": "quant/v1", "paths": 3000,
    }}}


def test_passing_consistency_appends_insight_callout():
    blocks = S.run_all(_doc(), _snapshot())
    tones = [block["tone"] for block in blocks]
    assert "insight" in tones
    assert any("已通过" in block.get("text", "") for block in blocks)


def test_calibration_gap_shows_how_many_samples_are_missing():
    blocks = S.run_all(_doc(), _snapshot())
    text = " ".join(block.get("text", "") for block in blocks)
    assert "还差 5 个样本" in text


def test_missing_repro_inputs_are_named():
    snapshot = _snapshot(inputs={"symbol": "600000"})
    blocks = S.run_all(_doc(), snapshot)
    text = " ".join(block.get("text", "") for block in blocks)
    assert "lastBar" in text


def test_soft_checks_never_raise_on_broken_snapshot():
    assert S.run_all(_doc(), {"quant": "broken"}) == []
    assert S.run_all(_doc(), None) == []


def test_soft_failure_degrades_to_callout_and_keeps_sections():
    """软失败只追加 callout：文档章节数必须不变（继承 D-23 的教训）。"""
    doc = _doc()
    before = len(doc["sections"])
    count = S.apply_to_doc(doc, _snapshot())
    assert count >= 1
    assert len(doc["sections"]) == before
    assert all(block["type"] == "callout" for block in doc["sections"][1]["blocks"][1:])
