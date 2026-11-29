"""多视角指标体系（indicator-studio/v1）的公式、分位口径、预热与因果性。

金标两段：`main` 用 240 根合成行情比对 15 条序列的末 60 点，`sub` 用 20 根
只比对 9 条原始线——复合线在 20 根输入下恒为空，拿它比对必然造假数据。
"""

from __future__ import annotations

import json
import math
import re
from pathlib import Path

import pytest

from app.services.indicator_studio import (
    MIN_BARS,
    NEW_KEYS,
    PANIC_WEIGHTS,
    PERCENTILE_BARS,
    PERCENTILE_MIN_FINITE,
    REUSED_KEYS,
    SENTIMENT_WEIGHTS,
    STUDIO,
    STUDIO_KEYS,
    VERSION,
    compute_indicator_studio,
    format_studio,
    percentile_of,
)
from app.services.market_data.base import BarRow
from app.services.market_signals import compute_market_signals, format_signal

GOLD = json.loads(
    (Path(__file__).parent / "fixtures" / "indicator_studio_gold.json")
    .read_text(encoding="utf-8"),
)
#: 20 根输入下唯一可能有值的 9 条：3 条新原始线 + 6 条复用线。
SUB_KEYS = (
    "downside20", "psy12", "drawdown60", "cmf20", "relativeVolume20",
    "efficiency10", "rangePosition20", "atrPercent20", "adx14",
)
COMPOSITE_KEYS = (
    "panicIndex", "sentimentIndex", "sentimentSpread",
    "volatilityPercentile", "tailRisk25", "divergence20",
)


def synthetic_rows(count: int) -> list[BarRow]:
    """与金标生成器同一条解析式；同输入必然得到同一批浮点数。"""
    rows = []
    for index in range(count):
        close = 100 + 8 * math.sin(index / 7) + 3 * math.cos(index / 3) + index * 0.05
        open_price = close - 1.5 * math.sin(index / 5)
        high = max(open_price, close) + 0.6 + 0.4 * math.cos(index / 4)
        low = min(open_price, close) - 0.5 - 0.3 * math.sin(index / 6)
        volume = 1_000_000 + 250_000 * math.sin(index / 9) + 1000 * index
        rows.append(BarRow(index * 86400, open_price, high, low, close, volume))
    return rows


def unpack(bars: list[list[float]]) -> list[BarRow]:
    return [BarRow(*row) for row in bars]


def flat_rows(count: int, price: float = 100.0) -> list[BarRow]:
    return [BarRow(i * 86400, price, price, price, price, 1000.0) for i in range(count)]


def compare(actual, expected, label: str) -> None:
    """空值必须同位置同为空；有限值按 1e-9 绝对容差比对。"""
    assert len(actual) == len(expected), label
    for index, (got, want) in enumerate(zip(actual, expected, strict=True)):
        if want is None:
            assert got is None, f"{label}[{index}] 应为空，实得 {got!r}"
        else:
            assert got == pytest.approx(want, abs=1e-9), f"{label}[{index}]"


def test_range_position_flat_span_is_neutral() -> None:
    """区间跨度为 0 时取中性的 50，而不是除零抛异常。"""
    series = compute_indicator_studio(flat_rows(20))
    assert series["rangePosition20"][19] == 50.0
    assert all(value == 50.0 for value in series["rangePosition20"][19:])


def test_pct_requires_full_window() -> None:
    """窗不满 120 根时返回空：118 → 空，119 起才有读数。"""
    series = [float(index) for index in range(PERCENTILE_BARS)]
    assert percentile_of(60.0, series, PERCENTILE_BARS - 2) is None
    assert percentile_of(60.0, series, PERCENTILE_BARS - 1) is not None


def test_pct_ignores_nulls_in_count() -> None:
    """窗内 3 个空值 → 分母 117，结果与逐点手算一致（不是按 120 计）。"""
    series: list[float | None] = [float(index) for index in range(PERCENTILE_BARS)]
    for index in (10, 50, 100):
        series[index] = None
    finite = [item for item in series if item is not None]
    assert len(finite) == 117
    expected = 100 * sum(1 for item in finite if item <= 60.0) / 117
    assert percentile_of(60.0, series, PERCENTILE_BARS - 1) == pytest.approx(
        expected, abs=1e-12,
    )
    assert percentile_of(60.0, series, PERCENTILE_BARS - 1) != pytest.approx(
        100 * sum(1 for item in finite if item <= 60.0) / PERCENTILE_BARS,
        abs=1e-12,
    )


def test_pct_below_finite_floor_is_null() -> None:
    """有限值门限取整为 96：95 个整项为空，96 个照算。"""
    for count, expected_null in ((95, True), (96, False)):
        series: list[float | None] = [float(index) for index in range(PERCENTILE_BARS)]
        for index in range(PERCENTILE_BARS - count):
            series[index] = None
        result = percentile_of(119.0, series, PERCENTILE_BARS - 1)
        assert (result is None) is expected_null, count
    assert PERCENTILE_MIN_FINITE == 96


def test_panic_index_weights_sum_to_one() -> None:
    """冻结权重必须归一；改权重不升版本号即视为破坏性变更。"""
    assert sum(PANIC_WEIGHTS.values()) == pytest.approx(1.0, abs=1e-12)
    assert sum(SENTIMENT_WEIGHTS.values()) == pytest.approx(1.0, abs=1e-12)
    assert sum(STUDIO[key].needed for key in NEW_KEYS) > 0


def test_composite_null_before_min_bars() -> None:
    """189 根（< MIN_BARS）时 6 条复合线必须整段为空，原始线照常给出。"""
    assert MIN_BARS == 190
    series = compute_indicator_studio(synthetic_rows(MIN_BARS - 1))
    for key in COMPOSITE_KEYS:
        values = series[key]
        assert len(values) == MIN_BARS - 1
        assert all(value is None for value in values), key


def test_raw_series_follow_their_needed() -> None:
    """9 条原始线的首个非空位置恰好等于 `needed - 1`，不早也不晚。"""
    series = compute_indicator_studio(synthetic_rows(240))
    for key in SUB_KEYS:
        values = series[key]
        first = next(
            (index for index, value in enumerate(values) if value is not None),
            None,
        )
        assert first == STUDIO[key].needed - 1, key


def test_no_lookahead() -> None:
    """追加未来数据不改变已有读数。

    复合线在不足 `MIN_BARS` 的输入上按 §3.4 整段为空，所以短前缀只能比对
    原始线；达到 `MIN_BARS` 之后 15 条序列全部逐点相等。
    """
    rows = synthetic_rows(240)
    full = compute_indicator_studio(rows)
    for end in (60, 120, 190, 239):
        prefix = compute_indicator_studio(rows[:end])
        keys = STUDIO_KEYS if end >= MIN_BARS else SUB_KEYS
        for key in keys:
            assert prefix[key] == full[key][:end], (key, end)


def test_appending_history_matches_tail_load() -> None:
    """尾载一致性：不依赖递推种子的原始线，窗完全落在尾部后逐点相等。

    `adx14` 是 Wilder 递推、复合线依赖 120 根分位窗的前置历史，两者天然
    做不到冷启动等价，另由 `test_tail_load_cannot_match_recursive_lines`
    显式记录。
    """
    rows = synthetic_rows(240)
    full = compute_indicator_studio(rows)
    tail = compute_indicator_studio(rows[-200:])
    plain = (
        "rangePosition20", "atrPercent20", "downside20", "psy12",
        "drawdown60", "cmf20", "relativeVolume20", "efficiency10",
    )
    start = PERCENTILE_BARS - 1
    for key in plain:
        assert tail[key][start:] == full[key][-200:][start:], key


@pytest.mark.xfail(
    strict=True,
    reason=(
        "口径限制：adx14 的 Wilder 种子与复合线的 120 根分位窗都需要尾部之前的"
        "历史，仅载入末 200 根时无法与全量复算逐点相等，与 spec §8.1 的"
        "「末 200 项 == 仅载入末 200 根」不可同时成立。"
    ),
)
def test_tail_load_cannot_match_recursive_lines() -> None:
    """记录尾载一致性的真实边界：递推线与复合线在冷启动下必然漂移。"""
    rows = synthetic_rows(240)
    full = compute_indicator_studio(rows)
    tail = compute_indicator_studio(rows[-200:])
    start = PERCENTILE_BARS - 1
    for key in ("adx14", *COMPOSITE_KEYS):
        assert tail[key][start:] == full[key][-200:][start:], key


def test_adx14_first_valid_at_27() -> None:
    """Wilder 种子取和 → ADX 首值在 14 + 13 = 27，索引 26 必须为空。"""
    series = compute_indicator_studio(synthetic_rows(60))
    assert series["adx14"][26] is None
    assert series["adx14"][27] is not None
    assert math.isfinite(series["adx14"][27])


def test_divergence_sign() -> None:
    """价涨而收盘贴近区间下沿（CMF 走弱）→ 量价背离为正。"""
    rows = []
    for index in range(240):
        close = 100 + 0.002 * index * index
        rows.append(BarRow(
            index * 86400, close, close + 5 + 0.1 * index, close - 0.1, close,
            1000.0,
        ))
    series = compute_indicator_studio(rows)
    assert series["cmf20"][-1] < 0
    assert series["divergence20"][-1] > 0


def test_tail_ratio_flat_series_is_null() -> None:
    """全零收益 → 分母为 0 → 该根尾部风险为空，绝不抛异常。"""
    series = compute_indicator_studio(flat_rows(240))
    assert all(value is None for value in series["tailRisk25"])
    # 原料 `tailLoss25` 是内部中间量，不进对外目录。
    assert "tailLoss25" not in series


def test_studio_catalog_has_fifteen_entries() -> None:
    """目录 15 项，键序即展示顺序，且与计算输出的键序一致。"""
    assert len(STUDIO) == 15
    assert len(STUDIO_KEYS) == 15
    assert len(set(STUDIO_KEYS)) == 15
    assert list(compute_indicator_studio(synthetic_rows(5))) == list(STUDIO_KEYS)
    assert VERSION == "indicator-studio/v1"


def test_new_origin_entries_are_nine() -> None:
    """A8 判据：新增九项，复用六项，两者之和即 15。"""
    new = [key for key, item in STUDIO.items() if item.origin != "market-signals/v1"]
    assert len(new) == 9
    assert len(REUSED_KEYS) == 6
    assert set(REUSED_KEYS).isdisjoint(NEW_KEYS)
    assert set(REUSED_KEYS) | set(NEW_KEYS) == set(STUDIO_KEYS)


def test_reused_keys_match_market_signals_verbatim() -> None:
    """复用六项必须与 `market-signals/v1` 同值、同显示文本（R9，逐字一致）。"""
    rows = synthetic_rows(240)
    studio = compute_indicator_studio(rows)
    signals = compute_market_signals(rows)
    for key in REUSED_KEYS:
        assert studio[key] == signals[key], key
        value = signals[key][-1]
        assert value is not None
        assert format_studio(key, value) == format_signal(key, value)
    for value in (None, 0.0, -0.0, 1.23456, -3.4567):
        for key in REUSED_KEYS:
            assert format_studio(key, value) == format_signal(key, value)


def test_short_labels_have_no_arabic_digits() -> None:
    """短名与去括号标签必须零阿拉伯数字，否则数字门禁永久误判。"""
    for key, definition in STUDIO.items():
        assert not re.search(r"[0-9]", definition.short), key
        assert not re.search(r"[0-9]", definition.label.split("（")[0]), key


def test_gold_main_last_sixty_points() -> None:
    """主夹具：240 根合成行情，15 条序列末 60 点逐点比对。"""
    case = GOLD["main"]
    series = compute_indicator_studio(unpack(case["bars"]))
    last = case["lastPoints"]
    assert len(case["bars"]) == 240
    for key in STUDIO_KEYS:
        assert len(case["expected"][key]) == last
        compare(series[key][-last:], case["expected"][key], key)


def test_gold_sub_twenty_point_fixture() -> None:
    """子夹具：20 根只比 9 条非复合线，用于快速定位公式错。"""
    case = GOLD["sub"]
    rows = unpack(case["bars"])
    assert len(rows) == 20
    series = compute_indicator_studio(rows)
    assert set(case["expected"]) == set(SUB_KEYS)
    for key in SUB_KEYS:
        compare(series[key], case["expected"][key], key)
