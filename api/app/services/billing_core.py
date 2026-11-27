"""计费域内核：值对象、下单、事件留痕、幂等应用、订阅状态机（spec §28.2.3–§28.2.6）。

**这个模块是唯一写权益的地方。** 四条路径（`mock-pay` / `notify` / `sync` / `sweep`）以及
管理员的 `mark-paid` 全部收敛到 `apply_payment()`：它先取 `_stripe(user_id)`（复用
`quota_service._stripe` 的同一算法），再靠 `ux_payment_event_applied` 这个数据库级部分唯一索引
判定"谁是第一个"。任何"先读 `order.status` 再写"的写法都是同一类事故的复现（D-28-7）。

三条最容易被写错的地方：

1. **`notified` 事件必须在应用事务之外先提交**。校验失败也要留痕；而重复回调那一支
   **只能 `flush()`，绝不能 `rollback()`** —— 否则会把调用方先落的留痕一起抹掉（P1-7）。
2. **同套餐 = 续费**，`period_end` 从**旧 end** 叠加；换套餐才 supersede 且重置周期起点（P1-8）。
3. **周期赠送写 `daily`、充值写 `bonus`**（P1-14），见 `billing_grants`。

时间口径三处不同，不要混：**订单号用 UTC**、**周期边界用 `QUOTA_TZ`**、**展示一律本地化**（P2-9）。

依赖方向（单向，无环）：本模块只依赖 `models` / `security` / `billing_*` 叶子模块与
`billing_errors`；`billing_payments` / `billing_sweep` / `billing_admin` 反过来依赖本模块。
"""

from __future__ import annotations

import secrets
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import get_settings
from ..db.base import iso, parse_iso
from ..logging import get_logger
from ..models import PaymentEvent, PaymentOrder, Plan, Subscription
from ..models.billing import PAYMENT_EVENT_KINDS  # noqa: F401 - re-exported for callers
from ..security import clock
from . import billing_entitlements, billing_grants, billing_plans, payment_provider, settings_service
from .billing_errors import (
    BillingDisabled,
    BillingGatewayIncomplete,
    NothingToRenew,
    OrderNotFound,
    PaymentGatewayError,
    PlanNotFound,
    PlanNotPurchasable,
)
from .payment_provider import PaymentIntent, PaymentResponse, ProviderError

logger = get_logger("billing")

#: 订单有效期（§28.2.7：`expires_at = created + 30 min`）。
ORDER_TTL_MINUTES = 30
#: 漏单补偿的门槛：下单后 5 分钟仍未支付才去网关查（§28.2.7 第 3 步）。
SWEEP_QUERY_AFTER_MINUTES = 5
#: 清扫每步的批量上限。
SWEEP_BATCH = 200
#: 同一用户 5 分钟内"同套餐同类型"的未付订单直接复用（AC-304，RV-Y17 同构）。
REUSE_WINDOW_MINUTES = 5
#: 每周期天数的兜底（套餐行缺失时）。
DEFAULT_PERIOD_DAYS = 30

# ── 值对象 ───────────────────────────────────────────────────────────────────


@dataclass(frozen=True, slots=True)
class ApplyResult:
    """`apply_payment()` 的结果。`duplicate=True` 表示"幂等锁挡住了"，不是错误。"""

    duplicate: bool
    order: PaymentOrder
    subscription: Subscription | None = None


@dataclass(frozen=True, slots=True)
class OrderCreation:
    """下单结果。`reused=True` 表示返回的是 5 分钟内那张旧单（AC-304）。"""

    order: PaymentOrder
    response: PaymentResponse | None
    reused: bool = False

# ── 小工具 ───────────────────────────────────────────────────────────────────


def _new_id(prefix: str) -> str:
    """内部 id：`prefix_` + 24 hex（≤ 32，与 `String(32)` 一致）。"""
    return f"{prefix}_{uuid.uuid4().hex[:24]}"


def _out_trade_no(now: datetime) -> str:
    """订单号：`AT` + UTC `%Y%m%d%H%M%S` + 6 位随机 hex → 22 字符（§28.2.5）。

    22 < 网关上限 32，也 < 本表的 `String(48)`。唯一性由 `ux_payment_out_trade_no` 保证。
    """
    return f"AT{now.strftime('%Y%m%d%H%M%S')}{secrets.token_hex(3).upper()}"


def _stripe(user_id: str):  # noqa: ANN201 - returns the shared RLock
    """复用 `quota_service._stripe` 的**同一组**条带锁（P1-12）。

    共用而不是另建一组，是因为"发额度"与"额度预留"改的是同一批 ledger 行；
    两把独立的锁等于没有锁。
    """
    from .quota_service import _stripe as quota_stripe

    return quota_stripe(user_id)


def _period_days(plan: Plan | billing_plans.BuiltinPlan) -> int:
    days = int(getattr(plan, "period_days", 0) or DEFAULT_PERIOD_DAYS)
    return max(1, days)


def _period_end_from(start: datetime, days: int) -> datetime:
    """周期边界：`QUOTA_TZ` 下的第 N 天 `23:59:59`（§28.2.6）。

    对齐额度日与订阅日的翻页时刻，避免用户在 00:00 看到"套餐已过期但额度还没重置"。
    实现用 `22:59:59` 不对：必须走本地时区换算，所以借助 `clock.local_zone`。
    """
    tz = clock.local_zone(get_settings().quota_tz)
    local_start = start.astimezone(tz)
    local_end = (local_start + timedelta(days=days)).replace(hour=23, minute=59, second=59, microsecond=0)
    return local_end


def _plan_snapshot_name(plan: Plan) -> str:
    return plan.name

# ── 下单 ─────────────────────────────────────────────────────────────────────


def _assert_billing_ready(db: Session) -> None:
    """下单前的两道闸：总开关 + 真实通道配置完整。

    Raises:
        BillingDisabled: `billing.orders_enabled` 为假。
        BillingGatewayIncomplete: provider=zpay 但缺配置（不产生订单行）。
    """
    if not settings_service.billing_orders_enabled(db):
        raise BillingDisabled()
    if payment_provider.current_provider_name(db) == "zpay":
        missing = payment_provider.gateway_missing(db)
        if missing:
            raise BillingGatewayIncomplete(missing=missing)


def _resolve_plan_for_kind(db: Session, plan_id: str, kind: str) -> Plan:
    """套餐校验（§28.3.1 规则 2 / P1-9 / D-28-21）。

    `free` 不可购买；`credit` 还要求 `price_cents > 0` 且至少有一个赠送额度 ——
    否则"充值 0 元买 0 次"会变成一条无意义的订单行。

    ★D-28-21（G-1b 资损口）：**订单 `kind` 必须与套餐 `kind` 一致**。没有这条校验时，
    `kind='subscribe'` 可以拿 0.1 元的额度包下出一张订阅单，`_upsert_subscription()`
    会照常建出一条 30 天订阅 —— 花一分钱买到整档套餐。它排在最后一条的原因是
    **只有**它拦得住 `pro`（`grant_report=50>0`，前面几条校验全部通过，AC-338）。

    `kind='renew'` 与 `kind='subscribe'` 同属订阅类，`expected` 都是 `'plan'`：
    续费只能续订阅，不能拿额度包续出一个周期。

    Args:
        db: 请求级会话。
        plan_id: 套餐 id。
        kind: `subscribe` / `renew` / `credit`。

    Returns:
        可购买的套餐行。

    Raises:
        PlanNotFound: 不存在或已下架。
        PlanNotPurchasable: `free`、无内容，或 `kind` 与套餐类型不匹配。
    """
    plan = billing_plans.get_active(db, plan_id)
    if plan is None:
        raise PlanNotFound(plan_id=plan_id)
    if plan.id == billing_plans.FREE_PLAN_ID or int(plan.price_cents) <= 0:
        raise PlanNotPurchasable(plan_id=plan_id)
    if kind == "credit" and int(plan.period_grant_report) <= 0 and int(plan.period_grant_deep_ask) <= 0:
        raise PlanNotPurchasable(plan_id=plan_id)
    # `getattr` 而不是 `plan.kind`：`BuiltinPlan`（兜底常量）没有该字段，直接点属性
    # 会在"套餐被删、走兜底"的路径上 AttributeError —— 那正是最不该崩的路径。
    # 另一层用意（P0-2）：本行在迁移 0014 之前也必须能跑，所以列不存在时按 'plan' 兜底。
    expected = "credit" if kind == "credit" else "plan"
    if getattr(plan, "kind", "plan") != expected:
        raise PlanNotPurchasable(plan_id=plan_id)
    return plan


def _mark_pending(db: Session, order: PaymentOrder) -> None:
    """把订单置 `pending`（D-28-22 的唯一写入点）。

    清扫第 3 步（漏单补偿）只查 `pending`，而 v2 全仓没有任何代码写 `pending`，
    那一步是死代码 —— 于是"付了钱没到账"这个第一大客诉的自愈路径从未运行过（G-2）。

    三个判断一个都不能省：

    * **只在拿到真实支付参数之后**（`response is not None`）：网关没回参数等于用户没拿到
      二维码，那张单没有"离站去付款"的语义，保持 `created` 才能被第 1 步按 TTL 正常过期。
    * **只对 `zpay` 快照**：mock 的支付动作是同页面点按钮、同步完成，"离站"从未发生；
      写 `pending` 只会让第 3 步对 mock 单做无意义查询。
    * **用 `order.provider`（快照）而不是 `current_provider_name()`**：状态描述的是
      "这张单当时发生了什么"，用当前通道判断会让历史单在新设置下改变含义。

    **为什么不加 `pending` 事件**：`PAYMENT_EVENT_KINDS` 是带 `CheckConstraint` 的封闭
    词表，加一个值要同时改 3 处并写一条迁移；而"用户去付款了"这一事实零账务价值 ——
    `created` 事件已经记录了这张单的产生。**状态的语义不靠事件表达。**

    Args:
        db: 请求级会话（本函数只 `flush`，提交由调用方决定）。
        order: 已拿到支付参数的订单。
    """
    if order.provider != "zpay" or order.status != "created":
        return
    order.status = "pending"
    db.flush()


def _find_reusable(db: Session, user_id: str, plan_id: str, kind: str, now: datetime) -> PaymentOrder | None:
    """5 分钟内同套餐同类型的未付订单（AC-304：双击不产生一堆垃圾单）。"""
    horizon = iso(now - timedelta(minutes=REUSE_WINDOW_MINUTES))
    statement = (
        select(PaymentOrder)
        .where(
            PaymentOrder.user_id == user_id,
            PaymentOrder.plan_id == plan_id,
            PaymentOrder.kind == kind,
            PaymentOrder.status.in_(("created", "pending")),
            PaymentOrder.created_at >= horizon,
        )
        .order_by(PaymentOrder.created_at.desc())
        .limit(1)
    )
    return db.execute(statement).scalars().first()


def create_order(
    db: Session,
    *,
    user_id: str,
    plan_id: str,
    kind: str,
    pay_type: str | None = None,
    client_ip: str = "",
    device: str = "pc",
    now: datetime | None = None,
) -> OrderCreation:
    """创建（或复用）一张订单，并按当前通道取支付参数。

    **请求体里没有任何价格字段**：金额只从套餐行取（AC-302 的结构性保证 ——
    这个函数的签名里干脆不存在金额参数）。

    Args:
        db: 请求级会话。
        user_id: 下单用户。
        plan_id: 套餐 id。
        kind: `subscribe` / `renew` / `credit`。
        pay_type: `alipay` / `wxpay`；`mock` 通道忽略它。
        client_ip: 真实客户端 IP（`mapi.php` 的必填字段）。
        device: `pc` / `mobile`。
        now: 当前时刻。

    Returns:
        `OrderCreation`（含是否复用）。

    Raises:
        BillingDisabled: 下单总开关关闭。
        BillingGatewayIncomplete: 真实通道缺配置。
        PlanNotFound / PlanNotPurchasable: 套餐不可买。
        NothingToRenew: `kind='renew'` 但无生效订阅。
        PaymentGatewayError: 网关下单失败。
    """
    moment = now or clock.now()
    _assert_billing_ready(db)
    plan = _resolve_plan_for_kind(db, plan_id, kind)
    if kind == "renew" and billing_entitlements.active_subscription(db, user_id, moment) is None:
        raise NothingToRenew()

    reusable = _find_reusable(db, user_id, plan_id, kind, moment)
    if reusable is not None:
        # ★审阅 I-28-4：复用时也必须重新取一次支付参数。
        # 回 None 会让“双击下单”走到收银台后看不到二维码/链接（前端只能拿到一张什么都没有的订单）。
        # 重取是幂等的：真实通道下同一 `out_trade_no` 向网关重新要一次付款码不会多出一笔账。
        response = _provider_response(db, reusable, plan, device=device)
        # ★P1-4（v4）：**复用分支也必须置 `pending`**。双击、刷新重下、换设备重新打开
        # 那一单走的都是这条路径：支付参数拿到了、用户也真去付款了，订单却还是 `created`
        # ⇒ 清扫第 3 步永远扫不到它，G-2 在"最常见的路径"上依然没修好。
        if response is not None:
            _mark_pending(db, reusable)
            db.commit()
        return OrderCreation(order=reusable, response=response, reused=True)

    provider_name = payment_provider.current_provider_name(db)
    resolved_pay_type = "mock" if provider_name == "mock" else (pay_type or "alipay")
    order = PaymentOrder(
        id=_new_id("po"),
        out_trade_no=_out_trade_no(moment),
        user_id=user_id,
        plan_id=plan.id,
        kind=kind,
        plan_snapshot_json=billing_plans.dumps_snapshot(plan),
        amount_cents=int(plan.price_cents),
        status="created",
        provider=provider_name,
        pay_type=resolved_pay_type,
        client_ip=(client_ip or "")[:48] or None,
        created_at=iso(moment),
        expires_at=iso(moment + timedelta(minutes=ORDER_TTL_MINUTES)),
    )
    db.add(order)
    db.flush()
    _record_event(db, order, event="created", sign_ok=0, note=provider_name, amount_cents=order.amount_cents, at=moment)
    db.commit()

    response = _provider_response(db, order, plan, device=device)
    if response is not None:
        # D-28-22：新建路径的 `pending` 写入点（见 `_mark_pending` 的说明）。
        _mark_pending(db, order)
        db.commit()
    return OrderCreation(order=order, response=response, reused=False)

def _provider_response(
    db: Session, order: PaymentOrder, plan: Plan, *, device: str
) -> PaymentResponse | None:
    """按订单的**通道快照**取支付参数（历史 mock 单切真支付后仍走 mock）。

    `ProviderError` 转成 `502 payment_gateway_error`：订单行已提交，
    用户可以稍后用 `sync` 或重新下单，不会丢账。
    """
    provider = payment_provider.build_provider(db)
    intent = PaymentIntent(
        out_trade_no=order.out_trade_no,
        name=_plan_snapshot_name(plan),
        money=None,
        amount_cents=int(order.amount_cents),
        pay_type=order.pay_type,
        client_ip=order.client_ip or "",
        notify_url="",
        return_url="",
        device=device,
    )
    try:
        if order.provider == "zpay" and isinstance(provider, payment_provider.ZpayProvider):
            return provider.page_form(intent) if device == "mobile" else provider.create(intent)
        return provider.create(intent)
    except ProviderError as exc:
        logger.warning("下单取支付参数失败 out_trade_no=%s detail=%s", order.out_trade_no, exc.detail)
        raise PaymentGatewayError(detail=exc.detail) from exc

# ── 事件留痕 ──────────────────────────────────────────────────────────────────


def _record_event(
    db: Session,
    order: PaymentOrder,
    *,
    event: str,
    sign_ok: int,
    note: str | None,
    amount_cents: int | None = None,
    provider_status: str | None = None,
    provider_trade_no: str | None = None,
    at: datetime | None = None,
) -> None:
    """写一行 `payment_events`（只 append，不 commit —— 调用方决定事务边界）。

    `event` 必须来自封闭词表；写错值会在 `CheckConstraint` 上炸掉，这是有意的护栏。
    """
    if event not in PAYMENT_EVENT_KINDS:  # pragma: no cover - 开发期拼写错误
        raise ValueError(f"unknown payment event: {event!r}")
    db.add(
        PaymentEvent(
            order_id=order.id,
            out_trade_no=order.out_trade_no,
            event=event,
            sign_ok=int(sign_ok),
            provider_status=(provider_status or None),
            amount_cents=amount_cents,
            provider_trade_no=provider_trade_no,
            note=(note or "")[:120] or None,
            created_at=iso(at or clock.now()),
        )
    )
    db.flush()


def record_notified(
    db: Session,
    order: PaymentOrder | None,
    *,
    out_trade_no: str,
    sign_ok: bool,
    provider_status: str | None = None,
    amount_cents: int | None = None,
    provider_trade_no: str | None = None,
    note: str | None,
    at: datetime | None = None,
) -> None:
    """落一条 `notified` 留痕**并立即提交**（P1-7 第 1 条）。

    必须独立于应用事务：校验失败（验签错、金额不符）时也要留痕；若与应用同事务，
    成功的那些会被顺带提交（无害），但**重复回调**那一支会把它回滚掉（有害）。

    订单找不到时 `order` 为 `None`，此时仍记一行（`order_id` 用空串）——
    "有人拿着一个不存在的单号来打我们"本身就是需要留痕的事件。
    """
    moment = at or clock.now()
    db.add(
        PaymentEvent(
            order_id=order.id if order is not None else "",
            out_trade_no=(out_trade_no or "")[:48],
            event="notified",
            sign_ok=1 if sign_ok else 0,
            provider_status=(provider_status or "")[:20] or None,
            amount_cents=amount_cents,
            provider_trade_no=(provider_trade_no or "")[:64] or None,
            note=(note or "")[:120] or None,
            created_at=iso(moment),
        )
    )
    db.commit()

# ── 幂等应用 ──────────────────────────────────────────────────────────────────


def _insert_ignore(db: Session):  # noqa: ANN202 - the dialect's `insert` constructor
    """与 `quota_service._insert_ignore` 同构（差异只在目标表）。"""
    if db.get_bind().dialect.name == "postgresql":
        from sqlalchemy.dialects.postgresql import insert as pg_insert

        return pg_insert
    from sqlalchemy.dialects.sqlite import insert as sqlite_insert

    return sqlite_insert


def apply_payment(
    db: Session,
    order: PaymentOrder,
    *,
    provider_trade_no: str | None,
    paid_cents: int,
    at: datetime | None = None,
    source: str = "notify",
) -> ApplyResult:
    """**唯一**写权益的地方（§28.2.5）。"恰好一次"由数据库唯一索引保证。

    调用方已校验签名与金额，本函数只负责三件事：抢幂等锁、改订单、发权益。

    Args:
        db: 请求级会话。
        order: 目标订单（调用方已确认它属于本次支付）。
        provider_trade_no: 网关订单号。
        paid_cents: 实收金额（分）。
        at: 支付时刻。
        source: 触发来源（`notify` / `sync` / `mock` / `admin` / `sweep`），写进事件 `note`。

    Returns:
        `ApplyResult`；`duplicate=True` 表示幂等锁挡住了（不是错误）。
    """
    moment = at or clock.now()
    with _stripe(order.user_id):
        inserted = db.execute(
            _insert_ignore(db)(PaymentEvent)
            .values(
                order_id=order.id,
                out_trade_no=order.out_trade_no,
                event="applied",
                sign_ok=1,
                provider_status=None,
                amount_cents=int(paid_cents),
                provider_trade_no=(provider_trade_no or None),
                note=source[:120],
                created_at=iso(moment),
            )
            .on_conflict_do_nothing()
        ).rowcount
        if not inserted:
            # ★P1-7：**不 rollback**。调用方在**本事务之前**已用独立事务写过 `notified`；
            # 这里一旦 rollback，会把那条留痕一起抹掉。而且 rollback 会连带丢弃调用方
            # 在同一会话里已 flush 的其他行。`flush()` 让冲突后的会话状态干净即可。
            db.flush()
            db.refresh(order)
            return ApplyResult(duplicate=True, order=order)

        order.status = "paid"
        order.paid_at = iso(moment)
        order.provider_trade_no = (provider_trade_no or order.provider_trade_no or "")[:64] or None
        # ★P1-7 第 3 条：实收必须落库，否则对账时永远看不出"报单金额与实收不一致"那批单。
        order.paid_cents = int(paid_cents)

        subscription: Subscription | None = None
        if order.kind in ("subscribe", "renew"):
            subscription = _upsert_subscription(db, order, moment)
            _grant_period_credits(db, order, moment)
        else:
            _grant_credits(db, order, moment)

        _record_event(
            db,
            order,
            event="verified",
            sign_ok=1,
            note=source,
            amount_cents=int(paid_cents),
            provider_trade_no=provider_trade_no,
            at=moment,
        )
        db.commit()
        return ApplyResult(duplicate=False, order=order, subscription=subscription)


def _upsert_subscription(db: Session, order: PaymentOrder, at: datetime) -> Subscription:
    """按订单建/续/换订阅（§28.2.6 状态机）。

    三条判定顺序**不可调换**（P1-8）：

    1. **同套餐 = 续费**：`period_end += period_days`，`period_start` 不变。
       否则用户连点两次"升级"就会丢掉整个剩余周期（纯资损）。
    2. **换套餐 = supersede 旧行 + 新开一行**，新周期从 `now` 起算。
       事务顺序必须是"先 UPDATE 旧 → flush → 再 INSERT 新"，反过来撞
       `ux_subscription_active`（与 §25 RV-Y10 的 `ux_reports_latest` 交接坑同构）。
    3. **无生效订阅 = 首订**：`period_start=now`、`period_end=now+period_days`。

    Args:
        db: 请求级会话。
        order: 已标记 paid 的订单。
        at: 支付时刻。

    Returns:
        生效的订阅行。
    """
    current = billing_entitlements.active_subscription(db, order.user_id, at)
    plan = billing_plans.resolve_for_entitlement(db, order.plan_id)
    days = _period_days(plan)
    snapshot = order.plan_snapshot_json

    if current is not None and current.plan_id == order.plan_id:
        # 同套餐：续费。从**旧 end** 叠加，不从 now —— 否则用户"丢"掉剩余天数（AC-324）。
        previous_end = parse_iso(current.period_end) or at
        current.period_end = iso(_period_end_from(previous_end, days))
        current.updated_at = iso(at)
        current.order_id = order.id
        db.flush()
        return current

    if current is not None:
        # 换套餐：立即失效、不退款；新周期从头开始（这个不对称是有意的）。
        current.status = "superseded"
        current.updated_at = iso(at)
        db.flush()  # 必须先 flush 再 INSERT，否则撞 ux_subscription_active

    subscription = Subscription(
        id=_new_id("sub"),
        user_id=order.user_id,
        plan_id=order.plan_id,
        plan_snapshot_json=snapshot,
        status="active",
        source="purchase",
        period_start=iso(at),
        period_end=iso(_period_end_from(at, days)),
        order_id=order.id,
        note=None,
        created_at=iso(at),
        updated_at=iso(at),
    )
    db.add(subscription)
    db.flush()
    return subscription


def _grant_period_credits(db: Session, order: PaymentOrder, at: datetime) -> int:
    """周期赠送 → `source='daily'` 的正 delta 行（P1-14，AC-307b）。

    幂等键是**订单 id**（`order.id`），**不是订阅 id**（评审 I-28-3）。同套餐续费会
    **复用同一行订阅**（续费分支只推 `period_end`），用订阅 id 当 `ref_id` 时
    `ux_quota_purchase_reason` 会把**第二个周期**的赠送当成重复而挡掉。
    """
    plan = billing_plans.loads_snapshot(order.plan_snapshot_json)
    return billing_grants.grant_period_credits(
        db,
        user_id=order.user_id,
        idempotency_ref=order.id,
        report_credits=int(plan.get("periodGrantReport") or 0),
        deep_ask_credits=int(plan.get("periodGrantDeepAsk") or 0),
        now=at,
        note=f"套餐周期赠送 {plan.get('name') or order.plan_id}",
    )


def _grant_credits(db: Session, order: PaymentOrder, at: datetime) -> int:
    """充值 → `source='bonus'` 的两行（§28.4.1-E，AC-307c）。

    `ref_id` 用**订单 id**：一张充值订单只发一次，且退款时能按 `ref_id` 精确找回。
    """
    plan = billing_plans.loads_snapshot(order.plan_snapshot_json)
    return billing_grants.grant_credits(
        db,
        user_id=order.user_id,
        order_id=order.id,
        report_credits=int(plan.get("periodGrantReport") or 0),
        deep_ask_credits=int(plan.get("periodGrantDeepAsk") or 0),
        now=at,
        note=f"充值额度包 {plan.get('name') or order.plan_id}",
    )

# ── 订单读取 ──────────────────────────────────────────────────────────────────


def get_order(db: Session, order_id: str, *, user_id: str | None = None) -> PaymentOrder:
    """按 id 取订单；给了 `user_id` 就同时校验归属。

    不属于本人一律 `404 order_not_found`（不泄露订单存在性，AC-310）。

    Raises:
        OrderNotFound: 不存在或不属于该用户。
    """
    order = db.get(PaymentOrder, order_id)
    if order is None:
        raise OrderNotFound()
    if user_id is not None and order.user_id != user_id:
        raise OrderNotFound()
    return order


def get_order_by_out_trade_no(db: Session, out_trade_no: str) -> PaymentOrder | None:
    """按我方订单号取（网关回调只认这个）。"""
    statement = select(PaymentOrder).where(PaymentOrder.out_trade_no == out_trade_no)
    return db.execute(statement).scalars().first()


def is_applied(db: Session, out_trade_no: str) -> bool:
    """该订单是否已有 `applied` 事件（`applied` 字段的出参来源）。"""
    statement = (
        select(PaymentEvent.id)
        .where(PaymentEvent.out_trade_no == out_trade_no, PaymentEvent.event == "applied")
        .limit(1)
    )
    return db.execute(statement).scalar_one_or_none() is not None


def list_orders(
    db: Session, *, user_id: str, limit: int = 20, before: str | None = None
) -> tuple[list[PaymentOrder], str | None]:
    """用户订单历史，`(created_at, id)` 倒序 keyset 分页。"""
    limit = max(1, min(int(limit), 100))
    statement = select(PaymentOrder).where(PaymentOrder.user_id == user_id)
    if before:
        cursor_at, _, cursor_id = before.partition("|")
        statement = statement.where(
            (PaymentOrder.created_at < cursor_at)
            | ((PaymentOrder.created_at == cursor_at) & (PaymentOrder.id < cursor_id))
        )
    rows = list(
        db.execute(statement.order_by(PaymentOrder.created_at.desc(), PaymentOrder.id.desc()).limit(limit + 1))
        .scalars()
    )
    next_cursor = f"{rows[limit - 1].created_at}|{rows[limit - 1].id}" if len(rows) > limit else None
    return rows[:limit], next_cursor

