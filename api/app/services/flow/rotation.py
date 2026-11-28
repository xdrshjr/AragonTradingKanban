"""行业轮动位置（spec §8.3）：相对强度四象限。

象限由**两个符号**决定，不是由涨跌幅决定：

- 相对强度 `RS = 行业指数 / 大盘`（两者都归一化到 20 个交易日前 = 1.0）。
- `RS > 0` 表示行业跑赢大盘，`RS 的 20 日变化 > 0` 表示相对强度还在走强。

于是四象限为：

| RS | RS 变化 | 象限 |
| --- | --- | --- |
| 正 | 正 | `leading` 领先 |
| 正 | 负 | `weakening` 走弱 |
| 负 | 负 | `lagging` 落后 |
| 负 | 正 | `improving` 改善 |

这条判据的价值在于把「涨得多」和「跑赢」分开：一个行业可能绝对在跌，但相对强度
正在改善——那正是轮动早期。**拿不到行业指数或大盘序列就返回 `None`**，绝不
用板块涨跌幅或个股自身走势顶替（那会得到「本标的始终与自身同步」的废话）。

`industryMomentumRank` 需要全行业指数逐一取数，代价是几十次请求，所以只在能拿到
行业名单时才算；拿不到就 `None`——它是锦上添花，不是本章的立论。
"""

from __future__ import annotations

from typing import Any

from ..fundamentals.tables import as_float, run_with_deadline

#: 单次外部调用截止（秒）。
DEADLINE_SECONDS = 20.0
#: 相对强度的比较窗口（交易日）。
RS_WINDOW = 20
#: 排名计算的最大行业数，防止把生成预算吃光。
MAX_INDUSTRY_PROBES = 30
#: 大盘基准的几种可能标识（新浪用 `sh000300`，东财用 `000300`）。
BENCHMARK_SYMBOLS = ("sh000300", "000300")


def quadrant_of(
    relative_strength: float | None, rs_change: float | None
) -> str | None:
    """四象限判定。任一输入缺失返回 `None`（不是猜一个默认象限）。"""
    if relative_strength is None or rs_change is None:
        return None
    if relative_strength > 0 and rs_change > 0:
        return "leading"
    if relative_strength > 0:
        return "weakening"
    if rs_change > 0:
        return "improving"
    return "lagging"


def relative_strength(
    series: list[float], window: int = RS_WINDOW
) -> float | None:
    """`(行业/大盘)` 相对 `window` 日前的比值变化（%）。样本不足返回 `None`。"""
    if len(series) < window + 1:
        return None
    base, last = series[-window - 1], series[-1]
    if not base or base <= 0:
        return None
    return round((last / base - 1.0) * 100.0, 4)


def ratio_series(industry: list[float], benchmark: list[float]) -> list[float]:
    """两条等长收盘序列 → 相对强度序列。长度按较短的一侧对齐（取尾部）。"""
    size = min(len(industry), len(benchmark))
    if size <= 0:
        return []
    tail_i, tail_b = industry[-size:], benchmark[-size:]
    return [(i / b) if b else 0.0 for i, b in zip(tail_i, tail_b, strict=True)]


def _closes_from_frame(frame: Any, column: str = "收盘") -> list[float]:
    """从行情 DataFrame 取收盘序列；列名缺失时试英文 `close`。"""
    for name in (column, "close"):
        try:
            values = [as_float(value) for value in frame[name].tolist()]
        except Exception:  # noqa: BLE001 - 列名漂移，换下一个
            continue
        clean = [value for value in values if value is not None]
        if clean:
            return clean
    return []


def _benchmark_closes() -> list[float]:
    """沪深 300 收盘序列。新浪接口实测可用，东财接口在本机常被拒。"""
    try:
        import akshare as ak  # noqa: PLC0415 - 可选依赖
    except Exception:  # noqa: BLE001
        return []
    for symbol in BENCHMARK_SYMBOLS:
        frame = run_with_deadline(
            lambda symbol=symbol: ak.stock_zh_index_daily(symbol=symbol),
            DEADLINE_SECONDS,
        )
        if frame is None:
            continue
        closes = _closes_from_frame(frame)
        if closes:
            return closes
    return []


def _industry_closes(industry: str) -> list[float]:
    """行业指数收盘序列（东财板块指数）。拿不到返回空列表。"""
    try:
        import akshare as ak  # noqa: PLC0415
    except Exception:  # noqa: BLE001
        return []
    end = "20991231"
    start = "20150101"
    frame = run_with_deadline(
        lambda: ak.stock_board_industry_hist_em(
            symbol=industry,
            start_date=start,
            end_date=end,
            period="日k",
            adjust="",
        ),
        DEADLINE_SECONDS,
    )
    if frame is None:
        return []
    return _closes_from_frame(frame)


def _industry_momentum_rank(
    industry: str, own_momentum: float | None
) -> dict[str, Any]:
    """在所有行业里按 20 日动量排名。拿不到名单就是 `None`。"""
    empty = {"industryMomentumRank": None, "peerCount": None}
    if own_momentum is None:
        return empty
    try:
        import akshare as ak  # noqa: PLC0415
    except Exception:  # noqa: BLE001
        return empty
    frame = run_with_deadline(
        lambda: ak.stock_board_industry_name_em(), DEADLINE_SECONDS
    )
    if frame is None:
        return empty
    try:
        names = [str(name) for name in frame["板块名称"].tolist()][
            :MAX_INDUSTRY_PROBES
        ]
    except Exception:  # noqa: BLE001
        return empty
    if industry not in names:
        return empty
    moments: list[tuple[str, float]] = []
    for name in names:
        closes = _industry_closes(name)
        value = relative_strength(closes)
        if value is not None:
            moments.append((name, value))
    if not moments:
        return empty
    moments.sort(key=lambda item: -item[1])
    position = next(
        (
            index + 1
            for index, (name, _) in enumerate(moments)
            if name == industry
        ),
        None,
    )
    return {"industryMomentumRank": position, "peerCount": len(moments)}


def _peer_count(industry: str) -> int | None:
    """行业成分家数；拿不到 `None`。"""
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
        return int(len(frame))
    except Exception:  # noqa: BLE001
        return None


def _guard(job: Any, default: Any) -> Any:
    """跑一个可能失败的外部调用，异常一律换成 `default`。

    公开入口「永不抛」这条纪律不能靠每个子函数自己记得写 try/except：
    akshare 的列名漂移、pandas 版本差异、依赖缺失都可能从任何一层冒出来。
    所以边界上统一兜一次。
    """
    try:
        return job()
    except Exception:  # noqa: BLE001 - 外部接口任何异常都等于「不可得」
        return default


def _momentum_and_change(
    ratios: list[float],
) -> tuple[float | None, float | None]:
    """相对强度与它的 20 日变化。

    变化 = 「最近 20 日的相对强度」减「再前 20 日的相对强度」。样本不足以取两段时
    变化为 `None`，象限随之退化为 `None` 而不是默认某一格。
    """
    momentum = relative_strength(ratios)
    if len(ratios) < RS_WINDOW * 2 + 1:
        return momentum, None
    older = relative_strength(ratios[:-RS_WINDOW])
    if older is None or momentum is None:
        return momentum, None
    return momentum, round(momentum - older, 4)


def _rank_and_peers(
    industry: str, momentum: float | None
) -> tuple[int | None, int | None]:
    """行业动量排名与成分家数。两个都是锦上添花，拿不到就给 `None`。"""
    rank = _guard(
        lambda: _industry_momentum_rank(industry, momentum),
        {"industryMomentumRank": None, "peerCount": None},
    )
    peer_count = rank["peerCount"] or _guard(
        lambda: _peer_count(industry), None
    )
    return rank["industryMomentumRank"], peer_count


def rotation_position(
    symbol: str,
    industry: str,
    *,
    lookback: int = 120,
    session: Any = None,
) -> dict[str, Any] | None:
    """行业相对强度与轮动象限。

    Args:
        symbol: 标的代码（只用于回填结果，象限本身是行业级的）。
        industry: 行业名（东财板块名，如 `白酒`）。
        lookback: 行业指数回溯天数。
        session: 预留的 SQLAlchemy `Session`（本轮不做缓存，仅为签名一致）。

    Returns:
        `{"industryMomentumRank", "industryMomentumPct", "peerCount",
        "quadrant", ...}`；行业不适用或行业指数、基准序列不可得时返回 `None`
        （**从不抛异常**）。
    """
    # 本轮不缓存：行业指数一天内变化有限，但缓存键需要行业维度，留待后续。
    del session
    if not industry:
        return None
    industry_closes = _guard(lambda: _industry_closes(industry), [])
    benchmark_closes = _guard(_benchmark_closes, [])
    if not industry_closes or not benchmark_closes:
        return None
    ratios = ratio_series(
        industry_closes[-lookback:], benchmark_closes[-lookback:]
    )
    if len(ratios) < RS_WINDOW + 1:
        return None
    momentum, change = _momentum_and_change(ratios)
    momentum_rank, peer_count = _rank_and_peers(industry, momentum)
    return {
        "symbol": symbol,
        "industry": industry,
        "industryMomentumPct": momentum,
        "industryMomentumChg": change,
        "industryMomentumRank": momentum_rank,
        "peerCount": peer_count,
        "quadrant": quadrant_of(momentum, change),
        "sampleDays": len(ratios),
        "note": (
            "象限由相对强度（行业指数/沪深300，20 日）及其 20 日变化的正负决定。"
        ),
    }


__all__ = [
    "BENCHMARK_SYMBOLS",
    "DEADLINE_SECONDS",
    "MAX_INDUSTRY_PROBES",
    "RS_WINDOW",
    "quadrant_of",
    "ratio_series",
    "relative_strength",
    "rotation_position",
]
