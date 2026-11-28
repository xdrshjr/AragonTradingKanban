"""北向持股 / 融资余额 / 龙虎榜（spec §8.1）。

三条硬纪律，任何一条被破坏这一章就变成伪数据：

1. **非 A 股整章不适用**。北向、两融、龙虎榜都是 A 股制度性口径，港股美股没有
   等价物。返回 `available=False` + 中文 `reason`，由 `flows_blocks` 出
   `missingFlows` callout——**绝不拿成交量冒充资金流**（那是本章最容易犯的错）。
2. **每个子项独立降级**。只拿到龙虎榜也照样返回，因为「有一项真数据」比
   「整章空白」对读者更有价值；缺失的子项就是 `None`。
3. **口径写在字段旁边**。北向给的是**持股占比**（%），不是资金净流入；两融给的是
   **融资余额**（元）。这两者在报告里被引用时口径不能混，所以序列每点都带 `date`。

关于 `dict | None`：本函数**始终返回 `dict`**，不可得时用 `available=False`。
原因是 `None` 会把 `reason`（为什么不可得）一起丢掉，而 `flows_blocks` 正是靠
`reason` 决定 callout 措辞；这是对 spec 签名的一处有意偏离，已记入可行性报告。
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from ..fundamentals.tables import as_float, is_a_share, run_with_deadline

#: 单次外部调用截止（秒）。
DEADLINE_SECONDS = 20.0
#: 两融逐日明细的总预算（秒）。接口每次只给一天，逐步累加会很快吃满生成预算。
MARGIN_BUDGET_SECONDS = 20.0
#: `chg20d` 需要的点数：最新点 + 20 个交易日前那一点。
CHG_POINTS = 21
#: 非 A 股时给出的理由原文。
NON_A_SHARE_REASON = "北向/两融/龙虎榜为 A 股专属"
#: 席位类型的中文判定词（接口没有直接给类型，只能从原因文本读）。
_SEAT_WORDS = {
    "institution": ("机构", "基金专用", "社保"),
    "hot_money": ("游资", "营业部", "知名私募"),
}


def _empty(reason: str) -> dict[str, Any]:
    return {
        "available": False,
        "reason": reason,
        "northbound": None,
        "margin": None,
        "dragonTiger": [],
    }


def _guard(job: Any, default: Any) -> Any:
    """外部调用统一兜底：异常一律换成 `default`（公开入口「永不抛」）。"""
    try:
        return job()
    except Exception:  # noqa: BLE001 - 外部接口任何异常都等于「不可得」
        return default


def _code(symbol: str) -> str:
    text = str(symbol or "").strip().upper()
    for prefix in ("SH", "SZ", "BJ"):
        if text.startswith(prefix):
            text = text[len(prefix) :]
    return text.partition(".")[0]


def _is_sse(code: str) -> bool:
    """沪市（6 开头，含科创板 688）。两融明细接口按交易所分开，深市走另一支。"""
    return code.startswith("6")


def _session_dates(bars: list[Any], days: int) -> list[str]:
    """`bars` 里的交易日（`YYYYMMDD`，升序），只取最近 `days` 个。"""
    out: list[str] = []
    for bar in bars or []:
        ts = getattr(bar, "ts", None)
        if ts is None:
            continue
        out.append(datetime.fromtimestamp(ts, tz=UTC).strftime("%Y%m%d"))
    return out[-days:] if days > 0 else out


def _change_over(
    points: list[dict[str, Any]], points_back: int = 20
) -> float | None:
    """`最新值 - N 点前的值`（两个都是同一口径的百分数，差是百分点）。"""
    if len(points) < points_back + 1:
        return None
    last, before = (
        points[-1].get("value"),
        points[-points_back - 1].get("value"),
    )
    if last is None or before is None:
        return None
    return round(float(last) - float(before), 4)


def _northbound(code: str, days: int) -> dict[str, Any] | None:
    """北向持股占比序列。返回 `{latestPct, chg20d, series}` 或 `None`。"""
    try:
        import akshare as ak  # noqa: PLC0415 - 可选依赖
    except Exception:  # noqa: BLE001 - 依赖缺失即不可得
        return None
    frame = run_with_deadline(
        lambda: ak.stock_hsgt_individual_em(symbol=code), DEADLINE_SECONDS
    )
    if frame is None:
        return None
    points: list[dict[str, Any]] = []
    try:
        for row in frame.to_dict("records"):
            day = str(row.get("持股日期") or "").strip()[:10]
            value = as_float(row.get("持股数量占A股百分比"))
            if day and value is not None:
                points.append({"date": day, "value": value})
    except Exception:  # noqa: BLE001 - 列名漂移
        return None
    if not points:
        return None
    points.sort(key=lambda item: item["date"])
    points = points[-max(days, CHG_POINTS) :]
    latest = points[-1]
    return {
        "latestPct": round(float(latest["value"]), 4),
        "chg20d": _change_over(points),
        "series": points,
        "unit": "占 A 股发行股本比例（%）",
        "asOf": latest["date"],
    }


def _margin_point(code: str, day: str) -> float | None:
    """某一天的融资余额（元）。只支持沪市：深市接口依赖 openpyxl 版本，缺则不可得。"""
    if not _is_sse(code):
        return None
    try:
        import akshare as ak  # noqa: PLC0415
    except Exception:  # noqa: BLE001
        return None
    frame = run_with_deadline(
        lambda: ak.stock_margin_detail_sse(date=day), DEADLINE_SECONDS
    )
    if frame is None:
        return None
    try:
        for row in frame.to_dict("records"):
            if str(row.get("标的证券代码") or "").strip() == code:
                return as_float(row.get("融资余额"))
    except Exception:  # noqa: BLE001
        return None
    return None


def _margin(code: str, dates: list[str]) -> dict[str, Any] | None:
    """融资余额序列。逐日明细接口 + 总预算，取不满就说清取不满。"""
    start = datetime.now(UTC)
    points: list[dict[str, Any]] = []
    for day in reversed(dates):
        spent = (datetime.now(UTC) - start).total_seconds()
        if spent > MARGIN_BUDGET_SECONDS:
            break
        value = _margin_point(code, day)
        if value is not None:
            points.append({"date": day, "value": value})
        if len(points) >= CHG_POINTS + 5:
            break
    if not points:
        return None
    points.reverse()
    balance = points[-1]["value"]
    change = None
    if len(points) >= CHG_POINTS and points[-CHG_POINTS]["value"]:
        base = float(points[-CHG_POINTS]["value"])
        change = (
            round((float(balance) / base - 1.0) * 100.0, 4) if base else None
        )
    return {
        "balance": round(float(balance), 2),
        "chg20dPct": change,
        "series": points,
        "unit": "元",
        "asOf": points[-1]["date"],
        "coverage": len(points),
    }


def _seat_type(text: str) -> str | None:
    """从原因文本读席位类型。读不出来就是 `None`（渲染为 —），**不猜 `mixed`**。"""
    found = {
        kind
        for kind, words in _SEAT_WORDS.items()
        if any(word in text for word in words)
    }
    if len(found) == 2:
        return "mixed"
    return found.pop() if found else None


def _dragon_tiger(code: str, days: int) -> list[dict[str, Any]]:
    """龙虎榜近 N 次上榜。拿不到返回空列表（与「没上榜」在下游都渲染为空）。"""
    try:
        import akshare as ak  # noqa: PLC0415
    except Exception:  # noqa: BLE001
        return []
    end = datetime.now(UTC)
    start = end - timedelta(days=max(days, 30) * 2)
    frame = run_with_deadline(
        lambda: ak.stock_lhb_detail_em(
            start_date=start.strftime("%Y%m%d"),
            end_date=end.strftime("%Y%m%d"),
        ),
        DEADLINE_SECONDS,
    )
    if frame is None:
        return []
    out: list[dict[str, Any]] = []
    try:
        for row in frame.to_dict("records"):
            if str(row.get("代码") or "").strip() != code:
                continue
            reason = str(row.get("上榜原因") or "").strip()
            detail = str(row.get("解读") or "").strip()
            out.append(
                {
                    "date": str(row.get("上榜日") or "").strip()[:10],
                    "reason": reason or detail or "未披露",
                    "seatType": _seat_type(f"{reason} {detail}"),
                    "netBuy": as_float(row.get("龙虎榜净买额")),
                }
            )
    except Exception:  # noqa: BLE001
        return []
    out.sort(key=lambda item: item["date"], reverse=True)
    return out[:10]


def _missing_reasons(
    code: str,
    northbound: dict[str, Any] | None,
    margin: dict[str, Any] | None,
    dragon: list[dict[str, Any]],
) -> list[str]:
    """逐项说清哪一项没拿到、以及**为什么**（读者据此判断是「无数据」还是「不适用」）。"""
    reasons: list[str] = []
    if northbound is None:
        reasons.append("北向持股接口不可得")
    if margin is None:
        reasons.append(
            "融资余额需逐日明细、深市接口依赖缺失，本次未取到"
            if not _is_sse(code)
            else "融资余额逐日明细未在预算内取到足够天数"
        )
    if not dragon:
        reasons.append("龙虎榜近期无记录或接口不可得")
    return reasons


def build_flows(
    symbol: str,
    bars: list[Any] | None,
    *,
    days: int = 60,
    market: str | None = None,
) -> dict[str, Any]:
    """北向持股、融资余额、龙虎榜三项。

    Args:
        symbol: 标的代码，`600519` 与 `600519.SH` 两种写法都接受。
        bars: `BarRow` 列表，只用来取「最近哪几天是交易日」（两融逐日明细要用）。
        days: 序列回溯天数。
        market: `CN` / `HK` / `US`；缺省按代码形态推断。

    Returns:
        `{"available", "reason", "northbound", "margin", "dragonTiger"}`。
        非 A 股时 `available=False` 且 `reason` 为
        「北向/两融/龙虎榜为 A 股专属」；三项都拿不到时同样 `available=False`。
        **从不抛异常**。
    """
    if not is_a_share(symbol, market):
        return _empty(NON_A_SHARE_REASON)
    code = _code(symbol)
    if not code:
        return _empty("标的代码不可识别，资金面无法查询")

    northbound = _guard(lambda: _northbound(code, days), None)
    dates = _guard(lambda: _session_dates(list(bars or []), days), [])
    margin = _guard(lambda: _margin(code, dates), None)
    dragon = _guard(lambda: _dragon_tiger(code, days), [])

    available = bool(northbound or margin or dragon)
    reasons = _missing_reasons(code, northbound, margin, dragon)
    return {
        "available": available,
        "reason": "" if available else "；".join(reasons),
        "northbound": northbound,
        "margin": margin,
        "dragonTiger": dragon,
    }


__all__ = [
    "CHG_POINTS",
    "DEADLINE_SECONDS",
    "MARGIN_BUDGET_SECONDS",
    "NON_A_SHARE_REASON",
    "build_flows",
]
