"""跨章自洽审计（spec §4.5 / R-15 / R-24）：让研报自己跟自己对得上。

四条独立文本线（执行摘要 / 三情景 / 展望 / 裁决行）各自生成，历史上没有任何门禁拦过
「摘要说偏多、而三情景显示下跌概率 0.62」这种自相矛盾。本模块把六条判定式做成可复算的
检查，并只产出**结论**，不改写任何既有块。

三条纪律：

1. **判定走枚举，不走正则**（R-24）。方向词从 `doc.rating.stance` 与 `fusion.lean` 取，
   文本只用于展示。用正则匹配自然语言会把「不偏多」判成偏多。
2. **无数据不等于通过**。校准不可得时 `C-4` 跳过并单记一条 `info`「未与校准对照」，
   绝不计入「已通过 N 项」。
3. **通过的证据也要露出来**。无矛盾时产出一条「已通过 N 项一致性检查」的 `info`，
   让读者看得见系统确实检查过，而不只是「没报错」。

纯函数：只读 `doc` 与 `snapshot["quant"]["facts"]`。
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from typing import Any

from .common import calibration_usable, sanitize_reason

#: 加权收益的判噪阈值：±1% 以内视为噪声，不据此判方向矛盾。
WEIGHTED_RETURN_NOISE = 0.01
#: 情景概率之和的容差。超过即视为「概率不是一套分布」。
PROB_SUM_TOLERANCE = 0.02
#: 执行摘要置信度达到此值即视为「高」。
HIGH_CONFIDENCE = 0.70
#: 覆盖率偏离名义值的容忍度（百分点）。
COVERAGE_DEVIATION_PP = 15.0
#: 校准 ECE 的容忍上限（与 `calibration.ECE_TOLERANCE` 同口径，此处独立常量是为了
#: 让一致性检查的阈值不随校准模块的实现细节漂移）。
ECE_LIMIT = 0.10
RISK_LEVELS = ("P0", "P1")
#: 六条判定式的 id（顺序即报告里的展示顺序）。文案与接地登记共用这一份真源：
#: 分叉会让「已通过 N 项」的 N 与真正跑过的检查数对不上。
AUDIT_RULES: tuple[str, ...] = ("C-1", "C-2", "C-3", "C-4", "C-5", "C-6")
#: RV-1 的「只标不改」尾注：任何涉及目标价/评级的提示都追加这句，绝不改写评级与目标价。
MARK_ONLY_SUFFIX = "；仅标注，不改写评级与目标价"


def _finite(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value) if math.isfinite(value) else None


def _findings(kind: str, risk: str, text: str) -> dict[str, Any]:
    return {"kind": kind, "risk": risk, "text": sanitize_reason(text)}


def _direction_of_stance(stance: Any) -> str | None:
    """`doc.rating.stance` → `bullish` / `neutral` / `bearish`；未知值返回 `None`。"""
    mapping = {"buy": "bullish", "hold": "neutral", "watch": "neutral", "sell": "bearish"}
    return mapping.get(str(stance)) if stance is not None else None


def _direction_of_lean(lean: Any) -> str | None:
    mapping = {"buy": "bullish", "hold": "neutral", "sell": "bearish"}
    return mapping.get(str(lean)) if lean is not None else None


def _scenario_rows(facts: Mapping[str, Any]) -> list[dict[str, Any]]:
    scenarios = facts.get("scenarios")
    rows = scenarios.get("scenarios") if isinstance(scenarios, Mapping) else None
    return [row for row in rows if isinstance(row, Mapping)] if isinstance(rows, list) else []


def _by_key(rows: Sequence[Mapping[str, Any]]) -> dict[str, Mapping[str, Any]]:
    return {str(row.get("key")): row for row in rows if row.get("key")}


def _exec_block(doc: Mapping[str, Any]) -> dict[str, Any] | None:
    """thesis 章里的 `execSummary` 块（结论卡的唯一载体）。"""
    for section in doc.get("sections") or []:
        if not isinstance(section, Mapping):
            continue
        for block in section.get("blocks") or []:
            if isinstance(block, Mapping) and block.get("type") == "execSummary":
                return dict(block)
    return None


def _check_exec_vs_scenario(direction: str | None, by_key: Mapping[str, Mapping]) -> dict[str, Any] | None:
    """C-1：摘要偏多，而悲观情景概率 ≥ 0.5。"""
    if direction != "bullish":
        return None
    bear = _finite((by_key.get("bear") or {}).get("prob"))
    if bear is None or bear < 0.5:
        return None
    return _findings(
        "EXEC_VS_SCENARIO", "P0",
        f"执行摘要方向为偏多，但悲观情景概率 {bear:.0%}，两者互相矛盾",
    )


def _check_target_range(target: float | None, by_key: Mapping[str, Mapping]) -> dict[str, Any] | None:
    """C-2：目标价落在「基准目标 ↔ 乐观目标」构成的区间之外。"""
    base = _finite((by_key.get("base") or {}).get("target"))
    bull = _finite((by_key.get("bull") or {}).get("target"))
    if target is None or base is None or bull is None:
        return None
    low, high = min(base, bull), max(base, bull)
    if low <= target <= high:
        return None
    return _findings(
        "TARGET_OUT_OF_RANGE", "P0",
        f"执行摘要目标价 {target:.2f} 不在基准与乐观目标区间 {low:.2f}～{high:.2f} 之内"
        + MARK_ONLY_SUFFIX,
    )


def _check_verdict_vs_scenario(lean: str | None, weighted: float | None) -> dict[str, Any] | None:
    """C-3：裁决行方向与概率加权收益符号相反（|加权收益| 超过噪声阈值才判）。"""
    if lean is None or weighted is None or abs(weighted) <= WEIGHTED_RETURN_NOISE:
        return None
    if (lean == "bullish" and weighted < 0) or (lean == "bearish" and weighted > 0):
        return _findings(
            "VERDICT_VS_SCENARIO", "P0",
            f"裁决方向 {lean} 与概率加权收益 {weighted:+.2%} 相反",
        )
    return None


def _check_probabilities(rows: Sequence[Mapping[str, Any]]) -> dict[str, Any] | None:
    """C-5：概率必须是一套分布——每个在 `[0,1]` 内，且和偏离 1 不超过容差。"""
    probs = [_finite(row.get("prob")) for row in rows]
    if not probs or any(value is None for value in probs):
        return None
    values = [float(value) for value in probs if value is not None]
    if any(value < 0.0 or value > 1.0 for value in values):
        return _findings("SCENARIO_PROB_INVALID", "P0", "情景概率存在超出 0～1 的取值")
    if abs(sum(values) - 1.0) > PROB_SUM_TOLERANCE:
        return _findings(
            "SCENARIO_PROB_INVALID", "P0",
            f"情景概率之和为 {sum(values):.3f}，偏离 1 超过容差 {PROB_SUM_TOLERANCE}",
        )
    return None


def _coverage_deviation(intervals: Sequence[Mapping[str, Any]]) -> float | None:
    """各层「实际覆盖率 − 名义覆盖率」的最大绝对偏离（百分点）。"""
    deviations = [
        abs(float(row["actual"]) - float(row["level"]))
        for row in intervals
        if _finite(row.get("actual")) is not None and _finite(row.get("level")) is not None
    ]
    return max(deviations) if deviations else None


def _calibration_facts(facts: Mapping[str, Any]) -> Mapping[str, Any]:
    """L1/L2 校准事实：优先 `calibrationDepth`，退到滚动自检的 `calibration`。

    两者语义不同（前者是复盘台账，后者是滚动起点自检），但都能回答
    「区间覆盖率准不准」。退到后者时 `ece` 缺失，C-4 自然只按覆盖率判定。
    """
    depth = facts.get("calibrationDepth")
    if isinstance(depth, Mapping):
        return depth
    legacy = facts.get("calibration")
    return legacy if isinstance(legacy, Mapping) else {}


def _check_confidence(
    confidence: float | None, calibration: Mapping[str, Any] | None
) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    """C-4：置信度标为「高」而校准不达标。返回 `(矛盾, 未对照说明)` 两者之一。"""
    if confidence is None or confidence < HIGH_CONFIDENCE:
        return None, None
    if not isinstance(calibration, Mapping) or not calibration_usable({"calibrationDepth": calibration}):
        return None, _findings(
            "CONFIDENCE_VS_CALIBRATION", "info",
            "置信度未与校准对照（校准数据不可得）",
        )
    ece = _finite(calibration.get("ece"))
    deviation = _coverage_deviation(calibration.get("intervals") or [])
    reasons = []
    if ece is not None and ece > ECE_LIMIT:
        reasons.append(f"期望校准误差 {ece:.3f} 超过 {ECE_LIMIT}")
    if deviation is not None and deviation > COVERAGE_DEVIATION_PP:
        reasons.append(f"区间覆盖率偏离名义值 {deviation:.1f} 个百分点")
    if not reasons:
        return None, None
    return _findings(
        "CONFIDENCE_VS_CALIBRATION", "P1",
        f"置信度标为高，但{'，'.join(reasons)}",
    ), None


def _check_exec_vs_fusion(direction: str | None, lean: str | None) -> dict[str, Any] | None:
    """C-6：摘要方向与融合 `lean` 相反。"""
    if direction is None or lean is None or direction == "neutral" or lean == "neutral":
        return None
    if direction == lean:
        return None
    return _findings(
        "EXEC_VS_FUSION", "P1",
        f"执行摘要方向 {direction} 与量化融合结论 {lean} 相反",
    )


def audit_consistency(
    doc: Mapping[str, Any], snapshot: Mapping[str, Any] | None
) -> dict[str, Any]:
    """跑六条判定式并汇总。

    Args:
        doc: 报告文档（读 `sections[].blocks[]` 里的 `execSummary` 与 `rating`）。
        snapshot: run 快照（读 `quant.facts.scenarios` / `fusion` / `calibration`）。

    Returns:
        `{available, reason, findings, checked, passed, skipped}`。`available=False`
        表示连判定所需的字段都取不到（此时 `reason` 必填，且**不算通过**）。

    Raises:
        无。任何畸形输入都降级为「检查未执行」，绝不抛。
    """
    quant = (snapshot or {}).get("quant")
    facts = quant.get("facts") if isinstance(quant, Mapping) else None
    if not isinstance(facts, Mapping):
        return {
            "available": False, "reason": "量化事实缺位，一致性检查未执行",
            "findings": [], "checked": [], "passed": [], "skipped": [],
        }
    rating = doc.get("rating") if isinstance(doc.get("rating"), Mapping) else {}
    direction = _direction_of_stance(rating.get("stance"))
    lean = _direction_of_lean((facts.get("fusion") or {}).get("lean"))
    rows = _scenario_rows(facts)
    by_key = _by_key(rows)
    exec_block = _exec_block(doc) or {}
    target = _finite(exec_block.get("targetPrice")) or _finite(rating.get("targetPrice"))
    confidence = _finite(exec_block.get("confidence"))
    scenarios = facts.get("scenarios") if isinstance(facts.get("scenarios"), Mapping) else {}
    weighted = _finite(scenarios.get("weightedReturn"))

    findings: list[dict[str, Any]] = []
    checked: list[str] = []
    skipped: list[str] = []
    for name, result in (
        (AUDIT_RULES[0], _check_exec_vs_scenario(direction, by_key)),
        (AUDIT_RULES[1], _check_target_range(target, by_key)),
        (AUDIT_RULES[2], _check_verdict_vs_scenario(lean, weighted)),
        (AUDIT_RULES[4], _check_probabilities(rows)),
        (AUDIT_RULES[5], _check_exec_vs_fusion(direction, lean)),
    ):
        if result is None and name == AUDIT_RULES[1] and target is None:
            skipped.append(name)
            continue
        checked.append(name)
        if result is not None:
            findings.append(result)
    conflict, note = _check_confidence(confidence, _calibration_facts(facts))
    checked.append(AUDIT_RULES[3])
    for item in (conflict, note):
        if item is not None:
            findings.append(item)
    if direction is None:
        return {
            "available": False,
            "reason": "执行摘要缺少结构化方向，一致性检查未执行",
            "findings": findings, "checked": checked,
            "passed": [], "skipped": [*skipped, "direction"],
        }
    failing = {_PREFIX[item["kind"]] for item in findings if item["risk"] in RISK_LEVELS}
    passed = [name for name in checked if name not in failing]
    return {
        "available": True, "reason": None, "findings": findings,
        "checked": checked, "passed": passed, "skipped": skipped,
    }


#: 判定 id → 它负责的 kind 前缀（用于把「通过」与「矛盾」对应起来）。
_PREFIX = {
    "EXEC_VS_SCENARIO": "C-1",
    "TARGET_OUT_OF_RANGE": "C-2",
    "VERDICT_VS_SCENARIO": "C-3",
    "CONFIDENCE_VS_CALIBRATION": "C-4",
    "SCENARIO_PROB_INVALID": "C-5",
    "EXEC_VS_FUSION": "C-6",
}


__all__ = [
    "AUDIT_RULES",
    "COVERAGE_DEVIATION_PP",
    "ECE_LIMIT",
    "HIGH_CONFIDENCE",
    "PROB_SUM_TOLERANCE",
    "WEIGHTED_RETURN_NOISE",
    "audit_consistency",
]
