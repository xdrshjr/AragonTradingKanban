"""计费服务门面：把拆分后的五个模块重新导出为**一个**稳定的引用点。

为什么保留这一层：`routers/billing.py`、`routers/admin_billing.py`、`routers/billing_zpay.py`
与 9 个测试文件都写 `billing_service.xxx`。让它们各自 import 五个模块会产生一次横跨
十几个文件的重命名 diff —— 而本轮的任务是实现功能，不是重构。门面让"单文件回到 800 行内"
与"调用点一字不改"同时成立。

拆分依据是**职责与依赖方向**，不是按行数硬切：

| 模块 | 职责 | 依赖 |
| --- | --- | --- |
| `billing_errors` | 附录 A 的 17 个稳定错误码 | 无（只 import `errors`） |
| `billing_core` | 值对象 / 下单 / 事件 / **幂等应用** / 订阅状态机 | 叶子模块 |
| `billing_payments` | `mock-pay` / `sync` / `cancel`（用户触发） | core |
| `billing_sweep` | 清扫与对账（`sweep_once` 四步） | core + payments |
| `billing_admin` | 管理员动作 / 凭证 / 概览统计 | core |

**`billing_core` 是唯一写权益的地方**（`apply_payment`），其余模块都只是它的调用方。
"""

from __future__ import annotations

from .billing_admin import (
    admin_cancel_subscription,
    admin_create_subscription,
    admin_mark_paid,
    admin_refund,
    admin_stats,
    admin_update_subscription,
    receipt,
    user_display_name,
)
from .billing_core import (
    DEFAULT_PERIOD_DAYS,
    ORDER_TTL_MINUTES,
    REUSE_WINDOW_MINUTES,
    SWEEP_BATCH,
    SWEEP_QUERY_AFTER_MINUTES,
    ApplyResult,
    OrderCreation,
    apply_payment,
    create_order,
    get_order,
    get_order_by_out_trade_no,
    is_applied,
    list_orders,
    record_notified,
)
from .billing_errors import (
    BillingDisabled,
    BillingGatewayIncomplete,
    FeatureNotInPlan,
    FreePlanLocked,
    MockPayForbidden,
    NothingToRenew,
    OrderExpired,
    OrderNotFound,
    OrderNotPayable,
    PaymentAmountMismatch,
    PaymentGatewayError,
    PaymentSignInvalid,
    PlanIdTaken,
    PlanInUse,
    PlanNotFound,
    PlanNotPurchasable,
    SubscriptionConflict,
    SubscriptionNotFound,
)
from .billing_payments import (
    BALANCE_RESOURCES,
    assert_mock_payable,
    balance,
    buy_pay_params,
    cancel_order,
    cancel_subscription,
    mock_pay,
    sync_order,
)
from .billing_sweep import sweep_once

__all__ = [
    # 常量
    "DEFAULT_PERIOD_DAYS",
    "ORDER_TTL_MINUTES",
    "REUSE_WINDOW_MINUTES",
    "SWEEP_BATCH",
    "SWEEP_QUERY_AFTER_MINUTES",
    # 值对象
    "ApplyResult",
    "OrderCreation",
    # 错误码（附录 A）
    "BillingDisabled",
    "BillingGatewayIncomplete",
    "FeatureNotInPlan",
    "FreePlanLocked",
    "MockPayForbidden",
    "NothingToRenew",
    "OrderExpired",
    "OrderNotFound",
    "OrderNotPayable",
    "PaymentAmountMismatch",
    "PaymentGatewayError",
    "PaymentSignInvalid",
    "PlanIdTaken",
    "PlanInUse",
    "PlanNotFound",
    "PlanNotPurchasable",
    "SubscriptionConflict",
    "SubscriptionNotFound",
    # 内核
    "apply_payment",
    "create_order",
    "get_order",
    "get_order_by_out_trade_no",
    "is_applied",
    "list_orders",
    "record_notified",
    # 用户动作
    "BALANCE_RESOURCES",
    "assert_mock_payable",
    "balance",
    "buy_pay_params",
    "cancel_order",
    "cancel_subscription",
    "mock_pay",
    "sync_order",
    # 清扫
    "sweep_once",
    # 管理员
    "admin_cancel_subscription",
    "admin_create_subscription",
    "admin_mark_paid",
    "admin_refund",
    "admin_stats",
    "admin_update_subscription",
    "receipt",
    "user_display_name",
]
