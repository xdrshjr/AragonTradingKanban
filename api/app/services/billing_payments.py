"""用户触发的支付动作：模拟支付、主动查单、取消（spec §28.3.1 / AC-308~311c）。

三件事集中在这里，因为它们共享同一个前提：**订单属于当前用户，且通道判定要看"现在"**。

* `assert_mock_payable()` 是**P0 护栏**（D-28-3）：真实支付下调用模拟支付 = 白拿套餐。
  它**重读** `billing.provider`，不信订单上的 `provider` 快照 —— 快照记录了"下单时"的通道，
  而这道闸要守的是"现在"。
* `sync_order()` 是"付了钱但没到账"的第一大客诉的解药：命中后**不另写一套应用逻辑**，
  而是调**同一个** `apply_payment()`，与 notify 共享幂等锁（P1-12）。
* `cancel_*` 只改状态，**不退款**（§28.9-1）。

依赖方向：本模块 → `billing_core`（拿 `apply_payment` / `_record_event`）。反向不存在。
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy.orm import Session

from ..db.base import iso, parse_iso
from ..logging import get_logger
from ..models import PaymentOrder, Subscription
from ..security import clock
from . import billing_entitlements, payment_provider
from .billing_core import ApplyResult, _record_event, apply_payment
from .billing_errors import (
    MockPayForbidden,
    OrderExpired,
    OrderNotPayable,
    PaymentAmountMismatch,
    PaymentGatewayError,
)
from .payment_provider import ProviderError

logger = get_logger("billing")

# ── 支付动作 ──────────────────────────────────────────────────────────────────


def assert_mock_payable(db: Session, order: PaymentOrder) -> None:
    """**P0 护栏**（D-28-3，AC-309）：只有当前通道是 mock 才允许模拟支付。

    重读 `billing.provider`，不信订单上的 `provider` 快照 —— 快照是"下单时"的通道，
    而这道闸要守的是"现在"。切到真支付后，mock 期留下的未付订单也一律拒绝。

    Raises:
        MockPayForbidden: 当前通道不是 mock。
    """
    current = payment_provider.current_provider_name(db)
    if current != "mock" or order.provider != "mock":
        raise MockPayForbidden(provider=current)


def _assert_payable(order: PaymentOrder, now: datetime) -> None:
    """订单必须处于可支付状态且未过期。

    Raises:
        OrderNotPayable: 状态不是 `created`/`pending`。
        OrderExpired: 已过 `expires_at`。
    """
    if order.status == "paid":
        # 已付不算错误：调用方按幂等语义回 200（重复回调也是这个分支）。
        return
    if order.status not in ("created", "pending"):
        raise OrderNotPayable(status=order.status)
    expires = parse_iso(order.expires_at)
    if expires is not None and expires <= now:
        raise OrderExpired(expires_at=order.expires_at)


def mock_pay(db: Session, order: PaymentOrder, *, now: datetime | None = None) -> ApplyResult:
    """模拟支付：走与真实支付**完全相同**的应用路径（D-28-2）。

    Raises:
        MockPayForbidden: 当前通道不是 mock（P0 护栏）。
        OrderNotPayable / OrderExpired: 状态不可支付。
    """
    moment = now or clock.now()
    assert_mock_payable(db, order)
    _assert_payable(order, moment)
    return apply_payment(
        db,
        order,
        provider_trade_no=f"MOCK{order.out_trade_no}",
        paid_cents=int(order.amount_cents),
        at=moment,
        source="mock",
    )


def sync_order(db: Session, order: PaymentOrder, *, now: datetime | None = None) -> ApplyResult | None:
    """主动查单（F 节）：解决"付了钱但没到账"这个第一大客诉。

    命中后**不另写一套应用逻辑** —— 把 `query()` 的金额转成分后调**同一个**
    `apply_payment()`，与 notify 共享幂等锁。这是"能被安全修补"的唯一前提。

    Args:
        db: 请求级会话。
        order: 目标订单。
        now: 当前时刻。

    Returns:
        应用结果；网关说未付则 `None`（订单不变，仅留痕）。

    Raises:
        PaymentGatewayError: 网关不可达 / 返回不可解析。
    """
    moment = now or clock.now()
    if order.status == "paid":
        return None
    provider = payment_provider.build_provider(db)
    try:
        result = provider.query(order.out_trade_no)
    except ProviderError as exc:
        logger.warning("查单失败 out_trade_no=%s detail=%s", order.out_trade_no, exc.detail)
        raise PaymentGatewayError(detail=exc.detail) from exc
    if not result.paid:
        _record_event(
            db,
            order,
            event="notified",
            sign_ok=1,
            note="sync_unpaid",
            provider_status=result.provider_status,
            at=moment,
        )
        db.commit()
        return None
    paid_cents = int(result.paid_cents or 0)
    if paid_cents != int(order.amount_cents):
        # 签名/鉴权都过了但金额不符：留痕 + 拒绝，两者必须能区分（AC-313 同构）。
        _record_event(
            db,
            order,
            event="failed",
            sign_ok=1,
            note="sync_amount_mismatch",
            amount_cents=paid_cents,
            provider_status=result.provider_status,
            at=moment,
        )
        db.commit()
        raise PaymentAmountMismatch(expected=int(order.amount_cents), actual=paid_cents)
    return apply_payment(
        db,
        order,
        provider_trade_no=result.provider_trade_no,
        paid_cents=paid_cents,
        at=moment,
        source="sync",
    )


def cancel_order(db: Session, order: PaymentOrder, *, now: datetime | None = None) -> None:
    """用户取消自己的未付订单。

    Raises:
        OrderNotPayable: 不是 `created`/`pending`。
    """
    moment = now or clock.now()
    if order.status not in ("created", "pending"):
        raise OrderNotPayable(status=order.status)
    order.status = "closed"
    _record_event(db, order, event="expired", sign_ok=0, note="cancelled_by_user", at=moment)
    db.commit()


def cancel_subscription(
    db: Session, *, user_id: str, reason: str | None = None, now: datetime | None = None
) -> Subscription | None:
    """用户自助取消：立即失去权益，**不退款**（AC-326）。

    Returns:
        被取消的订阅行；本来就没有生效订阅则 `None`（幂等，不报错 ——
        用户点两次"取消"不该看到第二个错误）。
    """
    moment = now or clock.now()
    current = billing_entitlements.active_subscription(db, user_id, moment)
    if current is None:
        return None
    current.status = "cancelled"
    current.cancelled_at = iso(moment)
    current.cancel_reason = (reason or "user_cancelled")[:120]
    current.updated_at = iso(moment)
    db.commit()
    return current

