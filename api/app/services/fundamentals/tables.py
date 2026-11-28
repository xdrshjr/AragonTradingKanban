"""三表趋势（spec §9.1）：近 8 个报告期的核心财务指标。

四条纪律，全部由本模块承担：

1. **绝不插值**。缺失报告期留 `None`，只计 `coverage`。插值会把「趋势」变成
   虚构——一条平滑上升的线里可能一半是编的，而读者无从分辨。
2. **绝不猜口径**。`akshare.stock_financial_abstract` 给的是**年初至今累计值**：
   Q1 < H1 < Q3 < 年报。所以 YoY 只能与「去年同期同一报告期」对比；拿相邻两期
   相减会凭空造出一个 50% 的假下滑。累计口径这件事在 `note` 里显式写出来。
3. **绝不推算编造**。总资产没有直接列，但可由 `净资产 / (1 - 资产负债率)` 恒等式
   还原，这是同一份报表里的两个真实数字，属于**换算**而非编造，记为
   `totalAssetsDerived: True`。应收账款余额不在本接口里，宁可为 `None`。
4. **拿不到就 `None`**。非 A 股、依赖缺失、接口异常一律返回 `None`，由调用方出
   `callout`；**任何异常都不抛给调用方**（spec §19 M0 的不可得语义）。
"""

from __future__ import annotations

import math
import threading
from typing import Any

#: 报告期数量（spec §9.1：近 8 个报告期）。
PERIOD_COUNT = 8
#: 单次外部调用的硬截止（秒）。akshare 内部超时不一致，外层再兜一层。
DEADLINE_SECONDS = 25.0

#: 指标行在接口里的中文名。同名行（接口有重复）取第一条。
METRIC_LABELS: dict[str, str] = {
    "revenue": "营业总收入",
    "netProfit": "归母净利润",
    "ocf": "经营现金流量净额",
    "equity": "股东权益合计(净资产)",
    "roe": "净资产收益率(ROE)",
    "debtRatio": "资产负债率",
    "ebitMargin": "息税前利润率",
    "taxRate": "所得税/利润总额",
    "revenueYoy": "营业总收入增长率",
    "netProfitYoy": "归属母公司净利润增长率",
}

#: 计入 `coverage` 的六项核心指标（spec §9.1 的六列）。
CORE_KEYS = ("revenue", "netProfit", "ocf", "totalAssets", "equity", "roe")

#: 中间报告期是累计值，这条提示必须跟数据一起走，否则趋势解读一定跑偏。
CUMULATIVE_NOTE = (
    "中间报告期为年初至今累计值，不可与相邻期直接比较；"
    "YoY 已对齐去年同期同一报告期。"
)

_QUARTER_BY_MONTH = {"03": "Q1", "06": "Q2", "09": "Q3"}


def run_with_deadline(job: Any, seconds: float = DEADLINE_SECONDS) -> Any:
    """在守护线程里跑 `job`，超过 `seconds` 返回 `None`，异常也返回 `None`。

    外部数据接口的超时行为不可信（有的走 requests 默认值、有的根本不设），
    所以外层必须自己兜一层。守护线程不会被回收等待，超时即放弃结果。
    """
    box: dict[str, Any] = {}

    def runner() -> None:
        try:
            box["value"] = job()
        except BaseException as exc:  # noqa: BLE001 - 外部接口什么都能抛
            box["error"] = exc

    thread = threading.Thread(target=runner, daemon=True)
    thread.start()
    thread.join(seconds)
    if thread.is_alive():
        return None
    return box.get("value")


def as_float(value: Any) -> float | None:
    """宽松转 `float`：`NaN` / `"--"` / `None` / 布尔一律 `None`。

    pandas 的缺失值会以 `numpy.nan` 或字符串 `"--"` 两种形态出现，两种都必须
    落到 `None`，否则 `None` 与 `nan` 会在下游比较里互相骗过。
    """
    if value is None or isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _date_columns(frame: Any) -> list[str]:
    """接口把报告期做成列名（`YYYYMMDD`），按接口给出的顺序（新→旧）返回。"""
    out: list[str] = []
    for column in list(frame.columns):
        text = str(column).strip()
        if len(text) == 8 and text.isdigit():
            out.append(text)
    return out


def period_label(column: str) -> str:
    """`20260930` → `2026Q3`；`20251231` → `2025年报`。"""
    month = column[4:6]
    if month == "12":
        return f"{column[:4]}年报"
    return f"{column[:4]}{_QUARTER_BY_MONTH.get(month, month)}"


def _row_positions(frame: Any) -> dict[str, int]:
    """中文指标名 → 行号（重名取第一条，接口的第二条是不同口径）。"""
    positions: dict[str, int] = {}
    try:
        labels = frame["指标"].astype(str).tolist()
    except Exception:  # noqa: BLE001 - 列名漂移时按不可得处理
        return positions
    for position, label in enumerate(labels):
        positions.setdefault(str(label).strip(), position)
    return positions


def _cell(
    frame: Any, positions: dict[str, int], key: str, column: str
) -> float | None:
    position = positions.get(METRIC_LABELS[key])
    if position is None:
        return None
    try:
        return as_float(frame.iloc[position][column])
    except Exception:  # noqa: BLE001 - 单格取不到不影响其它格
        return None


def year_over_year(current: float | None, prior: float | None) -> float | None:
    """同比增速（%）。负基数或零基数上算增速没有意义，返回 `None` 而不是数字。"""
    if current is None or prior is None or prior <= 0:
        return None
    return (current / prior - 1.0) * 100.0


def _total_assets(
    equity: float | None, debt_ratio: float | None
) -> float | None:
    """`净资产 / (1 - 资产负债率)` 还原总资产；两个输入必须是同一份报表的。"""
    if equity is None or debt_ratio is None or not 0 <= debt_ratio < 100:
        return None
    return equity / (1.0 - debt_ratio / 100.0)


def _yoy_or_compute(
    frame: Any,
    positions: dict[str, int],
    yoy_key: str,
    base_key: str,
    column: str,
    prior_column: str | None,
    current: float | None,
) -> float | None:
    """YoY：接口给了就用接口的，没给才用「去年同期同报告期」自己算。

    `yoy_key` 是接口里的增速行（`营业总收入增长率`），`base_key` 是它的基数行
    （`营业总收入`）——两者不能混用，混了就等于同比对齐到别的指标上。
    """
    value = _cell(frame, positions, yoy_key, column)
    if value is not None or prior_column is None:
        return value
    prior = _cell(frame, positions, base_key, prior_column)
    return year_over_year(current, prior)


def _tax_derived(
    net_profit: float | None, tax_rate_pct: float | None
) -> float | None:
    """税前利润 = 净利 / (1 - 实际税率)。税率缺失或 ≥100% 时无意义，返回 `None`。"""
    if net_profit is None or tax_rate_pct is None or tax_rate_pct >= 100:
        return None
    return net_profit / (1.0 - tax_rate_pct / 100.0)


def _period_yoy(
    frame: Any,
    positions: dict[str, int],
    column: str,
    prior_column: str | None,
    revenue: float | None,
    net_profit: float | None,
) -> tuple[float | None, float | None]:
    """两个 YoY 一起算，省掉一次重复的 `_cell` 查找。"""
    revenue_yoy = _yoy_or_compute(
        frame,
        positions,
        "revenueYoy",
        "revenue",
        column,
        prior_column,
        revenue,
    )
    profit_yoy = _yoy_or_compute(
        frame,
        positions,
        "netProfitYoy",
        "netProfit",
        column,
        prior_column,
        net_profit,
    )
    return revenue_yoy, profit_yoy


def _build_period(
    frame: Any,
    positions: dict[str, int],
    column: str,
    prior_column: str | None,
) -> dict[str, Any]:
    """单个报告期的所有口径。缺哪项就是 `None`，不做任何补齐。"""
    revenue = _cell(frame, positions, "revenue", column)
    net_profit = _cell(frame, positions, "netProfit", column)
    equity = _cell(frame, positions, "equity", column)
    debt_ratio = _cell(frame, positions, "debtRatio", column)
    ebit_margin_pct = _cell(frame, positions, "ebitMargin", column)
    tax_rate_pct = _cell(frame, positions, "taxRate", column)
    total_assets = _total_assets(equity, debt_ratio)
    revenue_yoy, profit_yoy = _period_yoy(
        frame, positions, column, prior_column, revenue, net_profit
    )

    ebit = None
    if revenue is not None and ebit_margin_pct is not None:
        ebit = revenue * ebit_margin_pct / 100.0

    return {
        "period": column,
        "label": period_label(column),
        "cumulative": column[4:6] != "12",
        "revenue": revenue,
        "revenueYoy": revenue_yoy,
        "netProfit": net_profit,
        "netProfitYoy": profit_yoy,
        "ocf": _cell(frame, positions, "ocf", column),
        "totalAssets": total_assets,
        "totalAssetsDerived": total_assets is not None,
        "equity": equity,
        "roe": _cell(frame, positions, "roe", column),
        "ebit": ebit,
        "preTaxProfit": _tax_derived(net_profit, tax_rate_pct),
        "ebitMarginPct": ebit_margin_pct,
        "taxRatePct": tax_rate_pct,
        # 本接口不含应收账款余额，只用周转率反推会得到噪声，所以直接留空。
        "accountsReceivable": None,
    }


def _prior_year_column(column: str, columns: list[str]) -> str | None:
    """去年同期同一报告期（月份日相同、年份减一）。"""
    try:
        target = f"{int(column[:4]) - 1}{column[4:]}"
    except ValueError:
        return None
    return target if target in columns else None


def _coverage(periods: list[dict[str, Any]]) -> float:
    """非空单元格占比。**只用于告诉读者「这份表填了几成」**，不参与任何计算。"""
    total = len(periods) * len(CORE_KEYS)
    if not total:
        return 0.0
    filled = sum(
        1
        for period in periods
        for key in CORE_KEYS
        if period.get(key) is not None
    )
    return round(filled / total, 4)


def statements_from_frame(
    frame: Any, *, limit: int = PERIOD_COUNT
) -> dict[str, Any] | None:
    """把接口 DataFrame 转成 8 期结构化口径。**纯函数**，不联网、不读库。

    Args:
        frame: `stock_financial_abstract` 返回的 DataFrame（列含 `指标` 与日期）。
        limit: 取最近多少个报告期。

    Returns:
        含 `periods` / `coverage` / `note` 的字典；接口形状不认识时返回 `None`。
    """
    columns = _date_columns(frame)
    if not columns:
        return None
    positions = _row_positions(frame)
    if not positions:
        return None
    chosen = columns[: max(1, limit)]
    periods = [
        _build_period(
            frame, positions, column, _prior_year_column(column, columns)
        )
        for column in chosen
    ]
    if not any(period.get("revenue") is not None for period in periods):
        return None
    return {
        "periods": periods,
        "coverage": _coverage(periods),
        "note": CUMULATIVE_NOTE,
        "unit": "元",
        "source": "akshare.stock_financial_abstract",
    }


def _normalize_code(symbol: str) -> str | None:
    """`600519` / `600519.SH` / `SH600519` → `600519`；非 6 位数字返回 `None`。"""
    text = str(symbol or "").strip().upper()
    for prefix in ("SH", "SZ", "BJ"):
        if text.startswith(prefix):
            text = text[len(prefix) :]
    text = text.partition(".")[0]
    return text if len(text) == 6 and text.isdigit() else None


def is_a_share(symbol: str, market: str | None = None) -> bool:
    """A 股判定：市场字段优先，缺失时看代码形态（这决定三个资金面接口能否用）。"""
    if market:
        return str(market).strip().upper() == "CN"
    return _normalize_code(symbol) is not None


def _load_frame(symbol: str, market: str | None) -> Any | None:
    """调 `stock_financial_abstract`。**任何失败都是 `None`**，不区分原因。"""
    if not is_a_share(symbol, market):
        return None
    code = _normalize_code(symbol)
    if code is None:
        return None
    try:
        import akshare as ak  # noqa: PLC0415 - 可选依赖，缺了也不该让导入失败
    except Exception:  # noqa: BLE001 - 依赖缺失就是不可得
        return None
    frame = run_with_deadline(
        lambda: ak.stock_financial_abstract(symbol=code), DEADLINE_SECONDS
    )
    if frame is None:
        return None
    try:
        return frame if len(frame) else None
    except TypeError:  # noqa: BLE001 - 形状不认识
        return None


def _cached(session: Any, symbol: str) -> dict[str, Any] | None:
    """读 `market_extra` 缓存；缓存是增强，读失败一律当作没缓存。"""
    if session is None:
        return None
    try:
        from ..market_extra import get, trading_day  # noqa: PLC0415 - 只为可选缓存

        return get(session, "fundamentals", symbol, trading_day())
    except Exception:  # noqa: BLE001 - 缓存不可用不该影响主路径
        return None


def _store(session: Any, symbol: str, payload: dict[str, Any]) -> None:
    if session is None:
        return
    try:
        from ..market_extra import put, trading_day  # noqa: PLC0415

        put(session, "fundamentals", symbol, trading_day(), payload)
    except Exception:  # noqa: BLE001 - 写缓存失败不是错误
        return


def build_statements(
    symbol: str,
    *,
    market: str | None = None,
    session: Any = None,
) -> dict[str, Any] | None:
    """近 8 个报告期的营收/归母净利/经营现金流/总资产/净资产/ROE（含 YoY）。

    Args:
        symbol: 标的代码，`600519` 与 `600519.SH` 两种写法都接受。
        market: `CN` / `HK` / `US`；缺省时按代码形态推断。
        session: 可选 SQLAlchemy `Session`，用于 `market_extra` 日级缓存。

    Returns:
        `{"periods": [...], "coverage": float, "note": str, ...}`；
        非 A 股、依赖缺失、接口失败或字段全空时返回 `None`（**从不抛异常**）。
    """
    cached = _cached(session, symbol)
    if cached and isinstance(cached.get("periods"), list):
        return cached
    frame = _load_frame(symbol, market)
    if frame is None:
        return None
    payload = statements_from_frame(frame)
    if payload is None:
        return None
    payload["symbol"] = symbol
    _store(session, symbol, payload)
    return payload


__all__ = [
    "CORE_KEYS",
    "CUMULATIVE_NOTE",
    "DEADLINE_SECONDS",
    "METRIC_LABELS",
    "PERIOD_COUNT",
    "as_float",
    "build_statements",
    "is_a_share",
    "period_label",
    "run_with_deadline",
    "statements_from_frame",
    "year_over_year",
]
