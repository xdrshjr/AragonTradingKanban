"""清扫与对账（spec §28.2.7 / Q9）：过期订单、到期订阅、漏单补偿、孤儿兜底。

由 `main._sweep_loop` 经 `asyncio.to_thread` 调用（I-11）。**不得**在事件循环线程上同步执行
——§25 RV-Y14 的教训是同步清扫会直接阻塞事件循环，而这条循环每 60 s 就跑一次。

四步全部幂等、每步独立提交、批量上限 `SWEEP_BATCH`：

1. **过期订单**：`created`/`pending` 且已过 `expires_at` → `expired`；
2. **到期订阅**：`active` 且 `period_end <= now` → `expired`（惰性判定是真相，这是卫生）；
3. **漏单补偿**：`pending` 且下单超过 5 分钟 → 网关查单，命中则应用；
4. **孤儿兜底**：`paid` 但没有 `applied` 事件（理论上不可能）→ 补应用 + `logger.error` 报警。

第 3 步只查 `pending`（用户已发起支付的），不查 `created`（还没去支付的）：
对后者做查单只是白白打网关。
"""

from __future__ import annotations

from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db.base import iso
from ..logging import get_logger
from ..models import PaymentEvent, PaymentOrder, Subscription
from ..security import clock
from . import payment_provider
from .billing_core import SWEEP_BATCH, SWEEP_QUERY_AFTER_MINUTES, _record_event, apply_payment
from .billing_errors import OrderNotPayable, PaymentAmountMismatch, PaymentGatewayError
from .billing_payments import sync_order

logger = get_logger("billing")

# ── 清扫与对账（§28.2.7）─────────────────────────────────────────────────────


def sweep_once(db: Session, *, now: datetime | None = None) -> dict[str, int]:
    """四步清扫，全部幂等、每步独立提交、批量上限 `SWEEP_BATCH`。

    **不得**在事件循环线程上同步执行（RV-Y14 教训）——`main._sweep_loop` 用
    `asyncio.to_thread` 调它。

    Args:
        db: 请求级会话。
        now: 当前时刻。

    Returns:
        `{"ordersExpired": n, "subscriptionsExpired": n, "recovered": n, "orphans": n}`。
    """
    moment = now or clock.now()
    counts = {
        "ordersExpired": _expire_orders(db, moment),
        "subscriptionsExpired": _expire_subscriptions(db, moment),
        "recovered": _recover_missing(db, moment),
        "orphans": _repair_orphans(db, moment),
    }
    if any(counts.values()):
        logger.info("计费清扫 %s", counts)
    return counts


def _expire_orders(db: Session, now: datetime) -> int:
    """第 1 步：`created`/`pending` 且已过 `expires_at` → `expired`。"""
    statement = (
        select(PaymentOrder)
        .where(
            PaymentOrder.status.in_(("created", "pending")),
            PaymentOrder.expires_at <= iso(now),
        )
        .limit(SWEEP_BATCH)
    )
    rows = list(db.execute(statement).scalars())
    for order in rows:
        order.status = "expired"
        _record_event(db, order, event="expired", sign_ok=0, note="sweep", at=now)
    if rows:
        db.commit()
    return len(rows)


def _expire_subscriptions(db: Session, now: datetime) -> int:
    """第 2 步：`active` 且 `period_end <= now` → `expired`（惰性判定是真相，这是卫生）。"""
    statement = (
        select(Subscription)
        .where(Subscription.status == "active", Subscription.period_end <= iso(now))
        .limit(SWEEP_BATCH)
    )
    rows = list(db.execute(statement).scalars())
    for subscription in rows:
        subscription.status = "expired"
        subscription.updated_at = iso(now)
    if rows:
        db.commit()
    return len(rows)


def _recover_missing(db: Session, now: datetime) -> int:
    """第 3 步：漏单补偿 —— `pending` 且下单超过 5 分钟的单去网关查一次。

    只查 `pending`（用户已发起支付的），不查 `created`（还没去支付的）：
    对后者做查单只是白白打网关。上限 `SWEEP_BATCH` 单。

    单笔失败（网关不可达/金额不符）只记日志，不中断整轮清扫。
    """
    if payment_provider.current_provider_name(db) != "zpay":
        return 0
    horizon = iso(now - timedelta(minutes=SWEEP_QUERY_AFTER_MINUTES))
    statement = (
        select(PaymentOrder)
        .where(
            PaymentOrder.status == "pending",
            PaymentOrder.provider == "zpay",
            PaymentOrder.created_at < horizon,
        )
        .limit(SWEEP_BATCH)
    )
    recovered = 0
    for order in list(db.execute(statement).scalars()):
        try:
            result = sync_order(db, order, now=now)
        except (PaymentGatewayError, PaymentAmountMismatch, OrderNotPayable) as exc:
            logger.warning("漏单补偿跳过 out_trade_no=%s err=%s", order.out_trade_no, type(exc).__name__)
            db.rollback()
            continue
        if result is not None and not result.duplicate:
            recovered += 1
    return recovered


def _repair_orphans(db: Session, now: datetime) -> int:
    """第 4 步：`paid` 但没有 `applied` 事件的订单（理论上不可能）→ 补应用 + `logger.error`。

    这是"如果幂等锁那一行被人工删掉了"的兜底。真跑到这里说明数据被手改过，
    所以必须 `logger.error` 报警，而不是安静修复。
    """
    applied = select(PaymentEvent.id).where(
        PaymentEvent.out_trade_no == PaymentOrder.out_trade_no,
        PaymentEvent.event == "applied",
    )
    statement = (
        select(PaymentOrder)
        .where(PaymentOrder.status == "paid")
        .where(~applied.exists())
        .limit(SWEEP_BATCH)
    )
    orphans = list(db.execute(statement).scalars())
    for order in orphans:
        logger.error("发现已支付但未发放权益的订单，正在补应用 out_trade_no=%s", order.out_trade_no)
        apply_payment(
            db,
            order,
            provider_trade_no=order.provider_trade_no,
            paid_cents=int(order.paid_cents or order.amount_cents),
            at=now,
            source="sweep",
        )
    return len(orphans)

