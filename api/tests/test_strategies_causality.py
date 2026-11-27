"""AC-RD-10：六策略无前视——截断不变性，且未来数据的改动不影响历史仓位。"""

from __future__ import annotations

import pytest
from quant_series import make_series

from app.services.quant.series import PriceSeries
from app.services.quant.strategies import STRATEGIES, TRIALS, WARMUP, StrategySpec

CASES = [(spec, params) for spec in STRATEGIES for params in spec.grid]


def _perturbed(series: PriceSeries, cut: int) -> PriceSeries:
    """保持 [0, cut) 不变，把之后的价格 / 成交量整体打乱。"""
    def bend(values: list[float]) -> list[float]:
        return values[:cut] + [v * (1.7 if i % 2 else 0.4) for i, v in enumerate(values[cut:])]
    return PriceSeries(series.dates, bend(series.open), bend(series.high), bend(series.low),
                       bend(series.close), bend(series.volume))


@pytest.mark.parametrize(("spec", "params"), CASES, ids=[f"{s.id}-{p}" for s, p in CASES])
def test_truncation_invariance(spec: StrategySpec, params: tuple[float, ...]) -> None:
    series = make_series(520, seed=11)
    full = spec.run(series, params)
    assert len(full) == len(series)
    for cut in (200, 301, 450):
        assert spec.run(series.head(cut), params) == full[:cut]


@pytest.mark.parametrize(("spec", "params"), CASES, ids=[f"{s.id}-{p}" for s, p in CASES])
def test_future_changes_do_not_alter_past_positions(spec: StrategySpec, params: tuple[float, ...]) -> None:
    series = make_series(520, seed=5)
    cut = 330
    assert spec.run(_perturbed(series, cut), params)[:cut] == spec.run(series, params)[:cut]


def test_positions_are_binary_and_trial_count_is_eighteen() -> None:
    series = make_series(400, seed=3)
    for spec in STRATEGIES:
        assert len(spec.grid) == 3 and spec.default == spec.grid[1]
        assert set(spec.run(series, spec.default)) <= {0.0, 1.0}
    assert TRIALS == 18 and WARMUP == 190


def test_ma_cross_long_only_when_fast_above_slow() -> None:
    rising = PriceSeries(
        [f"d{i}" for i in range(120)], *[[100.0 + i for i in range(120)]] * 4, [1000.0] * 120,
    )
    positions = STRATEGIES[0].run(rising, (20, 60))
    assert positions[:59] == [0.0] * 59 and positions[-1] == 1.0


def test_rsi_revert_exits_after_max_hold() -> None:
    # 先急跌（RSI 触底）再缓慢爬升：触发买入后 RSI 不会快速到 hi，必须靠 20 日持有上限离场。
    closes = [100.0 - i for i in range(30)] + [70.0 + 0.05 * i for i in range(60)]
    series = PriceSeries([f"d{i}" for i in range(len(closes))], closes, closes, closes, closes,
                         [1000.0] * len(closes))
    positions = STRATEGIES[2].run(series, (14, 30, 90))
    longest = run = 0
    for value in positions:
        run = run + 1 if value else 0
        longest = max(longest, run)
    assert 0 < longest <= 20
