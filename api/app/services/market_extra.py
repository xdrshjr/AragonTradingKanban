"""`market_extra` 的统一读写入口（spec §13.1 / PR-P1-9 / PR-P1-10）。

三个纪律，全部由本模块承担，调用点不许各写一份：

1. **`as_of` 只有一个口径**：`trading_day()` 取 `settings.quota_tz` 下的交易日。
   若一半写入用 UTC 日期、一半用 Asia/Shanghai 日期，同一交易日的两次重算会落成两行，
   缓存形同虚设——而且读侧按 `updated_at desc` 取哪一行完全看运气。
2. **`put` 是 INSERT-or-REPLACE 语义**：同日重算覆盖旧行，不新增行。
3. **TTL 按 `kind` 分档**：财报/同业/资金面 1 天，情绪/轮动/宏观 6 小时，事件样本 7 天。

读取失败（含 JSON 坏掉）一律返回 `None` 而不是抛：缓存是**增强**，不是必需——
一次缓存读失败让整份研报失败，是最不划算的失败方式。
"""

from __future__ import annotations

import json
from datetime import UTC, date, datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from ..logging import get_logger
from ..models.market_extra import MARKET_EXTRA_KINDS, MarketExtra

logger = get_logger("market_extra")

#: 分档 TTL（秒）。`event_study` 最长：事件样本不常变，回填一次想留久一点。
TTL_SECONDS: dict[str, int] = {
    "peers": 86_400,
    "fundamentals": 86_400,
    "flows": 86_400,
    "sentiment": 21_600,
    "rotation": 21_600,
    "macro": 21_600,
    "event_study": 604_800,
}
DEFAULT_TTL = 21_600
SWEEP_BATCH = 500


def _tz() -> ZoneInfo:
    """`settings.quota_tz` 的唯一读取点；配置坏了退回 UTC 而不是崩。"""
    try:
        from ..config import get_settings

        name = str(getattr(get_settings(), "quota_tz", "Asia/Shanghai") or "Asia/Shanghai")
    except Exception:  # noqa: BLE001 - 时区读不到不该让缓存失效
        name = "Asia/Shanghai"
    try:
        return ZoneInfo(name)
    except Exception:  # noqa: BLE001 - tzdata 缺失时退 UTC（Windows 偶发）
        return ZoneInfo("UTC")


def trading_day(snapshot: dict[str, Any] | None = None, *, now: datetime | None = None) -> date:
    """统一口径的**交易日**：优先 `snapshot["asOf"]`，否则 `quota_tz` 下的今天。

    `bars` 的日期本来就是交易所本地日（`market_data.base._session_date`），
    所以从 `snapshot.asOf` 派生与它天然一致；这也是唯一允许产生 `as_of` 的入口。
    """
    as_of = (snapshot or {}).get("asOf")
    if isinstance(as_of, str) and len(as_of) >= 10:
        try:
            return date.fromisoformat(as_of[:10])
        except ValueError:
            pass
    moment = now or datetime.now(UTC)
    return moment.astimezone(_tz()).date()


def expires_at(kind: str, *, start: datetime | None = None) -> datetime:
    base = start or datetime.now(UTC)
    return base.astimezone(UTC) + timedelta(seconds=TTL_SECONDS.get(kind, DEFAULT_TTL))


def is_fresh(row: MarketExtra, *, now: datetime | None = None) -> bool:
    """`expires_at` 是**惰性判定**的真相：读路径自己看它，不依赖 sweep 跑过。"""
    moment = now or datetime.now(UTC)
    expiry = row.expires_at
    if expiry.tzinfo is None:
        expiry = expiry.replace(tzinfo=UTC)
    return expiry > moment


def get(
    session: Session, kind: str, symbol: str, as_of: date, *, now: datetime | None = None,
) -> dict[str, Any] | None:
    """读一条**未过期**载荷；不存在/过期/JSON 坏掉一律 `None`（不抛）。

    Args:
        session: 数据库会话。
        kind: `MARKET_EXTRA_KINDS` 之一。
        symbol: 标的代码。
        as_of: 交易日（`trading_day()` 的产物）。
        now: 判定 TTL 的时刻；`None` 表示用真实时钟。**仅供测试注入**——
            与 `is_fresh(row, now=...)` 同一入口，否则「惰性 TTL」无法被确定性验证
            （历史上那条用例正是因此在某个日期之后必然变红）。
    """
    if kind not in MARKET_EXTRA_KINDS:
        raise ValueError(f"未知 market_extra.kind={kind!r}，允许：{', '.join(MARKET_EXTRA_KINDS)}")
    try:
        row = session.execute(
            select(MarketExtra).where(
                MarketExtra.kind == kind,
                MarketExtra.symbol == symbol,
                MarketExtra.as_of == as_of,
            )
        ).scalar_one_or_none()
    except Exception as exc:  # noqa: BLE001 - 缓存读失败只是错过加速
        logger.warning("market_extra 读取失败 kind=%s symbol=%s: %s", kind, symbol, exc)
        return None
    if row is None or not is_fresh(row, now=now):
        return None
    try:
        payload = json.loads(row.payload_json)
    except (TypeError, ValueError):
        logger.warning("market_extra 载荷损坏 kind=%s symbol=%s as_of=%s", kind, symbol, as_of)
        return None
    return payload if isinstance(payload, dict) else None


def put(
    session: Session,
    kind: str,
    symbol: str,
    as_of: date,
    payload: dict[str, Any],
    *,
    now: datetime | None = None,
) -> None:
    """同日幂等写入：存在即覆盖（含 `expires_at` 续期），不存在则插入。"""
    if kind not in MARKET_EXTRA_KINDS:
        raise ValueError(f"未知 market_extra.kind={kind!r}，允许：{', '.join(MARKET_EXTRA_KINDS)}")
    moment = now or datetime.now(UTC)
    text = json.dumps(payload, ensure_ascii=False, sort_keys=True)
    row = session.execute(
        select(MarketExtra).where(
            MarketExtra.kind == kind,
            MarketExtra.symbol == symbol,
            MarketExtra.as_of == as_of,
        )
    ).scalar_one_or_none()
    if row is None:
        session.add(
            MarketExtra(
                kind=kind,
                symbol=symbol,
                as_of=as_of,
                payload_json=text,
                expires_at=expires_at(kind, start=moment),
                updated_at=moment,
            )
        )
    else:
        row.payload_json = text
        row.expires_at = expires_at(kind, start=moment)
        row.updated_at = moment
    session.commit()


def invalidate(session: Session, kind: str, symbol: str, as_of: date | None = None) -> int:
    """删掉匹配行（`as_of` 为 `None` ⇒ 该标的该类的全部）。返回删除行数。"""
    statement = delete(MarketExtra).where(MarketExtra.kind == kind, MarketExtra.symbol == symbol)
    if as_of is not None:
        statement = statement.where(MarketExtra.as_of == as_of)
    result = session.execute(statement)
    session.commit()
    return int(result.rowcount or 0)


def sweep_expired(session: Session, *, now: datetime | None = None, batch: int = SWEEP_BATCH) -> int:
    """删过期行（每小时一次，由 `market_extra_sweep` 驱动）。返回删除行数。"""
    moment = now or datetime.now(UTC)
    rows = list(
        session.execute(
            select(MarketExtra.id).where(MarketExtra.expires_at <= moment).limit(batch)
        ).scalars()
    )
    if not rows:
        return 0
    session.execute(delete(MarketExtra).where(MarketExtra.id.in_(rows)))
    session.commit()
    return len(rows)


def parse_day(value: Any) -> date | None:
    """外部传入的 `as_of`（字符串或 date）归一化；坏值返回 `None`。"""
    if isinstance(value, date) and not isinstance(value, datetime):
        return value
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, str):
        try:
            return date.fromisoformat(value[:10])
        except ValueError:
            return None
    return None


def start_of_day(day: date) -> datetime:
    """交易日 → 该日 00:00 UTC，供按日统计的查询使用。"""
    return datetime.combine(day, time.min, tzinfo=UTC)


__all__ = [
    "DEFAULT_TTL",
    "MARKET_EXTRA_KINDS",
    "SWEEP_BATCH",
    "TTL_SECONDS",
    "expires_at",
    "get",
    "invalidate",
    "is_fresh",
    "parse_day",
    "put",
    "start_of_day",
    "sweep_expired",
    "trading_day",
]
