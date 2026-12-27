"""结论可信度分级（spec §4.6 / R-25）：把「仅供参考」变成一个可复算的标签。

四级 `strong / moderate / weak / anecdotal`，由三要素打分决定，**不打拍脑袋的印象分**：

| 要素 | 取值 | 计分 |
|---|---|---|
| 样本量 | 事件 / 复盘样本是否达门槛 | 达标 +1，未达标 0 |
| 跨源一致性 | 是否有第二个数据域同向支持 | 同向 +1，反向 −1，无第二源 0 |
| 历史校准 | 所在域覆盖率是否接近名义值（±10pp 内） | 通过 +1，偏离 −1，不可得 0 |

`score = sum(parts)`；任一样本量未达标时 `score = min(sum(parts), 1)`（最高封顶 `moderate`），
这是设计而非 bug：封顶时 `score != sum(parts)`，`parts` 仍是原始三项的计分。
`score >= 2 → strong`；`1 → moderate`；`0 → weak`；`<= -1 → anecdotal`。

样本门槛取真实配置值：`eventStudy.minN` / `calibration.minSamples` 缺位或 ≤ 0 时回退
`report_pro_event_study_min_n`（默认 5）与 `report_min_reviews`（默认 8），杜绝 `n=0 < 0`。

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


def _positive(value: Any) -> float | None:
    number = _finite(value)
    return number if number is not None and number > 0 else None


def _threshold(explicit: Any, setting_name: str, module: str, attr: str, hard: int) -> float:
    """样本门槛的唯一取值链：显式值 → 配置真源 → 模块默认 → 结构兜底，永不返回 0。

    生产 `facts.eventStudy` 恒为 `None`（`build_pro_facts` 未收到 `events`），旧
    `facts.calibration` 形状也没有 `minSamples`；不补这条回退链，缺口句就会拼出
    毫无意义的 `n=0 < 0`。
    """
    need = _positive(explicit)
    if need is not None:
        return need
    try:
        from ...config import get_settings

        need = _positive(getattr(get_settings(), setting_name, None))
        if need is not None:
            return need
    except Exception:  # noqa: BLE001 - 配置读不到时回退模块默认，不让分级失败
        pass
    try:
        from importlib import import_module

        need = _positive(getattr(import_module(module), attr, None))
        if need is not None:
            return need
    except Exception:  # noqa: BLE001 - quant 包不在时退结构兜底常量
        pass
    return float(hard)


def _grade(score: int) -> str:
    """分数 → 标签的唯一映射（单一真源）；`sample_ok` 不参与，封顶已在计分时完成。"""
    if score <= -1:
        return "anecdotal"
    if score >= 2:
        return "strong"
    return "moderate" if score == 1 else "weak"


def _facts_of(snapshot: Mapping[str, Any] | None) -> Mapping[str, Any] | None:
    """从 run 快照里取出 `quant.facts`；不是映射即视为缺位。"""
    quant = (snapshot or {}).get("quant")
    facts = quant.get("facts") if isinstance(quant, Mapping) else None
    return facts if isinstance(facts, Mapping) else None


def _sub_mapping(facts: Mapping[str, Any], key: str) -> Mapping[str, Any]:
    """取一个必须是映射的子字段，缺位或类型不对时给空映射（旧形状兼容）。"""
    value = facts.get(key)
    return value if isinstance(value, Mapping) else {}


def _calibration_of(facts: Mapping[str, Any]) -> Mapping[str, Any]:
    """校准块：优先 `calibrationDepth`（三层新形状），回落旧 `calibration`。"""
    depth = facts.get("calibrationDepth")
    return depth if isinstance(depth, Mapping) else _sub_mapping(facts, "calibration")


def _thresholds(event_study: Mapping[str, Any],
                calibration: Mapping[str, Any]) -> tuple[float, float]:
    """事件样本与复盘样本的门槛，各走自己的回退链。"""
    event_need = _threshold(
        event_study.get("minN"), "report_pro_event_study_min_n",
        "app.services.quant.event_study", "DEFAULT_MIN_N", 5,
    )
    review_need = _threshold(
        calibration.get("minSamples"), "report_min_reviews",
        "app.services.quant.calibration", "MIN_REVIEWS", 8,
    )
    return event_need, review_need


def _gap_text(event_ok: bool, review_ok: bool, event_samples: float | None,
              review_samples: float | None, event_need: float,
              review_need: float) -> list[str]:
    """只给未达标的样本写缺口句：缺什么、缺多少都要写出来。"""
    gaps: list[str] = []
    if not event_ok:
        gaps.append(f"事件样本 n={int(event_samples or 0)} < {int(event_need)}")
    if not review_ok:
        gaps.append(f"复盘样本 n={int(review_samples or 0)} < {int(review_need)}")
    return gaps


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
    facts = _facts_of(snapshot)
    if facts is None:
        return {
            "available": False, "grade": None, "score": 0, "gaps": [],
            "parts": {}, "reason": "量化事实缺位，未做可信度分级",
        }
    tech, fusion = _sub_mapping(facts, "tech"), _sub_mapping(facts, "fusion")
    calibration = _calibration_of(facts)
    event_study = _sub_mapping(facts, "eventStudy")
    event_samples, review_samples = _finite(event_study.get("events")), _finite(calibration.get("samples"))
    event_need, review_need = _thresholds(event_study, calibration)
    event_ok = _sample_score(event_samples, event_need) == 1
    review_ok = _sample_score(review_samples, review_need) == 1
    parts = {
        "samples": int(event_ok) + int(review_ok),
        "alignment": _alignment_score(tech, fusion),
        "calibration": _calibration_score(calibration),
    }
    raw = sum(parts.values())
    # 样本未达标最高只能到「中」：否则零样本靠 alignment+calibration 会拿到 strong。
    score = raw if (event_ok and review_ok) else min(raw, 1)
    grade = _grade(score)
    return {
        "available": True, "grade": grade, "score": score,
        "gaps": _gap_text(event_ok, review_ok, event_samples, review_samples,
                          event_need, review_need),
        "parts": parts, "gradeText": GRADE_TEXT[grade], "reason": None,
    }


__all__ = ["COVERAGE_TOLERANCE_PP", "GRADE_TEXT", "GRADES", "grade_evidence_strength"]
