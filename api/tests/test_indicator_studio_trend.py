"""`group` / `trend` 契约：阈值量纲、无前值、跨组判据的纯函数面。

设计见 `docs/plans/indicator-studio/spec.md` §15.1 与 §19.1。断言一律引用
`TREND_EPSILON` 常量，**禁止在测试里硬写小数**——阈值曾写成 `1/120`，与它自己
注的「≈0.83」差 100 倍，`flat` 因此永不成立（P0-1 / R16）。
"""

from __future__ import annotations

import math

import pytest

from app.services.indicator_studio import (
    PERCENTILE_BARS,
    STUDIO,
    STUDIO_GROUPS,
    STUDIO_KEYS,
    TREND_EPSILON,
    studio_observations,
    studio_trend,
)
from app.services.market_data.base import BarRow


def synthetic_rows(count: int = 240) -> list[BarRow]:
    """与 `test_report_indicator_studio` 同一条解析式，保证夹具可复现。"""
    rows = []
    for index in range(count):
        close = 100 + 8 * math.sin(index / 7) + 3 * math.cos(index / 3) + index * 0.05
        open_price = close - 1.5 * math.sin(index / 5)
        high = max(open_price, close) + 0.6 + 0.4 * math.cos(index / 4)
        low = min(open_price, close) - 0.5 - 0.3 * math.sin(index / 6)
        volume = 1_000_000 + 250_000 * math.sin(index / 9) + 1000 * index
        rows.append(BarRow(index * 86400, open_price, high, low, close, volume))
    return rows


def test_trend_epsilon_is_percentile_step() -> None:
    """阈值 = 分位最小步长 `100 / PERCENTILE_BARS`，不是 `1 / PERCENTILE_BARS`。"""
    assert pytest.approx(100 / PERCENTILE_BARS) == TREND_EPSILON
    assert pytest.approx(0.8333, abs=1e-3) == TREND_EPSILON
    # 量纲守卫：取 1/120 会让 flat 永不成立。
    assert TREND_EPSILON > 0.1


def test_trend_flat_within_percentile_step() -> None:
    """`|Δ分位| ≤ TREND_EPSILON` → `flat`；略大于该步长 → 不再 `flat`。"""
    base = 50.0
    assert studio_trend(10.0, 10.0, base, base) == "flat"
    assert studio_trend(10.0, 9.9, base + TREND_EPSILON * 0.5, base) == "flat"
    # 升：当期分位高于上一期分位，跨过两个步长。
    assert studio_trend(10.0, 9.9, base + TREND_EPSILON * 2, base) == "rising"
    assert studio_trend(9.0, 9.9, base - TREND_EPSILON * 2, base) == "falling"


def test_trend_falls_back_to_raw_value_without_percentile() -> None:
    """无分位时按原始值差判定；相等即 `flat`，不猜方向。"""
    assert studio_trend(2.0, 2.0, None, None) == "flat"
    # 无分位时退回原始值差，阈值仍是同一个 `TREND_EPSILON`：亚步长变动判持平。
    assert studio_trend(2.0 + TREND_EPSILON * 0.5, 2.0, None, None) == "flat"
    rising = 2.0 + TREND_EPSILON * 2
    assert studio_trend(rising, 2.0, None, None) == "rising"
    assert studio_trend(2.0 - TREND_EPSILON * 2, 2.0, None, None) == "falling"


def test_trend_null_without_previous() -> None:
    """`previous` 为空 → `trend is None`，绝不猜方向。"""
    assert studio_trend(12.0, None, 55.0, 60.0) is None
    assert studio_trend(None, 12.0, None, None) is None


def test_observation_carries_group_and_trend() -> None:
    """15 项都带 `group`，且 `trend` 属于冻结的四取值集合。"""
    packet = studio_observations(synthetic_rows(), "synthetic", "CN")
    observations = packet["observations"]
    assert tuple(observations) == STUDIO_KEYS
    allowed = {"rising", "falling", "flat", None}
    for key, fact in observations.items():
        assert fact["group"] == STUDIO[key].group
        assert fact["group"] in STUDIO_GROUPS
        assert fact["trend"] in allowed, key


def test_groups_have_exactly_two_members() -> None:
    """`group` 只有两个取值：`macd/rsi14/kdjK` 不是 studio 观测，不给它们编组。"""
    assert STUDIO_GROUPS == ("风险与情绪", "量价与趋势")
    assert {item.group for item in STUDIO.values()} == set(STUDIO_GROUPS)


def test_observations_still_carry_bars_used() -> None:
    """`barsUsed` 是未裁切时参与计算的根数，前端只做文案、不做减法。"""
    rows = synthetic_rows()
    packet = studio_observations(rows, "synthetic", "CN")
    assert packet["barsUsed"] == 200
    assert packet["sourceId"] == "S15"
