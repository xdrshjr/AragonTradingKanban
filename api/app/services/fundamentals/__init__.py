"""基本面包（spec §9 / §16.1）：三表趋势、杜邦拆解、盈利质量、可比公司。

对外只有一个入口 `build_fundamentals`，四个子模块各自可单独调用（测试与块生成
都直接用子模块，不必为了拿一张表先跑全套）。

**永不抛异常**：四个子项任一失败就是该项 `None` / `available=False` + 中文 `reason`，
由 `report_evidence` 决定出哪条 callout。这条纪律来自 spec §19 的 M0 结论——本仓库
的数据通道今天大概率拿不到三表与同业，**失败是常态而不是异常**，让异常冒到调用方
等于把「数据不可得」变成「研报生成失败」。
"""

from __future__ import annotations

from typing import Any

from .dupont import dupont
from .peers import build_peers
from .quality import earnings_quality
from .tables import build_statements

#: 四个子项在 `build_fundamentals` 返回体里的键，顺序即渲染顺序。
PARTS = ("statements", "dupont", "quality", "peers")


def _reason_for(missing: list[str]) -> str:
    """一句话说清缺了什么，供 `missingPeers` / `missingMacro` 之外的通用提示复用。"""
    if not missing:
        return ""
    return (
        "以下基本面数据不可得："
        + "、".join(missing)
        + "。本章不做方向性推断。"
    )


def _statements_and_quality(
    symbol: str, market: str | None, session: Any
) -> tuple[
    dict[str, Any] | None, dict[str, Any] | None, dict[str, Any] | None
]:
    """三表 + 杜邦 + 盈利质量：三表拿不到时后两项就没有输入，直接 `None`。"""
    statements: dict[str, Any] | None = None
    try:
        statements = build_statements(symbol, market=market, session=session)
    except Exception:  # noqa: BLE001 - 子模块已自兜异常，这里是最后一道
        statements = None
    if not statements:
        return None, None, None
    return statements, dupont(statements), earnings_quality(statements)


def _peer_payload(
    symbol: str, session: Any, max_peers: int
) -> dict[str, Any] | None:
    """同业包：关掉时不调用，调用失败也只让这一项为空。"""
    try:
        return build_peers(symbol, max_peers=max_peers, session=session)
    except Exception:  # noqa: BLE001
        return None


def build_fundamentals(
    symbol: str,
    *,
    market: str | None = None,
    session: Any = None,
    max_peers: int = 8,
    include_peers: bool = True,
) -> dict[str, Any]:
    """把三表、杜邦、盈利质量与同业打成一个包。

    Args:
        symbol: 标的代码，`600519` 与 `600519.SH` 两种写法都接受。
        market: `CN` / `HK` / `US`；缺省按代码形态推断。
        session: 可选 SQLAlchemy `Session`，用于日级缓存与行业归属。
        max_peers: 同业家数上限。
        include_peers: 关闭时跳过同业（估值章不需要时可省掉最贵的那步网络调用）。

    Returns:
        `{"symbol", "available", "statements", "dupont", "quality", "peers",
        "missing", "reason"}`。任何子项失败只让该子项变 `None`，**从不抛异常**。
    """
    statements, dupont_payload, quality_payload = _statements_and_quality(
        symbol, market, session
    )
    peers = (
        _peer_payload(symbol, session, max_peers) if include_peers else None
    )
    missing: list[str] = []
    if not statements:
        missing.append("三表趋势")
    if include_peers and not peers:
        missing.append("可比公司")
    return {
        "symbol": symbol,
        "available": bool(statements or peers),
        "statements": statements,
        "dupont": dupont_payload,
        "quality": quality_payload,
        "peers": peers,
        "missing": missing,
        "reason": _reason_for(missing),
    }


__all__ = [
    "PARTS",
    "build_fundamentals",
    "build_peers",
    "build_statements",
    "dupont",
    "earnings_quality",
]
