"""结论可信度分级（spec §4.6 / R-25）：把「仅供参考」变成一个可复算的标签。

四级 `strong / moderate / weak / anecdotal`，由三要素打分决定，**不打拍脑袋的印象分**：

| 要素 | 取值 | 计分 |
|---|---|---|
| 样本量 | 事件 / 复盘样本是否达门槛 | 达标 +1，未达标 0 |
| 跨源一致性 | 是否有第二个数据域同向支持 | 同向 +1，反向 −1，无第二源 0 |
| 历史校准 | 所在域覆盖率是否接近名义值（±10pp 内） | 通过 +1，偏离 −1，不可得 0 |

`score >= 2 → strong`；`1 → moderate`；`0 → weak`；`<= -1` 或任一样本量未达标 → `anecdotal`。

`anecdotal` 的语义是「样本不足，仅供参考」，因此**必须附带具体缺口**（如「事件样本
n=2 < 5」），不能只是一个灰标签。
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from typing import Any

#: 覆盖率偏离名义值的容忍度（百分点）。
COVERAGE_TOLERANCE_PP = 10.0
GRADES = ("strong", "moderate", "weak", "anecdotal")
GRADE_TEXT = {"strong": "强", "moderate": "中", "weak": "弱", "anecdotal": "样本不足"}


def _finite(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value) if math.isfinite(value) else None


def _sample_score(actual: Any, required: Any) -> int:
    have, need = _finite(actual), _finite(required)
    if have is None or need is None:
        return 0
    return 1 if have >= need else 0


def _alignment_score(tech: Mapping[str, Any], fusion: Mapping[str, Any]) -> int:
    """跨源一致性：技术面与技术评分之外的第二源（融合分）是否同向。"""
    technical = _finite(tech.get("score"))
    fusion_score = _finite(fusion.get("score"))
    if technical is None or fusion_score is None:
        return 0
    if technical == 0 or fusion_score == 0:
        return 0
    return 1 if (technical > 0) == (fusion_score > 0) else -1


def _calibration_score(calibration: Mapping[str, Any]) -> int:
    """历史校准：任一层覆盖率偏离名义值超过容忍度即扣分；不可得为 0（不加不减）。"""
    if not calibration.get("available"):
        return 0
    intervals = calibration.get("intervals") or []
    if not intervals:
        return 0
    worst = 0.0
    for row in intervals:
        actual, level = _finite(row.get("actual")), _finite(row.get("level"))
        if actual is None or level is None:
            continue
        worst = max(worst, abs(actual - level))
    return 1 if worst <= COVERAGE_TOLERANCE_PP else -1


def _grade(score: int, sample_ok: bool) -> str:
    if not sample_ok or score <= -1:
        return "anecdotal"
    if score >= 2:
        return "strong"
    return "moderate" if score == 1 else "weak"


def grade_evidence_strength(snapshot: Mapping[str, Any] | None) -> dict[str, Any]:
    """对「量化结论」整体给出一个分级与可读缺口清单。

    Args:
        snapshot: run 快照；读 `quant.facts.{tech, fusion, calibration, eventStudy}`。

    Returns:
        `{available, grade, score, gaps, parts, reason}`。`grade == "anecdotal"` 时
        `gaps` 必非空（每个缺口一句中文，说明缺什么、缺多少）。

    Raises:
        无。字段缺位只影响计分，不抛。
    """
    quant = (snapshot or {}).get("quant")
    facts = quant.get("facts") if isinstance(quant, Mapping) else None
    if not isinstance(facts, Mapping):
        return {
            "available": False, "grade": None, "score": 0, "gaps": [],
            "parts": {}, "reason": "量化事实缺位，未做可信度分级",
        }
    tech = facts.get("tech") if isinstance(facts.get("tech"), Mapping) else {}
    fusion = facts.get("fusion") if isinstance(facts.get("fusion"), Mapping) else {}
    depth = facts.get("calibrationDepth")
    calibration = depth if isinstance(depth, Mapping) else (
        facts.get("calibration") if isinstance(facts.get("calibration"), Mapping) else {}
    )
    event_study = facts.get("eventStudy") if isinstance(facts.get("eventStudy"), Mapping) else {}

    event_samples = _finite(event_study.get("events"))
    event_need = _finite(event_study.get("minN"))
    review_samples = _finite(calibration.get("samples"))
    review_need = _finite(calibration.get("minSamples"))
    event_ok = _sample_score(event_samples, event_need) == 1
    review_ok = _sample_score(review_samples, review_need) == 1

    parts = {
        "samples": int(event_ok) + int(review_ok),
        "alignment": _alignment_score(tech, fusion),
        "calibration": _calibration_score(calibration),
    }
    score = sum(parts.values())
    gaps: list[str] = []
    if not event_ok:
        gaps.append(f"事件样本 n={int(event_samples or 0)} < {int(event_need or 0)}")
    if not review_ok:
        gaps.append(f"复盘样本 n={int(review_samples or 0)} < {int(review_need or 0)}")
    grade = _grade(score, event_ok and review_ok)
    return {
        "available": True, "grade": grade, "score": score, "gaps": gaps,
        "parts": parts,
        "gradeText": GRADE_TEXT[grade], "reason": None,
    }


__all__ = ["COVERAGE_TOLERANCE_PP", "GRADE_TEXT", "GRADES", "grade_evidence_strength"]
