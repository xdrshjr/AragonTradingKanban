"""杜邦拆解（spec §9.2）：三因子与五因子 ROE 分解。

**恒等式是本模块唯一的正确性判据**：`ROE = 净利率 �� 总资产周转率 × 权益乘数`。
每个因子的输入只要有一项缺失，该因子就是 `None` —— 写 0 会让「权益乘数 = 0」
读成「公司没有负债」，与「数据缺一项」在投研语义里完全相反。

口径说明（`tables.py` 给的是**年初至今累计值**）：

- 净利率 = 归母净利 / 营收，累计口径，无年化。
- 总资产周转率 = 营收 / 期末总资产，累计口径，**不年化**。
- 权益乘数 = 期末总资产 / 期末净资产。
- 若以累计口径的周转率去乘，得到的 ROE 与「累计 ROE」同量级，二者可直接比对；
  与年化 ROE 比对时会偏低，这一点在 `basis` 字段里写明，避免读者误判。

五因子在此之上再拆两层：

- 税负 = 净利 / 税前利润（越小说明税负越重）。
- 息税前利润率 = EBIT / 营收。
于是 `ROE = 税负 × 息税前利润率 × 周转率 × 权益乘数`。
"""

from __future__ import annotations

from typing import Any

#: 各因子在恒等式里的乘号位置（三因子）。
THREE_FACTOR_KEYS = ("netMargin", "assetTurnover", "equityMultiplier")
FIVE_FACTOR_KEYS = (
    "taxBurden",
    "ebitMargin",
    "assetTurnover",
    "equityMultiplier",
)

BASIS_NOTE = (
    "周转率与利润率均为年初至今累计口径、未年化；"
    "因此三因子乘积对齐的是累计 ROE，而不是年化 ROE。"
)


def _finite(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return (
        number
        if number == number and number not in (float("inf"), float("-inf"))
        else None
    )


def safe_div(numerator: Any, denominator: Any) -> float | None:
    """分母为 0 / 缺失时返回 `None`。**不返回 0**，那是另一个含义。"""
    top, bottom = _finite(numerator), _finite(denominator)
    if top is None or bottom is None or bottom == 0:
        return None
    return top / bottom


def _ratio_pct(numerator: Any, denominator: Any) -> float | None:
    """百分数形态的比率（净利率这类要给人看的字段）。"""
    value = safe_div(numerator, denominator)
    return None if value is None else value * 100.0


def factor_row(period: dict[str, Any]) -> dict[str, Any]:
    """单期五因子 + 已算好的三因子乘积与五因子乘积。"""
    revenue = period.get("revenue")
    net_profit = period.get("netProfit")
    total_assets = period.get("totalAssets")
    equity = period.get("equity")
    ebit = period.get("ebit")
    pre_tax = period.get("preTaxProfit")

    net_margin = _ratio_pct(net_profit, revenue)
    asset_turnover = safe_div(revenue, total_assets)
    equity_multiplier = safe_div(total_assets, equity)
    tax_burden = safe_div(net_profit, pre_tax)
    ebit_margin = _ratio_pct(ebit, revenue)

    three = None
    if None not in (net_margin, asset_turnover, equity_multiplier):
        three = net_margin * asset_turnover * equity_multiplier
    five = None
    if None not in (
        tax_burden,
        ebit_margin,
        asset_turnover,
        equity_multiplier,
    ):
        five = tax_burden * ebit_margin * asset_turnover * equity_multiplier

    return {
        "period": period.get("period"),
        "label": period.get("label"),
        "netMargin": net_margin,
        "assetTurnover": asset_turnover,
        "equityMultiplier": equity_multiplier,
        "taxBurden": tax_burden,
        "ebitMargin": ebit_margin,
        "roeThreeFactor": three,
        "roeFiveFactor": five,
        "roeReported": _finite(period.get("roe")),
    }


def _change(
    current: dict[str, Any], prior: dict[str, Any] | None
) -> dict[str, Any]:
    """三因子的上期对比。任一缺失给 `None`，不补 0。"""
    if prior is None:
        return {
            "netMargin": None,
            "assetTurnover": None,
            "equityMultiplier": None,
        }
    out: dict[str, Any] = {}
    for key in THREE_FACTOR_KEYS:
        now, before = _finite(current.get(key)), _finite(prior.get(key))
        out[key] = None if now is None or before is None else now - before
    return out


def drivers(current: dict[str, Any], prior: dict[str, Any] | None) -> str:
    """一句话归因：ROE 的变化主要来自哪个因子。全缺时说「无法归因」。"""
    if prior is None:
        return "只有一期数据，无法归因。"
    changes = _change(current, prior)
    scored = [
        (abs(value), key)
        for key, value in changes.items()
        if value is not None
    ]
    if not scored:
        return "三因子缺失，无法归因。"
    _, top = max(scored)
    text = {
        "netMargin": "净利率（盈利能力）",
        "assetTurnover": "总资产周转率（运营效率）",
        "equityMultiplier": "权益乘数（财务杠杆）",
    }[top]
    current_roe, prior_roe = (
        _finite(current.get("roeThreeFactor")),
        _finite(prior.get("roeThreeFactor")),
    )
    if current_roe is None or prior_roe is None:
        return f"ROE 变化主要来自{text}。"
    direction = "上升" if current_roe >= prior_roe else "下降"
    return f"ROE {direction}主要来自{text}。"


def dupont(statements: dict[str, Any] | None) -> dict[str, Any]:
    """三因子与五因子 ROE 分解。

    Args:
        statements: `tables.build_statements()` 的返回值；允许为 `None`。

    Returns:
        `{"periods", "latest", "prior", "changes", "drivers", "basis", ...}`
        组成的字典。输入为空或没有报告期时返回 `available=False` 与中文
        `reason`（**不抛异常**），由调用方决定是否出 `callout`。
    """
    periods = (statements or {}).get("periods")
    if not isinstance(periods, list) or not periods:
        return {
            "available": False,
            "reason": "缺少财务报告期数据，杜邦拆解无法计算",
            "periods": [],
            "latest": None,
            "prior": None,
            "basis": BASIS_NOTE,
        }
    rows = [
        factor_row(period) for period in periods if isinstance(period, dict)
    ]
    if not rows:
        return {
            "available": False,
            "reason": "财务报告期结构不认识，杜邦拆解无法计算",
            "periods": [],
            "latest": None,
            "prior": None,
            "basis": BASIS_NOTE,
        }
    latest = rows[0]
    prior = rows[1] if len(rows) > 1 else None
    return {
        "available": latest["roeThreeFactor"] is not None,
        "reason": ""
        if latest["roeThreeFactor"] is not None
        else "三因子输入项缺失，无法得到乘积",
        "periods": rows[:4],
        "latest": latest,
        "prior": prior,
        "changes": _change(latest, prior),
        "drivers": drivers(latest, prior),
        "basis": BASIS_NOTE,
        "identity": "ROE = 净利率 × 总资产周转率 × 权益乘数",
    }


__all__ = [
    "BASIS_NOTE",
    "FIVE_FACTOR_KEYS",
    "THREE_FACTOR_KEYS",
    "drivers",
    "dupont",
    "factor_row",
    "safe_div",
]
