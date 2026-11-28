"""`market_extra` — 七种衍生数据域的统一缓存表（spec §13.1，迁移 `0017`）。

一张表覆盖 `peers / flows / sentiment / rotation / macro / fundamentals / event_study`
七种载荷，避免七张小表带来的迁移与清理碎片化。`as_of` 进唯一键 ⇒ **同一交易日重算幂等**。

ORM 模型存在的唯一理由，是给测试建 schema 的快路径提供元数据（`api/tests/conftest.py`）：
生产 schema 的唯一真源仍是 Alembic（CLAUDE.md 不变量 2），本文件不参与建表。
"""

from __future__ import annotations

from datetime import date, datetime

from sqlalchemy import Date, DateTime, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from ..db.base import Base, utcnow

#: 七种载荷。`kind` 取值即此元组——写入方传错就是编程错误，不是运行时输入。
MARKET_EXTRA_KINDS = (
    "peers",
    "flows",
    "sentiment",
    "rotation",
    "macro",
    "fundamentals",
    "event_study",
)


class MarketExtra(Base):
    __tablename__ = "market_extra"
    __table_args__ = (
        UniqueConstraint("kind", "symbol", "as_of", name="uq_market_extra_kind_symbol_asof"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    kind: Mapped[str] = mapped_column(String(24), nullable=False)
    symbol: Mapped[str] = mapped_column(String(32), nullable=False)
    #: 交易所本地**交易日**（`settings.quota_tz` 口径），不是 UTC 日期。
    as_of: Mapped[date] = mapped_column(Date, nullable=False)
    payload_json: Mapped[str] = mapped_column(Text, nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utcnow)
