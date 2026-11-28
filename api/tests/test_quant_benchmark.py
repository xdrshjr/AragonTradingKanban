"""基准对比（spec §6.3）：缺指数数据必须返回 None，绝不合成。"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from quant_series import make_bars, make_series

from app.services.market_data.base import BarRow
from app.services.quant.benchmark import compare_benchmarks
from app.services.quant.perf_stats import equity_curve

BARS = make_bars(500)


def _equity() -> list[float]:
    """策略净值：只吃标的六成涨幅（必然跑输满仓买入持有）。"""
    closes = make_series(500).close
    returns = [closes[i] / closes[i - 1] - 1.0 for i in range(1, len(closes))]
    return equity_curve([value * 0.6 for value in returns])


def test_buy_hold_row_carries_the_contracted_keys():
    result = compare_benchmarks(_equity(), BARS)
    row = result["benchmarks"]["buy_hold"]
    assert row is not None
    assert set(row) >= {
        "cagr", "sharpe", "maxDrawdown", "excessCagr", "excessSharpe", "beta",
        "alpha",
    }
    assert row["label"] == "买入持有"
    assert row["maxDrawdown"] is None or row["maxDrawdown"] <= 0


def test_index_without_data_is_none_not_a_synthetic_stand_in():
    result = compare_benchmarks(_equity(), BARS)
    assert result["benchmarks"]["sh000300"] is None
    assert result["missing"] == ["sh000300"]
    assert "不合成指数" in result["reason"]
    assert result["available"] is True  # buy_hold 仍然可用


def test_supplied_index_bars_produce_a_full_row():
    index_bars = make_bars(500, seed=99, drift=0.0002, vol=0.010)
    result = compare_benchmarks(
        _equity(), BARS, benchmarks=("buy_hold", {"name": "sh000300", "bars": index_bars})
    )
    row = result["benchmarks"]["sh000300"]
    assert row is not None
    assert row["label"] == "沪深300"
    assert row["beta"] is not None
    assert isinstance(row["alpha"], float)


def test_a_lagging_strategy_has_negative_excess_cagr():
    result = compare_benchmarks(_equity(), BARS)
    row = result["benchmarks"]["buy_hold"]
    assert row["excessCagr"] is not None
    assert row["excessCagr"] < 0  # 策略只吃六成涨幅，必然跑输满仓


def test_beta_of_the_strategy_against_itself_is_one():
    series = make_series(500)
    closes = series.close
    returns = [closes[i] / closes[i - 1] - 1.0 for i in range(1, len(closes))]
    own = equity_curve(returns)
    result = compare_benchmarks(
        own, BARS, benchmarks=("buy_hold", {"name": "self", "bars": BARS})
    )
    assert result["benchmarks"]["self"]["beta"] == 1.0


def test_flat_benchmark_has_no_excess_and_no_alpha():
    # 真正不动的价格序列（`make_bars` 的开盘价永远带噪声，造不出平的）。
    day = 86400
    flat = [
        BarRow(1_500_000_000 + i * day, 100.0, 100.0, 100.0, 100.0, 1000.0)
        for i in range(60)
    ]
    result = compare_benchmarks(
        _equity(), flat, benchmarks=("buy_hold", {"name": "flat", "bars": flat})
    )
    hold = result["benchmarks"]["buy_hold"]
    # 价格不动 ⇒ 收益只剩买入成本（佣金 + 滑点），略为负；不是 0，也不该是 0。
    assert hold["cagr"] is not None and -0.01 < hold["cagr"] < 0.0
    assert hold["maxDrawdown"] is not None and -0.01 < hold["maxDrawdown"] <= 0.0
    # 直接提供的常价基准收益恒为 0：方差为 0，beta 无意义 ⇒ 缺值，不编 0 或 1。
    assert result["benchmarks"]["flat"]["beta"] is None
    assert result["benchmarks"]["flat"]["cagr"] == 0.0
    assert result["benchmarks"]["flat"]["sharpe"] is None


def test_without_any_benchmark_the_result_is_explicitly_unavailable():
    result = compare_benchmarks(_equity(), BARS, benchmarks=("sh000300",))
    assert result["available"] is False
    assert result["benchmarks"]["sh000300"] is None
    assert result["reason"]
