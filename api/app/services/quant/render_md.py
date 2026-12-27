"""`quant.md` / `quant.json` 渲染（spec §9.1，样例见附录 A）。

`quant.md` 是 Agent 读到的形态：**所有数字都由 `facts` 原样格式化**，这里不做任何二次计算，
所以表里的数字与 `facts` 逐位一致，也就必然能被 `numeric_claims` 接地。
体积上限 6 KB：超限时按 复盘 → 校准 → 近期信号 → 回测明细 → 目标空间对照 的顺序省略，
并在末尾写明“已按体积上限省略：…”，不静默丢。
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from typing import Any

from .forecast import calibration_layers

MAX_BYTES = 6 * 1024
DASH = "—"
BASIS_TEXT = {"ma60": "MA60", "ma120": "MA120", "high52w": "52周高点", "low52w": "52周低点"}
DIRECTION_TEXT = {"long": "多", "flat": "空仓"}
DROP_ORDER = ("ledger", "calibration", "signals", "backtest_detail", "ladder_detail")


def _price(value: Any) -> str:
    return DASH if value is None else f"{value:,.2f}"


def _pct(value: Any, *, signed: bool = False) -> str:
    if value is None:
        return DASH
    return f"{value:+.1f}%" if signed else f"{value:.1f}%"


def _num(value: Any, digits: int = 2, *, signed: bool = False) -> str:
    if value is None:
        return DASH
    return f"{value:+.{digits}f}" if signed else f"{value:.{digits}f}"


def _header(quant: Mapping) -> list[str]:
    inputs = quant.get("inputs") or {}
    who = " ".join(x for x in (inputs.get("symbol"), inputs.get("name")) if x)
    return [
        f"# 量化资料包 {quant.get('version')} · {who} · 截至 {inputs.get('lastBar')} 收盘"
        f"（前复权日线 {inputs.get('bars')} 根，来源 {inputs.get('source')}）",
        "> 本文件全部数字由本地确定性计算得到，请原样引用，不要改写、不要自行再算。回测不是预测。",
    ]


def _tech_part(facts: Mapping) -> list[str]:
    tech = facts.get("tech")
    if not tech:
        return ["## 1 技术评分卡", "数据不足：日线少于 60 根，不提供技术读数。"]
    head = f"## 1 技术评分卡（综合 {_num(tech['score'], signed=True)} {tech['label']}）"
    lines = [head]
    for dim in tech["dims"]:
        score = DASH if dim["score"] is None else _num(dim["score"], signed=True)
        lines.append(f"{dim['label']} {score}｜{dim['reading']}")
    lines.append(f"波动（不计分）｜{tech['volatility']['reading']}")
    return lines


def _level_text(level: Mapping) -> str:
    kind = "阻力" if level["kind"] == "resistance" else "支撑"
    basis = BASIS_TEXT.get(level["basis"]) or f"摆动点×{level.get('touches')}"
    return f"{kind} {_price(level['price'])}（{basis}，距现价 {_pct(level['distPct'], signed=True)}）"


def _levels_part(facts: Mapping) -> list[str]:
    levels = facts.get("levels") or []
    body = "｜".join(_level_text(x) for x in levels) if levels else "无满足条件的价位簇"
    return ["## 2 关键价位", body]


def _signals_part(facts: Mapping) -> list[str]:
    signals = facts.get("signals") or []
    return ["## 3 近期信号（近 10 日）", "｜".join(s["text"] for s in signals) or "近 10 日无显著信号事件"]


def _state_text(row: Mapping) -> str:
    return f"{DIRECTION_TEXT.get(row['state'], row['state'])}（自 {row['since']}）"


def _strategy_line(row: Mapping) -> str:
    cells = [row["name"], _pct(row["cagr"], signed=True), _num(row["sharpe"]), _pct(row["maxDd"]),
             str(row["trades"]), _num(row["oosSharpe"]), _num(row["dsr"]), _num(row["robust"]),
             row["grade"], _state_text(row)]
    return "｜".join(cells)


def _backtest_head(backtest: Mapping) -> str:
    window = backtest["window"]
    return (
        f"## 4 回测（评估窗口 {window['start']}…{window['end']}，{window['days']} 日；"
        f"样本内 {window['isDays']} / 样本外 {window['oosDays']}；试验 K={backtest['trials']}）"
    )


def _benchmark_lines(backtest: Mapping) -> list[str]:
    bench, ens = backtest["benchmark"], backtest["ensemble"]
    return [
        f"买入持有｜{_pct(bench['cagr'], signed=True)}｜{_num(bench['sharpe'])}｜{_pct(bench['maxDd'])}",
        f"等权组合｜{_pct(ens['cagr'], signed=True)}｜{_num(ens['sharpe'])}｜{_pct(ens['maxDd'])}"
        f"｜样本外夏普 {_num(ens['oosSharpe'])}｜共识 {ens['consensusLong']}/{ens['consensusTotal']} 为多",
    ]


def _backtest_parts(facts: Mapping) -> tuple[list[str], list[str]]:
    """返回 (回测摘要, 回测明细)；明细（基准与等权行）可被体积门禁省略。"""
    backtest = facts.get("backtest") or {}
    if backtest.get("status") != "ok":
        note = f"## 4 回测\n历史不足（{backtest.get('bars', DASH)} 根 < {backtest.get('minBars', DASH)} 根），未回测。"
        return note.split("\n"), []
    summary = [_backtest_head(backtest),
               "策略｜年化｜夏普｜最大回撤｜交易数｜样本外夏普｜DSR｜稳健度｜判级｜当前"]
    summary += [_strategy_line(row) for row in backtest["strategies"]]
    detail = _benchmark_lines(backtest) + [f"整体判级 {backtest['grade']}。"]
    return summary, detail


def _assumption_lines(facts: Mapping) -> list[str]:
    a = facts.get("assumptions") or {}
    lines = ["## 假设与口径"]
    if "commissionBp" in a:
        limit = f"，涨跌停近似 {_pct(a['limitPct'])}" if a.get("limitPct") is not None else ""
        lines.append(
            f"回测（{a['market']}）：次日开盘成交，只做多满仓或空仓；单边佣金 {a['commissionBp']}bp、"
            f"滑点 {a['slippageBp']}bp、卖出印花税 {a['stampBp']}bp{limit}；热身 {a['warmup']} 根；"
            f"样本内 {a['isShare']}% / 样本外 {a['oosShare']}%；试验 K={a['trials']}；"
            f"A 级需 DSR≥{_num(a['gradeDsrA'])}、稳健度≥{_num(a['gradeRobustA'])}、已平仓≥{a['gradeTradesA']} 笔。"
        )
    if "paths" in a:
        lines.append(
            f"预测：FHS-GARCH(1,1) 固定参数 α={_num(a['alpha'])}、β={_num(a['beta'])}，"
            f"{a['paths']} 路径，{_drift_label(facts)}，种子由标的与最后交易日决定，可复现。"
        )
    return lines


def _drift_label(facts: Mapping) -> str:
    """漂移口径的一句话：有受限漂移时用 `facts.forecast.note`（非承诺），否则写“中性漂移”。

    文案只来自 `forecast.DRIFT_NOTE` 或字面量“中性漂移”，不含数字，因此不会成为
    不可溯源的数字声明（接地门禁据此判定）。
    """
    forecast = facts.get("forecast")
    note = forecast.get("note") if isinstance(forecast, Mapping) else None
    return str(note) if note else "中性漂移"


def _forecast_part(facts: Mapping) -> list[str]:
    forecast = facts.get("forecast")
    if not forecast:
        return ["## 5 概率预测", "数据不足：日线少于 60 根，不提供预测。"]
    short = "；样本偏短" if forecast.get("shortHistory") else ""
    lines = [
        f"## 5 概率预测（S0={_price(forecast['s0'])}；{_drift_label(facts)}；{forecast['paths']} 路径；"
        f"年化波动 {_pct(forecast['sigmaAnnual'])}{short}）",
        "期限｜P5｜P25｜P50｜P75｜P95｜上涨概率｜VaR95｜CVaR95｜触及+10%/-10%",
    ]
    for row in forecast["horizons"]:
        cells = [row["label"], *(_price(row[k]) for k in ("p5", "p25", "p50", "p75", "p95")),
                 _pct(row["pUp"]), _pct(row["var95"]), _pct(row["cvar95"]),
                 f"{_pct(row['touchUp10'])}/{_pct(row['touchDn10'])}"]
        lines.append("｜".join(cells))
    return lines


def _fusion_lines(fusion: Mapping) -> list[str]:
    cells = []
    for dim in fusion["dims"]:
        score = "数据不足" if dim["score"] is None else _num(dim["score"], signed=True)
        cells.append(f"{dim['label']} {score}（权重 {_num(dim['weight'])}）")
    summary = (f"综合评分 {_num(fusion['score'], signed=True)}，证据覆盖 {_pct(fusion['coverage'])}，"
               f"分歧度 {_num(fusion['dispersion'])}，倾向 {fusion['lean']}，"
               f"建议置信度 {fusion['suggestedConviction']}")
    return ["｜".join(cells), summary]


def _ladder_text(rows: list[Mapping], *, keep: set[int] | None = None) -> str:
    cells = [
        f"{row['d']:+d}% 价位 {_price(row['price'])} 达到概率 {_pct(row['pEnd'])} 触及概率 {_pct(row['pTouch'])}"
        for row in rows if keep is None or row["d"] in keep
    ]
    return "｜".join(cells)


def _scenario_text(scenario: Mapping) -> str:
    cells = [f"{name} {_price(scenario[name]['price'])}（概率 {_num(scenario[name]['probability'])}）"
             for name in ("bear", "base", "bull")]
    return ("分位情景（6 个月，统计区间，不是目标价）：" + "｜".join(cells)
            + f"｜概率加权情景价 {_price(scenario['weightedPrice'])}（{_pct(scenario['weightedPct'], signed=True)}）")


def _fusion_part(facts: Mapping, *, compact_ladder: bool) -> list[str]:
    fusion = facts.get("fusion")
    if not fusion:
        return ["## 6 证据融合与情景锚点", "数据不足：不提供综合研判读数。"]
    lines = ["## 6 证据融合与情景锚点", *_fusion_lines(fusion)]
    ladder = facts.get("ladder") or []
    if ladder:
        keep = {10, -10, 20, -20} if compact_ladder else None
        scope = "（精简为 ±10% / ±20%）" if compact_ladder else ""
        # 漂移口径必须与第 5 段**同一个**来源：ladder 与 fan 出自同一批带漂移的模拟路径，
        # 这里再写“中性漂移”会让同一份 quant.md 出现互相矛盾的两次口径。
        lines.append(f"目标空间对照（6 个月，{_drift_label(facts)}，价位为 S0 的固定涨跌幅档，"
                     f"不是目标价）{scope}：" + _ladder_text(ladder, keep=keep))
    if facts.get("scenario"):
        lines.append(_scenario_text(facts["scenario"]))
    return lines


def _calibration_part(facts: Mapping) -> list[str]:
    """校准自检段：每层名义覆盖率与它自己的覆盖字段一一对应（`CALIB_LAYER_KEYS`）。

    层映射的唯一真源是 `forecast.calib_layers`（95→cover95 / 80→cover80 / 50→cover50）。
    历史上这里按下标取 `levels[:2]`，当 `levels` 升到 `(95, 80, 50)` 时把 `cover80`
    错标成 95% 覆盖——正是“标签与字段错位”的 bug；现在逐层查表，字段缺值写 `—`，
    绝不把某一层的覆盖率安到另一层的名义覆盖率上。
    """
    cal = facts.get("calibration")
    if not cal:
        return []
    if cal["status"] != "ok":
        return [f"## 7 校准自检（h={cal['h']}）：{cal['text']}"]
    layers = calibration_layers(cal)
    rendered = "，".join(
        f"{layer['level']}% 区间覆盖 {_pct(cal.get(layer['coverKey']))}"
        for layer in layers
    )
    return [f"## 7 校准自检（h={cal['h']}，名义起点 {cal['origins']}，窗口重叠）："
            f"{rendered}，{cal['text']}"]


def _ledger_row_text(row: Mapping) -> str:
    inside = "区间内" if row["hit90"] else "区间外"
    return (f"v{row['version']}（{row['originDate']}）{row['label']}：中位 {_price(row['p50'])}，"
            f"实际 {_price(row['actual'])}，落在 {row['bucket']}，{inside}")


def _ledger_part(facts: Mapping) -> list[str]:
    ledger = facts.get("ledger") or {}
    review = ledger.get("review") or []
    if not review:
        return []
    lines = ["## 8 上期预测复盘", *(_ledger_row_text(r) for r in review)]
    summary = ledger.get("summary")
    if summary:
        lines.append(f"已到期 {summary['n']} 条，其中 {summary['hit50']} 条落在 50% 区间，"
                     f"{summary['hit90']} 条落在 90% 区间")
    return lines


def _assemble(quant: Mapping, dropped: list[str]) -> str:
    facts = quant.get("facts") or {}
    summary, detail = _backtest_parts(facts)
    parts: dict[str, list[str]] = {
        "tech": _tech_part(facts), "levels": _levels_part(facts), "signals": _signals_part(facts),
        "backtest": summary, "backtest_detail": detail, "assumptions": _assumption_lines(facts),
        "forecast": _forecast_part(facts),
        "fusion": _fusion_part(facts, compact_ladder="ladder_detail" in dropped),
        "calibration": _calibration_part(facts), "ledger": _ledger_part(facts),
    }
    lines = _header(quant)
    for key, part in parts.items():
        if key not in dropped:
            lines += part
    if dropped:
        names = {"ledger": "上期预测复盘", "calibration": "校准自检", "signals": "近期信号",
                 "backtest_detail": "回测基准与等权明细", "ladder_detail": "目标空间对照部分档位"}
        lines.append("（已按体积上限省略：" + "、".join(names[k] for k in dropped) + "）")
    return "\n".join(lines) + "\n"


def render_quant_md(quant: Mapping, *, max_bytes: int = MAX_BYTES) -> str:
    """渲染 `quant.md`；`unavailable` 时只给一段原因，不伪造任何读数。"""
    if quant.get("status") == "unavailable":
        notice = f"量化计算不可用（{quant.get('reason') or 'error'}），本次不提供量化读数。"
        return "\n".join([*_header(quant), notice]) + "\n"
    dropped: list[str] = []
    text = _assemble(quant, dropped)
    for key in DROP_ORDER:
        if len(text.encode("utf-8")) <= max_bytes:
            break
        dropped.append(key)
        text = _assemble(quant, dropped)
    return text


def quant_json(quant: Mapping) -> str:
    """审计 / 重放用的全量（含 plot）；`allow_nan=False` 保证产物是合法 JSON。

    用**紧凑**分隔符而不是 `indent=1`：48 KB 的审计体积是契约（spec §9.1），
    而缩进空白实测占了约 1/3 体积——同内容下紧凑写法留出充足余量，读者侧也只是
    `json.loads` 消费，不依赖排版。确定性不变（同一对象逐字节一致）。
    """
    return json.dumps(quant, ensure_ascii=False, separators=(",", ":"), allow_nan=False)

