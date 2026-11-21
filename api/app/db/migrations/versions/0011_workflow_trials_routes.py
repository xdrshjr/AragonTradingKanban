"""研究流程图迭代 2：试运行表、市场路由表、runs 两列、评审建议列（spec report-workflow-graph §10.7.1，M66）

Revision ID: 0011_workflow_trials_routes
Revises: 0010_workflow_graph

纪律与 0003–0010 一致：既有表只 `op.add_column` + `op.create_index`，不 batch、不重建表；新列全部可空、
**不回填**（历史行语义是"不知道"，不是"否"）；`runs.workflow_trial_id` 与 `workflow_trials.run_id` 不挂外键
（run 清扫不应牵连试运行行）。`ix_runs_trial` 是偏索引，`workflow_routes.market` 用 CHECK 守护取值。
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0011_workflow_trials_routes"
down_revision: str | None = "0010_workflow_graph"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "workflow_trials",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column(
            "template_id",
            sa.String(32),
            sa.ForeignKey(
                "workflow_templates.id",
                ondelete="CASCADE",
                name="fk_workflow_trials_template_id_workflow_templates",
            ),
            nullable=False,
        ),
        sa.Column("source_kind", sa.String(10), nullable=False),
        sa.Column("version_id", sa.String(32)),
        sa.Column("doc_json", sa.Text),
        sa.Column("doc_sha1", sa.String(12)),
        sa.Column("draft_revision", sa.Integer),
        sa.Column("instrument_id", sa.String(32), nullable=False),
        sa.Column("symbol", sa.String(24), nullable=False),
        sa.Column("run_id", sa.String(32), nullable=False),
        sa.Column("status", sa.String(16), nullable=False, server_default="queued"),
        sa.Column("error_code", sa.String(48)),
        sa.Column("error_message", sa.Text),
        sa.Column("result_doc_json", sa.Text),
        sa.Column("result_status", sa.String(16)),
        sa.Column("quality_json", sa.Text),
        sa.Column("grounded_ratio", sa.Float),
        sa.Column("tokens_in", sa.Integer),
        sa.Column("tokens_out", sa.Integer),
        sa.Column("cost_usd", sa.Float),
        sa.Column("cost_known", sa.Integer, nullable=False, server_default="0"),
        sa.Column("cost_source", sa.String(12)),
        sa.Column("duration_ms", sa.Integer),
        sa.Column("created_by", sa.String(32)),
        sa.Column("created_at", sa.Text, nullable=False),
        sa.Column("finished_at", sa.Text),
    )
    op.create_index("ix_workflow_trials_tpl", "workflow_trials", ["template_id", "created_at"])
    op.create_index("ux_workflow_trials_run", "workflow_trials", ["run_id"], unique=True)

    op.create_table(
        "workflow_routes",
        sa.Column("market", sa.String(8), primary_key=True),
        sa.Column(
            "template_id",
            sa.String(32),
            sa.ForeignKey("workflow_templates.id", name="fk_workflow_routes_template_id_workflow_templates"),
            nullable=False,
        ),
        sa.Column("updated_by", sa.String(32)),
        sa.Column("updated_at", sa.Text, nullable=False),
        sa.CheckConstraint("market IN ('CN','HK','US')", name="ck_workflow_routes_market"),
    )

    op.add_column("runs", sa.Column("workflow_trial_id", sa.String(32), nullable=True))
    op.add_column("runs", sa.Column("workflow_trace_json", sa.Text, nullable=True))
    op.create_index(
        "ix_runs_trial",
        "runs",
        ["workflow_trial_id"],
        sqlite_where=sa.text("workflow_trial_id IS NOT NULL"),
        postgresql_where=sa.text("workflow_trial_id IS NOT NULL"),
    )
    op.add_column("workflow_chat_messages", sa.Column("findings_json", sa.Text, nullable=True))


def downgrade() -> None:
    op.drop_column("workflow_chat_messages", "findings_json")
    op.drop_index("ix_runs_trial", table_name="runs")
    op.drop_column("runs", "workflow_trace_json")
    op.drop_column("runs", "workflow_trial_id")
    op.drop_table("workflow_routes")
    op.drop_index("ux_workflow_trials_run", table_name="workflow_trials")
    op.drop_index("ix_workflow_trials_tpl", table_name="workflow_trials")
    op.drop_table("workflow_trials")
