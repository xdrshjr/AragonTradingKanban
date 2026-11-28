"""机构级研报：`market_extra` 统一缓存表（spec §13.1）。

Revision ID: 0017_report_professional
Revises: 0016_arena_round2

**只建一张表**，且**只有** `market_extra`：

* v1 设计里的 `op.add_column("prediction_ledger", …)` 已删除（PR-P0-4）：`api/app` 下
  根本没有 `prediction_ledger` 这张表，照抄会在 `alembic upgrade head` 时
  `no such table` 崩掉整条迁移链——连本表也建不出来。台账的真实载体是
  `reports.quality_json.quant.ledger`（纯 JSON 扩展，无 DDL）。
* `as_of` 进唯一键 ⇒ 同一交易日重算幂等覆盖（`market_extra.put` 的 INSERT-or-REPLACE）。
* `downgrade()` 严格逆序（先 `drop_index` 再 `drop_table`），沿用本仓库既有纪律。
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0017_report_professional"
down_revision: str | None = "0016_arena_round2"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "market_extra",
        sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
        # peers|flows|sentiment|rotation|macro|fundamentals|event_study
        sa.Column("kind", sa.String(24), nullable=False),
        sa.Column("symbol", sa.String(32), nullable=False),
        sa.Column("as_of", sa.Date, nullable=False),
        sa.Column("payload_json", sa.Text, nullable=False),
        sa.Column("expires_at", sa.DateTime, nullable=False),
        sa.Column("updated_at", sa.DateTime, nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("kind", "symbol", "as_of", name="uq_market_extra_kind_symbol_asof"),
    )
    op.create_index(
        "ix_market_extra_lookup", "market_extra", ["kind", "symbol", "as_of"], unique=False
    )


def downgrade() -> None:
    op.drop_index("ix_market_extra_lookup", table_name="market_extra")
    op.drop_table("market_extra")
