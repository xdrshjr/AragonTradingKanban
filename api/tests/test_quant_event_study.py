"""历史同类事件响应（spec §4.3；AC-PR-10）。

这块最容易出两种错，两个都必须被看见：

1. **前视偏差**：事件日的 K 线本身不能进 CAR。盘后在当日发布的纪要，其价格反应
   发生在下一个交易日；若把事件当日算进 t0，等于用"消息前的收盘价"证明"消息有效"。
2. **样本不足编数**：n < min_n 时必须返回 `available: False`，且 `reason` 里带
   **真实 n** 与所处层级（L1/L2/L3），不允许把 2 条事件凑成一列均值。
"""

from __future__ import annotations

import json
import random
from datetime import date

import pytest

from app.services.market_data.base import BarRow, _session_date
from app.services.quant import event_study as E

DAY = 86400
START_TS = 1_500_000_000


def _bars(count: int = 400, seed: int = 3, drift: float = 0.0, vol: float = 0.01) -> list[BarRow]:
    """确定性随机游走；收益有波动，t 值才有定义（常数收益会让方差为 0）。"""
    rng = random.Random(seed)
    price, rows = 100.0, []
    for index in range(count):
        previous = price
        price = previous * (1.0 + drift + rng.gauss(0.0, vol))
        rows.append(BarRow(START_TS + index * DAY, previous, max(previous, price),
                           min(previous, price), price, 1_000_000.0))
    return rows


def _event_day(bars: list[BarRow], index: int) -> str:
    """第 `index` 根 K 线的会话日（事件日就记在这一天）。"""
    return _session_date(bars[index].ts, None).isoformat()


def _jump_bars(count: int = 400, jump_index: int = 160, factor: float = 1.10) -> list[BarRow]:
    """前 `jump_index` 根价格不动，第 `jump_index` 根一次性跳 `factor`，之后仍不动。"""
    return _multi_jump_bars(count, {jump_index: factor})


def _multi_jump_bars(count: int, jumps: dict[int, float]) -> list[BarRow]:
    """在若干指定下标上一次性跳价（其余交易日价格不动）；用来造多个"事件后跳变"样本。"""
    price, rows = 100.0, []
    for index in range(count):
        previous = price
        if index in jumps:
            price = previous * jumps[index]
        rows.append(BarRow(START_TS + index * DAY, previous, max(previous, price),
                           min(previous, price), price, 1_000_000.0))
    return rows


def _car(doc: dict, horizon: str = "1") -> dict:
    return doc["groups"][0]["horizons"][horizon]


def test_t0_is_the_first_trading_day_strictly_after_the_event_day():
    assert E.T0_RULE == "事件日之后第一个交易日（发布在当日收盘后即顺延一日，防前视偏差）"
    doc = E.run_event_study(_bars(), [("earnings", _event_day(_bars(), 150))], horizons=(1,),
                            est_window=60, min_n=2)
    assert doc["t0Rule"] == E.T0_RULE


def test_a_jump_on_the_day_after_the_event_is_captured_by_car_one():
    """事件记在第 159 根（收盘后发布）⇒ t0 = 第 160 根，跳变必须落进 CAR_1。"""
    bars = _multi_jump_bars(400, {160: 1.10, 300: 1.10})
    events = [("earnings", _event_day(bars, 159)), ("earnings", _event_day(bars, 299))]
    doc = E.run_event_study(bars, events, horizons=(1, 5), est_window=60, min_n=2)
    assert _car(doc)["mean"] == pytest.approx(0.10, abs=0.01)


def test_the_same_jump_is_excluded_when_the_event_day_is_the_jump_day():
    """事件记在跳变当天 ⇒ t0 顺延到下一根，跳变被排除，CAR_1 ≈ 0（防前视偏差）。

    "≈0" 的余量来自去均值口径本身：平坦窗口下 CAR_1 = -mean(est_window)，
    量级是 1e-3，与 10% 的跳变相差两个数量级，足以区分两种口径。
    """
    bars = _multi_jump_bars(400, {160: 1.10, 300: 1.10})
    events = [("earnings", _event_day(bars, 160)), ("earnings", _event_day(bars, 300))]
    doc = E.run_event_study(bars, events, horizons=(1,), est_window=60, min_n=2)
    assert abs(_car(doc)["mean"]) < 0.01


def test_event_day_and_day_after_give_opposite_car_one():
    """同一份数据、只挪动事件日记一天，CAR_1 从 +10% 变 ≈0——这就是前视偏差的量化。"""
    bars = _multi_jump_bars(400, {160: 1.10, 300: 1.10})
    before = E.run_event_study(
        bars, [("earnings", _event_day(bars, 159)), ("earnings", _event_day(bars, 299))],
        horizons=(1,), est_window=60, min_n=2)
    on_the_day = E.run_event_study(
        bars, [("earnings", _event_day(bars, 160)), ("earnings", _event_day(bars, 300))],
        horizons=(1,), est_window=60, min_n=2)
    assert _car(before)["mean"] == pytest.approx(0.10, abs=0.01)
    assert abs(_car(on_the_day)["mean"]) < 0.01


def test_two_day_horizon_keeps_the_jump_moved_one_day_later():
    """跳变后价格不动：CAR_2 应等于 CAR_1（跳变只发生一次，不重复计入）。"""
    bars = _multi_jump_bars(400, {160: 1.10, 300: 1.10})
    events = [("earnings", _event_day(bars, 159)), ("earnings", _event_day(bars, 299))]
    doc = E.run_event_study(bars, events, horizons=(1, 2), est_window=60, min_n=2)
    assert _car(doc, "2")["mean"] == pytest.approx(_car(doc, "1")["mean"], abs=1e-9)


def test_insufficient_sample_returns_available_false_with_real_n_and_layer():
    bars = _bars()
    events = [("earnings", _event_day(bars, index)) for index in (140, 180)]
    doc = E.run_event_study(bars, events, horizons=(5,), est_window=60, min_n=5, layer="L2")
    assert doc["available"] is False
    assert "n=2" in doc["reason"] and "< 5" in doc["reason"] and "L2" in doc["reason"]
    assert doc["layer"] == "L2" and doc["groups"][0]["n"] == 2
    block = _car(doc, "5")
    assert block["available"] is False and "n=2" in block["reason"] and "L2" in block["reason"]


def test_no_events_is_layer_three_with_an_honest_reason():
    doc = E.run_event_study(_bars(), [], horizons=(5,), est_window=60)
    assert doc["available"] is False and doc["layer"] == "L3"
    assert "n=0" in doc["reason"] and "L3" in doc["reason"]
    assert doc["groups"] == [] and doc["horizons"] == {}


def test_layer_flag_is_never_trusted_when_there_are_no_events():
    doc = E.run_event_study(_bars(), [], layer="L1")
    assert doc["layer"] == "L3"


def test_enough_samples_produce_mean_median_hit_rate_and_t_stat():
    bars = _bars(400)
    events = [("earnings", _event_day(bars, index)) for index in (150, 190, 230, 270, 310, 350)]
    doc = E.run_event_study(bars, events, horizons=(1, 5, 20), est_window=60, min_n=5)
    assert doc["available"] is True and doc["layer"] == "L2"
    block = doc["horizons"]["5"]
    assert set(block) >= {"h", "available", "n", "mean", "median", "hitRate", "tStat"}
    assert block["n"] == 6
    for key in ("mean", "median", "hitRate", "tStat"):
        assert block[key] is not None, key
    assert 0.0 <= block["hitRate"] <= 1.0
    assert block["median"] <= max(block["mean"], 0.0) + abs(block["mean"]) + 1.0


def test_car_equals_the_sum_of_abnormal_returns():
    """CAR_h 的定义可复核：`AR = r - mean(r, est_window)`，`CAR_h = Σ AR`。"""
    bars = _bars(400)
    horizon = 5
    indices = (200, 320)
    doc = E.run_event_study(bars, [("earnings", _event_day(bars, index)) for index in indices],
                            horizons=(horizon,), est_window=60, min_n=2)
    series = [b / a - 1.0 for a, b in zip([bar.close for bar in bars],
                                          [bar.close for bar in bars][1:], strict=False)]
    expected = []
    for index in indices:
        # 事件日记在第 index 根 ⇒ t0 = index + 1；t0 的收益是 series[index]
        estimation = series[index - 60:index]
        centre = sum(estimation) / len(estimation)
        expected.append(sum(series[index + offset] - centre for offset in range(horizon)))
    assert _car(doc, str(horizon))["mean"] == pytest.approx(sum(expected) / len(expected), abs=1e-6)


def test_benchmark_market_overrides_the_demeaned_fallback():
    """恒定收益序列上口径差异可以按算式核对：标的比市场每日多 0.1%。"""
    bars = _bars(400, drift=0.002, vol=0.0)
    market = _bars(400, drift=0.001, vol=0.0, seed=9)
    events = [("earnings", _event_day(bars, index)) for index in (150, 190, 230, 270, 310, 350)]
    with_market = E.run_event_study(bars, events, horizons=(5,), est_window=60, min_n=5,
                                    market_bars=market)
    demeaned = E.run_event_study(bars, events, horizons=(5,), est_window=60, min_n=5)
    assert with_market["benchmark"] == "market" and demeaned["benchmark"] == "demeaned"
    assert "benchmarkReason" not in with_market and "退化为去均值" in demeaned["benchmarkReason"]
    assert with_market["horizons"]["5"]["mean"] == pytest.approx(0.005, abs=1e-9)
    assert abs(demeaned["horizons"]["5"]["mean"]) < 1e-9  # 恒定收益在去均值口径下超额恒为 0


def test_partial_market_alignment_degrades_to_demeaned_with_a_reason():
    bars = _bars(400)
    market = _bars(120, seed=9)  # 与标的的交易日几乎不重叠
    events = [("earnings", _event_day(bars, index)) for index in (150, 190, 230, 270, 310, 350)]
    doc = E.run_event_study(bars, events, horizons=(5,), est_window=60, min_n=5, market_bars=market)
    assert doc["benchmark"] == "demeaned" and "覆盖率" in doc["benchmarkReason"]


def test_events_before_the_estimation_window_are_skipped_not_faked():
    bars = _bars(300)
    doc = E.run_event_study(bars, [("earnings", _event_day(bars, 5))], horizons=(5,),
                            est_window=60, min_n=2)
    assert doc["skipped"] == 1 and doc["groups"] == []
    assert doc["available"] is False and "n=0" in doc["reason"]


def test_grouping_is_per_event_key_not_pooled():
    bars = _bars(400)
    events = ([("earnings", _event_day(bars, index)) for index in (150, 190, 230, 270, 310, 350)]
              + [("mna", _event_day(bars, 160)), ("mna", _event_day(bars, 200))])
    doc = E.run_event_study(bars, events, horizons=(5,), est_window=60, min_n=5)
    assert [group["eventKey"] for group in doc["groups"]] == ["earnings", "mna"]
    assert doc["groups"][1]["available"] is False and doc["groups"][1]["n"] == 2


def test_invalid_arguments_raise():
    with pytest.raises(ValueError, match="horizons"):
        E.run_event_study(_bars(100), [], horizons=())
    with pytest.raises(ValueError, match="min_n"):
        E.run_event_study(_bars(100), [], min_n=1)
    with pytest.raises(ValueError, match="layer"):
        E.run_event_study(_bars(100), [], layer="L9")


def test_output_is_json_safe_and_accepts_date_objects():
    bars = _bars(300)
    doc = E.run_event_study(bars, [("earnings", date(2017, 12, 1))], horizons=(5,), est_window=60)
    json.dumps(doc, allow_nan=False)
    assert doc["benchmark"] == "demeaned"
