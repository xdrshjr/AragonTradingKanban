"""盈利质量三指标（spec §9.3）。**全部确定性公式，零主观判断。**

三项与阈值一一对应，阈值本身就是结论的边界：

1. `cfoToNi = 近 3 年 CFO 合计 / 近 3 年归母净利合计`，`< 0.8` → 利润含金量偏低。
   用**合计**而不是逐年平均：单年可被一次性项目搞成负值，合计口径才是可持续的
   现金转化能力。
2. `accrualRatio = (归母净利 - CFO) / 总资产`，`> 0.10` → 应计项偏高。
   用最新一期，取其与当期资产负债表规模匹配。
3. `receivableVsRevenueGrowth = 应收增速 - 营收增速`，`> 0.15` → 收入质量存疑。
   本模块**不猜**应收余额：`tables.py` 的接口没有这一列，所以该项在缺输入时
   返回 `None` 且 `flag=False`、`verdict` 说明缺失——而不是算一个假的 0。

每项都输出 `{value, flag, verdict}`，`verdict` 是中文短句。`value` 缺失时
**不给 0**：0 与「未知」在风控语义里是相反的两件事。
"""

from __future__ import annotations

from typing import Any

#: 阈值真源（spec §9.3 明码写死的三个数字）。
CFO_TO_NI_FLOOR = 0.8
ACCRUAL_RATIO_CEILING = 0.10
RECEIVABLE_GAP_CEILING = 0.15
#: 合计口径的年数。
YEARS = 3

DASH_VERDICT = "输入项缺失，未评估"


def _finite(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if number == number and abs(number) != float("inf") else None


def _sum(values: list[float | None]) -> float | None:
    """合计口径：**任何一期缺失就不合计**。少一期的合计会系统性偏低或偏高。"""
    if not values or any(value is None for value in values):
        return None
    return float(sum(value for value in values if value is not None))


def _item(
    value: float | None, *, flagged: bool, verdict: str
) -> dict[str, Any]:
    return {
        "value": value,
        "flag": bool(flagged),
        "verdict": verdict if value is not None else DASH_VERDICT,
    }


def cfo_to_net_income(periods: list[dict[str, Any]]) -> dict[str, Any]:
    """现金流对净利的转化率（近 3 期合计口径）。"""
    window = periods[:YEARS]
    cfo = _sum([_finite(row.get("ocf")) for row in window])
    net_profit = _sum([_finite(row.get("netProfit")) for row in window])
    if cfo is None or net_profit is None or net_profit <= 0:
        return _item(None, flagged=False, verdict="")
    value = cfo / net_profit
    flagged = value < CFO_TO_NI_FLOOR
    verdict = (
        "利润含金量偏低：经营现金流未能覆盖账面利润"
        if flagged
        else "利润含金量正常：经营现金流覆盖账面利润"
    )
    return _item(value, flagged=flagged, verdict=verdict)


def accrual_ratio(periods: list[dict[str, Any]]) -> dict[str, Any]:
    """应计项比率 `(净利 - CFO) / 总资产`（最新一期）。"""
    if not periods:
        return _item(None, flagged=False, verdict="")
    latest = periods[0]
    net_profit = _finite(latest.get("netProfit"))
    cfo = _finite(latest.get("ocf"))
    total_assets = _finite(latest.get("totalAssets"))
    if (
        net_profit is None
        or cfo is None
        or not total_assets
        or total_assets <= 0
    ):
        return _item(None, flagged=False, verdict="")
    value = (net_profit - cfo) / total_assets
    flagged = value > ACCRUAL_RATIO_CEILING
    verdict = (
        "应计项偏高：利润中非现金部分占比过大"
        if flagged
        else "应计项正常：利润以现金实现为主"
    )
    return _item(value, flagged=flagged, verdict=verdict)


def receivable_vs_revenue_growth(
    periods: list[dict[str, Any]],
) -> dict[str, Any]:
    """应收增速减营收增速（最新一期 YoY）。

    应收余额若不在 `periods` 里（本仓库的数据源就没有），返回 `None`；
    用「应收周转率下降」反推会得到一个方向对、幅度假的数字，宁可留空。
    """
    if not periods:
        return _item(None, flagged=False, verdict="")
    latest = periods[0]
    receivable_now = _finite(latest.get("accountsReceivable"))
    receivable_before = _finite(latest.get("accountsReceivablePrior"))
    revenue_yoy = _finite(latest.get("revenueYoy"))
    if (
        receivable_now is None
        or receivable_before is None
        or receivable_before <= 0
    ):
        return _item(None, flagged=False, verdict="")
    if revenue_yoy is None:
        return _item(None, flagged=False, verdict="")
    receivable_growth = (receivable_now / receivable_before - 1.0) * 100.0
    value = (receivable_growth - revenue_yoy) / 100.0
    flagged = value > RECEIVABLE_GAP_CEILING
    verdict = (
        "收入质量存疑：应收增速显著快于营收增速"
        if flagged
        else "收入质量正常：应收增速未显著快于营收增速"
    )
    return _item(value, flagged=flagged, verdict=verdict)


def earnings_quality(statements: dict[str, Any] | None) -> dict[str, Any]:
    """三项确定性盈利质量指标。

    Args:
        statements: `tables.build_statements()` 的返回值；允许为 `None`。

    Returns:
        `{"available": bool, "cfoToNi": {...}, "accrualRatio": {...},
        "receivableVsRevenueGrowth": {...}, "flags": [...], "reason": str}`。
        三项都可算时 `available=True`；判为异常的项进 `flags`。
    """
    periods = (statements or {}).get("periods")
    if not isinstance(periods, list) or not periods:
        empty = _item(None, flagged=False, verdict="")
        return {
            "available": False,
            "reason": "缺少财务报告期数据，盈利质量无法评估",
            "cfoToNi": dict(empty),
            "accrualRatio": dict(empty),
            "receivableVsRevenueGrowth": dict(empty),
            "flags": [],
        }
    rows = [row for row in periods if isinstance(row, dict)]
    metrics = {
        "cfoToNi": cfo_to_net_income(rows),
        "accrualRatio": accrual_ratio(rows),
        "receivableVsRevenueGrowth": receivable_vs_revenue_growth(rows),
    }
    flags = [
        str(item["verdict"])
        for item in metrics.values()
        if item["flag"] and item["value"] is not None
    ]
    return {
        "available": any(
            item["value"] is not None for item in metrics.values()
        ),
        "reason": "",
        **metrics,
        "flags": flags,
        "thresholds": {
            "cfoToNiBelow": CFO_TO_NI_FLOOR,
            "accrualRatioAbove": ACCRUAL_RATIO_CEILING,
            "receivableGapAbove": RECEIVABLE_GAP_CEILING,
        },
    }


__all__ = [
    "ACCRUAL_RATIO_CEILING",
    "CFO_TO_NI_FLOOR",
    "RECEIVABLE_GAP_CEILING",
    "YEARS",
    "accrual_ratio",
    "cfo_to_net_income",
    "earnings_quality",
    "receivable_vs_revenue_growth",
]
