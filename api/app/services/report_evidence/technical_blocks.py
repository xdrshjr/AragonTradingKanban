"""技术面与回测章的事实块（spec §3.2 technicals / §3.4 / §6 / §7）。

表格数字全部取自 `quant.facts`（已按展示精度舍入），本模块只做格式化，不二次计算。
"""

from __future__ import annotations

from typing import Any

from . import interpretation as interp
from .common import (
    DASH,
    callout,
    callout_title,
    chart,
    cite,
    contract,
    fit_caption,
    fmt_int,
    fmt_num,
    fmt_pct,
    fmt_price,
    fmt_signed,
    fmt_signed_pct,
    heading,
    metric,
    metrics_block,
    polarity_for,
    sanitize_reason,
    table,
)

BASIS_TEXT = {
    "swing": "摆动点",
    "ma60": "MA60",
    "ma120": "MA120",
    "high52w": "52周高点",
    "low52w": "52周低点",
}
GRADE_LABEL = {"robust": "稳健", "mixed": "分化", "weak": "偏弱"}
STRATEGY_ORDER = ("ma_cross", "macd_trend", "rsi_revert", "boll_revert", "donchian_break", "tsmom")
SOURCE = f"日线，来源 Aragon 本地计算 {cite('S4')}"


def _score_cell(value: Any) -> str:
    return "数据不足" if value is None else fmt_signed(value)


def _metrics(tech: dict[str, Any], backtest: dict[str, Any]) -> dict[str, Any]:
    labels = contract()["metricsLabels"]["technicals"]
    ensemble = backtest.get("ensemble") or {}
    ok = backtest.get("status") == "ok"
    long_n, total = ensemble.get("consensusLong"), ensemble.get("consensusTotal")
    consensus = f"{long_n}/{total}" if ok and total else DASH
    polarity = "neutral"
    if ok and total:
        polarity = "bullish" if long_n / total >= 4 / 6 else "bearish" if long_n / total <= 2 / 6 else "neutral"
    score = tech.get("score")
    return metrics_block(
        [
            metric(labels[0], f"{fmt_signed(score)} {tech.get('label', '')}".strip(), polarity_for(score, 0.6), ["S4"]),
            metric(labels[1], fmt_num(tech.get("adx"), 1), "neutral", ["S4"]),
            metric(labels[2], consensus, polarity, ["S4"]),
            metric(labels[3], GRADE_LABEL.get(backtest.get("grade"), "未回测") if ok else "未回测", "neutral", ["S4"]),
        ]
    )


def _scorecard(tech: dict[str, Any]) -> dict[str, Any]:
    rows = [
        {
            "dim": dim["label"],
            "reading": dim.get("reading") or DASH,
            "score": _score_cell(dim.get("score")),
            "direction": dim.get("direction", DASH),
        }
        for dim in tech.get("dims") or []
    ]
    vol = tech.get("volatility")
    if vol:
        rows.append(
            {"dim": "波动（不计分）", "reading": vol.get("reading") or DASH, "score": "不计分", "direction": DASH}
        )
    caption = fit_caption(contract()["captions"]["scorecard"], "阈值为固定规则，不构成预测", SOURCE)
    return table(
        caption,
        [("dim", "维度"), ("reading", "读数"), ("score", "评分"), ("direction", "方向")],
        rows,
    )


def _levels_table(levels: list[dict[str, Any]]) -> dict[str, Any] | None:
    if not levels:
        return None
    rows = [
        {
            "kind": "阻力" if row["kind"] == "resistance" else "支撑",
            "price": fmt_price(row["price"]),
            "basis": BASIS_TEXT.get(row.get("basis"), "其他"),
            "touches": fmt_int(row.get("touches")),
            "dist": fmt_signed_pct(row.get("distPct")),
        }
        for row in levels[:8]
    ]
    caption = fit_caption(contract()["captions"]["levels"], "摆动点聚类，距现价为相对收盘价", SOURCE)
    columns = [("kind", "类型"), ("price", "价位"), ("basis", "依据"), ("touches", "触及次数"), ("dist", "距现价")]
    return table(caption, columns, rows)


def _signals(signals: list[dict[str, Any]]) -> list[dict[str, Any]]:
    items = [{"text": row["text"], "sourceRefs": ["S4"]} for row in signals[:8]] or [
        {"text": "近 10 日无显著信号事件", "sourceRefs": ["S4"]},
    ]
    return [heading(contract()["systemHeadings"]["signals"]), {"type": "bullets", "items": items}]


def _pct_or_dash(value: Any) -> str:
    return DASH if value is None else fmt_signed_pct(value)


def _perf_row(name: str, row: dict[str, Any], *, full: bool) -> dict[str, Any]:
    grade = row.get("grade", DASH)
    if row.get("oosFailed"):
        grade = f"{grade}（样本外失效）"
    return {
        "name": name,
        "cagr": _pct_or_dash(row.get("cagr")),
        "sharpe": fmt_num(row.get("sharpe")),
        "maxdd": fmt_pct(row.get("maxDd")),
        "win": "样本不足" if full and row.get("winRate") is None else fmt_pct(row.get("winRate")),
        "trades": fmt_int(row.get("trades")) if full else DASH,
        "oos": fmt_num(row.get("oosSharpe")),
        "dsr": fmt_num(row.get("dsr")),
        "robust": fmt_num(row.get("robust")),
        "grade": grade if full else DASH,
    }


def _perf_table(backtest: dict[str, Any]) -> dict[str, Any]:
    strategies = {row["id"]: row for row in backtest.get("strategies") or []}
    rows = [
        _perf_row(strategies[key]["name"], strategies[key], full=True) for key in STRATEGY_ORDER if key in strategies
    ]
    rows.append(_perf_row("买入持有", backtest.get("benchmark") or {}, full=False))
    rows.append(_perf_row("等权组合", backtest.get("ensemble") or {}, full=False))
    columns = [
        ("name", "策略"),
        ("cagr", "年化"),
        ("sharpe", "夏普"),
        ("maxdd", "最大回撤"),
        ("win", "胜率"),
        ("trades", "交易数"),
        ("oos", "样本外夏普"),
        ("dsr", "DSR"),
        ("robust", "稳健度"),
        ("grade", "判级"),
    ]
    caption = fit_caption(contract()["captions"]["perf"], "含成本，回测不是预测", SOURCE)
    return table(caption, columns, rows)


def _curve(kind: str, title: str, payload: dict[str, Any], note: str) -> dict[str, Any] | None:
    series = payload.get("series") or []
    if not payload.get("labels") or not series:
        return None
    prefix = contract()["captionPrefix"]
    return chart(
        kind,
        f"{prefix}{title}",
        payload["labels"][:200],
        [{"name": item["name"][:48], "data": item["data"][:200]} for item in series[:6]],
        note,
    )


def assumptions_rows(backtest: dict[str, Any], assume: dict[str, Any]) -> list[dict[str, str]]:
    """“假设与口径”表：每个裸数字都来自 `facts.assumptions`（RV-5），模板里不写数字字面量。"""
    window = backtest.get("window") or {}
    limit = assume.get("limitPct")
    limit_text = f"，涨跌停按近似阈值 ±{limit}% 判定不可成交并顺延" if limit is not None else ""
    t_plus = "；A 股 T+1" if assume.get("market") == "CN" else ""
    return [
        {
            "item": "交易成本",
            "value": (
                f"佣金 {assume.get('commissionBp')} bp、卖出印花税 {assume.get('stampBp')} bp、"
                f"滑点 {assume.get('slippageBp')} bp（单边）"
            ),
        },
        {"item": "执行时点", "value": f"信号在收盘后产生，次日开盘成交；只做多，满仓或空仓{t_plus}{limit_text}"},
        {
            "item": "评估窗口",
            "value": (
                f"热身 {assume.get('warmup')} 根，评估 {window.get('start')} 至 {window.get('end')}"
                f"（{window.get('days')} 个交易日）；样本内 {assume.get('isShare')}%，样本外 {assume.get('oosShare')}%"
            ),
        },
        {
            "item": "多重检验",
            "value": (
                f"{assume.get('strategyCount')} 条策略 × {assume.get('paramGroups')} 组参数，名义试验数 K={assume.get('trials')}；"  # noqa: E501
                "DSR 是试过这些参数之后真实夏普仍为正的概率估计，越高越可信"
            ),
        },
        {
            "item": "判级规则",
            "value": (
                f"A：DSR ≥ {fmt_num(assume.get('gradeDsrA'))}、样本外夏普为正、稳健度 ≥ {fmt_num(assume.get('gradeRobustA'))}、"  # noqa: E501
                f"已平仓 ≥ {assume.get('gradeTradesA')} 笔；B：PSR ≥ {fmt_num(assume.get('gradePsrB'))}、样本外夏普为正、"  # noqa: E501
                f"已平仓 ≥ {assume.get('gradeTradesB')} 笔；C 存疑；D 无效"
            ),
        },
        {"item": "口径", "value": "夏普为日度夏普年化，未扣除资金利率；参数固定不寻优；样本内最优为事后挑选，仅作参照"},
    ]


def _assumptions_table(backtest: dict[str, Any], assume: dict[str, Any]) -> dict[str, Any]:
    caption = fit_caption(contract()["captions"]["assumptions"], "诚实性披露，不可省略", SOURCE)
    return table(caption, [("item", "项目"), ("value", "取值")], assumptions_rows(backtest, assume))


def _backtest_blocks(
    facts: dict[str, Any], plain: list[Any], known: set[str], repairs: list[str]
) -> tuple[list[Any], str]:
    backtest = facts.get("backtest") or {}
    head = [heading(contract()["systemHeadings"]["backtest"])]
    if backtest.get("status") != "ok":
        text = f"日线 {backtest.get('bars', 0)} 根，回测至少需要 {backtest.get('minBars', 450)} 根。{cite('S4')}"
        return [*head, callout("info", callout_title("noBacktest"), text)], "none"
    picked = interp.pick_interpretation(plain, "backtest", known, repairs)
    note = interp.interpretation_block("backtest", interp.fallback_backtest(backtest))
    blocks: list[Any] = [*head, picked or note]
    equity = _curve(
        "line",
        "净值曲线",
        (facts.get("_plot") or {}).get("equity") or {},
        "净值归一化为 1；样本内最优为事后挑选，仅作参照。",
    )
    drawdown = _curve("area", "回撤曲线", (facts.get("_plot") or {}).get("drawdown") or {}, "回撤为负百分数。")
    blocks += [item for item in (equity, drawdown) if item is not None]
    blocks += [_perf_table(backtest), _assumptions_table(backtest, facts.get("assumptions") or {})]
    return blocks, "model" if picked else "fallback"


def build_technicals_section(
    facts: dict[str, Any],
    plot: dict[str, Any],
    plain: list[Any],
    known_ids: set[str],
    repairs: list[str],
) -> tuple[list[Any], dict[str, str]]:
    extras = [
        b
        for b in plain
        if not (interp.is_reserved_callout(b, "technicals") or interp.is_reserved_callout(b, "backtest"))
    ]
    tech = facts.get("tech") or {}
    backtest = facts.get("backtest") or {}
    picked = interp.pick_interpretation(plain, "technicals", known_ids, repairs)
    note = picked or interp.interpretation_block("technicals", interp.fallback_technicals(tech))
    blocks: list[Any] = [_metrics(tech, backtest), note, _scorecard(tech)]
    levels = _levels_table(facts.get("levels") or [])
    if levels is not None:
        blocks.append(levels)
    blocks += _signals(facts.get("signals") or [])
    tail, bt_status = _backtest_blocks({**facts, "_plot": plot}, plain, known_ids, repairs)
    depth_blocks = [*_robustness_blocks(facts), *_cost_blocks(facts)]
    return (
        [*blocks, *tail, *depth_blocks, *extras],
        {"technicals": "model" if picked else "fallback", "backtest": bt_status},
    )

# ── ★本轮：稳健性（DSR / PBO）与成本弹性（spec §4.2 / §4.3）───────────────

ROBUST_TITLE = "过拟合诊断"
COST_TITLE = "成本弹性"


def _robustness_blocks(facts: dict[str, Any]) -> list[dict[str, Any]]:
    """稳健性：指标卡 + 不可得时一条说明性 callout。矩阵复用既有敏感性块。"""
    payload = facts.get("robustness")
    if not isinstance(payload, dict):
        return []
    if not payload.get("available"):
        return [callout("info", ROBUST_TITLE, sanitize_reason(payload.get("reason")))]
    items = [
        metric("有效夏普 DSR", _ratio_text(payload.get("dsr")), _polarity(payload.get("dsr")), ["S4"]),
        metric("过拟合概率 PBO", _ratio_text(payload.get("pbo")), _polarity_inverse(payload.get("pbo")), ["S4"]),
        metric("试参组数", fmt_int(payload.get("trials")), "neutral", ["S4"]),
        metric("观测夏普", fmt_num(payload.get("observedSharpe")), "neutral", ["S4"]),
    ]
    blocks: list[dict[str, Any]] = [metrics_block(items)]
    basis = payload.get("basis")
    if basis:
        blocks.append(
            callout(
                "info", ROBUST_TITLE,
                sanitize_reason(f"观测序列口径：{basis}；DSR 已按 {payload.get('trials')} 组试参做多重检验校正"),
            )
        )
    pbo = payload.get("pbo")
    if isinstance(pbo, (int, float)) and pbo >= 0.5:
        blocks.append(
            callout(
                "warn", ROBUST_TITLE,
                f"过拟合概率 {pbo:.0%}：样本内最优在样本外掉队的可能性偏高，请降低对回测夏普的依赖。",
            )
        )
    return blocks


def _cost_row(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "factor": f"{float(row.get('factor') or 0):g}x",
        "cagr": fmt_signed_pct(row.get("cagr")),
        "sharpe": fmt_num(row.get("sharpe")),
        "maxDd": fmt_signed_pct(row.get("maxDd")),
        "verdict": "成立" if _is_positive(row.get("cagr")) else "不成立",
    }


def _cost_blocks(facts: dict[str, Any]) -> list[dict[str, Any]]:
    """成本弹性：四档表 + 盈亏平衡倍数（caption 写结论，表体写原值）。"""
    payload = facts.get("costElasticity")
    if not isinstance(payload, dict):
        return []
    if not payload.get("available"):
        return [callout("info", COST_TITLE, sanitize_reason(payload.get("reason")))]
    rows = [_cost_row(row) for row in payload.get("points") or [] if isinstance(row, dict)]
    if not rows:
        return []
    detail = sanitize_reason(payload.get("text")) if payload.get("text") else "成本按基准成本模型等比例缩放"
    caption = fit_caption(
        f"系统计算｜{COST_TITLE}", detail, f"日线，来源 Aragon 本地计算 {cite('S4')}"
    )
    columns = [
        ("factor", "成本倍数"),
        ("cagr", "年化收益"),
        ("sharpe", "夏普"),
        ("maxDd", "最大回撤"),
        ("verdict", "是否成立"),
    ]
    return [table(caption, columns, rows)]


def _is_positive(value: Any) -> bool:
    """年化收益为正即「成本上升后策略仍成立」（与 `cost_elasticity.POSITIVE_METRIC` 同口径）。"""
    return isinstance(value, (int, float)) and not isinstance(value, bool) and value > 0


def _ratio_text(value: Any) -> str:
    number = value if isinstance(value, (int, float)) and not isinstance(value, bool) else None
    return DASH if number is None else f"{float(number) * 100:.0f}%"


def _polarity(value: Any) -> str:
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        return "neutral"
    return "bullish" if value >= 0.9 else "bearish" if value < 0.5 else "neutral"


def _polarity_inverse(value: Any) -> str:
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        return "neutral"
    return "bullish" if value <= 0.2 else "bearish" if value >= 0.5 else "neutral"
