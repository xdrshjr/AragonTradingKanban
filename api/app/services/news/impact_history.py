"""资讯影响路径个体化（spec §4.1 / R-3 / R-19）：把模板推理换成这只股票的经验事实。

读者看到的应该是「本股在近 N 次同类事件中 T+5 平均超额 +3.2%、胜率 4/5」，而不是
「降息 → 利好成长股」。

**数据来源修正（R-3）**：不在 `news/archive.py` 里检索历史事件——它的 `LOOKBACK_DAYS = 7`
且事件研究缓存 TTL 也是 7 天，任意时点上同一 `event_key` 几乎不可能凑出 5 个样本，
那样这个模块上线即恒为「样本不足」。改为从**价格序列 + 已归档事件清单**自建样本：
样本量随可回看的历史长度增长，而不是随 7 天窗口。

**「超额」必须有基准（R-19）**：`run_event_study(market_bars=None)` 算的是**绝对收益**。
拿不到基准时文案必须降级为「绝对收益」——数字没错但标签错了同样误导。

纯函数：只读调用方传入的快照与事件清单。
"""

from __future__ import annotations

import math
from collections.abc import Callable, Mapping, Sequence
from typing import Any

#: 每类事件的最小样本数；不足即不给数字（沿用 `report_pro_event_study_min_n` 的语义）。
MIN_SAMPLES = 5
#: 统计期限（交易日）：一周 / 一月 / 一季。
HORIZONS: tuple[tuple[int, str], ...] = ((5, "t1"), (21, "t5"), (63, "t20"))
#: 参与聚合的事件类型上限：报告版面有限，按样本量取前几名。
MAX_EVENTS = 6


def _finite(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value) if math.isfinite(value) else None


def _event_list(snapshot: Mapping[str, Any]) -> list[tuple[str, Any]]:
    """从快照取 `[(event_key, date), ...]`；任何畸形条目跳过而不是整块失败。

    优先读 `snapshot["news"]["events"]`（归档条目已带 `eventKey`），退到
    `snapshot["news"]["items"]` 里已分类的条目。
    """
    news = snapshot.get("news")
    if not isinstance(news, Mapping):
        return []
    events: list[tuple[str, Any]] = []
    for key in ("events", "items"):
        for row in news.get(key) or []:
            if not isinstance(row, Mapping):
                continue
            event_key = row.get("eventKey") or row.get("event_key")
            day = row.get("date") or row.get("publishedAt") or row.get("published")
            if isinstance(event_key, str) and event_key and day:
                events.append((event_key, day))
    return events


def _market_bars(snapshot: Mapping[str, Any]) -> list[Any]:
    """基准日线：`snapshot["indexBars"]`（接线层放入）或同业篮子的第一条。"""
    for key in ("indexBars", "benchmarkBars"):
        value = snapshot.get(key)
        if isinstance(value, Sequence) and not isinstance(value, (str, bytes)) and value:
            return list(value)
    return []


def _windows(group: Mapping[str, Any]) -> dict[str, dict[str, Any]]:
    """把 `event_study` 的 `horizons` 键（"5"/"21"/"63"）映射成 `t1/t5/t20`。"""
    source = group.get("horizons")
    if not isinstance(source, Mapping):
        source = {}
    windows: dict[str, dict[str, Any]] = {}
    for days, label in HORIZONS:
        row = source.get(str(days)) or {}
        windows[label] = {
            "days": days,
            "mean": _finite(row.get("mean")),
            "median": _finite(row.get("median")),
            "hitRate": _finite(row.get("hitRate")),
            "n": int(row.get("n") or 0),
            "available": bool(row.get("available")),
        } if isinstance(row, Mapping) else {"days": days, "mean": None, "median": None,
                                            "hitRate": None, "n": 0, "available": False}
    return windows


def _entry(group: Mapping[str, Any], min_samples: int) -> dict[str, Any]:
    windows = _windows(group)
    samples = max((block["n"] for block in windows.values()), default=0)
    main = windows.get("t5") or {}
    return {
        "samples": samples,
        "windows": windows,
        "hitRate": main.get("hitRate"),
        "medianAbnormal": main.get("median"),
        "insufficient": samples < min_samples,
    }


def build_impact_history(
    snapshot: Mapping[str, Any],
    *,
    event_study_fn: Callable[..., dict[str, Any]] | None = None,
    min_samples: int = MIN_SAMPLES,
    layer: str = "L2",
) -> dict[str, Any]:
    """按 `event_key` 聚合历史同类事件的响应分布。

    Args:
        snapshot: run 快照；读 `news`（事件清单）与 `indexBars`（超额收益的基准）。
        event_study_fn: 事件研究实现，由接线层注入。**本包不 import `quant`**：
            `quant` 与 `news` 是并列的数据域，跨域导入会破坏既有分层
            （`test_depth_contracts` 守着这条）。注入缺失时如实降级。
        min_samples: 每类事件的最小样本数，不足则只给「样本不足（N=X）」。
        layer: 事件样本来源层，透传给 `event_study`。

    Returns:
        `{available, reason, byEvent, minSamples, coverage, benchmark, benchmarkText}`。
        `benchmarkText` 是「超额收益 / 绝对收益」的措辞真源——文案不得自行假设（R-19）。

    Raises:
        无。事件研究失败一律落到不可用态。
    """
    events = _event_list(snapshot)
    market = _market_bars(snapshot)
    quant = snapshot.get("quant")
    quant_facts = quant.get("facts") if isinstance(quant, Mapping) else None
    has_quant_facts = isinstance(quant_facts, Mapping)
    if event_study_fn is None:
        return {
            "available": False,
            "reason": (
                f"影响路径个体化未接入事件研究实现（n=0 < {min_samples}，"
                f"待评估事件 {len(events)} 条），按通用逻辑给出"
            ),
            "byEvent": {}, "minSamples": min_samples,
            "coverage": {"matched": 0, "total": len(events)},
            "benchmark": "none", "benchmarkText": "绝对收益",
        }
    if not events or not has_quant_facts:
        return {
            "available": False,
            "reason": "暂无可比历史事件样本（n=0），资讯影响路径按通用逻辑给出",
            "byEvent": {}, "minSamples": min_samples,
            "coverage": {"matched": 0, "total": len(events)}, "benchmark": "none",
            "benchmarkText": "超额收益",
        }
    result = event_study_fn(
        _bars(snapshot), events, horizons=tuple(days for days, _ in HORIZONS),
        min_n=min_samples, market_bars=market or None, layer=layer,
    )
    by_event = {
        str(group.get("key")): _entry(group, min_samples)
        for group in result.get("groups") or []
        if isinstance(group, Mapping) and group.get("key")
    }
    ranked = sorted(by_event.items(), key=lambda item: -item[1]["samples"])[:MAX_EVENTS]
    benchmark = str(result.get("benchmark") or "none")
    if not ranked:
        return {
            "available": False, "reason": result.get("reason") or "事件研究未产出可用分组",
            "byEvent": {}, "minSamples": min_samples,
            "coverage": {"matched": 0, "total": len(events)}, "benchmark": benchmark,
            "benchmarkText": "超额收益" if benchmark == "market" else "绝对收益",
        }
    return {
        "available": True, "reason": None, "byEvent": dict(ranked),
        "minSamples": min_samples,
        "coverage": {
            "matched": sum(1 for _, item in ranked if not item["insufficient"]),
            "total": len(ranked),
        },
        "benchmark": benchmark,
        "benchmarkText": "超额收益" if benchmark == "market" else "绝对收益",
        "benchmarkReason": result.get("benchmarkReason"),
    }


def _bars(snapshot: Mapping[str, Any]) -> list[Any]:
    """日线：接线层把 `BarRow` 列表放在 `snapshot["bars"]`（本模块不碰 DB）。"""
    value = snapshot.get("bars")
    return list(value) if isinstance(value, Sequence) and not isinstance(value, (str, bytes)) else []


__all__ = ["HORIZONS", "MAX_EVENTS", "MIN_SAMPLES", "build_impact_history"]
