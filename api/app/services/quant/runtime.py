"""量化包的唯一装配点：把技术面 / 回测（Q1）与预测 / 融合 / 复盘（Q2）拼成 `snapshot["quant"]`。

`build_quant_pack` 是纯函数；`attach_to_snapshot` 是 snapshot 阶段唯一的接线点，**永不抛**：
任何异常都收敛成 `status="unavailable"`，让八章仍在、章节里显式说明（spec §3.4）。
"""

from __future__ import annotations

import logging
import math
from collections.abc import Callable, Mapping, Sequence
from typing import Any

from ..market_data.base import BarRow, _session_date
from . import fusion as fusion_mod
from . import ledger as ledger_mod
from .forecast import ALPHA, BETA, HORIZONS, MIN_CLOSES, build_forecast, calibrate

logger = logging.getLogger("aragon.quant")

VERSION = "quant/v1"
BACKTEST_MIN_BARS = 450
FAN_HISTORY = 60


def _load_technical() -> Callable[..., dict]:
    """延迟导入技术面入口（也是测试替换点）。"""
    from .technical import build_technical_facts

    return build_technical_facts


def _scrub(value: Any) -> Any:
    """把 NaN / ±inf 收敛成 None：`json.dumps` 默认会写出非法 JSON。"""
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if isinstance(value, dict):
        return {key: _scrub(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_scrub(item) for item in value]
    return value


def _inputs(instrument: Mapping, bars: Sequence[BarRow], snapshot: Mapping) -> dict:
    market = instrument.get("market")
    last = _session_date(bars[-1].ts, market).isoformat() if bars else None
    quality = snapshot.get("dataQuality") or {}
    return {
        "symbol": instrument.get("symbol"), "name": instrument.get("name"), "bars": len(bars),
        "lastBar": last, "adjust": "qfq", "source": quality.get("source"),
    }


def _forecast_assumptions(paths: int, calibration: Mapping | None) -> dict:
    return {
        "paths": paths, "alpha": ALPHA, "beta": BETA, "horizons": [h for h, _ in HORIZONS],
        "calibrationOrigins": calibration["origins"] if calibration else 0,
    }


def _short_pack(inputs: dict, news: Mapping | None, paths: int) -> dict:
    """日线不足 `MIN_CLOSES`：只剩 inputs 与诚实的缺位标记，章节走“仅 callout”形态。"""
    facts = {
        "tech": None, "levels": [], "signals": [],
        "backtest": {"status": "insufficient", "minBars": BACKTEST_MIN_BARS, "bars": inputs["bars"]},
        "assumptions": _forecast_assumptions(paths, None),
        "forecast": None, "ladder": None, "calibration": None,
        "fusion": None, "scenario": None, "ledger": None,
    }
    return {"version": VERSION, "status": "partial", "inputs": inputs, "facts": facts, "plot": {}}


def _fan_plot(dates: list[str], closes: list[float], fan: Mapping) -> dict:
    tail = slice(-FAN_HISTORY, None)
    return {"history": {"labels": [d[5:] for d in dates[tail]], "close": [round(c, 2) for c in closes[tail]]},
            "future": dict(fan)}


def _status(backtest: Mapping, news: Mapping | None) -> str:
    news_missing = news is not None and news.get("status") == "unavailable"
    return "partial" if backtest.get("status") != "ok" or news_missing else "ok"


def build_quant_pack(*, instrument: Mapping, bars: Sequence[BarRow], snapshot: Mapping,
                     news: Mapping | None, prior_ledgers: Sequence[Mapping] | None,
                     paths: int = 3000) -> dict:
    """纯函数：同一份行情 + 资讯 + 上期 ledger ⇒ 逐字节相同的结果（AC-RD-17）。"""
    inputs = _inputs(instrument, bars, snapshot)
    if len(bars) < MIN_CLOSES:
        return _short_pack(inputs, news, paths)
    market, last = instrument.get("market"), inputs["lastBar"]
    closes = [b.close for b in bars]
    dates = [_session_date(b.ts, market).isoformat() for b in bars]
    technical = _load_technical()(bars, market=market, symbol=instrument.get("symbol"),
                                  name=instrument.get("name"))
    predicted = build_forecast(closes, symbol=instrument["symbol"], last_date=last,
                               paths=paths, version=VERSION)
    forecast = predicted["forecast"]
    calibration = calibrate(closes, symbol=instrument["symbol"], last_date=last, version=VERSION)
    fusion = fusion_mod.build_fusion(snapshot, tech=technical.get("tech"),
                                     backtest=technical.get("backtest"), news=news)
    scenario = fusion_mod.build_scenario(fusion, forecast["horizons"][-1], forecast["s0"])
    ledger = ledger_mod.build_ledger(forecast, last, prior_ledgers, dates, closes)
    facts = {
        "tech": technical.get("tech"), "levels": technical.get("levels", []),
        "signals": technical.get("signals", []), "backtest": technical.get("backtest"),
        "assumptions": {**(technical.get("assumptions") or {}), **_forecast_assumptions(paths, calibration)},
        "forecast": forecast, "ladder": predicted["ladder"], "calibration": calibration,
        "fusion": fusion, "scenario": scenario, "ledger": ledger,
    }
    plot = {**(technical.get("plot") or {}), "fan": _fan_plot(dates, closes, predicted["fan"])}
    pack = {"version": VERSION, "status": _status(facts["backtest"] or {}, news),
            "inputs": inputs, "facts": facts, "plot": plot}
    return _scrub(pack)


def attach_to_snapshot(snapshot: dict, bars: Sequence[BarRow], news: Mapping | None,
                       prior_ledgers: Sequence[Mapping] | None, *, paths: int = 3000) -> dict:
    """写入 `snapshot["quant"]` 并返回；任何异常 ⇒ `status="unavailable"`（不抛，不使 run 失败）。"""
    instrument = snapshot.get("instrument") or {}
    try:
        pack = build_quant_pack(instrument=instrument, bars=bars, snapshot=snapshot,
                                news=news, prior_ledgers=prior_ledgers, paths=paths)
    except Exception as exc:  # noqa: BLE001 - 量化是增强而非必需，异常必须收敛为显式缺位
        logger.warning("quant unavailable symbol=%s: %s: %s", instrument.get("symbol"),
                       type(exc).__name__, str(exc)[:200])
        pack = {"version": VERSION, "status": "unavailable", "reason": "error",
                "inputs": _safe_inputs(instrument, bars, snapshot), "facts": {}, "plot": {}}
    snapshot["quant"] = pack
    return pack


def _safe_inputs(instrument: Mapping, bars: Sequence[BarRow], snapshot: Mapping) -> dict:
    try:
        return _inputs(instrument, bars, snapshot)
    except Exception:  # noqa: BLE001 - 兜底路径本身不得再抛
        return {"symbol": instrument.get("symbol"), "name": instrument.get("name"), "bars": len(bars),
                "lastBar": None, "adjust": "qfq", "source": None}
