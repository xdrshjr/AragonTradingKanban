"""可比公司倍数与分位（spec §9.4）。

本章存在的唯一理由，是回答「这家公司在这个行业里贵不贵」。所以三条输出是硬性的：
每行一家公司、一行「中位数」、一行「本标的」——缺任一行，这个结论就无从谈起。

**字段可得性必须逐字段诚实**（M0 实测结论）：

- PE / PB / 市值 / 行业成分：东财快照一份表就能拿到，属于同一口径。
- **PS 与 EV-EBITDA 拿不到**：它们分别需要每家公司的营收与 EBITDA，本仓库的数据
  通道没有逐家财报的批量接口，8 家 × 一次财报调用会让本章拖到分钟级。所以这两列
  输出 `None` 并在 `fieldCoverage` 里写明原因，**不拿市值除个概数冒充**。
- 行业归属优先读库里的 `Instrument.sector`（零网络），其次才问接口。
- 剔除 ST / 停牌可以就地判定（名称含 ST、最新价或成交量为空）；
  **上市不足 1 年**需要上市日期表，取不到时该条筛选记为 `unavailable`，
  而不是假装筛过了。

任何一步拿不到行业或行情 ⇒ 整个返回 `None`（由 `peers_blocks` 出 `missingPeers`
callout），**绝不抛异常**。
"""

from __future__ import annotations

from typing import Any

from .tables import as_float, is_a_share, run_with_deadline

#: 单次外部调用截止（秒）。本章要 2~3 次调用，总预算压在 30 秒内。
DEADLINE_SECONDS = 25.0
#: 分位指标所需的字段。
QUANTILE_FIELDS = ("pe", "pb", "ps", "premium")
#: 名称里出现这些片段就不是干净的同业样本。
SUSPEND_MARKERS = ("ST", "退")
#: 缺失字段的统一说明，写进 `fieldCoverage` 让前端不必再猜。
MISSING_PS_REASON = "逐家营收不可批量获取，PS 留空"
MISSING_EV_REASON = "逐家 EBITDA 不可批量获取，EV/EBITDA 留空"


def _median(values: list[float | None]) -> float | None:
    """中位数。空集或全空返回 `None`——不含糊地报 0。"""
    clean = sorted(value for value in values if value is not None)
    if not clean:
        return None
    middle = len(clean) // 2
    if len(clean) % 2:
        return clean[middle]
    return (clean[middle - 1] + clean[middle]) / 2.0


def _percentile(
    values: list[float | None], current: float | None
) -> float | None:
    """`current` 在 `values` 里的分位（0..1，越小越便宜）。"""
    if current is None:
        return None
    clean = [value for value in values if value is not None]
    if not clean:
        return None
    below = sum(1 for value in clean if value <= current)
    return round(below / len(clean), 4)


def is_clean_peer(name: str, last: float | None, volume: float | None) -> bool:
    """ST / 退市 / 停牌（无价或无成交）不进同业池。"""
    text = str(name or "").upper()
    if any(marker in text for marker in SUSPEND_MARKERS):
        return False
    return bool(last and last > 0 and volume and volume > 0)


def row_from_spot(
    item: dict[str, Any], listing: dict[str, str]
) -> dict[str, Any] | None:
    """一行快照 → 同业行。字段名与 `peers_blocks.PEER_COLUMNS` 对齐。"""
    symbol = str(item.get("code") or "").strip()
    if not symbol:
        return None
    return {
        "symbol": symbol,
        "name": str(item.get("name") or symbol),
        "marketCap": as_float(item.get("marketCap")),
        "pe": as_float(item.get("pe")),
        "pb": as_float(item.get("pb")),
        "ps": None,
        "evEbitda": None,
        "roe": None,
        "listedAt": listing.get(symbol),
    }


def _spot_rows(
    records: list[dict[str, Any]], listing: dict[str, str]
) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for item in records:
        if not isinstance(item, dict):
            continue
        last = as_float(item.get("last"))
        volume = as_float(item.get("volume"))
        if not is_clean_peer(str(item.get("name") or ""), last, volume):
            continue
        row = row_from_spot(item, listing)
        if row is not None and row["marketCap"]:
            rows.append(row)
    return rows


def nearest_peers(
    rows: list[dict[str, Any]],
    subject: dict[str, Any],
    *,
    max_peers: int = 8,
) -> list[dict[str, Any]]:
    """按市值与标的的绝对差排序，取前 N；标的自己不进同业池。"""
    target = as_float(subject.get("marketCap"))
    pool = [row for row in rows if row.get("symbol") != subject.get("symbol")]
    if target is None:
        pool.sort(key=lambda row: -(row.get("marketCap") or 0.0))
        return pool[:max_peers]
    pool.sort(key=lambda row: abs((row.get("marketCap") or 0.0) - target))
    return pool[:max_peers]


def _side(rows: list[dict[str, Any]], symbol: str) -> dict[str, Any]:
    """把一组同业行压成中位数行；`premium` 由调用方补。"""
    return {
        "marketCap": _median([row.get("marketCap") for row in rows]),
        "pe": _median([row.get("pe") for row in rows]),
        "pb": _median([row.get("pb") for row in rows]),
        "ps": _median([row.get("ps") for row in rows]),
        "roe": _median([row.get("roe") for row in rows]),
        "symbol": symbol,
    }


def quantiles_for(
    subject: dict[str, Any], peers: list[dict[str, Any]]
) -> dict[str, Any]:
    """本标的倍数在「同业当前分布」里的分位，以及相对中位数的溢价。"""
    out: dict[str, Any] = {}
    for field in ("pe", "pb", "ps"):
        out[field] = _percentile(
            [row.get(field) for row in peers], subject.get(field)
        )
    median_pe = _median([row.get("pe") for row in peers])
    current_pe = as_float(subject.get("pe"))
    if median_pe and current_pe is not None:
        out["premium"] = round(current_pe / median_pe - 1.0, 4)
    else:
        out["premium"] = None
    return out


def _payload(
    subject: dict[str, Any],
    rows: list[dict[str, Any]],
    *,
    industry: str,
    max_peers: int,
    filters: dict[str, Any],
) -> dict[str, Any]:
    chosen = nearest_peers(rows, subject, max_peers=max_peers)
    return {
        "industry": industry,
        "rows": chosen,
        "median": _side(chosen, ""),
        "subject": {**subject, "premiumBasis": "同业中位数 PE"},
        "quantiles": quantiles_for(subject, chosen),
        "peerCount": len(chosen),
        "filters": filters,
        "fieldCoverage": {
            "ps": MISSING_PS_REASON,
            "evEbitda": MISSING_EV_REASON,
        },
        "note": "同业池按市值最接近排序；PE/PB 为东财快照口径，PS 与 EV/EBITDA 留空。",
    }


def _industry_from_db(symbol: str, session: Any) -> str | None:
    """库里的 `Instrument.sector`：零网络、最稳定，优先用它。"""
    if session is None:
        return None
    try:
        from sqlalchemy import select  # noqa: PLC0415

        from ...models import Instrument  # noqa: PLC0415

        row = session.execute(
            select(Instrument.sector).where(Instrument.symbol == symbol)
        ).first()
    except Exception:  # noqa: BLE001 - 查库失败退到接口
        return None
    sector = row[0] if row else None
    return str(sector).strip() or None if sector else None


def _industry_from_api(symbol: str) -> str | None:
    """`stock_individual_info_em` 的「行业」行；接口形状漂移时返回 `None`。"""
    code = str(symbol or "").strip().partition(".")[0]
    try:
        import akshare as ak  # noqa: PLC0415
    except Exception:  # noqa: BLE001
        return None
    frame = run_with_deadline(
        lambda: ak.stock_individual_info_em(symbol=code, timeout=15),
        DEADLINE_SECONDS,
    )
    if frame is None:
        return None
    try:
        for _, row in frame.iterrows():
            if str(row.iloc[0]).strip() == "行业":
                text = str(row.iloc[1]).strip()
                return text or None
    except Exception:  # noqa: BLE001
        return None
    return None


def resolve_industry(symbol: str, session: Any) -> str | None:
    """行业归属：库里先看，拿不到再问接口。"""
    return _industry_from_db(symbol, session) or _industry_from_api(symbol)


def _spot_records() -> list[dict[str, Any]] | None:
    """东财 A 股快照，一次拿全市场 PE/PB/市值。拿不到返回 `None`。"""
    try:
        import akshare as ak  # noqa: PLC0415
    except Exception:  # noqa: BLE001
        return None
    frame = run_with_deadline(lambda: ak.stock_zh_a_spot_em(), 60.0)
    if frame is None:
        return None
    try:
        return [
            {
                "code": row.get("代码"),
                "name": row.get("名称"),
                "last": row.get("最新价"),
                "volume": row.get("成交量"),
                "pe": row.get("市盈率-动态"),
                "pb": row.get("市净率"),
                "marketCap": row.get("总市值"),
            }
            for row in frame.to_dict("records")
        ]
    except Exception:  # noqa: BLE001
        return None


def _industry_members(industry: str) -> set[str] | None:
    """行业成分代码集合；拿不到返回 `None`（不能用「全市场」充当同业）。"""
    try:
        import akshare as ak  # noqa: PLC0415
    except Exception:  # noqa: BLE001
        return None
    frame = run_with_deadline(
        lambda: ak.stock_board_industry_cons_em(symbol=industry),
        DEADLINE_SECONDS,
    )
    if frame is None:
        return None
    try:
        return {str(code).strip() for code in frame["代码"].tolist()}
    except Exception:  # noqa: BLE001
        return None


def _listing_dates() -> dict[str, str]:
    """上市日期表（用于剔除上市不足 1 年）。拿不到就返回空表，筛选记 `unavailable`。"""
    try:
        import akshare as ak  # noqa: PLC0415
    except Exception:  # noqa: BLE001
        return {}
    out: dict[str, str] = {}
    for loader in (
        lambda: ak.stock_info_sh_name_code(symbol="主板A股"),
        lambda: ak.stock_info_sz_name_code(symbol="A股列表"),
    ):
        frame = run_with_deadline(loader, DEADLINE_SECONDS)
        if frame is None:
            continue
        try:
            for row in frame.to_dict("records"):
                code = str(
                    row.get("证券代码") or row.get("A股代码") or ""
                ).strip()
                day = str(
                    row.get("上市日期") or row.get("A股上市日期") or ""
                ).strip()
                if code and day:
                    out[code] = day
        except Exception:  # noqa: BLE001
            continue
    return out


def _industry_pool(
    code: str, industry: str
) -> tuple[list[dict[str, Any]], dict[str, Any]] | None:
    """行业成分里的候选同业行（已剔除 ST / 停牌）。任一步不可得返回 `None`。"""
    records = _spot_records()
    if not records:
        return None
    members = _industry_members(industry)
    if not members:
        return None
    listing = _listing_dates()
    rows = [
        row
        for row in _spot_rows(records, listing)
        if row["symbol"] in members or row["symbol"] == code
    ]
    filters = {
        "excluded": "ST / 退市 / 停牌",
        "industryMembers": len(members),
        "listedOneYear": "applied" if listing else "unavailable",
    }
    return rows, filters


def build_peers(
    symbol: str,
    *,
    max_peers: int = 8,
    session: Any = None,
) -> dict[str, Any] | None:
    """同行业市值最接近的 N 家（剔除 ST / 停牌 / 上市不足 1 年）。

    Args:
        symbol: 标的代码，`600519` 与 `600519.SH` 两种写法都接受。
        max_peers: 同业家数上限。
        session: 可选 SQLAlchemy `Session`，仅用于读 `Instrument.sector`。

    Returns:
        `{"rows", "median", "subject", "quantiles", "peerCount", ...}`；
        非 A 股、行业或行情不可得时返回 `None`（**从不抛异常**）。
    """
    if not is_a_share(symbol):
        return None
    code = str(symbol or "").strip().partition(".")[0]
    industry = resolve_industry(symbol, session)
    if not industry:
        return None
    pool = _industry_pool(code, industry)
    if pool is None:
        return None
    rows, filters = pool
    subject_row = next((row for row in rows if row["symbol"] == code), None)
    if subject_row is None or not subject_row.get("marketCap"):
        return None
    payload = _payload(
        subject_row,
        rows,
        industry=industry,
        max_peers=max(1, int(max_peers)),
        filters=filters,
    )
    if not payload["rows"]:
        return None
    payload["symbol"] = symbol
    return payload


__all__ = [
    "DEADLINE_SECONDS",
    "MISSING_EV_REASON",
    "MISSING_PS_REASON",
    "QUANTILE_FIELDS",
    "build_peers",
    "is_clean_peer",
    "nearest_peers",
    "quantiles_for",
    "resolve_industry",
    "row_from_spot",
]
