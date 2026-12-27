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
from . import calibration as calibration_mod
from . import cost_elasticity as cost_elasticity_mod
from . import forecast_eval as forecast_eval_mod
from . import fusion as fusion_mod
from . import ledger as ledger_mod
from . import robustness as robustness_mod
from .forecast import (
    ALPHA,
    BETA,
    HORIZONS,
    MIN_CLOSES,
    build_forecast,
    calibrate,
    drift_from_score,
)

logger = logging.getLogger("aragon.quant")

VERSION = "quant/v1"
BACKTEST_MIN_BARS = 450
FAN_HISTORY = 60
#: ★本轮（spec §18 R-2）：量化增值计算的硬预算。超预算按优先级裁剪，
#: 保留 regime/scenarios（读者最需要），牺牲 sensitivity（最贵且是尽力块）。
DEFAULT_PRO_BUDGET_SEC = 45.0
PRO_HORIZONS = (5, 21, 63)

#: 机构级键的**空形态**。键必须存在且值为 `None`/空容器：
#: 章节据"键在但为 None"出 callout；键整条缺席会让 `quant_facts()` 的消费方
#: 分不清"没算"与"算了但没数据"，两者在报告里必须说不同的话。
_PRO_KEYS_EMPTY: dict[str, Any] = {
    "regime": None,
    "divergence": [],
    "resonance": None,
    "walkforward": None,
    "sensitivity": None,
    "benchmark": None,
    "drawdown": None,
    "scenarios": None,
    "layered": None,
    "riskmetrics": None,
    "factors": None,
    "liquidity": None,
    "eventStudy": None,
    "targetSensitivity": None,
    # ★本轮（spec §5.1）：分析深度四键。同上，键必须在且显式缺位。
    "robustness": None,
    "costElasticity": None,
    "forecastEval": None,
    "impactHistory": None,
    #: 复盘台账推出的 L1/L2 校准事实（与 `calibration` 的滚动自检并列，不覆盖）。
    "calibrationDepth": None,
}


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
        # 报告自称的口径必须是数据源**实际**给的那个：yfinance 一律返回自动
        # 复权，硬编码 `qfq` 会让报告与图表（`effectiveAdjust`）互相矛盾。
        "lastBar": last,
        "adjust": quality.get("effectiveAdjust") or quality.get("adjust") or "qfq",
        "source": quality.get("source"),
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
        # ★本轮：机构级键全部显式缺位（不是缺席）——章节据此出 callout 而不是崩。
        **_PRO_KEYS_EMPTY,
    }
    return {"version": VERSION, "status": "partial", "inputs": inputs, "facts": facts, "plot": {}}


def _fan_plot(dates: list[str], closes: list[float], fan: Mapping) -> dict:
    tail = slice(-FAN_HISTORY, None)
    return {"history": {"labels": [d[5:] for d in dates[tail]], "close": [round(c, 2) for c in closes[tail]]},
            "future": dict(fan)}


def _depth_flags() -> dict[str, Any]:
    """读本轮三个开关与两个样本门槛；配置不可读时用模块默认值。

    Returns:
        `{calibration, robustness, consistency, min_reviews, min_reviews_calibrated}`。
        「读不到就全开」是刻意的：静默关掉一项等于让报告少一块而读者无从察觉
        （I-92 的教训——配置存在但不生效，比配置报错更难发现）。
    """
    try:
        from ...config import get_settings

        settings = get_settings()
        return {
            "calibration": bool(getattr(settings, "report_enable_calibration", True)),
            "robustness": bool(getattr(settings, "report_enable_robustness", True)),
            "consistency": bool(getattr(settings, "report_enable_consistency", True)),
            "min_reviews": int(
                getattr(settings, "report_min_reviews", calibration_mod.MIN_REVIEWS)
            ),
            "min_reviews_calibrated": int(
                getattr(settings, "report_min_reviews_calibrated",
                        calibration_mod.MIN_REVIEWS_CALIBRATED)
            ),
        }
    except Exception:  # noqa: BLE001 - 配置读不到时宁可多算一项
        return {
            "calibration": True, "robustness": True, "consistency": True,
            "min_reviews": calibration_mod.MIN_REVIEWS,
            "min_reviews_calibrated": calibration_mod.MIN_REVIEWS_CALIBRATED,
        }


def _depth_facts_for(
    *,
    bars: Sequence[BarRow],
    snapshot: Mapping,
    news: Mapping | None,
    prior_ledgers: Sequence[Mapping] | None,
    dates: list[str],
    closes: list[float],
    facts: dict[str, Any],
) -> dict[str, Any]:
    """本轮四个新事实键；每一项独立降级，**从不抛**。

    校准用的是**全量**复盘序列（`limit=None`）：`MAX_REVIEW_ROWS = 10` 的截断服务于
    「给读者看最近几条」，与校准需要的样本量是两件事（spec R-5）。
    """
    flags = _depth_flags()
    full_review = ledger_mod.review_prior(prior_ledgers, dates, closes, limit=None)
    out: dict[str, Any] = {
        "forecastEval": forecast_eval_mod.evaluate(full_review),
        # `impactHistory` 由 `depth_runtime` 计算：`quant` 不得 import `news`
        # （两者是并列数据域，`test_depth_contracts` 守着这条）。
        "robustness": None,
        "costElasticity": None,
    }
    if flags["calibration"]:
        # 校准读 `facts.ledger.review` 会拿到被截断的 10 条；这里改用全量重算。
        out["calibrationDepth"] = calibration_mod.build_calibration(
            {"quant": {"facts": {"ledger": {"review": full_review}}}},
            min_reviews=flags["min_reviews"],
            min_reviews_calibrated=flags["min_reviews_calibrated"],
        )
    # 历史不足 `BACKTEST_MIN_BARS` 时回测本身是 `insufficient`，而稳健性与成本弹性
    # 各要重跑一遍参数网格（合计可达 32 次回测）。对这类标的做诊断既无意义、
    # 又会把 run 的耗时成倍放大，所以直接留空——消费端拿到 `None` 会出说明性 callout。
    if flags["robustness"] and len(bars) >= BACKTEST_MIN_BARS:
        out["robustness"] = _robustness_facts(bars, facts)
        out["costElasticity"] = _cost_facts(bars, snapshot)
    return out


def _robustness_facts(bars: Sequence[BarRow], facts: Mapping) -> dict[str, Any]:
    """过拟合诊断：复用敏感性网格的规模，先看它是否已跳过（R-22）。"""
    try:
        from .pro_facts import DEFAULT_GRID, DEFAULT_STRATEGY

        return robustness_mod.build_robustness(
            bars=list(bars), strategy=DEFAULT_STRATEGY, grid=DEFAULT_GRID,
            sensitivity=facts.get("sensitivity"), walkforward=facts.get("walkforward"),
        )
    except Exception:  # noqa: BLE001
        return {"available": False, "reason": "过拟合诊断未执行", "dsr": None, "pbo": None,
                "observedSharpe": None, "expectedMaxSharpe": None, "trials": 0,
                "samples": 0, "stability": None, "minTrials": 2}


def _cost_facts(bars: Sequence[BarRow], snapshot: Mapping) -> dict[str, Any]:
    """成本弹性：与诊断同一个策略，保证读者看到的是同一条回测。"""
    try:
        from .pro_facts import DEFAULT_PARAMS, DEFAULT_STRATEGY

        market = str(((snapshot.get("instrument") or {}).get("market")) or "") or None
        return cost_elasticity_mod.build_cost_elasticity(
            bars=list(bars), strategy=DEFAULT_STRATEGY, params=DEFAULT_PARAMS, market=market,
        )
    except Exception:  # noqa: BLE001
        return {"available": False, "reason": "成本弹性未执行", "points": [],
                "factor": None, "status": "unavailable", "text": None}


def _status(backtest: Mapping, news: Mapping | None) -> str:
    news_missing = news is not None and news.get("status") == "unavailable"
    return "partial" if backtest.get("status") != "ok" or news_missing else "ok"


def _pro_budget() -> tuple[int, float]:
    """从配置读敏感性网格上限与总预算；配置不可读时用模块默认（不抛）。"""
    try:
        from ...config import get_settings

        settings = get_settings()
        runs = int(getattr(settings, "report_pro_sensitivity_max_runs", 25))
        budget = float(getattr(settings, "report_pro_backtest_budget_sec", DEFAULT_PRO_BUDGET_SEC))
    except Exception:  # noqa: BLE001 - 配置读不到时用默认，绝不让量化失败
        return 25, DEFAULT_PRO_BUDGET_SEC
    return runs, budget


def _equity_series(plot: Mapping) -> list[float] | None:
    """从回测图里取等权组合（或第一条）净值曲线；没有就返回 `None`。"""
    equity = plot.get("equity") if isinstance(plot, Mapping) else None
    if not isinstance(equity, Mapping):
        return None
    for series in equity.get("series") or []:
        data = (series or {}).get("data") if isinstance(series, Mapping) else None
        values = [float(value) for value in (data or []) if isinstance(value, (int, float))]
        if len(values) > 1:
            return values
    return None


def _pro_facts_for(
    bars: Sequence[BarRow], snapshot: Mapping, forecast: Mapping | None, plot: Mapping,
) -> dict[str, Any]:
    """14 个机构级键；异常一律收敛为全 `None`（`quant` 是增强而非必需）。"""
    runs, budget = _pro_budget()
    try:
        from .pro_facts import build_pro_facts

        return build_pro_facts(
            bars=bars,
            snapshot=snapshot,
            forecast=forecast,
            equity=_equity_series(plot),
            max_sensitivity_runs=runs,
            budget_sec=budget,
        )
    except Exception:  # noqa: BLE001 - 任何失败都退回「键在但为 None」
        return dict(_PRO_KEYS_EMPTY)


def build_quant_pack(*, instrument: Mapping, bars: Sequence[BarRow], snapshot: Mapping,
                     news: Mapping | None, prior_ledgers: Sequence[Mapping] | None,
                     paths: int = 3000) -> dict:
    """纯函数：同一份行情 + 资讯 + 上期 ledger ⇒ 逐字节相同的结果（AC-RD-17）。

    预测在**融合之后**计算：先由 `fusion.build_fusion` 得到综合评分，再把评分映射成
    受限年化对数漂移（`forecast.drift_from_score`，上限 `±forecast.DRIFT_CAP`）传给
    `build_forecast`。这样 `pUp` 不再恒落在 47–50%——但漂移被封顶且只用于分布定位，
    不改写 `rating.targetPrice`（RV-1）。融合评分本身不依赖预测，重排不改变其输入。
    """
    inputs = _inputs(instrument, bars, snapshot)
    if len(bars) < MIN_CLOSES:
        return _short_pack(inputs, news, paths)
    market, last = instrument.get("market"), inputs["lastBar"]
    closes = [b.close for b in bars]
    dates = [_session_date(b.ts, market).isoformat() for b in bars]
    technical = _load_technical()(bars, market=market, symbol=instrument.get("symbol"),
                                  name=instrument.get("name"))
    fusion = fusion_mod.build_fusion(snapshot, tech=technical.get("tech"),
                                     backtest=technical.get("backtest"), news=news)
    drift = drift_from_score(fusion.get("score"), fusion.get("coverage"))
    predicted = build_forecast(closes, symbol=instrument["symbol"], last_date=last,
                               paths=paths, version=VERSION, drift=drift)
    forecast = predicted["forecast"]
    calibration = calibrate(closes, symbol=instrument["symbol"], last_date=last, version=VERSION)
    scenario = fusion_mod.build_scenario(fusion, forecast["horizons"][-1], forecast["s0"])
    ledger = ledger_mod.build_ledger(forecast, last, prior_ledgers, dates, closes)
    facts = {
        "tech": technical.get("tech"), "levels": technical.get("levels", []),
        "signals": technical.get("signals", []), "backtest": technical.get("backtest"),
        "assumptions": {**(technical.get("assumptions") or {}), **_forecast_assumptions(paths, calibration)},
        "forecast": forecast, "ladder": predicted["ladder"], "calibration": calibration,
        "fusion": fusion, "scenario": scenario, "ledger": ledger,
        # ★本轮：14 个机构级键。**必须在主路径产出**——它们只出现在 `_short_pack`
        # 会让 12 章报告的每一个新块都长期读不到数据，而测试因为各自造 facts
        # 而全绿（这正是本轮评审发现的 P0）。
        **_pro_facts_for(bars, snapshot, forecast, technical.get("plot") or {}),
    }
    # ★本轮（spec §3.3 第 1 段）：分析深度四键。**由接线层算**，因为 evidence 阶段
    # 拿不到 `bars`，也不许在组装阶段做 IO/重活（R-18）。
    facts.update(_depth_facts_for(
        bars=bars, snapshot=snapshot, news=news, prior_ledgers=prior_ledgers,
        dates=dates, closes=closes, facts=facts,
    ))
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
