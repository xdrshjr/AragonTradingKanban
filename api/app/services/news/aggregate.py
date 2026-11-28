"""时间衰减、可信度加权、情绪指数与要点选择（§5.7）。纯函数。"""

from __future__ import annotations

from collections import defaultdict
from datetime import UTC, datetime, timedelta
from typing import Any

from .classify import event_coef, event_label
from .grading import grade_weight
from .models import NewsItem

SENTIMENT_HALF_LIFE_DAYS = 7.0
IMPORTANCE_HALF_LIFE_DAYS = 14.0
SHRINKAGE = 3.0
FUSION_MIN_KEPT = 5
FUSION_MIN_N_EFF = 3.0

#: 等级权重的参照基准（= B 级权重，0.25）。见 `grade_factor`：
#: 重要度的既有公式与既有用例都以"聚合源"为基线，所以放大倍数按 B 归一，
#: 而不是直接把 `grade_weight` 乘进去（那会让全体重要度同时缩到 1/4）。
GRADE_REFERENCE = grade_weight("B")


def age_days(as_of_ts: int, published_at: int) -> int:
    """`floor((asOf − published)/86400)`，未来时间戳（时钟偏差）按 0 天算。"""
    return max(0, (as_of_ts - published_at) // 86400)


def sentiment_index(items: list[NewsItem], as_of_ts: int) -> tuple[float | None, float]:
    """(SI, n_eff)。SI = SI_raw × n_eff/(n_eff+3)：两条消息不会给出 ±0.9 的“强情绪”。"""
    weights = [
        0.5 ** (age_days(as_of_ts, item.published_at) / SENTIMENT_HALF_LIFE_DAYS) * item.credibility
        for item in items
    ]
    total = sum(weights)
    if not items or total <= 0:
        return None, 0.0
    raw = sum(w * item.sentiment for w, item in zip(weights, items, strict=True)) / total
    n_eff = total ** 2 / sum(w * w for w in weights)
    return raw * n_eff / (n_eff + SHRINKAGE), n_eff


def grade_factor(item: NewsItem) -> float:
    """来源等级的放大倍数，**以聚合源（B 级）为 1.0 基准**（§4.1 的 aggregate 计权）。

    为什么按 B 归一而不是直接乘 `grade_weight`：既有公式与 `test_importance_formula`
    都以"一条聚合源资讯"为单位 1。直接乘 0.25 会让全体重要度同时缩到 1/4，
    排序不变但绝对值的含义变了（门槛、阈值、截图全部对不上）。
    按 B 归一时：S = 4.0、A = 2.4、B = 1.0 —— 相对次序与契约权重严格一致（4:2.4:1
    == 1.0:0.6:0.25），而基线与既有语义都不动。
    """
    level = str(getattr(item, "grade", "B") or "B").strip().upper()
    return grade_weight(level) / GRADE_REFERENCE if GRADE_REFERENCE else 1.0


def importance(item: NewsItem, as_of_ts: int) -> float:
    """credibility × 衰减 × (0.5+|s|) × 事件系数 × 去重加成 × 等级倍数。"""
    return (
        item.credibility
        * 0.5 ** (age_days(as_of_ts, item.published_at) / IMPORTANCE_HALF_LIFE_DAYS)
        * (0.5 + abs(item.sentiment))
        * event_coef(item.event)
        * (1 + 0.1 * min(item.dup_count, 5))
        * grade_factor(item)
    )


def select_top(items: list[NewsItem], as_of_ts: int, keep: int) -> list[NewsItem]:
    """按重要度降序取前 `keep` 条；同分按更近、再按 key，保证确定性。"""
    ranked = sorted(items, key=lambda it: (-importance(it, as_of_ts), -it.published_at, it.key))
    return ranked[:keep]


def recent_baseline(items: list[NewsItem], as_of_ts: int) -> tuple[int, float | None]:
    """(近 7 日条数, 对前 23 日按 7 日折算基线的比值)。基线为 0 时比值为 None（“基线为空”）。"""
    recent = sum(1 for item in items if age_days(as_of_ts, item.published_at) < 7)
    earlier = sum(1 for item in items if 7 <= age_days(as_of_ts, item.published_at) < 30)
    baseline = earlier * 7 / 23
    return recent, (recent / baseline if baseline > 0 else None)


def event_distribution(items: list[NewsItem]) -> list[dict[str, Any]]:
    grouped: dict[str, list[float]] = defaultdict(list)
    for item in items:
        grouped[item.event].append(item.sentiment)
    rows = [
        {"id": event_id, "label": event_label(event_id), "count": len(values),
         "avgSentiment": round(sum(values) / len(values), 2)}
        for event_id, values in grouped.items()
    ]
    return sorted(rows, key=lambda row: (-row["count"], row["id"]))


def daily_series(
    items: list[NewsItem], as_of: datetime, window_days: int, offset_hours: int,
) -> list[dict[str, Any]]:
    """逐日情绪（不做时间衰减）；无新闻日为 None，**不插值**。"""
    shift = timedelta(hours=offset_hours)
    today = (as_of.astimezone(UTC) + shift).date()
    sums: dict[str, list[float]] = defaultdict(lambda: [0.0, 0.0])
    for item in items:
        day = (datetime.fromtimestamp(item.published_at, tz=UTC) + shift).date().isoformat()
        sums[day][0] += item.credibility * item.sentiment
        sums[day][1] += item.credibility
    out: list[dict[str, Any]] = []
    for back in range(window_days - 1, -1, -1):
        day = (today - timedelta(days=back)).isoformat()
        num, den = sums.get(day, (0.0, 0.0))
        out.append({"date": day, "si": round(num / den, 2) if den > 0 else None})
    return out


def fusion_eligible(*, demo: bool, kept: int, n_eff: float) -> bool:
    """非合成 且 kept ≥ 5 且 n_eff ≥ 3；否则综合评分里“资讯情绪”记“数据不足”。"""
    return not demo and kept >= FUSION_MIN_KEPT and n_eff >= FUSION_MIN_N_EFF


def build_stats(
    items: list[NewsItem], as_of_ts: int, *, counts: dict[str, int], announcements_seen: bool,
) -> dict[str, Any]:
    """`stats` 契约（impl-contract §1）。全部数值已按展示精度取整。"""
    si, n_eff = sentiment_index(items, as_of_ts)
    n7, ratio = recent_baseline(items, as_of_ts)
    announcements = sum(1 for item in items if item.kind == "announcement")
    share = round(announcements / len(items) * 100, 1) if items and announcements_seen else None
    return {
        **counts,
        "kept": len(items),
        "si": None if si is None else round(si, 2),
        "nEff": round(n_eff, 1),
        "n7": n7,
        "baselineRatio": None if ratio is None else round(ratio, 1),
        "announcementShare": share,
        "eventTypes": len({item.event for item in items}),
    }
