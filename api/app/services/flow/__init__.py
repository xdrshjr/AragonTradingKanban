"""资金面与市场情绪包（spec §8 / §16.1）：资金流、情绪分、行业轮动。

对外只有一个入口 `build_flows`（spec §16.1 明写的包导出）；`sentiment.py` 与
`rotation.py` 各自被 `report_evidence` 直接调用，因为它们是**任何市场都能算**的
（纯量价），而北向/两融/龙虎榜是 A 股专属——这条区别必须在包边界上就看得见。

`build_flows` 会把情绪分与轮动位置一并并进返回体（`flows` / `sentiment` /
`rotation` 三键），这样 `professional._flow_extras` 拿到一份载荷就能渲染整章，
不必自己再判断该不该调哪一个。

**永不抛异常**：三个子模块任一失败就是该项 `None` / `available=False` + 中文
`reason`，由 `flows_blocks` 决定出哪条 callout。
"""

from __future__ import annotations

from typing import Any

from .flows import NON_A_SHARE_REASON
from .flows import build_flows as _build_flows
from .rotation import rotation_position
from .sentiment import sentiment_score


def _flow_core(
    symbol: str, bars: list[Any] | None, days: int, market: str | None
) -> dict[str, Any]:
    """资金流三项；子模块异常时收敛成一条可解释的不可得结果。"""
    try:
        return _build_flows(symbol, bars, days=days, market=market)
    except Exception:  # noqa: BLE001 - 子模块已自兜，这里是最后一道
        return {
            "available": False,
            "reason": "资金流子模块异常，本次按不可得处理",
            "northbound": None,
            "margin": None,
            "dragonTiger": [],
        }


def build_flows(
    symbol: str,
    bars: list[Any] | None,
    *,
    days: int = 60,
    market: str | None = None,
    industry: str | None = None,
    lookback: int = 250,
    session: Any = None,
) -> dict[str, Any]:
    """资金流 + 情绪分 + 轮动位置的统一入口。

    Args:
        symbol: 标的代码，`600519` 与 `600519.SH` 两种写法都接受。
        bars: `BarRow` 列表（升序）；情绪分与两融交易日都依赖它。
        days: 资金流序列回溯天数。
        market: `CN` / `HK` / `US`；缺省按代码形态推断。
        industry: 行业名；给出时才算轮动位置（拿不到行业指数仍是 `None`）。
        lookback: 情绪分的分位窗口。
        session: 可选 SQLAlchemy `Session`，透传给轮动子模块。

    Returns:
        `{"available", "reason", "northbound", "margin", "dragonTiger",
        "sentiment", "rotation"}`。非 A 股时资金流三项为 `None`、`reason` 为
        「北向/两融/龙虎榜为 A 股专属」，情绪分照常给（纯量价）。**从不抛异常**。
    """
    payload = _flow_core(symbol, bars, days, market)
    try:
        payload["sentiment"] = sentiment_score(
            bars or [], payload, lookback=lookback
        )
    except Exception:  # noqa: BLE001
        payload["sentiment"] = None

    payload["rotation"] = None
    if industry:
        try:
            payload["rotation"] = rotation_position(
                symbol, industry, session=session
            )
        except Exception:  # noqa: BLE001
            payload["rotation"] = None

    if payload.get("sentiment") and not payload.get("available"):
        payload["reason"] = payload.get("reason") or NON_A_SHARE_REASON
    return payload


__all__ = [
    "NON_A_SHARE_REASON",
    "build_flows",
    "rotation_position",
    "sentiment_score",
]
