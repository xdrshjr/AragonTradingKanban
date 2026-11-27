"""管理员动作、订阅凭证与概览统计（spec §28.3.3 / §28.2.9）。

三条与用户侧不同的纪律：

* 管理员的 `mark-paid` 与 `refund` **也走同一个 `apply_payment()`**（P1-12：四条应用路径统一）。
  手感上的"兜底按钮"不是一条新代码路径，否则它会漏掉幂等、漏掉周期赠送、漏掉额度。
* **退款只标记 + 撤销权益，不打款**（§28.9-1）：钱由运维在 Zpay 商户后台手工退。
  自动退款需要商户 API 的额外权限与风控确认，而本项目是 2 vCPU 单机。
* 改套餐**不重发**周期赠送（`ref_id` 仍是同一订阅 id，幂等索引会挡住）——
  管理员"纠正一下套餐"不该变成一次免费加额度。
"""

from __future__ import annotations

from datetime import datetime, timedelta

from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from ..config import get_settings
from ..db.base import iso, parse_iso
from ..errors import InvalidSetting
from ..logging import get_logger
from ..models import PaymentOrder, Subscription, User
from ..security import clock
from . import billing_entitlements, billing_grants, billing_plans
from .billing_core import (
    ApplyResult,
    _new_id,
    _period_days,
    _period_end_from,
    _record_event,
    apply_payment,
)
from .billing_errors import OrderNotPayable, PlanNotFound, SubscriptionConflict

logger = get_logger("billing")

# ── 管理员动作（§28.3.3）─────────────────────────────────────────────────────


def admin_mark_paid(db: Session, order: PaymentOrder, *, now: datetime | None = None) -> ApplyResult:
    """对账兜底：管理员手工标记已付。走同一个 `apply_payment`（P1-12）。"""
    moment = now or clock.now()
    return apply_payment(
        db,
        order,
        provider_trade_no=order.provider_trade_no or f"ADMIN{order.out_trade_no}",
        paid_cents=int(order.amount_cents),
        at=moment,
        source="admin",
    )


def admin_refund(db: Session, order: PaymentOrder, *, reason: str | None = None, now: datetime | None = None) -> None:
    """标记已退款 + 撤销权益，**不打款**（§28.9-1，钱由运维在商户后台手工退）。

    撤销的边界（P2-4）：充值单写一笔反向 ledger 行；订阅单一律"只改状态"，
    不回溯扣减已发放的周期赠送（否则账本会出现负 bonus 行，而 `_remaining()` 用
    `max(0, bonus)` 兜住之后那笔负数就永远查不清）。
    """
    moment = now or clock.now()
    if order.status != "paid":
        raise OrderNotPayable(status=order.status)
    order.status = "refunded"
    _record_event(
        db,
        order,
        event="refunded",
        sign_ok=1,
        note=(reason or "admin_refund")[:120],
        amount_cents=int(order.paid_cents or order.amount_cents),
        at=moment,
    )
    if order.kind == "credit":
        billing_grants.revoke_for_order(db, order_id=order.id, now=moment)
    current = billing_entitlements.active_subscription(db, order.user_id, moment)
    if current is not None and current.order_id == order.id:
        current.status = "cancelled"
        current.cancelled_at = iso(moment)
        current.cancel_reason = "refunded"[:120]
        current.updated_at = iso(moment)
    db.commit()


def admin_create_subscription(
    db: Session,
    *,
    user_id: str,
    plan_id: str,
    days: int | None = None,
    note: str | None = None,
    now: datetime | None = None,
) -> Subscription:
    """管理员直接开一个订阅（`source='admin_grant'`，无订单）。

    Raises:
        PlanNotFound: 套餐不存在或已下架。
        SubscriptionConflict: 该用户已有生效订阅（AC-327：不静默覆盖）。
    """
    moment = now or clock.now()
    plan = billing_plans.get_active(db, plan_id)
    if plan is None:
        raise PlanNotFound(plan_id=plan_id)
    existing = billing_entitlements.active_subscription(db, user_id, moment)
    if existing is not None:
        raise SubscriptionConflict(active_id=existing.id)
    period_days = max(1, int(days)) if days else _period_days(plan)
    subscription = Subscription(
        id=_new_id("sub"),
        user_id=user_id,
        plan_id=plan.id,
        plan_snapshot_json=billing_plans.dumps_snapshot(plan),
        status="active",
        source="admin_grant",
        period_start=iso(moment),
        period_end=iso(_period_end_from(moment, period_days)),
        order_id=None,
        note=(note or "")[:120] or None,
        created_at=iso(moment),
        updated_at=iso(moment),
    )
    db.add(subscription)
    db.flush()
    billing_grants.grant_period_credits(
        db,
        user_id=user_id,
        idempotency_ref=subscription.id,
        report_credits=int(plan.period_grant_report),
        deep_ask_credits=int(plan.period_grant_deep_ask),
        now=moment,
        note="管理员开卡赠送",
    )
    db.commit()
    return subscription


def admin_update_subscription(
    db: Session,
    subscription: Subscription,
    *,
    plan_id: str | None = None,
    period_end: str | None = None,
    status: str | None = None,
    note: str | None = None,
    now: datetime | None = None,
) -> Subscription:
    """改套餐 / 改到期日 / 复活（D-28-23）。

    改套餐**不重发**周期赠送（`ref_id` 仍是同一订阅 id，幂等索引会挡住）——
    这是有意的：管理员"纠正一下套餐"不该变成一次免费加额度。

    ★两处严谨度修正（G-3，P1-2）：

    1. **`status='active'` 前必须查冲突**。直接赋值会撞 `ux_subscription_active`
       （一用户至多一条生效订阅），用户看到的是一句 500 而不是提示。
       `admin_create_subscription()` 早就这么做了（AC-327），这里是同一个洞。
    2. **`period_end` 必须解析得出来**。原来直接写库，而权益层 `_is_live()` 在
       `parse_iso()` 返回 `None` 时判为**非存活** ⇒ 一个手误的日期字符串会让订阅
       **静默变成已过期**，而管理员看到 200 以为改成功了。
       schema 的 `pattern` 只拦形态明显不对的输入（`validation_error`）；
       "形态合法但语义不可解析"（`2026-02-31T00:00:00Z`）必须在这里拦（`invalid_setting`）。

    冲突判定的谓词只能是 `status == 'active'`（与 `ux_subscription_active` 同谓词）：
    `active_subscription()` 的 `now` 参数是死代码（两分支都返回同一行），依赖它会让
    "冲突"与"存活"两套语义悄悄分叉。

    Args:
        db: 请求级会话。
        subscription: 目标订阅行。
        plan_id: 新套餐 id。
        period_end: 新到期时间（ISO-8601 UTC 文本）。
        status: 新状态。
        note: 备注。
        now: 当前时刻。

    Returns:
        更新后的订阅行。

    Raises:
        PlanNotFound: 新套餐不存在。
        SubscriptionConflict: 该用户已有另一条生效订阅（409）。
        InvalidSetting: `periodEnd` 无法解析为时刻（422 `invalid_setting`）。
    """
    moment = now or clock.now()
    if plan_id is not None and plan_id != subscription.plan_id:
        plan = billing_plans.get_active(db, plan_id)
        if plan is None:
            raise PlanNotFound(plan_id=plan_id)
        subscription.plan_id = plan.id
        subscription.plan_snapshot_json = billing_plans.dumps_snapshot(plan)
    if period_end is not None:
        # **先校验再赋值**：写进库再被权益层判非存活，就是"200 但订阅已过期"。
        if parse_iso(period_end) is None:
            raise InvalidSetting(field="periodEnd")
        subscription.period_end = period_end
    if status is not None:
        if status == "active" and subscription.status != "active":
            rival = billing_entitlements.active_subscription(db, subscription.user_id, moment)
            if rival is not None and rival.id != subscription.id:
                raise SubscriptionConflict(active_id=rival.id)
        subscription.status = status
        if status == "active":
            subscription.cancelled_at = None
            subscription.cancel_reason = None
    if note is not None:
        subscription.note = note[:120] or None
    subscription.updated_at = iso(moment)
    db.commit()
    return subscription


def admin_cancel_subscription(
    db: Session, subscription: Subscription, *, reason: str | None = None, now: datetime | None = None
) -> Subscription:
    """软取消：保留行供审计（不删）。"""
    moment = now or clock.now()
    subscription.status = "cancelled"
    subscription.cancelled_at = iso(moment)
    subscription.cancel_reason = (reason or "admin_cancel")[:120]
    subscription.updated_at = iso(moment)
    db.commit()
    return subscription


def user_display_name(db: Session, user_id: str) -> str:
    """后台列表要显示的用户名；找不到回 `user_id` 前 8 位（匿名化后仍可辨认）。"""
    row = db.execute(select(User.username).where(User.id == user_id)).scalar_one_or_none()
    return str(row) if row else user_id[:8]


def _checksum(subscription_id: str, period_end: str | None) -> str:
    return billing_entitlements.receipt_checksum(subscription_id, period_end)


def receipt(db: Session, subscription: Subscription) -> dict[str, object]:
    """订阅凭证（需求"凭证"的落点，§28.2.8 第 2 条）。

    只读、可复制、可打印；`checksum` 供客服核对（由公开字段推导，**不含**权限含义）。
    订单号与支付方式取订阅指向的那张订单 —— 管理员开卡没有订单，此时为空串。
    """
    snapshot = billing_plans.loads_snapshot(subscription.plan_snapshot_json)
    order = db.get(PaymentOrder, subscription.order_id) if subscription.order_id else None
    return {
        "subscriptionId": subscription.id,
        "planId": subscription.plan_id,
        "planName": str(snapshot.get("name") or subscription.plan_id),
        "status": subscription.status,
        "source": subscription.source,
        "periodStart": subscription.period_start,
        "periodEnd": subscription.period_end,
        "amountCents": int(order.amount_cents) if order is not None else 0,
        "payType": order.pay_type if order is not None else "",
        "outTradeNo": order.out_trade_no if order is not None else "",
        "issuedAt": subscription.created_at,
        "checksum": _checksum(subscription.id, subscription.period_end),
    }


def _amount_cents():
    """对账口径的唯一表达式：`COALESCE(paid_cents, amount_cents)`（★v4 / P1-7）。

    三个金额（gross / refunded / net）**全部**走它。理由：`paid_cents` 可空
    （`models/billing.py:165`），未落实收的老单要回退到应收；而"报单金额与实收不一致"
    的那批单正是 `paid_cents` 落库要解决的事（v2 P1-7），报表里必须看得出差额。
    """
    return func.coalesce(PaymentOrder.paid_cents, PaymentOrder.amount_cents)


def admin_stats(db: Session, *, now: datetime | None = None) -> dict[str, object]:
    """后台概览：四个数字 + 三类金额 + 按套餐分组 + 14 天序列（§28.2.9 / D-28-26）。"""
    moment = now or clock.now()
    paid = PaymentOrder.status == "paid"
    today_key = clock.local_day_key(moment, get_settings().quota_tz)
    month_prefix = today_key[:7]

    today_cents = db.execute(
        select(func.coalesce(func.sum(PaymentOrder.paid_cents), 0)).where(
            paid, PaymentOrder.paid_at >= f"{today_key}T00:00:00Z"
        )
    ).scalar_one()
    month_cents = db.execute(
        select(func.coalesce(func.sum(PaymentOrder.paid_cents), 0)).where(
            paid, PaymentOrder.paid_at >= f"{month_prefix}-01T00:00:00Z"
        )
    ).scalar_one()
    active_rows = list(
        db.execute(
            select(Subscription.plan_id, func.count())
            .where(Subscription.status == "active", Subscription.period_end > iso(moment))
            .group_by(Subscription.plan_id)
        ).all()
    )
    pending_orders = db.execute(
        select(func.count()).select_from(PaymentOrder).where(PaymentOrder.status.in_(("created", "pending")))
    ).scalar_one()
    paying_users = db.execute(
        select(func.count(func.distinct(PaymentOrder.user_id))).where(paid)
    ).scalar_one()
    total_users = db.execute(select(func.count()).select_from(User)).scalar_one()

    series: list[dict[str, object]] = []
    for offset in range(13, -1, -1):
        day = clock.local_day_key(moment - timedelta(days=offset), get_settings().quota_tz)
        cents = db.execute(
            select(func.coalesce(func.sum(PaymentOrder.paid_cents), 0)).where(
                paid, PaymentOrder.paid_at >= f"{day}T00:00:00Z", PaymentOrder.paid_at < f"{day}T99"
            )
        ).scalar_one()
        series.append({"date": day, "cents": int(cents or 0)})

    gross_cents, refunded_cents, plan_revenue = _revenue_breakdown(db)

    return {
        "todayCents": int(today_cents or 0),
        "monthCents": int(month_cents or 0),
        "activeSubscriptions": int(sum(int(count) for _plan, count in active_rows)),
        "byPlan": [{"planId": str(plan_id), "count": int(count)} for plan_id, count in active_rows],
        "pendingOrders": int(pending_orders or 0),
        "payingUsers": int(paying_users or 0),
        "totalUsers": int(total_users or 0),
        "conversion": (round(int(paying_users or 0) / int(total_users), 4) if total_users else 0.0),
        "series": series,
        # ★D-28-26（G-5）：纯查询、零新表。概览页靠这三个数回答
        # "哪档套餐最赚钱、退了多少"，而原来只有 `paid` 计数。
        "grossCents": gross_cents,
        "refundedCents": refunded_cents,
        "netCents": gross_cents - refunded_cents,
        "revenueByPlan": plan_revenue,
    }


def _revenue_breakdown(db: Session) -> tuple[int, int, list[dict[str, object]]]:
    """三金额 + 按套餐的收入分组（D-28-26）。

    口径细节两条，都写进注释因为看代码的人一定会问：

    * **`gross` 要把 `refunded` 也算进去**：退款单曾经是收入，不算进去会让"毛收入"
      随退款一起缩水，净额就看不出差额。
    * **`net = gross - refunded`**，三者同口径（都走 `COALESCE(paid_cents, amount_cents)`）。

    Returns:
        `(gross_cents, refunded_cents, by_plan)`，其中 `by_plan` 每项含
        `planId` / `planName` / `paidCount` / `refundedCount` / `netCents`。
    """
    amount = _amount_cents()
    settled = PaymentOrder.status.in_(("paid", "refunded"))
    gross = db.execute(select(func.coalesce(func.sum(amount), 0)).where(settled)).scalar_one()
    refunded = db.execute(
        select(func.coalesce(func.sum(amount), 0)).where(PaymentOrder.status == "refunded")
    ).scalar_one()

    paid_count = func.sum(case((PaymentOrder.status == "paid", 1), else_=0))
    refunded_count = func.sum(case((PaymentOrder.status == "refunded", 1), else_=0))
    paid_amount = func.sum(case((PaymentOrder.status == "paid", amount), else_=0))
    refunded_amount = func.sum(case((PaymentOrder.status == "refunded", amount), else_=0))
    rows = db.execute(
        select(
            PaymentOrder.plan_id,
            paid_count,
            refunded_count,
            paid_amount,
            refunded_amount,
        )
        .where(settled)
        .group_by(PaymentOrder.plan_id)
    ).all()

    by_plan: list[dict[str, object]] = []
    for plan_id, paid_hits, refund_hits, paid_sum, refund_sum in rows:
        plan = billing_plans.get(db, str(plan_id))
        by_plan.append(
            {
                "planId": str(plan_id),
                "planName": plan.name if plan is not None else str(plan_id),
                "paidCount": int(paid_hits or 0),
                "refundedCount": int(refund_hits or 0),
                "netCents": int(paid_sum or 0) - int(refund_sum or 0),
            }
        )
    by_plan.sort(key=lambda item: int(item["netCents"]), reverse=True)
    return int(gross or 0), int(refunded or 0), by_plan

