"""计费域的**后台侧** Pydantic 模型（spec §28.3.3 / §28.2.9）。

与 `schemas/billing.py`（用户侧）拆开是为了守住 CLAUDE.md 的"单文件 ≤ 800 行"
（评审记录 C-9）。两边的字段命名、金额单位、时间格式完全一致 —— 它们镜像的是同一批表。

后台侧的三个额外约束，全部写进类型而不是文档：

* `AdminBillingSettingsOut` **没有** `zpayKey` 字段。密钥只能写、不能读（D-28-9）；
  出参里只有 `zpayKeySet`（布尔）与 `zpayKeyMasked`（`****` + 末 4 位）。
* `AdminPlanPatch` 的每个字段都是 `None` 默认 —— 部分更新（`exclude_unset`）。
* `AdminSubscriptionIn` 要求 `userId` 与 `planId`，`days` 可选（默认取套餐的 `period_days`）。
"""

from __future__ import annotations

from pydantic import BaseModel, Field

# ── 套餐 ─────────────────────────────────────────────────────────────────────


class AdminPlanRow(BaseModel):
    """后台套餐表的一行（含下架项，与用户侧 `PlanOut` 的区别是多了 `isActive` 等）。"""

    id: str
    name: str
    #: `plan` | `credit`（D-28-20）。后台表格的 kind 列与新建对话框的 kind 选择都吃它。
    kind: str = "plan"
    tier: int
    priceCents: int
    periodDays: int
    dailyReportLimit: int
    dailyDeepAskLimit: int
    periodGrantReport: int
    periodGrantDeepAsk: int
    features: list[str]
    isActive: bool
    sortOrder: int
    createdAt: str
    updatedAt: str


class AdminPlanListOut(BaseModel):
    items: list[AdminPlanRow]


class AdminPlanIn(BaseModel):
    """新建套餐。`id` **不在这里** —— 由服务端按名称 slug 化（§28.4.1-A）。"""

    name: str = Field(min_length=1, max_length=40)
    #: `plan` = 订阅套餐，`credit` = 一次性额度包。额度包必须 `daily_*` 为 0。
    kind: str = Field(default="plan", pattern="^(plan|credit)$")
    tier: int = Field(ge=0, le=3)
    priceCents: int = Field(ge=0, le=10_000_000)
    periodDays: int = Field(default=30, ge=1, le=3650)
    dailyReportLimit: int = Field(default=0, ge=-1, le=100_000)
    dailyDeepAskLimit: int = Field(default=0, ge=-1, le=100_000)
    periodGrantReport: int = Field(default=0, ge=0, le=100_000)
    periodGrantDeepAsk: int = Field(default=0, ge=0, le=100_000)
    features: list[str] = Field(default_factory=list, max_length=20)
    isActive: bool = True
    sortOrder: int = Field(default=0, ge=0, le=9999)


class AdminPlanPatch(BaseModel):
    """部分更新。`free` 的价格 / 名称 / 上架状态会被服务端拒绝（`422 free_plan_locked`）。"""

    name: str | None = Field(default=None, min_length=1, max_length=40)
    tier: int | None = Field(default=None, ge=0, le=3)
    priceCents: int | None = Field(default=None, ge=0, le=10_000_000)
    periodDays: int | None = Field(default=None, ge=1, le=3650)
    dailyReportLimit: int | None = Field(default=None, ge=-1, le=100_000)
    dailyDeepAskLimit: int | None = Field(default=None, ge=-1, le=100_000)
    periodGrantReport: int | None = Field(default=None, ge=0, le=100_000)
    periodGrantDeepAsk: int | None = Field(default=None, ge=0, le=100_000)
    features: list[str] | None = Field(default=None, max_length=20)
    isActive: bool | None = None
    sortOrder: int | None = Field(default=None, ge=0, le=9999)


# ── 订阅 ─────────────────────────────────────────────────────────────────────


class AdminSubscriptionRow(BaseModel):
    id: str
    userId: str
    username: str
    planId: str
    planName: str
    status: str
    source: str
    periodStart: str
    periodEnd: str
    orderId: str | None = None
    note: str | None = None
    createdAt: str


class AdminSubscriptionListOut(BaseModel):
    items: list[AdminSubscriptionRow]
    nextCursor: str | None = None


class AdminSubscriptionIn(BaseModel):
    """管理员直接开卡（`source='admin_grant'`，无订单）。"""

    userId: str = Field(min_length=1, max_length=32)
    planId: str = Field(min_length=1, max_length=32)
    #: 不传则取套餐的 `period_days`。
    days: int | None = Field(default=None, ge=1, le=3650)
    note: str | None = Field(default=None, max_length=120)


class AdminSubscriptionPatch(BaseModel):
    """改套餐 / 改到期日 / 复活（`status='active'` 即复活）。"""

    planId: str | None = Field(default=None, min_length=1, max_length=32)
    #: ★P1-2（v4）：形态校验在 schema 层（不合法 ⇒ `validation_error`），
    #: "形态合法但语义不可解析"（`2026-02-31T00:00:00Z`）由服务的 `parse_iso` 拦，
    #: 抛 `invalid_setting`。两层都不能省 —— 后者不会让 `pattern` 失败。
    periodEnd: str | None = Field(
        default=None,
        max_length=32,
        pattern=r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$",
    )
    status: str | None = Field(default=None, pattern="^(pending|active|expired|cancelled|superseded)$")
    note: str | None = Field(default=None, max_length=120)


# ── 订单 ─────────────────────────────────────────────────────────────────────


class AdminOrderRow(BaseModel):
    id: str
    outTradeNo: str
    userId: str
    username: str
    planId: str
    planName: str
    kind: str
    amountCents: int
    paidCents: int | None = None
    status: str
    provider: str
    payType: str
    providerTradeNo: str | None = None
    createdAt: str
    paidAt: str | None = None
    applied: bool = False


class AdminOrderListOut(BaseModel):
    items: list[AdminOrderRow]
    nextCursor: str | None = None


class AdminRefundIn(BaseModel):
    """退款只标记 + 撤销权益，**不打款**（§28.9-1）。"""

    reason: str | None = Field(default=None, max_length=120)


# ── 概览 ─────────────────────────────────────────────────────────────────────


class PlanCountOut(BaseModel):
    planId: str
    count: int


class PlanRevenueOut(BaseModel):
    """按套餐的收入分解（D-28-26 / AC-360）。口径：`COALESCE(paid_cents, amount_cents)`。"""

    planId: str
    planName: str
    paidCount: int
    refundedCount: int
    netCents: int


class RevenuePointOut(BaseModel):
    date: str
    cents: int


class BillingOverviewOut(BaseModel):
    """后台概览四张卡 + 14 天折线 + 待处理计数。"""

    todayCents: int
    monthCents: int
    activeSubscriptions: int
    byPlan: list[PlanCountOut]
    pendingOrders: int
    payingUsers: int
    totalUsers: int
    #: 付费用户 / 总用户（0–1）。总用户为 0 时是 0.0 而不是 NaN。
    conversion: float
    series: list[RevenuePointOut]
    #: ★D-28-26（v3/v4）三类金额。`gross` 含已退款的单（它曾经是收入），
    #: `net = gross - refunded`，三者都按**实收** `COALESCE(paid_cents, amount_cents)`。
    grossCents: int = 0
    refundedCents: int = 0
    netCents: int = 0
    revenueByPlan: list[PlanRevenueOut] = Field(default_factory=list)


# ── 网关设置（root 专属）──────────────────────────────────────────────────────


class AdminBillingSettingsOut(BaseModel):
    """网关设置出参。**没有** `zpayKey` 字段 —— 这是 D-28-9 的类型级保证。"""

    billingProvider: str
    billingOrdersEnabled: bool
    zpayPayAlipay: bool
    zpayPayWxpay: bool
    zpayGateway: str
    zpayPid: str
    #: 是否已设置密钥（不是密钥本身）。
    zpayKeySet: bool
    #: `"****" + 末 4 位`；未设置时为空串。
    zpayKeyMasked: str
    #: 真实支付还缺哪些配置（空列表 = 可以下真单）。前端直接显示这一列。
    missing: list[str] = Field(default_factory=list)


class AdminBillingSettingsPatch(BaseModel):
    """网关设置入参。`zpayKey` 留空 = **保持不变**（不是清空）。"""

    billingProvider: str | None = Field(default=None, pattern="^(mock|zpay)$")
    billingOrdersEnabled: bool | None = None
    zpayPayAlipay: bool | None = None
    zpayPayWxpay: bool | None = None
    zpayGateway: str | None = Field(default=None, max_length=200)
    zpayPid: str | None = Field(default=None, max_length=64)
    #: write-only：能写、不能读（D-28-9）。
    zpayKey: str | None = Field(default=None, max_length=128)
