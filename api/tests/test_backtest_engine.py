"""AC-RD-11/12/13/47：次日开盘成交、成本、T+1、涨跌停按板块、停牌顺延、恒多 ≈ 买入持有。"""

from __future__ import annotations

import pytest
from quant_series import flat_series, make_series

from app.services.quant.backtest import run_backtest, tradable
from app.services.quant.costs import CostModel, cost_model, limit_threshold

# 整数 bp：佣金 10、卖出印花 10、滑点 20 ⇒ 买入费率 0.001、卖出费率 0.002、滑点 0.002
COST = CostModel("X", 10, 0, 10, 20)
FREE = CostModel("X", 0, 0, 0, 0)


def _series(opens: list[float], closes: list[float]):
    return flat_series(opens, closes)


def test_round_trip_matches_hand_computation() -> None:
    series = _series([100, 100, 102, 104, 105], [100, 101, 103, 105, 106])
    run = run_backtest(series, [1, 1, 0, 0, 0], COST, None, start=1)
    buy_day = 101 / (100 * 1.002) - 1 - 0.001   # 次日（第 1 天）开盘买入，当日收盘计收益
    hold_day = 103 / 101 - 1
    sell_day = 104 * 0.998 / 103 - 1 - 0.002    # 信号后第二天开盘卖出
    assert run.returns == pytest.approx([buy_day, hold_day, sell_day, 0.0])
    assert run.weights == [1.0, 1.0, 0.0, 0.0]
    (trade,) = run.trades
    assert (trade.entry_index, trade.exit_index) == (0, 2)
    assert trade.net_return == pytest.approx((1 + buy_day) * (1 + hold_day) * (1 + sell_day) - 1)


def test_flat_strategy_earns_exactly_zero() -> None:
    series = make_series(300)
    run = run_backtest(series, [0.0] * 300, COST, None, start=190)
    assert set(run.returns) == {0.0} and run.trades == [] and run.turnover == 0


def test_always_long_differs_from_buy_and_hold_only_by_entry_cost() -> None:
    series = make_series(260)
    n, start = len(series), 190
    run = run_backtest(series, [1.0] * n, COST, None, start)
    free = run_backtest(series, [1.0] * n, FREE, None, start)
    assert run.returns[1:] == pytest.approx(free.returns[1:])
    close0, open0 = series.close[start], series.open[start]
    assert free.returns[0] == pytest.approx(close0 / open0 - 1)
    assert run.returns[0] == pytest.approx(close0 / (open0 * 1.002) - 1 - 0.001)  # 唯一的建仓成本


def test_untradable_day_defers_the_order_to_next_tradable_day() -> None:
    series = _series([100, 100, 102, 104, 105], [100, 101, 103, 105, 106])
    series.volume[1] = 0.0  # 第 1 天停牌：买单顺延到第 2 天
    run = run_backtest(series, [1, 1, 1, 1, 1], FREE, None, start=1)
    assert run.weights == [0.0, 1.0, 1.0, 1.0]
    assert run.returns[0] == 0.0
    assert run.returns[1] == pytest.approx(103 / 102 - 1)


def test_limit_up_open_blocks_buying_on_main_board_but_not_chinext() -> None:
    series = _series([100, 112, 113], [100, 113, 114])  # 第 1 天开盘较昨收 +12%
    main = run_backtest(series, [1, 1, 1], FREE, limit_threshold("600519.SH", "贵州茅台", "CN"), start=1)
    chinext = run_backtest(series, [1, 1, 1], FREE, limit_threshold("300750.SZ", "宁德时代", "CN"), start=1)
    assert main.weights == [0.0, 1.0]       # 主板：第 1 天买不到，顺延到第 2 天
    assert chinext.weights == [1.0, 1.0]    # 创业板 ±20%：+12% 跳空仍可成交


def test_limit_down_open_blocks_selling() -> None:
    series = _series([100, 100, 88, 90], [100, 100, 89, 91])  # 第 2 天开盘 -12%
    blocked = run_backtest(series, [1, 0, 0, 0], FREE, 0.098, start=1)
    assert blocked.weights == [1.0, 1.0, 0.0]  # 第 2 天卖不出，第 3 天才卖掉
    allowed = run_backtest(series, [1, 0, 0, 0], FREE, 0.198, start=1)
    assert allowed.weights == [1.0, 0.0, 0.0]


def test_tradable_requires_volume_and_respects_direction() -> None:
    series = _series([100, 111], [100, 111])
    assert tradable(series, 1, True, None)
    assert not tradable(series, 1, True, 0.098) and tradable(series, 1, False, 0.098)
    series.volume[1] = 0.0
    assert not tradable(series, 1, False, None)


def test_t_plus_one_no_round_trip_closes_before_it_opens() -> None:
    series = make_series(520, seed=9)
    from app.services.quant.strategies import STRATEGIES
    for spec in STRATEGIES:
        run = run_backtest(series, spec.run(series, spec.default), cost_model("CN"), 0.098, 190)
        assert run.t1_violations == 0
        assert all(t.exit_index is None or t.exit_index > t.entry_index for t in run.trades)


def test_fractional_target_pays_cost_only_on_the_traded_portion() -> None:
    series = _series([100, 100, 100, 100], [100, 100, 100, 100])
    run = run_backtest(series, [0.5, 0.5, 0.0, 0.0], COST, None, start=1)
    assert run.weights == [0.5, 0.5, 0.0]
    assert run.returns[0] == pytest.approx(0.5 * (100 / (100 * 1.002) - 1 - 0.001))
    assert run.turnover == pytest.approx(1.0)


@pytest.mark.parametrize(("symbol", "name", "expected"), [
    ("600519.SH", "贵州茅台", 0.098), ("000858.SZ", "五粮液", 0.098),
    ("688981.SH", "中芯国际", 0.198), ("300750.SZ", "宁德时代", 0.198), ("301000.SZ", "某创业板", 0.198),
    ("830799.BJ", "某北交所", 0.298), ("430047.BJ", "某北交所", 0.298), ("920001.BJ", "某北交所", 0.298),
    ("600001.SH", "ST某某", 0.048), ("300001.SZ", "*ST某某", 0.048),
])
def test_cn_limit_threshold_by_board(symbol: str, name: str, expected: float) -> None:
    assert limit_threshold(symbol, name, "CN") == expected


def test_hk_and_us_have_no_price_limit_and_distinct_costs() -> None:
    assert limit_threshold("0700.HK", "腾讯控股", "HK") is None
    assert limit_threshold("AAPL", "Apple Inc.", "US") is None
    assert cost_model("CN").stamp_sell_bp == 5 and cost_model("CN").stamp_buy_bp == 0
    assert cost_model("US").commission_bp == 0
    assert cost_model("HK").stamp_buy_bp == cost_model("HK").stamp_sell_bp > 0
    assert cost_model(None).market == "CN"
