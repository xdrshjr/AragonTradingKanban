"""综合研判与预测章的事实块（spec §3.2 outlook / §8.4 / §8.6 / §8.7）。

`rating.targetPrice` 在这里**只读**：目标空间对照表给读者对照，引擎绝不改写（RV-1）。
"""

from __future__ import annotations

import math
from typing import Any

from ..quant.forecast import calibration_layers
from . import interpretation as interp
from .common import (
    DASH,
    METHOD_STATEMENT,
    callout,
    callout_title,
    chart,
    cite,
    contract,
    fit_caption,
    fmt_num,
    fmt_pct,
    fmt_price,
    fmt_range,
    fmt_signed,
    fmt_signed_pct,
    heading,
    metric,
    metrics_block,
    polarity_for,
    table,
)

SOURCE = f"日线，来源 Aragon 本地计算 {cite('S4')}"
NEUTRAL_NOTE = "中性漂移，不含方向观点"
DIM_ORDER = ("fundamentals", "valuation", "technicals", "strategy", "news")
CONFLICT_TEXT = {
    "direction": "模型评级与量化综合评分方向相反，请对照各维度明细自行判断。",
    "conviction": "模型置信度高于量化证据所支持的水平，请关注证据覆盖与分歧度。",
    "target": "目标价与评级方向不一致，或超出六个月模拟分布的极端分位区间，需要额外论据。",
}
SCENARIO_NAMES = ("bear", "base", "bull")
#: 背离提示的固定尾句（RV-1：只标不改）。不含数字，因此不会变成不可溯源的数字声明。
CONFLICT_SUFFIX = "以上仅为一致性提示，只标不改：引擎不改写评级与目标价。"


def forecast_calib_layers(calibration: dict[str, Any]) -> list[dict[str, Any]]:
    """`facts.calibration` → 校准层清单（唯一入口是 `quant.forecast.calibration_layers`）。

    层映射与层文字的**唯一真源**是 `quant.forecast`（`CALIB_LEVELS` → `cover95/80/50`，
    文字在 `CALIB_INTERVAL_TEXT` / `CALIB_NOMINAL_TEXT`）。`report_evidence` → `quant`
    的依赖方向合法（`quant` 不反向 import 本包），所以这里是**顶层导入**而不是本地兜底表：
    复制一份兜底表会让真源改一次而报告继续输出旧文案，没有任何测试会红。

    Args:
        calibration: `facts.calibration`；`levels` 缺省/空（老报告与夹具）时由
            `calib_layers` 自己退回老口径两层，这里不另立一套层集合语义。

    Returns:
        `[{"level", "coverKey", "interval", "nominal"}]`，按 `CALIB_LEVELS` 排序。
    """
    layers = calibration_layers(calibration)
    # 空清单只可能来自「`layers` 键给了非空但畸形、且 `levels` 也没登记过」——
    # 交给同一个入口按缺省口径再取一次，绝不在此处手写第二份层集合。
    return layers or calibration_layers({"levels": None})


def drift_note(forecast: dict[str, Any]) -> str:
    """预测口径的一句话：有受限漂移时用 `forecast.note`（非承诺），否则用 `NEUTRAL_NOTE`。"""
    note = forecast.get("note")
    return str(note) if note else NEUTRAL_NOTE


def forecast_horizon(forecast: dict[str, Any], h: int) -> dict[str, Any] | None:
    return next((row for row in forecast.get("horizons") or [] if row.get("h") == h), None)


def interval_text(forecast: dict[str, Any]) -> str:
    row = forecast_horizon(forecast, 63) or {}
    return fmt_range(row.get("p10"), row.get("p90"))


def _metrics(fusion: dict[str, Any], forecast: dict[str, Any]) -> dict[str, Any]:
    labels = contract()["metricsLabels"]["outlook"]
    return metrics_block(
        [
            metric(labels[0], fmt_signed(fusion.get("score")), polarity_for(fusion.get("score"), 0.6), ["S4"]),
            metric(labels[1], fmt_pct(fusion.get("coverage")), "neutral", ["S4"]),
            metric(labels[2], fmt_num(fusion.get("dispersion")), "neutral", ["S4"]),
            metric(labels[3], interval_text(forecast), "neutral", ["S4"]),
        ]
    )


def _fusion_table(fusion: dict[str, Any]) -> dict[str, Any]:
    by_id = {dim["id"]: dim for dim in fusion.get("dims") or []}
    rows = []
    for key in DIM_ORDER:
        dim = by_id.get(key)
        if dim is None:
            continue
        rows.append(
            {
                "dim": dim["label"],
                "score": fmt_signed(dim["score"]) if dim.get("available") else "数据不足",
                "weight": fmt_num(dim.get("weight")),
                "basis": dim.get("basis") or DASH,
            }
        )
    unavailable = any(not dim.get("available") for dim in by_id.values())
    detail = "权重与阈值为固定启发式，不构成对未来的拟合" + (
        "；缺数据维度的权重已按可用维度重分配" if unavailable else ""
    )
    caption = fit_caption(contract()["captions"]["fusion"], detail, SOURCE)
    return table(caption, [("dim", "维度"), ("score", "评分"), ("weight", "权重"), ("basis", "依据")], rows)


def _fan_chart(plot: dict[str, Any], forecast: dict[str, Any]) -> dict[str, Any] | None:
    fan = plot.get("fan") or {}
    history, future = fan.get("history") or {}, fan.get("future") or {}
    closes, steps = history.get("close") or [], future.get("steps") or []
    if not closes or not steps:
        return None
    hist_n = len(closes)
    keep = [i for i, step in enumerate(steps) if step > 0]
    labels = [*history["labels"], *[future["labels"][i] for i in keep]]
    pad_future = [None] * len(keep)
    series = [{"name": "历史收盘", "data": [*closes, *pad_future]}]
    for key, name in (("p5", "P5"), ("p25", "P25"), ("p50", "P50"), ("p75", "P75"), ("p95", "P95")):
        junction = closes[-1]
        series.append({"name": name, "data": [*([None] * (hist_n - 1)), junction, *[future[key][i] for i in keep]]})
    note = f"{forecast.get('method', 'FHS-GARCH(1,1)')}，{drift_note(forecast)}；{METHOD_STATEMENT}"
    prefix = contract()["captionPrefix"]
    return chart("band", f"{prefix}价格扇形图", labels, series, note)


def _forecast_table(forecast: dict[str, Any]) -> dict[str, Any]:
    rows = [
        {
            "h": row["label"],
            "p5": fmt_price(row["p5"]),
            "p25": fmt_price(row["p25"]),
            "p50": fmt_price(row["p50"]),
            "p75": fmt_price(row["p75"]),
            "p95": fmt_price(row["p95"]),
            "pup": fmt_pct(row.get("pUp")),
            "var": fmt_pct(row.get("var95")),
            "cvar": fmt_pct(row.get("cvar95")),
            "touch": f"{fmt_pct(row.get('touchUp10'))}/{fmt_pct(row.get('touchDn10'))}",
        }
        for row in forecast.get("horizons") or []
    ]
    columns = [
        ("h", "期限"),
        ("p5", "P5"),
        ("p25", "P25"),
        ("p50", "P50"),
        ("p75", "P75"),
        ("p95", "P95"),
        ("pup", "上涨概率"),
        ("var", "VaR95"),
        ("cvar", "CVaR95"),
        ("touch", "触及±10%"),
    ]
    caption = fit_caption(contract()["captions"]["forecast"], f"{METHOD_STATEMENT}{drift_note(forecast)}", SOURCE)
    return table(caption, columns, rows)


def _ladder_table(ladder: list[dict[str, Any]], forecast: dict[str, Any]) -> dict[str, Any]:
    """目标空间对照表。`ladder` 与扇形图出自同一批模拟路径，所以口径取自同一个 `forecast`。"""
    rows = [
        {
            "d": fmt_signed_pct(row["d"], 0),
            "price": fmt_price(row["price"]),
            "end": fmt_pct(row.get("pEnd")),
            "touch": fmt_pct(row.get("pTouch")),
        }
        for row in ladder
    ]
    columns = [("d", "档位"), ("price", "价位"), ("end", "6个月后到达概率"), ("touch", "6个月内触及概率")]
    detail = f"{drift_note(forecast)}；价位为现价的固定涨跌幅档，不是目标价；可对照评级目标价"
    return table(fit_caption(contract()["captions"]["ladder"], detail, SOURCE), columns, rows)


def _scenario_blocks(scenario: dict[str, Any], model_assumptions: dict[str, str]) -> tuple[list[Any], bool]:
    items, used_fallback = [], False
    for name in SCENARIO_NAMES:
        row = scenario[name]
        text = model_assumptions.get(name)
        if not text:
            text, used_fallback = interp.fallback_scenario_text(name), True
        items.append(
            {
                "name": name,
                "targetPrice": row["price"],
                "probability": row["probability"],
                "assumptions": text[:400],
            }
        )
    note = (
        f"{contract()['scenarioNotePrefix']}6 个月分布的 P10、P50、P90（统计区间，不是估值目标价）；"
        f"概率加权情景价 {fmt_price(scenario.get('weightedPrice'))}（{fmt_signed_pct(scenario.get('weightedPct'))}），"
        f"仅为情景加权结果，不是目标价。{cite('S4')}"
    )
    return [{"type": "scenario", "scenarios": items}, {"type": "paragraph", "text": note}], used_fallback


def _calibration_rows(calibration: dict[str, Any]) -> list[dict[str, Any]]:
    """校准表的行：层文字与覆盖字段的映射**只**取自 `forecast.calib_layers`（单一真源）。

    老报告的 `levels` 是 `(80, 50)`，于是只出两行；新口径 `(95, 80, 50)` 出三行。
    每一行的名义层与它自己的 `coverKey` 绑定（95→cover95 / 80→cover80 / 50→cover50），
    绝不把某一层的覆盖率安到另一层的名义覆盖率上。
    """
    rows: list[dict[str, Any]] = [
        {"item": "名义起点数", "value": f"{calibration['origins']} 个（窗口重叠，有效样本更少）"},
    ]
    for layer in forecast_calib_layers(calibration):
        rows.append({
            "item": f"{layer['interval']} 区间覆盖",
            "value": f"{fmt_pct(calibration.get(layer['coverKey']))}（{layer['nominal']}）",
        })
    rows.append({"item": "判读", "value": calibration.get("text") or DASH})
    return rows


def _calibration_table(calibration: dict[str, Any]) -> dict[str, Any]:
    if calibration.get("status") != "ok":
        rows = [{"item": "判读", "value": calibration.get("text") or "样本不足，不判断"}]
    else:
        rows = _calibration_rows(calibration)
    detail = "滚动起点自检，区间覆盖率偏离时需谨慎使用预测区间"
    return table(
        fit_caption(contract()["captions"]["calibration"], detail, SOURCE), [("item", "项目"), ("value", "取值")], rows
    )


def _coverage_chart(calibration: dict[str, Any]) -> dict[str, Any] | None:
    """三层区间：名义 vs 实际覆盖率（`chart.kind="coverage"`）。"""
    intervals = [row for row in calibration.get("intervals") or [] if isinstance(row, dict)]
    if not intervals:
        return None
    labels = [f"{float(row.get('level') or 0):g}%" for row in intervals]
    nominal = [float(row.get("level") or 0.0) for row in intervals]
    actual = [row.get("actual") for row in intervals]
    if not any(value is not None for value in actual):
        return None
    prefix = contract()["captionPrefix"]
    note = "名义覆盖率为区间设计值，实际覆盖率为复盘样本中的兑现比例；两者差距即校准偏差。"
    return chart(
        "coverage",
        f"{prefix}区间覆盖率（名义 vs 实际）",
        labels,
        [{"name": "名义", "data": nominal}, {"name": "实际", "data": actual}],
        note,
    )


def _reliability_chart(calibration: dict[str, Any]) -> dict[str, Any] | None:
    """可靠性曲线（`chart.kind="reliability"`）：预测概率 vs 实际频率，note 写 ECE。"""
    bins = [row for row in calibration.get("bins") or [] if isinstance(row, dict)]
    if not bins:
        return None
    labels = [f"{index + 1}" for index in range(len(bins))]
    predicted = [row.get("predicted") for row in bins]
    actual = [row.get("actual") for row in bins]
    ece = calibration.get("ece")
    note = "对角虚线为完美校准；柱高为每箱样本的实际兑现频率。"
    if isinstance(ece, (int, float)):
        note = f"期望校准误差 ECE {float(ece):.3f}；{note}"
    prefix = contract()["captionPrefix"]
    return chart(
        "reliability",
        f"{prefix}概率可靠性曲线",
        labels,
        [{"name": "预测概率", "data": predicted}, {"name": "实际频率", "data": actual}],
        note,
    )


def _depth_charts(facts: dict[str, Any]) -> list[dict[str, Any]]:
    """校准两个图；不可得时不出图（表与 callout 已经说明原因，不重复占版面）。"""
    calibration = facts.get("calibrationDepth")
    if not isinstance(calibration, dict) or not calibration.get("available"):
        return []
    return [block for block in (
        _reliability_chart(calibration), _coverage_chart(calibration),
    ) if block is not None]


def _ledger_table(ledger: dict[str, Any], forecast: dict[str, Any]) -> dict[str, Any] | None:
    review = (ledger or {}).get("review") or []
    if not review:
        return None
    label = {row["h"]: row["label"] for row in forecast.get("horizons") or []}
    rows = [
        {
            "version": f"v{row['version']}（{row['originDate']}）",
            "h": label.get(row["h"], f"{row['h']} 日"),
            "mid": fmt_price(row["p50"]),
            "band": fmt_range(row.get("p5"), row.get("p95")),
            "actual": fmt_price(row["actual"]),
            "bucket": row["bucket"],
            "in50": "是" if row.get("hit50") else "否",
            "in90": "是" if row.get("hit90") else "否",
        }
        for row in review[:10]
    ]
    summary = ledger.get("summary")
    detail = "回看上一版冻结的预测在今天的实际命中情况"
    if summary:
        detail += f"；已到期 {summary['n']} 条，其中 {summary['hit50']} 条落在 P25 至 P75，{summary['hit90']} 条落在 P5 至 P95"  # noqa: E501
    columns = [
        ("version", "来源版本"),
        ("h", "期限"),
        ("mid", "预测中位"),
        ("band", "P5至P95区间"),
        ("actual", "实际"),
        ("bucket", "落点"),
        ("in50", "P25至P75内"),
        ("in90", "P5至P95内"),
    ]
    return table(fit_caption(contract()["captions"]["ledger"], detail, SOURCE), columns, rows)


# ── 评级一致性（只标不改）─────────────────────────────────────────────────


def _finite(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value) if math.isfinite(value) else None


def _target_conflict(rating: dict[str, Any], forecast: dict[str, Any]) -> bool:
    target, s0 = _finite(rating.get("targetPrice")), _finite(forecast.get("s0"))
    row = forecast_horizon(forecast, 126) or {}
    if target is None or s0 is None:
        return False
    stance = rating.get("stance")
    if (stance == "buy" and target <= s0) or (stance == "sell" and target >= s0):
        return True
    low, high = _finite(row.get("p5")), _finite(row.get("p95"))
    return low is not None and high is not None and not low <= target <= high


def rating_conflict(rating: dict[str, Any], fusion: dict[str, Any], forecast: dict[str, Any]) -> dict[str, Any] | None:
    """三类背离：direction / conviction / target。命中返回 `{kind, kinds, stance, lean, score}`。"""
    stance, lean = rating.get("stance"), fusion.get("lean")
    kinds: list[str] = []
    if (stance, lean) in (("buy", "sell"), ("sell", "buy")):
        kinds.append("direction")
    conviction, suggested = rating.get("conviction"), fusion.get("suggestedConviction")
    if isinstance(conviction, int) and isinstance(suggested, int) and conviction > suggested + 1:
        kinds.append("conviction")
    if _target_conflict(rating, forecast):
        kinds.append("target")
    if not kinds:
        return None
    return {"kind": kinds[0], "kinds": kinds, "stance": stance, "lean": lean, "score": fusion.get("score")}


def conflict_callout(conflict: dict[str, Any]) -> dict[str, Any]:
    text = "".join(CONFLICT_TEXT[kind] for kind in conflict["kinds"])
    # RV-1 的「只标不改」必须写在读者看得见的地方：引擎不重写 rating.targetPrice，
    # 也不把评级改成融合倾向——它只把背离标出来，让读者自行判断。
    return callout("warn", callout_title("ratingConflict"), f"{text}{CONFLICT_SUFFIX}")


def _calibration_warning(calibration: dict[str, Any]) -> dict[str, Any] | None:
    if calibration.get("status") != "ok" or calibration.get("verdict") not in ("narrow", "wide"):
        return None
    return callout("warn", callout_title("calibration"), f"{calibration.get('text')}：请降低对预测区间宽度的依赖。")


def split_model_scenarios(plain: list[Any]) -> tuple[list[Any], dict[str, str]]:
    """摘出模型写的 scenario，只取每个情景的 assumptions（数值一律以引擎为准）。"""
    assumptions: dict[str, str] = {}
    rest: list[Any] = []
    for block in plain:
        if isinstance(block, dict) and block.get("type") == "scenario":
            for item in block.get("scenarios") or []:
                text = str(item.get("assumptions") or "").strip() if isinstance(item, dict) else ""
                # 上一次拼装留下的模板假设不算模型原文（再次拼装时仍记 fallback，保持幂等）。
                if text and item["name"] in SCENARIO_NAMES and text != interp.fallback_scenario_text(item["name"]):
                    assumptions.setdefault(item["name"], text)
            continue
        rest.append(block)
    return rest, assumptions


def build_outlook_section(
    facts: dict[str, Any],
    plot: dict[str, Any],
    rating: dict[str, Any],
    plain: list[Any],
    known_ids: set[str],
    repairs: list[str],
) -> tuple[list[Any], dict[str, str], dict[str, Any] | None]:
    """返回 (blocks, interpretation 记录, 评级背离)。"""
    forecast, fusion = facts.get("forecast") or {}, facts.get("fusion") or {}
    plain, assumptions = split_model_scenarios(plain)
    plain, model_bullets = interp.split_falsifiers(plain)
    extras = [block for block in plain if not interp.is_reserved_callout(block, "outlook")]
    picked = interp.pick_interpretation(plain, "outlook", known_ids, repairs)
    falsifiers = interp.pick_falsifiers(model_bullets, known_ids)
    fallback_items = [{"text": text, "sourceRefs": ["S4"]} for text in interp.fallback_falsifiers(facts)]
    conflict = rating_conflict(rating, fusion, forecast)
    blocks: list[Any] = [
        item
        for item in (
            conflict_callout(conflict) if conflict else None,
            _calibration_warning(facts.get("calibration") or {}),
        )
        if item
    ]
    blocks += [
        _metrics(fusion, forecast),
        picked or interp.interpretation_block("outlook", interp.fallback_outlook(fusion)),
        _fusion_table(fusion),
    ]
    fan = _fan_chart(plot, forecast)
    if fan is not None:
        blocks.append(fan)
    blocks += [_forecast_table(forecast), _ladder_table(facts.get("ladder") or [], forecast)]
    scenario_blocks, scenario_fallback = _scenario_blocks(facts["scenario"], assumptions)
    blocks += scenario_blocks
    blocks += [heading(contract()["falsifiers"]["heading"]), {"type": "bullets", "items": falsifiers or fallback_items}]
    blocks.append(_calibration_table(facts.get("calibration") or {}))
    blocks += _depth_charts(facts)
    ledger = _ledger_table(facts.get("ledger") or {}, forecast)
    if ledger is not None:
        blocks.append(ledger)
    status = {
        "outlook": "model" if picked else "fallback",
        "falsifiers": "model" if falsifiers else "fallback",
        "scenario": "fallback" if scenario_fallback else "model",
    }
    return [*blocks, *extras], status, conflict
