"""批注与书签：`report_annotations`（WP annotations §6）。

Revision ID: 0019_report_annotations
Revises: 0018_symbol_placeholder_cleanup

## 为什么是这张表

批注是**个人**读书记录：一条笔记或书签锚定在某份报告的一个块上
（`block_id = sectionId#index`，由 `services/block_text.block_ids()` 派生，前端镜像
`web/lib/blocks.ts`）。它既不是报告内容的一部分（不改 `reports.doc_json`、不参与
diff / 导出 / 检索），也不属于全站共享数据——所以独立成表，并按人隔离。

## 约束与索引

* `kind` 上的 CHECK `kind IN ('note','bookmark')`：数据库面与 ORM 的
  `CheckConstraint` 同名同谓词，`kind` 只能是这两个值之一（`test_annotations`
  用一次真实写入验证约束真的拒绝第三个值）。
* `(report_id, user_id)`：唯一的列表查询形态（某份报告 × 某个人）；
  `(user_id)`：账号域的"我的全部批注"。
* 两个外键都是 `ON DELETE CASCADE`：删报告/删用户在库层面收尾（`users` 实际上是
  匿名化而非删除，`reports` 是软删，所以真实路径几乎不会触发，但约束不该只靠
  约定）。索引与 CHECK 的名称在这里显式给出，与 `Base.metadata` 的命名约定一致，
  于是 `test_annotations.py` 的 ORM ↔ 迁移逐列对账能逐项比对。

## downgrade

严格逆序：先删两个索引再删表，`alembic downgrade 0018_symbol_placeholder_cleanup`
之后再 `upgrade head` 回到原样（往返无损，`test_annotations.py` 断言）。
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0019_report_annotations"
down_revision: str | None = "0018_symbol_placeholder_cleanup"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "report_annotations",
        sa.Column("id", sa.String(40), primary_key=True),
        sa.Column(
            "user_id",
            sa.String(32),
            sa.ForeignKey(
                "users.id",
                ondelete="CASCADE",
                name="fk_report_annotations_user_id_users",
            ),
            nullable=False,
        ),
        sa.Column(
            "report_id",
            sa.String(32),
            sa.ForeignKey(
                "reports.id",
                ondelete="CASCADE",
                name="fk_report_annotations_report_id_reports",
            ),
            nullable=False,
        ),
        sa.Column("block_id", sa.String(80), nullable=False),
        sa.Column("kind", sa.String(16), nullable=False),
        sa.Column("quote", sa.Text),
        sa.Column("body", sa.Text),
        sa.Column("created_at", sa.Text, nullable=False),
        sa.CheckConstraint(
            "kind IN ('note','bookmark')", name="ck_report_annotations_kind"
        ),
    )
    op.create_index(
        "ix_report_annotations_report_user",
        "report_annotations",
        ["report_id", "user_id"],
        unique=False,
    )
    op.create_index(
        "ix_report_annotations_user",
        "report_annotations",
        ["user_id"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_report_annotations_user", table_name="report_annotations")
    op.drop_index(
        "ix_report_annotations_report_user", table_name="report_annotations"
    )
    op.drop_table("report_annotations")
