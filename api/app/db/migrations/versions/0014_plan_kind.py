"""`plans.kind` + 额度包种子 + 4 行 features 修正（spec user-subscription-payment §28.10.5，M107）。

Revision ID: 0014_plan_kind
Revises: 0013_billing

本迁移只做四件事，**不重建任何表**：

1. `plans` 加一列 `kind`（`plan` | `credit`），默认 `'plan'`；
2. 唯一索引 `ux_plans_tier_name` → `ux_plans_kind_tier_name (kind, tier, name)`；
3. 追加 3 行 `kind='credit'` 的额度包（10 / 20 / 50 分 ⇒ 0.1 / 0.2 / 0.5 元）；
4. **修正 4 行既有套餐的 `features_json`**：给三档付费套餐补 `cap:export`，
   `pro` / `enterprise` 补 `cap:concurrency:2`，`pro` 删掉从未实现的「优先队列」。

第 4 条是本轮的正确性前提，不是文案调整。既有种子的 features 全是中文散文，
`parse_features` 只认 `cap:` 前缀的记号 ⇒ 若不补 `cap:export`，新上线的
`require_feature('export')` 会**对所有套餐**返回 False，等于上线一次
「全站禁止导出」（连已付费用户一起禁掉）。`free` 显式**不加**，它就是闸门要拦的那一档。

`kind` 的 CHECK 用列级约束（`ALTER TABLE ... ADD COLUMN ... CONSTRAINT ... CHECK`）：
SQLite 的 `ADD COLUMN` 允许列级 CHECK 而**不允许**表级约束，表级约束会逼着用
`batch_alter_table` 重建整张表 —— 那是本迁移明确避免的事。
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0014_plan_kind"
down_revision: str | None = "0013_billing"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_SEED_AT = "2026-01-01T00:00:00Z"

#: 0013 时期的 features（`downgrade()` 要一字还原成它们）。
_FEATURES_V1: dict[str, str] = {
    "free": '["每日 3 次研究报告","每日 10 次深度追问","完整三栏工作台","报告库与版本对比"]',
    "basic": '["每日 20 次研究报告","每日 50 次深度追问","报告库与版本对比","导出 HTML / Markdown"]',
    "pro": (
        '["每日 100 次研究报告","每日 200 次深度追问",'
        '"每周期额外赠送 50 次报告","每周期额外赠送 100 次追问",'
        '"优先队列"]'
    ),
    "enterprise": '["研究报告不限量","深度追问不限量","完整量化与新闻证据包","独占支持通道"]',
}

#: 本轮修正后的 features。三档付费套餐各补 `cap:export`；
#: `pro` / `enterprise` 再补 `cap:concurrency:2`（真生效的每用户并发）；
#: `pro` 的「优先队列」被删 —— 代码里从来没有队列优先级，写它就是撒谎（D-28-24）。
_FEATURES_V2: dict[str, str] = {
    "basic": (
        '["每日 20 次研究报告","每日 50 次深度追问","报告库与版本对比",'
        '"导出 HTML / Markdown","cap:export"]'
    ),
    "pro": (
        '["每日 100 次研究报告","每日 200 次深度追问",'
        '"每周期额外赠送 50 次报告","每周期额外赠送 100 次追问",'
        '"每用户并发 2 个生成","导出 HTML / Markdown",'
        '"cap:export","cap:concurrency:2"]'
    ),
    "enterprise": (
        '["研究报告不限量","深度追问不限量","完整量化与新闻证据包","独占支持通道",'
        '"每用户并发 2 个生成","导出 HTML / Markdown",'
        '"cap:export","cap:concurrency:2"]'
    ),
}

#: 3 个额度包。`tier` 必须显式给值（列 `NOT NULL`，且唯一索引含 `tier`），
#: 两类商品各自从 0 起算。`daily_*_limit=0` 是不变量：额度包不是订阅，
#: 它不该有「每日额度」的含义（§28.10.3.1 第 1 条）。
#: 列序：id, name, tier, price_cents, grant_report, grant_deep, features
_CREDIT_PACKS: tuple[tuple[str, str, int, int, int, int, str], ...] = (
    (
        "credit-10",
        "轻量额度包",
        0,
        10,
        10,
        20,
        '["10 次研究报告","20 次深度追问","额度永久有效","可与套餐叠加"]',
    ),
    (
        "credit-25",
        "标准额度包",
        1,
        20,
        25,
        60,
        '["25 次研究报告","60 次深度追问","额度永久有效","不锁定周期"]',
    ),
    (
        "credit-70",
        "专业额度包",
        2,
        50,
        70,
        200,
        '["70 次研究报告","200 次深度追问","额度永久有效","大额更划算"]',
    ),
)


def _plans_table() -> sa.Table:
    """`plans` 的最小可写投影（`kind` 由 `upgrade()` 决定是否参与）。"""
    return sa.table(
        "plans",
        sa.column("id", sa.String),
        sa.column("features_json", sa.Text),
        sa.column("updated_at", sa.Text),
    )


def upgrade() -> None:
    # ── 1. 列 ───────────────────────────────────────────────────────────────
    op.add_column(
        "plans",
        # 约束作为**位置参数**传入（`Column` 只接受位置约束）。
        # 列级 CHECK：SQLite 的 `ADD COLUMN` 支持它，表级约束则要重建整张表。
        sa.Column(
            "kind",
            sa.String(6),
            sa.CheckConstraint("kind IN ('plan','credit')", name="kind"),
            nullable=False,
            server_default="plan",
        ),
    )

    # ── 2. 索引：把 kind 放进唯一键 ─────────────────────────────────────────
    op.drop_index("ux_plans_tier_name", table_name="plans")
    op.create_index(
        "ux_plans_kind_tier_name", "plans", ["kind", "tier", "name"], unique=True
    )

    # ── 3. 追加 3 个额度包 ──────────────────────────────────────────────────
    credit_table = sa.table(
        "plans",
        sa.column("id", sa.String),
        sa.column("name", sa.String),
        sa.column("kind", sa.String),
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
        credit_table,
        [
            {
                "id": pack_id,
                "name": name,
                "kind": "credit",
                "tier": tier,
                "price_cents": price_cents,
                "period_days": 1,
                "daily_report_limit": 0,
                "daily_deep_ask_limit": 0,
                "period_grant_report": grant_report,
                "period_grant_deep_ask": grant_deep,
                "features_json": features,
                "is_active": 1,
                # 排序排在四档套餐之后（套餐 sort_order 是 0..3）。
                "sort_order": 100 + tier,
                "created_at": _SEED_AT,
                "updated_at": _SEED_AT,
            }
            for (pack_id, name, tier, price_cents, grant_report, grant_deep, features) in (
                _CREDIT_PACKS
            )
        ],
    )

    # ── 4. 修正既有套餐的 features（P0-1：闸门能否放行付费用户取决于这一行）──
    plans = _plans_table()
    for plan_id, features in _FEATURES_V2.items():
        op.execute(
            plans.update()
            .where(plans.c.id == plan_id)
            .values(features_json=features, updated_at=_SEED_AT)
        )


def _plans_with_kind_no_check() -> sa.Table:
    """`plans` 的**当前**定义，但**故意不含** `kind` 的 CHECK 约束。

    这是 `downgrade()` 能在 SQLite 上跑通的唯一办法。SQLite 没有真正的
    `DROP COLUMN` 语义（Alembic 用 batch 模式建临时表再搬数据），而 batch 会
    反射出表上的全部约束 —— 反射到的 `ck_plans_kind CHECK (kind IN ('plan','credit'))`
    会被一起写进临时表的 DDL，可那时 `kind` 列已经被删掉了：
    `no such column: kind`（实测于 `test_ask_context_migration` 的往返用例）。

    所以显式给出 `copy_from`：列全给（含 `kind`，数据要搬），约束只给与 `kind`
    无关的那两条。这样临时表既搬得到数据、又不会带上一个悬空的 CHECK。
    """
    return sa.Table(
        "plans",
        sa.MetaData(),
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("name", sa.String(40), nullable=False),
        sa.Column("kind", sa.String(6), nullable=False, server_default="plan"),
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
        # ★索引也必须声明：给了 `copy_from` 之后，Alembic 以它为唯一事实来源，
        # 表上"库里存在但这里没写"的索引会被它 `DROP INDEX`。漏掉 `ix_plans_active_sort`
        # 就会在 downgrade 阶段报 `no such index`（实测）。
        sa.Index("ux_plans_tier_name", "tier", "name", unique=True),
        sa.Index("ix_plans_active_sort", "is_active", "sort_order"),
    )


def downgrade() -> None:
    # 4 → 3 → 2 → 1 的严格逆序。
    plans = _plans_table()
    for plan_id, features in _FEATURES_V1.items():
        op.execute(
            plans.update()
            .where(plans.c.id == plan_id)
            .values(features_json=features, updated_at=_SEED_AT)
        )

    # 只删本次种入的 3 行（id 是模块常量，不是外部输入）。
    credit_ids = ",".join(f"'{pack[0]}'" for pack in _CREDIT_PACKS)
    op.execute(sa.text(f"DELETE FROM plans WHERE id IN ({credit_ids})"))

    op.drop_index("ux_plans_kind_tier_name", table_name="plans")
    op.create_index("ux_plans_tier_name", "plans", ["tier", "name"], unique=True)

    with op.batch_alter_table("plans", copy_from=_plans_with_kind_no_check()) as batch:
        batch.drop_column("kind")
