"""计费域的 Pydantic 出参 / 入参（spec §28.4.3 的「Pydantic / TS 镜像」）。

**方向单一：后端先定义，前端 `web/lib/types.ts` 镜像它。** 永远不要为了迁就前端而在这里
发明字段（CLAUDE.md 架构不变量 3）。

字段命名一律小驼峰（既有 `schemas/*.py` 的风格），金额一律 `*Cents` 的整数
（D-28-1：钱的唯一表示是分）。

拆分依据（C-9）：用户侧与后台侧分两个文件，避免单文件逼近 CLAUDE.md 的 800 行红线。
本文件只放**用户侧**。
"""

from __future__ import annotations

from pydantic import BaseModel, Field


class PlanOut(BaseModel):
    """定价页的一张套餐卡。价格由服务端算好，客户端不做任何换算。"""

    id: str
    name: str
    #: `plan` = 订阅套餐（定价页），`credit` = 一次性额度包（充值页）—— D-28-20。
    kind: str = "plan"
    tier: int
    priceCents: int
    periodDays: int
    dailyReportLimit: int = Field(description="-1 不限 / 0 禁用 / N 每日 N 次")
    dailyDeepAskLimit: int
    periodGrantReport: int
    periodGrantDeepAsk: int
    features: list[str]
    #: 是否可购买（`free` 与后台下架项为 `False`）。
    purchasable: bool


class PlanListOut(BaseModel):
    """`GET /billing/plans` 的响应外层（既有列表端点都是 `{items: [...]}` 形状）。"""

    items: list[PlanOut]


class BalanceItemOut(BaseModel):
    """一项资源的**可用余额**（`source='bonus'` 池，跨天保留）。"""

    resource: str
    balance: int


class BalanceReasonOut(BaseModel):
    """按 `reason` 拆分的充值明细（充值页的"明细入口"消费它）。"""

    reason: str
    resource: str
    amount: int
    lastAt: str | None = None


class BalanceOut(BaseModel):
    """`GET /billing/balance`：**余额卡片的唯一数据源**（★v4 / P1-8）。

    `EntitlementOut` 没有 bonus 字段（E-R27），所以"充值完能看见东西"这件事
    必须有一条自己的接口 —— 否则余额卡只能显示硬编码的 0。
    零新表：直接复用 `quota_service` 的 `source='bonus'` 求和。
    """

    #: 报告次数余额（不限量套餐的用户该值是 bonus 池，不含当日额度）。
    report: int
    #: 深度追问次数余额。
    deepAsk: int
    #: 按原因拆分（`credit_purchase` / `admin_grant` / `admin_revoke` …）。
    byReason: list[BalanceReasonOut] = Field(default_factory=list)


class EntitlementOut(BaseModel):
    """`GET /billing/me` 与支付成功后的响应。"""

    planId: str
    planName: str
    tier: int
    #: `free` | `purchase` | `admin_grant`
    source: str
    #: `active` | `expired` | `cancelled` | `none`
    status: str
    subscriptionId: str | None = None
    periodStart: str | None = None
    periodEnd: str | None = None
    daysLeft: int | None = None
    dailyReportLimit: int
    dailyDeepAskLimit: int
    features: list[str]
    #: 到期提醒阈值（`daysLeft <= expiryWarnDays` 时前端显示 amber 提示条）。
    expiryWarnDays: int = 3
    #: 是否还可以下单（`billing.orders_enabled`，前端据此隐藏/禁用按钮）。
    ordersEnabled: bool = True
    #: 当前通道：`mock` 时收银台必须显示模拟支付横幅（D-28-2 的可见证据）。
    provider: str = "mock"


class OrderOut(BaseModel):
    """一条订单。`applied` 表示权益是否已发放（对账与调试用）。"""

    id: str
    outTradeNo: str
    planId: str
    planName: str
    kind: str
    amountCents: int
    paidCents: int | None = None
    status: str
    provider: str
    payType: str
    createdAt: str
    paidAt: str | None = None
    expiresAt: str
    applied: bool = False


class OrderListOut(BaseModel):
    items: list[OrderOut]
    nextCursor: str | None = None


class OrderCreatedOut(BaseModel):
    """下单响应。三种支付呈现方式（§28.2.8 收银台三态）在这里一次性给全。"""

    orderId: str
    outTradeNo: str
    amountCents: int
    payType: str
    #: `mock` | `zpay`
    mode: str
    #: 5 分钟内复用了旧单（AC-304）。
    reused: bool = False
    #: `mock` 模式下是本地收银台路径；`zpay` 模式可能为空（有 `img` 时不需要）。
    payUrl: str | None = None
    #: 二维码图片 URL（`<img src>` 直接展示，零依赖）。
    img: str | None = None
    qrCode: str | None = None
    #: 页面跳转模式（移动端 / 微信内置浏览器）：前端用自提交表单整页跳转。
    submitUrl: str | None = None
    submitFields: dict[str, str] | None = None


class ReceiptOut(BaseModel):
    """订阅凭证（可复制 + 可打印）。"""

    subscriptionId: str
    planId: str
    planName: str
    status: str
    source: str
    periodStart: str
    periodEnd: str
    amountCents: int = 0
    payType: str = ""
    outTradeNo: str = ""
    issuedAt: str
    #: `sha256(subscriptionId + periodEnd)` 前 12 位，供客服核对。
    checksum: str


class CreateOrderIn(BaseModel):
    """下单入参。**没有价格字段** —— 金额只从库里取（AC-302 的结构性保证）。"""

    planId: str = Field(min_length=1, max_length=32)
    kind: str = Field(default="subscribe", pattern="^(subscribe|renew|credit)$")
    payType: str | None = Field(default=None, pattern="^(alipay|wxpay)$")


class ChangePlanIn(BaseModel):
    """换套餐入参（等价于下一张换套餐订单，走收银台）。"""

    planId: str = Field(min_length=1, max_length=32)


class CancelSubscriptionIn(BaseModel):
    """取消订阅入参。原因只用于审计与凭证备注。"""

    reason: str | None = Field(default=None, max_length=120)
