"""预测校准（spec §4.4 / R-2 / R-4 / R-5）：把「命中率」升级为「校准」。

命中率不是校准。一个每期都喊「80% 概率上涨」的模型在牛市里命中率可以有 80%，却毫无
信息量；校准问的是「你说的概率，兑现了几成」。本模块只做这件事，并且**分层交付**：

L1（区间覆盖率）  复盘行已冻结 `p25/p75` 与 `p5/p95`，足以判定 50% 与 90% 两层的名义与
                  实际覆盖。每行一个布尔值，样本效率高，门槛 `MIN_REVIEWS = 8`。
L2（分箱校准）    需要**预测概率** `prob`（`freeze_rows` 本期起才写入）。产出 Brier、
                  对数损失与可靠性曲线。ECE 是分箱量，门槛 `MIN_REVIEWS_CALIBRATED = 30`。

两条禁令，违反任何一条都会造出一个「永远完美」的假指标：

1. **禁止用分位数反推概率。** 从 P25/P75 反推「落在区间内的概率是 50%」得到的是预测器
   自己声明的名义概率，拿它算 Brier 等于用答案验证答案。
2. **禁止用 L1 的数据冒充 L2。** 老报告的行里没有 `prob`，L2 必须 `available=False`，
   而不是退回覆盖率冒充校准曲线。

纯函数：只读调用方传入的复盘行，不碰 DB、不发网络请求（R-18 的数据入口约定）。
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from typing import Any

#: L1（覆盖率）样本门槛：一个布尔值一行，8 条足以看出方向性偏离。
MIN_REVIEWS = 8
#: L2（ECE / Brier）样本门槛：ECE 是分箱量，n≤10 时每箱 2 个样本，算出来是噪声。
MIN_REVIEWS_CALIBRATED = 30
#: 分箱数自适应（R-5）：n=8~39 两箱，n≥100 才五箱。箱少而每箱有样本，胜于箱多而每箱 2 个。
BINS_MIN = 2
BINS_MAX = 5
SAMPLES_PER_BIN = 20
#: ECE 视为「校准良好」的上界；超过即在一致性检查里触发 `CONFIDENCE_VS_CALIBRATION`。
ECE_TOLERANCE = 0.10
REASON_NO_PROB = "历史台账未记录预测概率（本期起开始记录）"
#: 复盘行真正被冻结的分位对 → 该层名义覆盖率（%）。`freeze_rows` 只冻结这五个分位，
#: 所以台账层面能诚实声称的层只有 50% 与 90%；80%/95% 属于 `forecast.py` 的滚动自检。
COVERAGE_LAYERS: tuple[tuple[str, str, float, str], ...] = (
    ("p25", "p75", 50.0, "P25 至 P75"),
    ("p5", "p95", 90.0, "P5 至 P95"),
)


def _finite(value: Any) -> float | None:
    """有限浮点或 `None`；布尔值不算数字（`True` 不是 1）。"""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value) if math.isfinite(value) else None


def bin_count(samples: int) -> int:
    """可靠性曲线的分箱数：随样本自适应，n=0 时返回下限（调用方已判不可得）。"""
    return max(BINS_MIN, min(BINS_MAX, samples // SAMPLES_PER_BIN))


def coverage_layers(review: Sequence[Mapping]) -> list[dict[str, Any]]:
    """L1：每层一条 `{level, nominal, actual, samples}`；样本为 0 的层不出现。

    实际覆盖率用「落在该层分位区间内的行数 / 有效行数」计算。分位缺失或非有限的行
    直接跳过——**不进分母**，否则缺数据会被读成「覆盖率极低」。
    """
    layers: list[dict[str, Any]] = []
    for low_key, high_key, nominal, _label in COVERAGE_LAYERS:
        hits, samples = 0, 0
        for row in review:
            low, high = _finite(row.get(low_key)), _finite(row.get(high_key))
            actual = _finite(row.get("actual"))
            if low is None or high is None or actual is None:
                continue
            samples += 1
            if low <= actual <= high:
                hits += 1
        if samples:
            layers.append({
                "level": nominal,
                "actual": round(hits / samples * 100.0, 2), "samples": samples,
            })
    return layers


def _realised(row: Mapping) -> bool | None:
    """情景行的方向性判定：乐观=实际收在中位数之上，悲观=之下，基准行不构成方向判据。

    基准情景的中枢价≈起点价，「是否兑现」在冻结的分位里没有判据，硬判会造成假样本，
    因此只让方向性情景进入概率对（详见 spec 新增的「实施过程发现的方案缺陷」）。
    """
    key, mid = row.get("scenarioKey"), _finite(row.get("p50"))
    actual = _finite(row.get("actual"))
    if mid is None or actual is None:
        return None
    if key == "bull":
        return actual > mid
    if key == "bear":
        return actual < mid
    return None


def scenario_pairs(review: Sequence[Mapping]) -> list[tuple[float, bool]]:
    """从复盘行抽取 `(预测概率, 是否兑现)` 对；无 `prob` 的行一律跳过。

    没有 `prob` 不是「概率为 0」，也不是「概率缺失可跳过重算」——它是**本期之前冻结的
    历史台账**，L2 对它必须整体不可得，由 `build_calibration` 统一判定。
    """
    pairs: list[tuple[float, bool]] = []
    for row in review:
        probability, realised = _finite(row.get("prob")), _realised(row)
        if probability is None or realised is None:
            continue
        pairs.append((min(1.0, max(0.0, probability)), realised))
    return pairs


def brier_score(pairs: Sequence[tuple[float, bool]]) -> float | None:
    """二元 Brier 分数：均值平方误差，0 为完美，0.25 为「恒定 0.5」的基线。"""
    if not pairs:
        return None
    return sum((probability - float(outcome)) ** 2 for probability, outcome in pairs) / len(pairs)


def log_loss(pairs: Sequence[tuple[float, bool]]) -> float | None:
    """对数损失；概率被夹到 `[1e-6, 1-1e-6]` 以免 `log(0)` 把整份报告打成异常。"""
    if not pairs:
        return None
    total = 0.0
    for probability, outcome in pairs:
        clamped = min(1.0 - 1e-6, max(1e-6, probability))
        total += -math.log(clamped if outcome else 1.0 - clamped)
    return total / len(pairs)


def reliability_curve(
    pairs: Sequence[tuple[float, bool]], bins: int | None = None
) -> dict[str, Any]:
    """可靠性曲线与 ECE：`{bins: [{predicted, actual, count}], ece}`。

    分箱按预测概率等宽切分；空箱不出现在结果里（写一个 `count=0` 的箱只会让曲线看起来
    「有数据」）。`ece` 是各箱偏差按样本量加权平均，与箱数无关，因此可以跨标的比较。
    """
    if not pairs:
        return {"bins": [], "ece": None}
    count = bins if bins is not None else bin_count(len(pairs))
    count = max(1, count)
    buckets: list[list[tuple[float, bool]]] = [[] for _ in range(count)]
    for probability, outcome in pairs:
        index = min(count - 1, int(probability * count))
        buckets[index].append((probability, outcome))
    rows: list[dict[str, Any]] = []
    ece, total = 0.0, len(pairs)
    for bucket in buckets:
        if not bucket:
            continue
        predicted = sum(p for p, _ in bucket) / len(bucket)
        actual = sum(1.0 for _, hit in bucket if hit) / len(bucket)
        rows.append({
            "predicted": round(predicted, 4),
            "actual": round(actual, 4),
            "count": len(bucket),
        })
        ece += len(bucket) / total * abs(actual - predicted)
    return {"bins": rows, "ece": round(ece, 4)}


def _unavailable(reason: str, samples: int, threshold: int, level: str) -> dict[str, Any]:
    """不可得态的唯一形状：`reason` 必填且非空，前端照原文显示（AC-D-14）。"""
    return {
        "available": False, "reason": reason, "level": level,
        "brier": None, "ece": None, "logLoss": None, "bins": [],
        "intervals": [], "samples": samples, "minSamples": threshold,
    }


def build_calibration(
    snapshot: Mapping[str, Any] | None,
    *,
    min_reviews: int = MIN_REVIEWS,
    min_reviews_calibrated: int = MIN_REVIEWS_CALIBRATED,
) -> dict[str, Any]:
    """读 `snapshot["quant"]["facts"]["ledger"]["review"]`，产出 L1 + L2 两层事实。

    Args:
        snapshot: run 工作区快照；复盘序列由接线层预先放进
            `snapshot["quant"]["facts"]["ledger"]["review"]`（R-18：本模块不碰 DB）。

    Returns:
        `{available, reason, level, brier, ece, logLoss, bins, intervals, samples,
        minSamples}`。`available` 只要**任一层**可得即为 `True`（覆盖率有用就先给读者），
        `level` 标出是哪一层拿到了数字。

    Raises:
        无。任何畸形输入都落到不可得态，绝不抛（证据阶段不许因加分项崩溃）。
    """
    quant = (snapshot or {}).get("quant")
    facts = quant.get("facts") if isinstance(quant, Mapping) else None
    ledger = facts.get("ledger") if isinstance(facts, Mapping) else None
    review = ledger.get("review") if isinstance(ledger, Mapping) else None
    rows = [row for row in review if isinstance(row, Mapping)] if isinstance(review, list) else []
    layers = coverage_layers(rows)
    if not rows:
        return _unavailable("无已到期的复盘记录，暂不给出校准结论", 0, min_reviews, "L1")
    if not layers or layers[0]["samples"] < min_reviews:
        samples = layers[0]["samples"] if layers else 0
        return _unavailable(
            f"样本不足（n={samples} < {min_reviews}），暂不给出校准结论",
            samples, min_reviews, "L1",
        )
    pairs = scenario_pairs(rows)
    l1 = {
        "available": True, "reason": None, "level": "L1",
        "brier": round(value, 4) if (value := brier_score(pairs)) is not None else None,
        "ece": None, "logLoss": None, "bins": [], "intervals": layers,
        "samples": max(layer["samples"] for layer in layers), "minSamples": min_reviews,
    }
    if not pairs:
        l1["level"] = "L1"
        l1["reason"] = REASON_NO_PROB
        return l1
    if len(pairs) < min_reviews_calibrated:
        l1["level"] = "L1"
        l1["reason"] = (
            f"预测概率样本不足（n={len(pairs)} < {min_reviews_calibrated}），"
            "暂不给出分箱校准"
        )
        l1["minSamples"] = min_reviews_calibrated
        l1["samples"] = len(pairs)
        return l1
    curve = reliability_curve(pairs)
    return {
        "available": True, "reason": None, "level": "L2",
        "brier": round(brier_score(pairs) or 0.0, 4),
        "ece": curve["ece"], "logLoss": round(log_loss(pairs) or 0.0, 4),
        "bins": curve["bins"], "intervals": layers,
        "samples": len(pairs), "minSamples": min_reviews_calibrated,
    }


__all__ = [
    "COVERAGE_LAYERS",
    "ECE_TOLERANCE",
    "MIN_REVIEWS",
    "MIN_REVIEWS_CALIBRATED",
    "bin_count",
    "brier_score",
    "build_calibration",
    "coverage_layers",
    "log_loss",
    "reliability_curve",
    "scenario_pairs",
]
