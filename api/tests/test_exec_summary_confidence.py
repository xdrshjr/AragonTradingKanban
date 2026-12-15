"""执行摘要置信度分解的口径回归（Bug C：区间校准 100.0% vs 校准数据不可得）。

守的是 `docs/diagnoses/report-metrics-inconsistent/analysis.md` 的 C-1′：

1. `fusion.coverage` 是 0–100 的百分数，`confidence_parts` 必须 /100 后再归一；
2. `calibrationDepth.available=False` 是校准可用性的**唯一判据**：不可得 ⇒
   `calibrationCoverage == 0.0`，`confidence_basis` 不得出现「区间校准 100.0%」；
3. NaN / ±inf 不得被 `_ratio` 饱和成 1.0（`_finite` 补 `math.isfinite`）；
4. 台账 `intervals` 只有 50% / 90% 两层，可用时用 90% 层归一（没有 80% 层）；
5. 权重常量与 `compute_confidence` 公式固定为 0.4 / 0.35 / 0.25，不归一化。
"""

from __future__ import annotations

from typing import Any

from app.services.report_evidence import exec_summary as E


def _snapshot(
    *,
    coverage: Any = 64.0,
    sharpe: Any = 0.29,
    calibration_depth: Any = None,
    calibration: Any = None,
) -> dict[str, Any]:
    facts: dict[str, Any] = {
        "fusion": {"coverage": coverage},
        "walkforward": {"oosConcatenated": {"sharpe": sharpe}},
    }
    if calibration_depth is not None:
        facts["calibrationDepth"] = calibration_depth
    if calibration is not None:
        facts["calibration"] = calibration
    return {"quant": {"facts": facts}}


UNAVAILABLE = {
    "available": False,
    "reason": "无已到期的复盘记录，暂不给出校准结论",
    "samples": 0,
    "minSamples": 8,
    "intervals": [],
}


def test_coverage_percent_is_converted_to_ratio() -> None:
    """64.0（百分数）必须是 0.64，不是饱和的 1.0。"""
    parts = E.confidence_parts(_snapshot())
    assert parts["coverage"] == 0.64


def test_unavailable_calibration_is_zero_even_with_legacy_cover80() -> None:
    """旧键 cover80=93.8 仍在，但 calibrationDepth.available=False ⇒ 校准计 0。"""
    snapshot = _snapshot(
        calibration_depth=UNAVAILABLE,
        calibration={"status": "ok", "cover80": 93.8, "cover50": 60.4},
    )
    parts = E.confidence_parts(snapshot)
    assert parts["calibrationCoverage"] == 0.0
    assert parts["coverage"] == 0.64
    assert parts["backtestStability"] == 0.29
    # 0.4*0.64 + 0.35*0 + 0.25*0.29 = 0.3285
    assert E.compute_confidence(parts) == 0.3285


def test_basis_does_not_claim_100_calibration_when_unavailable() -> None:
    snapshot = _snapshot(
        calibration_depth=UNAVAILABLE,
        calibration={"status": "ok", "cover80": 93.8},
    )
    parts = E.confidence_parts(snapshot)
    basis = E.confidence_basis(parts, calibration_available=False)
    assert "区间校准 100.0%" not in basis
    assert "区间校准 不可得（未计分）" in basis
    assert "证据覆盖 64.0%" in basis
    assert basis.endswith("权重 0.40/0.35/0.25")


def test_basis_default_available_keeps_percent_shape() -> None:
    parts = {"coverage": 0.64, "calibrationCoverage": 0.5, "backtestStability": 0.29}
    basis = E.confidence_basis(parts)
    assert "区间校准 50.0%" in basis
    assert "不可得" not in basis


def test_nan_and_inf_do_not_saturate_to_full_score() -> None:
    """NaN / ±inf 一律按 0 计，绝不因为 `min(1.0, nan) == 1.0` 变成满分。"""
    snapshot = _snapshot(coverage=float("nan"), sharpe=float("inf"))
    snapshot["quant"]["facts"]["calibrationDepth"] = UNAVAILABLE
    parts = E.confidence_parts(snapshot)
    assert parts["coverage"] == 0.0
    assert parts["backtestStability"] == 0.0
    assert parts["calibrationCoverage"] == 0.0
    assert E.compute_confidence(parts) == 0.0
    assert E.compute_confidence({"coverage": float("nan")}) == 0.0


def test_available_calibration_uses_ninety_percent_layer() -> None:
    """`intervals` 只有 50/90 层（没有 80）：用 level=90 的 actual/90 归一。"""
    depth = {
        "available": True,
        "reason": None,
        "samples": 12,
        "minSamples": 8,
        "intervals": [
            {"level": 50.0, "actual": 60.0, "samples": 12},
            {"level": 90.0, "actual": 81.0, "samples": 12},
        ],
    }
    parts = E.confidence_parts(_snapshot(calibration_depth=depth))
    assert parts["calibrationCoverage"] == round(81.0 / 90.0, 4)


def test_available_calibration_falls_back_to_legacy_cover80() -> None:
    depth = {"available": True, "intervals": []}
    snapshot = _snapshot(
        calibration_depth=depth,
        calibration={"status": "ok", "cover80": 60.0},
    )
    parts = E.confidence_parts(snapshot)
    assert parts["calibrationCoverage"] == 0.75  # 0.60 / 0.80


def test_weight_constants_are_stable() -> None:
    assert (E.W_COVERAGE, E.W_CALIBRATION, E.W_STABILITY) == (0.4, 0.35, 0.25)
    assert E.compute_confidence(
        {"coverage": 1.0, "calibrationCoverage": 1.0, "backtestStability": 1.0}
    ) == 1.0
