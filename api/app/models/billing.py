"""计费域的 4 张表：`plans` / `subscriptions` / `payment_orders` / `payment_events`（spec §28.4.1）。

为什么是这 4 张表而不是 3 张：事件表不是日志，它是**幂等锁的唯一载体**。Zpay 的通知会重试
（`0/15/15/30/180/1800×4/3600` 秒），用户会双击，`sync` 会与 `notify` 并发；把"是否已发放"
寄托在 `order.status` 上就是先读后写的竞赛。`ux_payment_event_applied` 这个部分唯一索引
（`out_trade_no` 唯一，`WHERE event='applied'`）让数据库来仲裁"谁是第一个"，
`rowcount` 就是答案（D-28-7 / §28.2.5）。

三条与既有表一致的纪律：

* **金额一律整数分**（`price_cents` / `amount_cents` / `paid_cents`）。本域的价格表里就有
  0.1/0.2/0.5 三个值，用浮点存会在对账时出现"差一分"的幽灵 bug（D-28-1）。
* **`user_id` 没有外键**，与 `quota_ledger` 同纪律：用户被匿名化而非删除，订阅行与凭证
  必须比用户活得久。
* **套餐定义在订单与订阅上各留一份快照**（`plan_snapshot_json`）：管理员改价后历史订单与
  凭证仍要显示当时的名字与金额，否则账目无法对账（D-28-11）。

时间戳全部是 `db.base.iso()` 的 ISO-8601 UTC 文本，与全仓一致；只有 `period_end` 的
**语义**边界取 `QUOTA_TZ`（§28.2.6），表示方式仍是 UTC 文本。
"""

from __future__ import annotations

from sqlalchemy import CheckConstraint, Index, Integer, String, Text, text
from sqlalchemy.orm import Mapped, mapped_column

from ..db.base import Base

#: 四档套餐的排序位。`0` = 免费版（不落订阅表，D-28-4）。
PLAN_TIERS: tuple[int, ...] = (0, 1, 2, 3)
#: `plans.kind` 的封闭词表（D-28-20）：`plan` = 订阅套餐，`credit` = 一次性额度包。
#: 两类商品共用一张表，靠这一列分流；唯一索引因此是 `(kind, tier, name)`。
PLAN_KINDS: tuple[str, ...] = ("plan", "credit")
#: 订阅状态机（§28.2.6）。只允许这些值，`CheckConstraint` 是护栏。
SUBSCRIPTION_STATUSES: tuple[str, ...] = ("pending", "active", "expired", "cancelled", "superseded")
#: `purchase` = 用户支付产生；`admin_grant` = 管理员直接开。免费版是隐式的，不落行。
SUBSCRIPTION_SOURCES: tuple[str, ...] = ("purchase", "admin_grant")
#: `subscribe`/`renew` 买一个周期；`credit` 买一份额度包（只写 ledger，不建订阅）。
ORDER_KINDS: tuple[str, ...] = ("subscribe", "renew", "credit")
ORDER_STATUSES: tuple[str, ...] = ("created", "pending", "paid", "failed", "expired", "refunded", "closed")
#: 下单时的通道**快照**：切到真支付后仍要能正确处理历史 mock 单（§28.4.1-C）。
PAY_PROVIDERS: tuple[str, ...] = ("mock", "zpay")
PAY_TYPES: tuple[str, ...] = ("alipay", "wxpay", "mock")
#: `payment_events.event` 的封闭词表（只追加表，与 `audit_log` 同纪律）。
PAYMENT_EVENT_KINDS: tuple[str, ...] = (
    "created",
    "notified",
    "verified",
    "applied",
    "duplicate",
    "failed",
    "expired",
    "refunded",
)


def _in_clause(column: str, values: tuple[str, ...]) -> str:
    """Render `column IN ('a','b')` for a `CheckConstraint` (values are module constants)."""
    joined = ",".join(f"'{value}'" for value in values)
    return f"{column} IN ({joined})"


class Plan(Base):
    """套餐目录。管理员可增删改查；`free` 是保留行（不可下架 / 改名 / 改价）。

    `daily_*_limit` 沿用既有额度语义：`-1` 不限、`0` 禁用、`N` 每日 N 次。
    `period_grant_*` 是"每个周期送多少"，发放时写 `source='daily'` 的**正** delta 行，
    理由见 §28.4.1-E：写 `bonus` 会跨周期累加且永不过期，等于把"按月订阅"变成永久囤积。
    """

    __tablename__ = "plans"

    #: slug，字符集契约 `^[a-z0-9][a-z0-9_-]{0,31}$`（§28.4.1-A / P1-11）。
    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    name: Mapped[str] = mapped_column(String(40), nullable=False)
    #: `plan` | `credit`（D-28-20）。**归属 M107**：本列必须与迁移 `0014_plan_kind`
    #: 同一次提交上线。若它先于迁移存在（例如随 M106 提交），`select(plans.*)` 会在
    #: 迁移跑之前就 `no such column: plans.kind` ⇒ 定价页、下单、权益解析、后台计费全 500，
    #: 而测试夹具是**从模型**建表的（见 `api/tests/conftest.py`），于是**测试全绿、生产全红**
    #: （R-28-22）—— 这正是这条约束能用 AC-334b 钉住的理由。
    kind: Mapped[str] = mapped_column(String(6), nullable=False, default="plan", server_default="plan")
    tier: Mapped[int] = mapped_column(Integer, nullable=False)
    #: **分**，唯一金额表示（D-28-1）。
    price_cents: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    period_days: Mapped[int] = mapped_column(Integer, nullable=False, default=30, server_default="30")
    daily_report_limit: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    daily_deep_ask_limit: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    period_grant_report: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    period_grant_deep_ask: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    #: `["..."]`。同一个字段承担两个用途，靠 `cap:` 前缀分开（§28.10.3.1 第 4 条）：
    #: **只有 `cap:<name>` / `cap:<name>:<int>` 参与授权判定**（`billing_entitlements.
    #: parse_features`），其余任意字符串都是纯展示文案（中文卖点）。
    #: 这条规则的存在理由是一次真实的设计事故：若把每项都当能力名，`has_feature('export')`
    #: 会对所有套餐返回 False，加了闸门就等于全站禁止导出（含付费用户）。
    #: **改一句定价页文案，不应当改变任何人的授权。**
    features_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]", server_default="[]")
    is_active: Mapped[int] = mapped_column(Integer, nullable=False, default=1, server_default="1")
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    created_at: Mapped[str] = mapped_column(Text, nullable=False)
    updated_at: Mapped[str] = mapped_column(Text, nullable=False)

    __table_args__ = (
        CheckConstraint("price_cents >= 0", name="price_cents"),
        CheckConstraint("period_days >= 1", name="period_days"),
        CheckConstraint(_in_clause("kind", PLAN_KINDS), name="kind"),
        # `kind` 必须进唯一键：两类商品的 `tier` 各自从 0 起算，只按 `(tier, name)` 唯一
        # 会让"充值包 tier=1"与"基础版 tier=1"互相排斥（只是名字不同也一样排斥）。
        Index("ux_plans_kind_tier_name", "kind", "tier", "name", unique=True),
        Index("ix_plans_active_sort", "is_active", "sort_order"),
    )


class Subscription(Base):
    """一条订阅 = 一个用户在一个周期内的权益来源。

    `ux_subscription_active`（`user_id` 唯一，`WHERE status='active'`）不是性能索引，
    是**业务不变量**："一个用户至多一条生效订阅"（D-28-4 / §28.2.6）。
    换套餐时因此必须"先 UPDATE 旧 → superseded + flush()，再 INSERT 新"，
    反过来会撞这个索引（与 §25 RV-Y10 的 `ux_reports_latest` 交接坑完全同构）。
    """

    __tablename__ = "subscriptions"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    #: 无 FK：用户被匿名化而非删除，订阅与凭证必须比用户活得久。
    user_id: Mapped[str] = mapped_column(String(32), nullable=False)
    #: 无 FK，理由同上；指向 `plans.id`。
    plan_id: Mapped[str] = mapped_column(String(32), nullable=False)
    #: 下单/开卡时的套餐定义快照（名称、价格、额度），D-28-11。
    plan_snapshot_json: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(12), nullable=False, default="active", server_default="active")
    source: Mapped[str] = mapped_column(String(12), nullable=False, default="purchase", server_default="purchase")
    period_start: Mapped[str] = mapped_column(Text, nullable=False)
    period_end: Mapped[str] = mapped_column(Text, nullable=False)
    #: 产生它的订单；管理员授予时为 `NULL`。
    order_id: Mapped[str | None] = mapped_column(String(32))
    cancelled_at: Mapped[str | None] = mapped_column(Text)
    cancel_reason: Mapped[str | None] = mapped_column(String(120))
    note: Mapped[str | None] = mapped_column(String(120))
    created_at: Mapped[str] = mapped_column(Text, nullable=False)
    updated_at: Mapped[str] = mapped_column(Text, nullable=False)

    __table_args__ = (
        CheckConstraint(_in_clause("status", SUBSCRIPTION_STATUSES), name="status"),
        CheckConstraint(_in_clause("source", SUBSCRIPTION_SOURCES), name="source"),
        Index(
            "ux_subscription_active",
            "user_id",
            unique=True,
            sqlite_where=text("status = 'active'"),
            postgresql_where=text("status = 'active'"),
        ),
        Index("ix_subscription_user_created", "user_id", "created_at"),
        Index("ix_subscription_status_end", "status", "period_end"),
    )


class PaymentOrder(Base):
    """一张订单。`amount_cents` 是**唯一**金额来源，请求体里没有任何价格字段（AC-302）。

    `plan_id` **恒非空**（P1-9）：充值（`kind='credit'`）与订阅共用 `plans` 表，
    区别只在 `kind`。这样"充多少钱、充多少额度"永远能追到一行套餐定义，
    客户端也就没有传额度的口子。
    """

    __tablename__ = "payment_orders"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    #: 我方订单号（`AT` + UTC 时间戳 + 6 hex），唯一。
    out_trade_no: Mapped[str] = mapped_column(String(48), nullable=False)
    user_id: Mapped[str] = mapped_column(String(32), nullable=False)
    plan_id: Mapped[str] = mapped_column(String(32), nullable=False)
    kind: Mapped[str] = mapped_column(String(10), nullable=False)
    plan_snapshot_json: Mapped[str] = mapped_column(Text, nullable=False)
    amount_cents: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String(10), nullable=False, default="created", server_default="created")
    #: 下单时的通道快照：切真支付后，历史 mock 单仍按 mock 处理。
    provider: Mapped[str] = mapped_column(String(8), nullable=False)
    pay_type: Mapped[str] = mapped_column(String(8), nullable=False, default="mock", server_default="mock")
    provider_trade_no: Mapped[str | None] = mapped_column(String(64))
    #: 实收，供对账差异排查（"报单金额与实收不一致"的那批单靠它才看得出来）。
    paid_cents: Mapped[int | None] = mapped_column(Integer)
    client_ip: Mapped[str | None] = mapped_column(String(48))
    created_at: Mapped[str] = mapped_column(Text, nullable=False)
    paid_at: Mapped[str | None] = mapped_column(Text)
    expires_at: Mapped[str] = mapped_column(Text, nullable=False)

    __table_args__ = (
        CheckConstraint("amount_cents >= 0", name="amount_cents"),
        CheckConstraint(_in_clause("kind", ORDER_KINDS), name="kind"),
        CheckConstraint(_in_clause("status", ORDER_STATUSES), name="status"),
        CheckConstraint(_in_clause("provider", PAY_PROVIDERS), name="provider"),
        Index("ux_payment_out_trade_no", "out_trade_no", unique=True),
        Index("ix_payment_user_created", "user_id", "created_at"),
        Index("ix_payment_status_created", "status", "created_at"),
        Index("ix_payment_provider_trade", "provider_trade_no"),
    )


class PaymentEvent(Base):
    """只追加的支付事件账本（与 `audit_log` 同纪律：无 UPDATE、无 DELETE 的 HTTP 面）。

    `ux_payment_event_applied` 就是整个设计的幂等锁（§28.2.5）。注意它**只**约束
    `event='applied'`：`notified` 事件可以有很多行 —— 那正是"重复回调"的唯一证据，
    所以重复分支**只能 `flush()`，绝不能 `rollback()`**（P1-7）。
    """

    __tablename__ = "payment_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    order_id: Mapped[str] = mapped_column(String(32), nullable=False)
    out_trade_no: Mapped[str] = mapped_column(String(48), nullable=False)
    event: Mapped[str] = mapped_column(String(12), nullable=False)
    sign_ok: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    provider_status: Mapped[str | None] = mapped_column(String(20))
    amount_cents: Mapped[int | None] = mapped_column(Integer)
    provider_trade_no: Mapped[str | None] = mapped_column(String(64))
    note: Mapped[str | None] = mapped_column(String(120))
    created_at: Mapped[str] = mapped_column(Text, nullable=False)

    __table_args__ = (
        CheckConstraint(_in_clause("event", PAYMENT_EVENT_KINDS), name="event"),
        Index(
            "ux_payment_event_applied",
            "out_trade_no",
            unique=True,
            sqlite_where=text("event = 'applied'"),
            postgresql_where=text("event = 'applied'"),
        ),
        Index("ix_payment_event_order", "order_id", "id"),
    )
