"""计费域四张表（spec user-subscription-payment §28.4.1，M97）。

Revision ID: 0013_billing
Revises: 0011_workflow_trials_routes

与 0003–0011 一致：**只 `create_table` + `create_index`**，不重建任何既有表；
`downgrade()` 严格逆向删表。`quota_ledger` 不新增列（`LEDGER_REASONS` 只是 Python 常量，
`reason` 列没有 `CheckConstraint`），本迁移只**追加**它的部分唯一索引。

三条表示约定沿用全仓（与 §28.4.1 对齐）：

* 时间戳一律 **ISO-8601 UTC 文本**（`db/base.py::iso`），只有 `period_end` 的**语义**边界
  取 `QUOTA_TZ`。
* 金额一律 **整数分**（`Integer`），没有 Float —— 价格表里就有 0.1/0.2/0.5。
* 布尔一律 `Integer` + `server_default`（PG 上 `BOOLEAN DEFAULT 1` 是硬 DDL 错误）。

两条部分唯一索引是**业务不变量**而不是性能优化：

* `ux_subscription_active`（`user_id` 唯一，`WHERE status='active'`）—— 一用户至多一条生效订阅；
* `ux_payment_event_applied`（`out_trade_no` 唯一，`WHERE event='applied'`）—— 幂等锁。

种子 4 档套餐按需求的价格：**0 / 0.1 / 0.2 / 0.5 元** → **0 / 10 / 20 / 50 分**。
`free` 是保留行（不可下架 / 改名 / 改价），`period_days` 统一 30。
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0013_billing"
down_revision: str | None = "0011_workflow_trials_routes"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_SEED_AT = "2026-01-01T00:00:00Z"

#: 出厂套餐目录（§28.1.2）。`id` 已经是合法 slug，不再经 `slugify`。
#: 列序：id, name, tier, price_cents, daily_report, daily_deep, grant_report, grant_deep, features
_SEED_PLANS: tuple[tuple[str, str, int, int, int, int, int, int, str], ...] = (
    (
        "free",
        "免费版",
        0,
        0,
        3,
        10,
        0,
        0,
        '["每日 3 次研究报告","每日 10 次深度追问","完整三栏工作台","报告库与版本对比"]',
    ),
    (
        "basic",
        "基础版",
        1,
        10,
        20,
        50,
        0,
        0,
        '["每日 20 次研究报告","每日 50 次深度追问","报告库与版本对比","导出 HTML / Markdown"]',
    ),
    (
        "pro",
        "高级版",
        2,
        20,
        100,
        200,
        50,
        100,
        (
            '["每日 100 次研究报告","每日 200 次深度追问",'
            '"每周期额外赠送 50 次报告","每周期额外赠送 100 次追问",'
            '"优先队列"]'
        ),
    ),
    (
        "enterprise",
        "企业版",
        3,
        50,
        -1,
        -1,
        0,
        0,
        '["研究报告不限量","深度追问不限量","完整量化与新闻证据包","独占支持通道"]',
    ),
)


def upgrade() -> None:
    # ── plans ───────────────────────────────────────────────────────────────
    op.create_table(
        "plans",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("name", sa.String(40), nullable=False),
        sa.Column("tier", sa.Integer, nullable=False),
        sa.Column("price_cents", sa.Integer, nullable=False, server_default="0"),
        sa.Column("period_days", sa.Integer, nullable=False, server_default="30"),
        sa.Column("daily_report_limit", sa.Integer, nullable=False, server_default="0"),
        sa.Column("daily_deep_ask_limit", sa.Integer, nullable=False, server_default="0"),
        sa.Column("period_grant_report", sa.Integer, nullable=False, server_default="0"),
        sa.Column("period_grant_deep_ask", sa.Integer, nullable=False, server_default="0"),
        sa.Column("features_json", sa.Text, nullable=False, server_default="[]"),
        sa.Column("is_active", sa.Integer, nullable=False, server_default="1"),
        sa.Column("sort_order", sa.Integer, nullable=False, server_default="0"),
        sa.Column("created_at", sa.Text, nullable=False),
        sa.Column("updated_at", sa.Text, nullable=False),
        sa.CheckConstraint("price_cents >= 0", name="price_cents"),
        sa.CheckConstraint("period_days >= 1", name="period_days"),
    )
    op.create_index("ux_plans_tier_name", "plans", ["tier", "name"], unique=True)
    op.create_index("ix_plans_active_sort", "plans", ["is_active", "sort_order"])

    # ── subscriptions ───────────────────────────────────────────────────────
    op.create_table(
        "subscriptions",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("user_id", sa.String(32), nullable=False),
        sa.Column("plan_id", sa.String(32), nullable=False),
        sa.Column("plan_snapshot_json", sa.Text, nullable=False),
        sa.Column("status", sa.String(12), nullable=False, server_default="active"),
        sa.Column("source", sa.String(12), nullable=False, server_default="purchase"),
        sa.Column("period_start", sa.Text, nullable=False),
        sa.Column("period_end", sa.Text, nullable=False),
        sa.Column("order_id", sa.String(32)),
        sa.Column("cancelled_at", sa.Text),
        sa.Column("cancel_reason", sa.String(120)),
        sa.Column("note", sa.String(120)),
        sa.Column("created_at", sa.Text, nullable=False),
        sa.Column("updated_at", sa.Text, nullable=False),
        sa.CheckConstraint(
            "status IN ('pending','active','expired','cancelled','superseded')", name="status"
        ),
        sa.CheckConstraint("source IN ('purchase','admin_grant')", name="source"),
    )
    op.create_index(
        "ux_subscription_active",
        "subscriptions",
        ["user_id"],
        unique=True,
        sqlite_where=sa.text("status = 'active'"),
        postgresql_where=sa.text("status = 'active'"),
    )
    op.create_index("ix_subscription_user_created", "subscriptions", ["user_id", "created_at"])
    op.create_index("ix_subscription_status_end", "subscriptions", ["status", "period_end"])

    # ── payment_orders ──────────────────────────────────────────────────────
    op.create_table(
        "payment_orders",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("out_trade_no", sa.String(48), nullable=False),
        sa.Column("user_id", sa.String(32), nullable=False),
        sa.Column("plan_id", sa.String(32), nullable=False),
        sa.Column("kind", sa.String(10), nullable=False),
        sa.Column("plan_snapshot_json", sa.Text, nullable=False),
        sa.Column("amount_cents", sa.Integer, nullable=False),
        sa.Column("status", sa.String(10), nullable=False, server_default="created"),
        sa.Column("provider", sa.String(8), nullable=False),
        sa.Column("pay_type", sa.String(8), nullable=False, server_default="mock"),
        sa.Column("provider_trade_no", sa.String(64)),
        sa.Column("paid_cents", sa.Integer),
        sa.Column("client_ip", sa.String(48)),
        sa.Column("created_at", sa.Text, nullable=False),
        sa.Column("paid_at", sa.Text),
        sa.Column("expires_at", sa.Text, nullable=False),
        sa.CheckConstraint("amount_cents >= 0", name="amount_cents"),
        sa.CheckConstraint("kind IN ('subscribe','renew','credit')", name="kind"),
        sa.CheckConstraint(
            "status IN ('created','pending','paid','failed','expired','refunded','closed')",
            name="status",
        ),
        sa.CheckConstraint("provider IN ('mock','zpay')", name="provider"),
    )
    op.create_index("ux_payment_out_trade_no", "payment_orders", ["out_trade_no"], unique=True)
    op.create_index("ix_payment_user_created", "payment_orders", ["user_id", "created_at"])
    op.create_index("ix_payment_status_created", "payment_orders", ["status", "created_at"])
    op.create_index("ix_payment_provider_trade", "payment_orders", ["provider_trade_no"])

    # ── payment_events（只追加；`ux_payment_event_applied` 就是幂等锁）────────
    op.create_table(
        "payment_events",
        sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
        sa.Column("order_id", sa.String(32), nullable=False),
        sa.Column("out_trade_no", sa.String(48), nullable=False),
        sa.Column("event", sa.String(12), nullable=False),
        sa.Column("sign_ok", sa.Integer, nullable=False, server_default="0"),
        sa.Column("provider_status", sa.String(20)),
        sa.Column("amount_cents", sa.Integer),
        sa.Column("provider_trade_no", sa.String(64)),
        sa.Column("note", sa.String(120)),
        sa.Column("created_at", sa.Text, nullable=False),
        sa.CheckConstraint(
            "event IN ('created','notified','verified','applied','duplicate',"
            "'failed','expired','refunded')",
            name="event",
        ),
    )
    op.create_index(
        "ux_payment_event_applied",
        "payment_events",
        ["out_trade_no"],
        unique=True,
        sqlite_where=sa.text("event = 'applied'"),
        postgresql_where=sa.text("event = 'applied'"),
    )
    op.create_index("ix_payment_event_order", "payment_events", ["order_id", "id"])

    # ── quota_ledger：只追加索引（不新增列，§28.4.1-E）──────────────────────
    # 防重复发放：同一 (ref_id, reason, resource) 只允许一行 plan_grant / credit_purchase。
    # 三元组是必需的（实施期发现的方案缺陷 I-28-1）：一次发放要写 report
    # 与 deep_ask 两行，它们共享同一个 ref_id 与 reason；若按二元组建，第二行
    # 会撞自己的唯一键 ⇒ 每次发放只发出一半，而 rowcount 看起来是成功的。
    op.create_index(
        "ux_quota_purchase_reason",
        "quota_ledger",
        ["ref_id", "reason", "resource"],
        unique=True,
        sqlite_where=sa.text("reason IN ('plan_grant','credit_purchase')"),
        postgresql_where=sa.text("reason IN ('plan_grant','credit_purchase')"),
    )

    # ── 种子 4 档套餐 ───────────────────────────────────────────────────────
    plans_table = sa.table(
        "plans",
        sa.column("id", sa.String),
        sa.column("name", sa.String),
        sa.column("tier", sa.Integer),
        sa.column("price_cents", sa.Integer),
        sa.column("period_days", sa.Integer),
        sa.column("daily_report_limit", sa.Integer),
        sa.column("daily_deep_ask_limit", sa.Integer),
        sa.column("period_grant_report", sa.Integer),
        sa.column("period_grant_deep_ask", sa.Integer),
        sa.column("features_json", sa.Text),
        sa.column("is_active", sa.Integer),
        sa.column("sort_order", sa.Integer),
        sa.column("created_at", sa.Text),
        sa.column("updated_at", sa.Text),
    )
    op.bulk_insert(
        plans_table,
        [
            {
                "id": plan_id,
                "name": name,
                "tier": tier,
                "price_cents": price_cents,
                "period_days": 30,
                "daily_report_limit": daily_report,
                "daily_deep_ask_limit": daily_deep,
                "period_grant_report": grant_report,
                "period_grant_deep_ask": grant_deep,
                "features_json": features,
                "is_active": 1,
                "sort_order": tier,
                "created_at": _SEED_AT,
                "updated_at": _SEED_AT,
            }
            for (
                plan_id,
                name,
                tier,
                price_cents,
                daily_report,
                daily_deep,
                grant_report,
                grant_deep,
                features,
            ) in _SEED_PLANS
        ],
    )


def downgrade() -> None:
    op.drop_index("ux_quota_purchase_reason", table_name="quota_ledger")
    op.drop_index("ix_payment_event_order", table_name="payment_events")
    op.drop_index("ux_payment_event_applied", table_name="payment_events")
    op.drop_table("payment_events")
    op.drop_index("ix_payment_provider_trade", table_name="payment_orders")
    op.drop_index("ix_payment_status_created", table_name="payment_orders")
    op.drop_index("ix_payment_user_created", table_name="payment_orders")
    op.drop_index("ux_payment_out_trade_no", table_name="payment_orders")
    op.drop_table("payment_orders")
    op.drop_index("ix_subscription_status_end", table_name="subscriptions")
    op.drop_index("ix_subscription_user_created", table_name="subscriptions")
    op.drop_index("ux_subscription_active", table_name="subscriptions")
    op.drop_table("subscriptions")
    op.drop_index("ix_plans_active_sort", table_name="plans")
    op.drop_index("ux_plans_tier_name", table_name="plans")
    op.drop_table("plans")
