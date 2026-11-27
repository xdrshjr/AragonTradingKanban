"""FHS-GARCH 预测引擎（spec §8.2；AC-RD-17 / 18 / 19）。"""

from __future__ import annotations

import asyncio
import json
import math
import time

import pytest
from quant_pack_fixtures import synthetic_bars

from app.services.quant import forecast as F

VERSION = "quant/v1"


def _closes(count: int = 742, seed: int = 0, **kwargs) -> list[float]:
    return [bar.close for bar in synthetic_bars(count, seed, **kwargs)]


def _forecast(closes: list[float], paths: int = 1000, symbol: str = "600519") -> dict:
    result = F.build_forecast(closes, symbol=symbol, last_date="2026-11-24", paths=paths, version=VERSION)
    assert result is not None
    return result


def test_quantile_type7_matches_hand_values():
    values = [1.0, 2.0, 3.0, 4.0]
    assert F.quantile(values, 0.0) == 1.0
    assert F.quantile(values, 0.25) == pytest.approx(1.75)
    assert F.quantile(values, 0.5) == pytest.approx(2.5)
    assert F.quantile(values, 1.0) == 4.0


def test_seed_is_pinned_and_depends_on_every_key_part():
    # 钉死一个值：跨 Python 小版本若 blake2b 之外的环节漂移，这里最先报警（R-5）。
    assert F.make_seed("600519", "2026-11-24", VERSION, 3000) == 13577508555491274056
    base = F.make_seed("600519", "2026-11-24", VERSION, 3000)
    assert base != F.make_seed("600520", "2026-11-24", VERSION, 3000)
    assert base != F.make_seed("600519", "2026-11-25", VERSION, 3000)
    assert base != F.make_seed("600519", "2026-11-24", VERSION, 3001)
    assert base != F.make_seed("600519", "2026-11-24", VERSION, 3000, salt="250")


def test_same_input_gives_byte_identical_forecast():
    closes = _closes()
    first = json.dumps(_forecast(closes), sort_keys=True)
    second = json.dumps(_forecast(closes), sort_keys=True)
    assert first == second


def test_symbol_changes_the_paths_not_the_structure():
    closes = _closes()
    a, b = _forecast(closes, symbol="AAA"), _forecast(closes, symbol="BBB")
    assert a["forecast"]["seed"] != b["forecast"]["seed"]
    assert a["forecast"]["horizons"][-1]["p50"] != b["forecast"]["horizons"][-1]["p50"]


def test_quantiles_are_monotone_and_probabilities_bounded():
    result = _forecast(_closes())
    facts = result["forecast"]
    assert [row["h"] for row in facts["horizons"]] == [5, 21, 63, 126]
    for row in facts["horizons"]:
        chain = [row[k] for k in ("p5", "p10", "p25", "p50", "p75", "p90", "p95")]
        assert chain == sorted(chain)
        for key in ("pUp", "touchUp10", "touchDn10"):
            assert 0.0 <= row[key] <= 100.0
        assert row["var95"] > 0 and row["cvar95"] >= row["var95"]


def test_neutral_drift_keeps_median_near_s0_and_no_drift_warning():
    facts = _forecast(_closes(), paths=3000)["forecast"]
    assert facts["driftWarning"] is False
    for row in facts["horizons"]:
        assert abs(row["pUp"] - 50.0) < 8.0  # 中性漂移下上涨概率恒近 50%，不具方向信息（RV-1）


def test_wider_horizons_widen_the_distribution():
    rows = _forecast(_closes())["forecast"]["horizons"]
    spans = [row["p95"] - row["p5"] for row in rows]
    assert spans == sorted(spans)


def test_ladder_is_monotone_and_touch_never_below_end():
    ladder = _forecast(_closes(), paths=2000)["ladder"]
    assert [row["d"] for row in ladder] == [30, 20, 15, 10, 5, -5, -10, -15, -20, -30]
    up, down = ladder[:5], ladder[5:]
    assert [r["pEnd"] for r in up] == sorted(r["pEnd"] for r in up)
    assert [r["pEnd"] for r in down] == sorted((r["pEnd"] for r in down), reverse=True)
    assert all(r["pTouch"] >= r["pEnd"] for r in ladder)
    assert ladder[0]["price"] > ladder[4]["price"] > ladder[5]["price"] > ladder[-1]["price"]


def test_ladder_is_consistent_with_quantile_row():
    facts = _forecast(_closes(vol=0.008), paths=2000)
    s0, row = facts["forecast"]["s0"], facts["forecast"]["horizons"][-1]
    # 价位不低于 P95 的档，到达概率应不超过约 5%；价位不高于 P5 的档同理。
    above = [r for r in facts["ladder"] if r["d"] > 0 and r["price"] >= row["p95"]]
    below = [r for r in facts["ladder"] if r["d"] < 0 and r["price"] <= row["p5"]]
    assert above and all(r["pEnd"] <= 6.0 for r in above)
    assert all(r["pEnd"] <= 6.0 for r in below)
    assert facts["ladder"][0]["price"] == pytest.approx(s0 * 1.3, abs=0.01)


def test_fan_has_27_points_and_starts_at_s0():
    fan = _forecast(_closes())["fan"]
    assert fan["steps"][0] == 0 and fan["steps"][-1] == 126 and len(fan["steps"]) == 27
    assert fan["labels"][:3] == ["T+0", "T+5", "T+10"]
    s0 = _forecast(_closes())["forecast"]["s0"]
    assert all(fan[k][0] == s0 for k in ("p5", "p25", "p50", "p75", "p95"))
    assert all(a <= b for a, b in zip(fan["p5"], fan["p95"], strict=True))


def test_too_short_history_has_no_forecast_and_short_flag_below_250():
    assert F.build_forecast(_closes(59), symbol="X", last_date="d", paths=100, version=VERSION) is None
    assert _forecast(_closes(120))["forecast"]["shortHistory"] is True
    assert _forecast(_closes(300))["forecast"]["shortHistory"] is False


def test_constant_price_series_degrades_to_a_point_not_a_crash():
    result = _forecast([50.0] * 200)
    row = result["forecast"]["horizons"][-1]
    assert row["p5"] == row["p95"] == 50.0 and row["pUp"] == 0.0
    assert json.dumps(result, allow_nan=False)


def test_extreme_jump_series_stays_finite():
    closes = _closes(300)
    closes[150] = closes[149] * 40.0  # 4000% 跳变：残差池里出现极端值
    result = _forecast(closes)
    assert json.dumps(result, allow_nan=False)
    row = result["forecast"]["horizons"][-1]
    assert math.isfinite(row["p95"]) and row["p5"] > 0


def test_performance_gate_and_event_loop_is_not_blocked():
    closes = _closes()

    async def run() -> tuple[float, int]:
        ticks = 0

        async def ticker() -> None:
            nonlocal ticks
            while True:
                await asyncio.sleep(0.01)
                ticks += 1

        task = asyncio.create_task(ticker())
        started = time.perf_counter()
        await asyncio.to_thread(
            F.build_forecast, closes, symbol="600519", last_date="2026-11-24", paths=3000, version=VERSION)
        elapsed = time.perf_counter() - started
        task.cancel()
        return elapsed, ticks

    elapsed, ticks = asyncio.run(run())
    assert elapsed <= 6.0  # AC-RD-19：p95 ≤ 3s，CI 以 2× 余量断言
    assert ticks >= 3  # 事件循环在计算期间仍在转
