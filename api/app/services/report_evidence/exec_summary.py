"""执行摘要块（spec §11.1 / §3.1 的 `thesis` 章首块）。

三条纪律，全部在这一层守住：

1. **`confidence` 由系统算，模型自填值一律覆盖**（AC-PR-37）：
   `0.4*coverage + 0.35*calibrationCoverage + 0.25*backtestStability`。
2. **`reasons` 每条必须能反查到至少一个 `sourceId`**（AC-PR-36）：反查不到的条目
   被剔除并计 `repairs`，宁可少一条也不要一条查无实据的结论。
3. **恰好 3 条理由 + 3 条风险**（AC-PR-35）：不足时用**已知真事实**补齐，
   绝不用套话占位——一条「请关注风险」式的空话比缺一条更糟。
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from typing import Any

from ..block_text import source_ids_in_text
from .common import (
    DASH,
    calibration_usable,
    cite,
    exec_summary,
    fmt_pct,
    fmt_price,
    fmt_signed,
    quant_facts,
)

REASONS_NEEDED = 3
RISKS_NEEDED = 3
#: 三项置信度权重（AC-PR-37 要求可单测验证，所以是模块级常量而不是内联字面量）。
W_COVERAGE = 0.4
W_CALIBRATION = 0.35
W_STABILITY = 0.25
#: 回测稳定性：OOS 夏普达到这个值即视为满分。
STABILITY_REF = 1.0
#: 校准覆盖率达到这个值即视为满分（80% 区间的名义覆盖率）。
CALIBRATION_REF = 0.8
#: 复盘台账 `calibrationDepth.intervals` 里可用的名义覆盖率层（%）；没有 80% 层（§9.3）。
CALIBRATION_LAYER = 90.0

STANCE_TEXT = {"buy": "增持", "hold": "中性", "sell": "减持", "watch": "观望"}


def _finite(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value) if math.isfinite(value) else None


def _ratio(value: Any, ref: float) -> float:
    """把一个原始指标压到 `[0,1]`；缺值/非有限 ⇒ 0（**不猜**，缺值就是不自信）。"""
    number = _finite(value)
    if number is None or ref <= 0:
        return 0.0
    return max(0.0, min(1.0, number / ref))


def _calibration_coverage(facts: Mapping[str, Any]) -> float:
    """区间校准覆盖率（0–1）：先过 `calibration_usable` 唯一闸门，再按名义层归一。

    台账 `calibrationDepth.intervals` 只有 50% / 90% 两层（没有 80% 层），所以用 90%
    层的实际覆盖率 ÷ 90 归一——它代替不了 80% 层，但不会永远取不到值。`intervals`
    缺该层时回退旧 `calibration.cover80`（只在 `status == "ok"` 时有值）。
    """
    if not calibration_usable(facts):
        return 0.0
    depth = facts.get("calibrationDepth")
    intervals = depth.get("intervals") if isinstance(depth, Mapping) else None
    if isinstance(intervals, list):
        for row in intervals:
            if not isinstance(row, Mapping):
                continue
            level, actual = _finite(row.get("level")), _finite(row.get("actual"))
            if level is not None and actual is not None and level == CALIBRATION_LAYER:
                return _ratio(actual, CALIBRATION_LAYER)
    legacy = facts.get("calibration")
    if isinstance(legacy, Mapping) and legacy.get("status") == "ok":
        return _ratio(legacy.get("cover80"), 100.0 * CALIBRATION_REF)
    return 0.0


def confidence_parts(snapshot: dict[str, Any]) -> dict[str, float]:
    """三项置信度输入，全部来自系统实算；缺什么就是 0，绝不用平均值兜底。

    `fusion.coverage` 是 0–100 的百分数（`fusion.py` 乘了 100），必须除以 100 再归一，
    否则任何正值都会被 `_ratio` 饱和成 1.0 → 「证据覆盖 100.0%」。
    """
    facts = quant_facts(snapshot)
    fusion = facts.get("fusion") or {}
    walkforward = facts.get("walkforward") or {}
    oos = walkforward.get("oosConcatenated") or {}
    coverage = _ratio(fusion.get("coverage"), 100.0)
    calibration_coverage = _calibration_coverage(facts)
    stability = _ratio(oos.get("sharpe"), STABILITY_REF)
    return {
        "coverage": round(coverage, 4),
        "calibrationCoverage": round(calibration_coverage, 4),
        "backtestStability": round(stability, 4),
    }


def _part(parts: dict[str, float], key: str) -> float:
    value = _finite(parts.get(key, 0.0))
    return 0.0 if value is None else max(0.0, min(1.0, value))


def compute_confidence(parts: dict[str, float]) -> float:
    """`0.4*coverage + 0.35*calibration + 0.25*stability`，截断到 `[0,1]`。

    非有限输入（NaN / ±inf）一律按 0 计——不猜，也不让它饱和成满分。
    """
    total = (
        W_COVERAGE * _part(parts, "coverage")
        + W_CALIBRATION * _part(parts, "calibrationCoverage")
        + W_STABILITY * _part(parts, "backtestStability")
    )
    return round(max(0.0, min(1.0, total)), 4)


def confidence_basis(parts: dict[str, float], *, calibration_available: bool = True) -> str:
    """一句话说清置信度是怎么来的（前端 tooltip 直接显示它）。

    校准不可得时该项固定写「不可得（未计分）」，不得输出「区间校准 100.0%」。
    """
    calibration = (
        f"区间校准 {fmt_pct(_part(parts, 'calibrationCoverage') * 100)}"
        if calibration_available
        else "区间校准 不可得（未计分）"
    )
    return (
        f"证据覆盖 {fmt_pct(_part(parts, 'coverage') * 100)}"
        f"、{calibration}"
        f"、样本外稳定 {fmt_pct(_part(parts, 'backtestStability') * 100)}；"
        f"权重 {W_COVERAGE:.2f}/{W_CALIBRATION:.2f}/{W_STABILITY:.2f}"
    )


def _cited(text: Any, known_ids: set[str]) -> bool:
    refs = source_ids_in_text(str(text or ""))
    return bool(refs) and all(ref in known_ids for ref in refs)


def _clean_reasons(
    candidates: list[str], known_ids: set[str], repairs: list[str]
) -> list[str]:
    """逐条检查引用角标；不合规的剔除并记 repair（AC-PR-36）。"""
    kept: list[str] = []
    for text in candidates:
        body = str(text or "").strip()
        if not body:
            continue
        if not _cited(body, known_ids):
            repairs.append("执行摘要理由缺少可核验来源，已剔除")
            continue
        kept.append(body)
    return kept


def _fallback_reasons(snapshot: dict[str, Any]) -> list[str]:
    """用**已知真事实**补齐到 3 条：每个数字都来自 facts，不带任何套话。"""
    facts = quant_facts(snapshot)
    fusion = facts.get("fusion") or {}
    tech = facts.get("tech") or {}
    backtest = facts.get("backtest") or {}
    news = snapshot.get("news") or {}
    stats = news.get("stats") or {}
    news_ids = [item["id"] for item in (news.get("items") or [])[:1]]
    news_ref = cite(*(news_ids or ["S4"]))
    pool = [
        f"综合评分 {fmt_signed(fusion.get('score'))}，证据覆盖 {fmt_pct(fusion.get('coverage'))}。{cite('S4')}",
        f"技术评分 {fmt_signed(tech.get('score'))}（{tech.get('label', '数据不足')}）。{cite('S4')}",
        f"资讯情绪 {fmt_signed(stats.get('si'))}，近 7 日 {stats.get('n7', 0)} 条。{news_ref}",
        f"回测判级 {backtest.get('grade', '未评级')}。{cite('S4')}",
    ]
    return pool


def _var_at(risk_metrics: Any, confidence: float = 0.95) -> float | None:
    """取指定置信度的单日 VaR。

    `risk_metrics()` 返回的 `var` / `cvar` 是**按置信度排列的列表**
    （`[{"confidence": 0.95, "var": …, "cvar": …, "tailCount": …}, …]`），
    不是 `{"p95": …}` 那样的字典。本轮评审实测：把它当字典读会在
    `var.get("p95")` 上抛 `AttributeError: 'list' object has no attribute 'get'`，
    整个执行摘要随之装配失败。这里同时接受两种形态，避免再次因形状漂移而崩。
    """
    if not isinstance(risk_metrics, dict):
        return None
    rows = risk_metrics.get("var")
    if isinstance(rows, list):
        for row in rows:
            if not isinstance(row, dict):
                continue
            if _finite(row.get("confidence")) == confidence:
                return _finite(row.get("var"))
        return None
    if isinstance(rows, dict):
        return _finite(rows.get("p95"))
    return None


def _fallback_risks(snapshot: dict[str, Any]) -> list[str]:
    """风险侧同样只用**已知事实**：缺项本身就是一条可核验的风险。

    「某数据域不可得」是关于**这份报告**的事实陈述，不是套话：读者据此知道哪一层
    判断缺席。它比「请关注市场风险」这类占位句有用得多，也比编一个数字安全得多。
    """
    facts = quant_facts(snapshot)
    risk_metrics = facts.get("riskmetrics") or {}
    levels = facts.get("levels") or []
    professional = snapshot.get("professional") or {}
    pool: list[str] = []
    var = _var_at(risk_metrics)
    if var is not None:
        pool.append(f"95% 单日 VaR 为 {fmt_pct(var * 100)}，尾部损失需自行承担。{cite('S4')}")
    support = next((row for row in levels if row.get("kind") == "support"), None)
    if support is not None and _finite(support.get("price")) is not None:
        pool.append(f"跌破支撑位 {fmt_price(support['price'])} 则当前判断需要重估。{cite('S4')}")
    walkforward = facts.get("walkforward") or {}
    gap = _finite(walkforward.get("overfitGap"))
    if gap is not None:
        pool.append(f"样本内外夏普差 {fmt_signed(gap)}，存在策略过拟合风险。{cite('S4')}")
    for key, text in (
        ("peers", "同业可比公司数据不可得，相对估值缺少行业分位这一层依据。"),
        ("flows", "资金面数据不可得，无法验证持仓变化与情绪的一致性。"),
        ("macro", "宏观序列样本不足，折现率与系统性风险敞口未做量化。"),
    ):
        if not professional.get(key):
            pool.append(f"{text}{cite('S4')}")
    pool.append(f"预测区间为统计分位，实际结果可能落在区间之外。{cite('S4')}")
    return pool


def build_exec_summary(
    doc: dict[str, Any],
    snapshot: dict[str, Any],
    repairs: list[str],
) -> dict[str, Any] | None:
    """构造并返回 `execSummary` 块；数据不足返回 `None`（宁可不置顶结论卡也不编）。

    返回的块由调用方放到 `thesis` 章首；本函数**不改 doc**，便于幂等重跑。
    """
    facts = quant_facts(snapshot)
    fusion = facts.get("fusion") or {}
    rating = doc.get("rating") if isinstance(doc.get("rating"), dict) else {}
    target = _finite(rating.get("targetPrice"))
    if target is None:
        target = _finite((fusion.get("target") or {}).get("price"))
    last = _finite((snapshot.get("quote") or {}).get("last"))
    if last is None or last <= 0:
        return None
    upside = (target / last - 1.0) if target is not None else None
    horizon = int(((facts.get("scenarios") or {}).get("horizonDays")) or 21)
    known = {
        s["id"] for s in snapshot.get("sources") or [] if isinstance(s, dict) and isinstance(s.get("id"), str)
    } | {"S4"} | {item["id"] for item in (snapshot.get("news") or {}).get("items") or []}
    model_reasons = [str(item) for item in (doc.get("summary") or "").split("；") if item.strip()]
    reasons = _clean_reasons(model_reasons, known, repairs)
    for candidate in _fallback_reasons(snapshot):
        if len(reasons) >= REASONS_NEEDED:
            break
        if candidate not in reasons and _cited(candidate, known):
            reasons.append(candidate)
    risks_pool = [
        str(risk.get("title")) + f"。{cite('S4')}"
        for risk in doc.get("risks") or []
        if isinstance(risk, dict) and risk.get("title")
    ]
    risks = [text for text in risks_pool if _cited(text, known)][:RISKS_NEEDED]
    for candidate in _fallback_risks(snapshot):
        if len(risks) >= RISKS_NEEDED:
            break
        if candidate not in risks:
            risks.append(candidate)
    parts = confidence_parts(snapshot)
    calibration_available = calibration_usable(facts)
    try:
        return exec_summary(
            rating=STANCE_TEXT.get(str(rating.get("stance")), str(rating.get("stance") or "观望")),
            target_price=target,
            horizon_days=horizon,
            upside=upside,
            confidence=compute_confidence(parts),
            confidence_basis=confidence_basis(
                parts, calibration_available=calibration_available
            ),
            reasons=reasons[:REASONS_NEEDED],
            risks=risks[:RISKS_NEEDED],
            as_of=str(snapshot.get("asOf") or "")[:40],
            depth_level=2,
        )
    except ValueError as exc:
        # 3 条凑不齐：说明这份标的数据太薄，宁可不放结论卡（上层会记 repair）。
        repairs.append(f"执行摘要未能生成：{exc}")
        return None


def key_metric_target(snapshot: dict[str, Any], doc: dict[str, Any]) -> str:
    """结论卡的目标价文本，供 `keyMetrics` 复用同一格式（避免两处形态漂移）。"""
    rating = doc.get("rating") if isinstance(doc.get("rating"), dict) else {}
    target = _finite(rating.get("targetPrice"))
    return DASH if target is None else fmt_price(target)


__all__ = [
    "CALIBRATION_REF",
    "REASONS_NEEDED",
    "RISKS_NEEDED",
    "STABILITY_REF",
    "W_CALIBRATION",
    "W_COVERAGE",
    "W_STABILITY",
    "build_exec_summary",
    "compute_confidence",
    "confidence_basis",
    "confidence_parts",
    "key_metric_target",
]
