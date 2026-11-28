"""事件历史回填：把每次 run 的新闻事件累积进 `market_extra(kind="event_study")`（§4.3 / PR-P1-1）。

为什么必须有这个模块：`news/` 只保留当前窗口（`news_window_days` 默认 30、`news_keep ≤ 10`），
既没有事件历史归档表，也没有回填路径。而 §4.3 的同类事件研究要求 `min_n = 5` 个**同类**样本，
冷启动时几乎必然是 `available: false`。于是实现只剩两条烂路：把窗口里的一两条硬凑成样本
（编数），或者静默删掉那张表（看起来做了、其实从未出现）。本模块是第三条路：**每次 run
结束时把本次事件追加进已有缓存表**，跑 5~10 次之后 §4.3 的 L1 层才真正可用。

三条纪律：

1. **不自建表、不 import alembic。** 复用 `market_extra`（迁移 `0017` 已建）与
   `services/market_extra` 的统一读写入口。加一张"事件历史表"等于把一个纯缓存需求变成
   一次 DDL 变更，而 `market_extra` 的 `kind` 元组里早就有 `event_study` 这一档。
2. **`as_of` 只有一个口径**：一律走 `market_extra.trading_day()`，与其它 `market_extra`
   写方一致。一半写 UTC 日期、一半写 Asia/Shanghai 日期，会让同一交易日的两次重算落成两行。
3. **同日同事件去重**：`(symbol, eventKey, date)` 是身份。重复 run 不会让同一条消息
   变成两个样本——那会直接把 `n` 灌水成假的 `available: true`，是本模块最危险的失败模式。
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any

from ...db import session as db_session
from ...db.session import SessionLocal
from ...logging import get_logger
from .. import market_extra
from ..market_data.base import _session_date
from .models import NewsItem

logger = get_logger("news.archive")

#: `market_extra.kind`：与本模块同名的档位（`MARKET_EXTRA_KINDS` 已含）。
KIND = "event_study"

#: 载荷版本。样本结构一旦要变（比如加超额收益字段），老载荷靠它识别，不必猜。
PAYLOAD_VERSION = 1

#: 单个标的的样本上限。事件研究只需要几十到几百个样本，无界增长会让载荷越写越大、
#: 每次 run 都要整块读写。超出时**丢最旧的**（新样本才有研究价值）。
MAX_EVENTS = 600

#: 向前回看的日历天数（含当日）。取 `market_extra` 的 `event_study` TTL 档（7 天）：
#: 超过它的行已经过期读不到，回看更久只会空转。
LOOKBACK_DAYS = 7


def _grade_rank(grade: str) -> int:
    """等级序数，用于同日重复事件时保留**更好**的那条来源。"""
    return {"S": 3, "A": 2, "B": 1}.get(str(grade or "").strip().upper(), 0)


def _load_events(session: Any, symbol: str, day: date) -> list[dict[str, Any]]:
    """读当日已归档的样本；不存在/过期/形状不对一律当空列表（写入方自己容错）。"""
    payload = market_extra.get(session, KIND, symbol, day)
    events = (payload or {}).get("events")
    return [item for item in events if isinstance(item, dict)] if isinstance(events, list) else []


def _event_date(item: NewsItem, market: str) -> str:
    """发布日：按交易所本地日（与 `pack._snapshot_item` 的 `date` 同一口径）。

    不能用 UTC 日期：同一条收盘后发布的消息在 UTC 与交易所本地可能隔着一天，
    §4.3 的事件日 `t0` 要按交易日对齐，差一天就等于错一个交易日的超额收益。
    """
    return _session_date(int(item.published_at), market).isoformat()


def _entry(item: NewsItem, market: str) -> dict[str, Any]:
    """一条样本：`(symbol 由外层带), eventKey, date, grade` + 便于人工核对的最小上下文。"""
    return {
        "eventKey": str(item.event or "other"),
        "date": _event_date(item, market),
        "grade": str(item.grade or "B").strip().upper(),
        "title": item.title,
        "key": item.key,
    }


def _merge(existing: list[dict[str, Any]], incoming: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], int, bool]:
    """按 `(eventKey, date)` 合并；重复时保留等级更高的那条。

    Returns:
        `(合并结果, 新增条数, 是否发生过升级)`。第三个返回值不可省：升等级时
        `新增条数 == 0`，只按新增数决定要不要写库，升级会被静默丢掉
        ——"先归档了一条 B 级、后来拿到 S 级"是这条路径上最常见的真实情形。
    """
    index = {(str(row.get("eventKey")), str(row.get("date"))): position
             for position, row in enumerate(existing)}
    merged = list(existing)
    added = 0
    upgraded = False
    for row in incoming:
        identity = (str(row["eventKey"]), str(row["date"]))
        position = index.get(identity)
        if position is None:
            index[identity] = len(merged)
            merged.append(row)
            added += 1
            continue
        if _grade_rank(row["grade"]) > _grade_rank(str(merged[position].get("grade"))):
            merged[position] = row
            upgraded = True
    return merged, added, upgraded


def _load_window(session: Any, symbol: str, day: date) -> list[dict[str, Any]]:
    """读最近 `LOOKBACK_DAYS` 天（含当日）的样本并合并成一个列表。

    为什么要回看多天，而不是只读当日那一行：`market_extra` 的唯一键含 `as_of`，
    每天一个新行。若每次都把「本次事件」写进当日行、且样本只从当日行累积，那么
    每行永远只有当天那几条——§4.3 的 `min_n = 5` 个**同类**样本在 30 天窗口内
    也几乎不可能凑齐，L1 层就永远不可用。回看窗口把跨日样本并到当日行，
    才真正实现「每跑一次研报就积累一批样本」。

    回看天数取 `LOOKBACK_DAYS`（与 `event_study` 的 7 天 TTL 对齐）：更早的行已过期，
    读回来也是 `None`。
    """
    merged: list[dict[str, Any]] = []
    for back in range(LOOKBACK_DAYS - 1, -1, -1):
        merged, _, _ = _merge(merged, _load_events(session, symbol, day - timedelta(days=back)))
    return merged


def archive_events(
    items: list[NewsItem], *, symbol: str, as_of: date | datetime | str | None = None,
    market: str = "CN", session: Any = None,
) -> dict[str, int]:
    """把本次新闻事件追加进 `market_extra(kind="event_study")` 的累积列表（§4.3 / PR-P1-1）。

    Args:
        items: 本次 `news_pack` 的条目（用其 `event` / `published_at` / `grade`）。
        symbol: 标的代码；样本按标的隔离，跨标的事件研究没有意义。
        as_of: 交易日口径的锚。缺省用 `market_extra.trading_day()`（与其它写方同一口径）；
            接受 `date` / `datetime` / `"YYYY-MM-DD"` 字符串。
        market: 市场（`CN` / `HK` / `US`），决定发布日按哪个时区落到交易日。
        session: 可选的 `Session`；缺省用 `db.session.SessionLocal` 开一个并自行关闭。

    Returns:
        `{"archived": 本次新增条数, "total": 合并后该标的当日累积总数}`。
        身份是 `(eventKey, 发布日)` —— 同日同事件重跑不会灌水（见 `_merge`）。

    Raises:
        Exception: 数据库写入失败原样上抛。这是**显式**取舍：样本是研报的交付物，
            静默吞掉写入失败会让「样本永远攒不起来」变成一件没人看得见的事。
    """
    day = _resolve_day(as_of)
    owned = session is None
    db = SessionLocal() if owned else session
    try:
        existing = _load_window(db, symbol, day)
        merged, added, upgraded = _merge(existing, [_entry(item, market) for item in items])
        if len(merged) > MAX_EVENTS:
            logger.info("event_study 样本超过上限，丢弃最旧样本 symbol=%s drop=%s",
                        symbol, len(merged) - MAX_EVENTS)
            merged = merged[-MAX_EVENTS:]
        # 升级（同日同事件拿到更高来源等级）也必须落库，见 `_merge` 的 Returns 说明。
        if added or upgraded:
            market_extra.put(db, KIND, symbol, day, {"version": PAYLOAD_VERSION, "events": merged})
        return {"archived": added, "total": len(merged)}
    finally:
        if owned:
            db.close()


def _resolve_day(as_of: date | datetime | str | None) -> date:
    """`as_of` → 交易日（唯一口径是 `market_extra.trading_day`）。"""
    parsed = market_extra.parse_day(as_of)
    if parsed is not None:
        return parsed
    if isinstance(as_of, date):
        return as_of
    return market_extra.trading_day({"asOf": as_of} if isinstance(as_of, str) else None)


def load_archived_events(symbol: str, *, as_of: date | datetime | str | None = None,
                         session: Any = None) -> list[dict[str, Any]]:
    """读某标的当日已归档的样本（给 §4.3 的 L1 层与研究/调试用）。

    只读当日那一行：`market_extra` 的唯一键含 `as_of`，跨日累积由"每次都往当日行里追加"
    实现，而不是"一行装全部历史"——后者会让 TTL 续期与幂等语义都失效。

    Returns:
        样本列表（可能为空）；不存在或过期时返回 `[]`，不抛。
    """
    day = _resolve_day(as_of)
    owned = session is None
    db = db_session.SessionLocal() if owned else session
    try:
        return _load_events(db, symbol, day)
    finally:
        if owned:
            db.close()


__all__ = ["KIND", "MAX_EVENTS", "PAYLOAD_VERSION", "archive_events", "load_archived_events"]
