"""`market_extra` 缓存层（spec §13.1 / PR-P1-9 / PR-P1-10 / §16.5）。

三条被测纪律，每一条都对应一种「看起来能用、实际静默失效」的写法：

1. **同日幂等**：`(kind, symbol, as_of)` 唯一键下，同日两次 `put` 只留一行，
   且第二次覆盖第一次（不是 ignore）。
2. **TTL 惰性过期**：读路径自己看 `expires_at`，不依赖 sweep 跑过。
3. **时区统一**：`trading_day()` 是唯一产生 `as_of` 的入口，优先取 `snapshot["asOf"]`，
   否则取 `quota_tz` 的今天——绝不允许调用点各自 `date.today()`。
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

import pytest
from sqlalchemy import func, select

from app.models.market_extra import MarketExtra
from app.services import market_extra as me
from app.services import market_extra_sweep as sweep

DAY = date(2026, 11, 28)


def _count(session) -> int:
    return int(session.execute(select(func.count()).select_from(MarketExtra)).scalar() or 0)


def test_put_twice_same_day_keeps_one_row_and_overwrites(session) -> None:
    """同一交易日重算必须**覆盖**而不是新增行（缓存的存在意义全在这一条）。"""
    me.put(session, "peers", "600519.SH", DAY, {"value": 1})
    me.put(session, "peers", "600519.SH", DAY, {"value": 2})
    assert _count(session) == 1
    assert me.get(session, "peers", "600519.SH", DAY) == {"value": 2}


def test_different_kind_or_day_is_a_different_row(session) -> None:
    me.put(session, "peers", "600519.SH", DAY, {"value": 1})
    me.put(session, "macro", "600519.SH", DAY, {"value": 2})
    me.put(session, "peers", "600519.SH", DAY + timedelta(days=1), {"value": 3})
    assert _count(session) == 3


def test_expired_payload_is_not_returned(session) -> None:
    """TTL 是**惰性**判定的：没人跑 sweep，过期值也读不出来。"""
    now = datetime(2026, 11, 28, 6, tzinfo=UTC)
    me.put(session, "peers", "600519.SH", DAY, {"value": 1}, now=now)
    # 读路径同样注入 `now`：用真实时钟会让这条用例在 `now + TTL` 之后必然变红。
    assert me.get(session, "peers", "600519.SH", DAY, now=now) == {"value": 1}
    later = now + timedelta(seconds=me.TTL_SECONDS["peers"] + 1)
    row = session.execute(select(MarketExtra)).scalar_one()
    assert me.is_fresh(row, now=later) is False
    assert me.get(session, "peers", "600519.SH", DAY, now=later) is None


def test_missing_key_returns_none_not_raise(session) -> None:
    """缓存是增强不是必需：读不到就是 `None`，绝不让一次缓存 miss 打断生成。"""
    assert me.get(session, "peers", "000001.SZ", DAY) is None


def test_unknown_kind_is_a_programming_error(session) -> None:
    with pytest.raises(ValueError):
        me.get(session, "not_a_kind", "600519.SH", DAY)
    with pytest.raises(ValueError):
        me.put(session, "not_a_kind", "600519.SH", DAY, {})


def test_corrupt_payload_returns_none(session) -> None:
    me.put(session, "peers", "600519.SH", DAY, {"value": 1})
    row = session.execute(select(MarketExtra)).scalar_one()
    row.payload_json = "{not json"
    session.commit()
    assert me.get(session, "peers", "600519.SH", DAY) is None


def test_sweep_removes_only_expired(session) -> None:
    now = datetime(2026, 11, 28, 6, tzinfo=UTC)
    me.put(session, "peers", "600519.SH", DAY, {"value": 1}, now=now)
    me.put(session, "event_study", "600519.SH", DAY, {"value": 2}, now=now)
    # peers 1 天、event_study 7 天：过 2 天后只该删掉 peers。
    moment = now + timedelta(days=2)
    removed = me.sweep_expired(session, now=moment)
    assert removed == 1
    # 读路径必须注入同一个 `now`：该行的 `expires_at` 是用夹具的 `now`（2026-11-28）
    # 算出来的，而 `get(now=None)` 读真实时钟——写死日期的夹具一旦过了 `now + TTL`
    # 就必然读不到，这条用例会在日历前进后无故变红（同文件已有同款注释的先行修法）。
    assert me.get(session, "event_study", "600519.SH", DAY, now=moment) == {"value": 2}


def test_sweep_once_reports_count(session) -> None:
    now = datetime(2026, 11, 28, 6, tzinfo=UTC)
    me.put(session, "sentiment", "600519.SH", DAY, {"value": 1}, now=now)
    moment = now + timedelta(days=1)
    assert sweep.sweep_once(session, now=moment) == {"expired": 1}
    assert sweep.sweep_once(session, now=moment) == {"expired": 0}


def test_invalidate_by_kind_and_symbol(session) -> None:
    me.put(session, "flows", "600519.SH", DAY, {"value": 1})
    me.put(session, "flows", "600519.SH", DAY + timedelta(days=1), {"value": 2})
    assert me.invalidate(session, "flows", "600519.SH") == 2
    assert _count(session) == 0


def test_invalidate_single_day(session) -> None:
    me.put(session, "flows", "600519.SH", DAY, {"value": 1})
    me.put(session, "flows", "600519.SH", DAY + timedelta(days=1), {"value": 2})
    assert me.invalidate(session, "flows", "600519.SH", DAY) == 1
    assert _count(session) == 1


def test_trading_day_prefers_snapshot_as_of() -> None:
    """`snapshot.asOf` 是交易所本地日，比"现在几点"更接近真相（PR-P1-10）。"""
    moment = datetime(2026, 11, 28, 23, 30, tzinfo=UTC)  # 上海已是次日 07:30
    assert me.trading_day({"asOf": "2026-11-28T15:00:00+08:00"}, now=moment) == DAY
    assert me.trading_day({}, now=moment) == date(2026, 11, 29)


def test_trading_day_survives_broken_as_of() -> None:
    moment = datetime(2026, 11, 28, 6, tzinfo=UTC)
    assert me.trading_day({"asOf": "not-a-date"}, now=moment) == DAY


def test_parse_day_accepts_str_and_date() -> None:
    assert me.parse_day("2026-11-28") == DAY
    assert me.parse_day("2026-11-28T15:00:00+08:00") == DAY
    assert me.parse_day(DAY) == DAY
    assert me.parse_day(datetime(2026, 11, 28, 6, tzinfo=UTC)) == DAY
    assert me.parse_day("nope") is None
    assert me.parse_day(None) is None


def test_every_kind_has_a_ttl() -> None:
    """七种载荷都必须有 TTL：漏一种就会写出永不过期的行。"""
    assert set(me.TTL_SECONDS) == set(me.MARKET_EXTRA_KINDS)
