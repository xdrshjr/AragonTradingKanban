"""用户侧计费路由（spec §28.3.1，前缀 `/api/v1/billing`，11 条）。

routers 只做参数、权限、限速、审计编排 —— 与 `routers/` 的既有纪律一致。
所有业务判断在 `services/billing_service.py`。

三条必须在这一层写死的东西：

* `GET /billing/plans` 登记为 `billing.read`（**guest 也持**）：定价页必须游客可看。
* `GET /billing/me` 钉 `Cache-Control: no-store`（P2-7）：它被 `PlanBadge` 与
  `SubscriptionCard` 两处消费，缓存任何一层都会变成"买了套餐但徽标不变"。
* 收银台的「我已完成支付」走 `POST /orders/{id}/sync`，**绝不**用回跳参数改状态（D-28-8）。
"""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, Request, Response
from sqlalchemy.orm import Session

from ..db.session import get_db
from ..errors import Forbidden, Unauthorized
from ..schemas.billing import (
    BalanceOut,
    CancelSubscriptionIn,
    ChangePlanIn,
    CreateOrderIn,
    EntitlementOut,
    OrderCreatedOut,
    OrderListOut,
    OrderOut,
    PlanListOut,
    PlanOut,
    ReceiptOut,
)
from ..security import deps
from ..security.principal import Principal
from ..services import billing_entitlements, billing_plans, billing_service, payment_provider, settings_service

router = APIRouter(prefix="/billing", tags=["billing"])

PrincipalDep = Annotated[Principal, Depends(deps.get_principal)]
DbDep = Annotated[Session, Depends(get_db)]


def _require_user(principal: Principal) -> str:
    """取当前用户的 `user_id`；guest 401，service/system 403。

    为什么不用 `require_user_session`：那个依赖会额外校验会话 Cookie 的存在与新鲜度，
    而这些端点已经由 `policy.py` 的 `billing.subscribe` 守护。这里只需要"是谁"。

    Raises:
        Unauthorized: 未登录（guest）。
        Forbidden: `service` / `system` 主体（令牌不能拿来买东西）。
    """
    if principal.kind == "guest" or not principal.user_id:
        raise Unauthorized("请先登录")
    if principal.kind != "user":
        raise Forbidden("当前身份不可进行计费操作")
    return principal.user_id


#: 移动端 UA 的粗判（`mapi.php` 的 `device` 字段与 `submit.php` 兜底路径都用它）。
#: 不做 UA 库：判错的代价只是"手机上看到一个二维码"，不是功能不可用。
_MOBILE_UA = ("mobile", "android", "iphone", "ipad", "ipod", "micromessenger")


def _is_mobile(user_agent: str) -> bool:
    """UA 是否像移动端（含微信内置浏览器，§27 说明微信是真实流量）。"""
    lowered = (user_agent or "").lower()
    return any(token in lowered for token in _MOBILE_UA)


def _plan_out(plan: Any) -> PlanOut:
    """`Plan` 行 → 出参。`purchasable` 是**服务端**的判定（`free` 永不可买）。"""
    price = int(plan.price_cents)
    return PlanOut(
        id=plan.id,
        name=plan.name,
        kind=billing_plans.kind_of(plan),
        tier=int(plan.tier),
        priceCents=price,
        periodDays=int(plan.period_days),
        dailyReportLimit=int(plan.daily_report_limit),
        dailyDeepAskLimit=int(plan.daily_deep_ask_limit),
        periodGrantReport=int(plan.period_grant_report),
        periodGrantDeepAsk=int(plan.period_grant_deep_ask),
        # 只把「人读文案」送上 wire。`cap:` 前缀是授权词表，由 `parse_features`
        # 消费，不属于对外展示面（方案 A′ 的落点 2）。
        features=list(
            billing_entitlements.display_features(
                billing_plans.features_of(plan)
            )
        ),
        purchasable=price > 0 and plan.id != billing_plans.FREE_PLAN_ID,
    )


def _entitlement_out(db: Session, user_id: str) -> EntitlementOut:
    """组装 `EntitlementOut`（`/billing/me` 与支付成功响应的唯一构造点）。"""
    entitlement = billing_entitlements.for_user(db, user_id)
    return EntitlementOut(
        planId=entitlement.plan_id,
        planName=entitlement.plan_name,
        tier=entitlement.tier,
        source=entitlement.source,
        status=entitlement.status,
        subscriptionId=entitlement.subscription_id,
        periodStart=entitlement.period_start,
        periodEnd=entitlement.period_end,
        daysLeft=entitlement.days_left,
        dailyReportLimit=entitlement.daily_report_limit,
        dailyDeepAskLimit=entitlement.daily_deep_ask_limit,
        # 展示出口 2：登录用户的 `/billing/me` 同样不得上抛机读记号
        # （方案 A′ 的落点 3）。
        features=list(
            billing_entitlements.display_features(entitlement.features)
        ),
        expiryWarnDays=billing_entitlements.EXPIRY_WARN_DAYS,
        ordersEnabled=settings_service.billing_orders_enabled(db),
        provider=payment_provider.current_provider_name(db),
    )


def _order_out(db: Session, order: Any) -> OrderOut:
    """`PaymentOrder` 行 → 出参。`applied` 查事件表（对账与调试都要这一列）。"""
    snapshot = billing_plans.loads_snapshot(order.plan_snapshot_json)
    return OrderOut(
        id=order.id,
        outTradeNo=order.out_trade_no,
        planId=order.plan_id,
        planName=str(snapshot.get("name") or order.plan_id),
        kind=order.kind,
        amountCents=int(order.amount_cents),
        paidCents=order.paid_cents,
        status=order.status,
        provider=order.provider,
        payType=order.pay_type,
        createdAt=order.created_at,
        paidAt=order.paid_at,
        expiresAt=order.expires_at,
        applied=billing_service.is_applied(db, order.out_trade_no),
    )


def _created_out(creation: billing_service.OrderCreation, order: Any) -> OrderCreatedOut:
    """下单响应：三种支付呈现方式一次性给全（§28.2.8 收银台三态）。"""
    response = creation.response
    return OrderCreatedOut(
        orderId=order.id,
        outTradeNo=order.out_trade_no,
        amountCents=int(order.amount_cents),
        payType=order.pay_type,
        mode=order.provider,
        reused=creation.reused,
        payUrl=response.pay_url if response is not None else None,
        img=response.img if response is not None else None,
        qrCode=response.qr_code if response is not None else None,
        submitUrl=response.submit_url if response is not None else None,
        # 空 dict 与 `None` 在语义上必须一致："没有页面跳转模式"（AC-305）。
        # 让出参出现 `{}` 会诱导前端写 `if (submitFields)` —— 空对象是真值，
        # 于是 mock 模式下前端会尝试提交一个没有任何字段的表单。
        submitFields=(response.submit_fields or None) if response is not None else None,
    )


# ── 套餐目录（guest 可读）─────────────────────────────────────────────────────


@router.get("/plans", response_model=PlanListOut)
def list_plans(db: DbDep, kind: str = Query(default="plan")) -> PlanListOut:
    """在架商品，按 `sort_order` → `tier` 排序。游客可看（`billing.read`）。

    `?kind=` 默认 `plan`：既有 4 个调用点不传参数就是原来的行为（向后兼容）。
    `?kind=credit` 是充值页的目录；`?kind=all` 一次取全两类（后台/调试用）。
    """
    selected = None if kind == "all" else kind
    return PlanListOut(
        items=[_plan_out(plan) for plan in billing_plans.list_active(db, kind=selected)]
    )


# ── 我的权益 ─────────────────────────────────────────────────────────────────


@router.get("/me", response_model=EntitlementOut)
def get_my_entitlement(principal: PrincipalDep, response: Response, db: DbDep) -> EntitlementOut:
    """当前套餐与剩余天数。

    钉 `no-store`：这个值随"管理员改了订阅"或"刚付完款"立即变化，被缓存住就会
    变成"买了套餐但徽标不变"（P2-7）。
    """
    user_id = _require_user(principal)
    response.headers["Cache-Control"] = "no-store"
    return _entitlement_out(db, user_id)


# ── 订单 ─────────────────────────────────────────────────────────────────────


@router.get("/orders", response_model=OrderListOut)
def list_my_orders(
    principal: PrincipalDep,
    db: DbDep,
    limit: int = Query(default=20, ge=1, le=100),
    before: str | None = Query(default=None),
) -> OrderListOut:
    """订单历史，`(createdAt, id)` 倒序 keyset 分页。"""
    user_id = _require_user(principal)
    rows, next_cursor = billing_service.list_orders(db, user_id=user_id, limit=limit, before=before)
    return OrderListOut(items=[_order_out(db, row) for row in rows], nextCursor=next_cursor)


@router.post("/orders", response_model=OrderCreatedOut, status_code=201)
def create_order(
    payload: CreateOrderIn, request: Request, principal: PrincipalDep, db: DbDep
) -> OrderCreatedOut:
    """下单。**请求体里没有价格字段**，金额只从套餐行取（AC-302）。

    `clientip` 是 `mapi.php` 的**必填**字段（P0-1 ★v2）：v1 缺它，真支付必被网关拒。
    这里取 `deps.client_ip()` 的**原始地址**（不取 `/24` 截断值）—— 网关要的是付款人的
    真实出口 IP，不是我们为隐私截断后的网段。
    """
    user_id = _require_user(principal)
    raw_ip, _stored = deps.client_ip(request)
    device = "mobile" if _is_mobile(request.headers.get("user-agent", "")) else "pc"
    creation = billing_service.create_order(
        db,
        user_id=user_id,
        plan_id=payload.planId,
        kind=payload.kind,
        pay_type=payload.payType,
        client_ip=raw_ip,
        device=device,
    )
    return _created_out(creation, creation.order)


@router.get("/orders/{order_id}", response_model=OrderOut)
def get_order(order_id: str, principal: PrincipalDep, db: DbDep) -> OrderOut:
    """单张订单。不属于本人一律 404（AC-310：不泄露订单存在性）。"""
    user_id = _require_user(principal)
    order = billing_service.get_order(db, order_id, user_id=user_id)
    return _order_out(db, order)


@router.post("/orders/{order_id}/mock-pay", response_model=EntitlementOut)
def mock_pay(order_id: str, principal: PrincipalDep, db: DbDep) -> EntitlementOut:
    """模拟支付（出厂默认通道）。

    **P0 护栏**（AC-309 / D-28-3）：当前通道不是 `mock` 时一律 `403 mock_pay_forbidden`，
    订单不变、权益不变。守门逻辑在 `billing_service.assert_mock_payable`，它**重读**
    `billing.provider` 而不信订单上的快照。
    """
    user_id = _require_user(principal)
    order = billing_service.get_order(db, order_id, user_id=user_id)
    billing_service.mock_pay(db, order)
    return _entitlement_out(db, user_id)


@router.post("/orders/{order_id}/sync", response_model=OrderOut)
def sync_order(order_id: str, principal: PrincipalDep, db: DbDep) -> OrderOut:
    """「我已完成支付」：主动向网关查单（F 节）。

    命中后走**同一个** `apply_payment`，与 notify 共享幂等锁（P1-12 / AC-311b）。
    网关说未付时订单不变，只在 `payment_events` 留痕。
    """
    user_id = _require_user(principal)
    order = billing_service.get_order(db, order_id, user_id=user_id)
    billing_service.sync_order(db, order)
    db.refresh(order)
    return _order_out(db, order)


@router.post("/orders/{order_id}/cancel", status_code=204)
def cancel_order(order_id: str, principal: PrincipalDep, db: DbDep) -> Response:
    """取消自己的未付订单。"""
    user_id = _require_user(principal)
    order = billing_service.get_order(db, order_id, user_id=user_id)
    billing_service.cancel_order(db, order)
    return Response(status_code=204)


@router.get("/balance", response_model=BalanceOut)
def get_balance(principal: PrincipalDep, response: Response, db: DbDep) -> BalanceOut:
    """当前 bonus 余额与按原因拆分的明细（余额卡片的唯一数据源）。

    钉 `no-store`：充值成功后这个值立即变化，被缓存住就会出现
    "付了钱但余额还是 0"。
    """
    user_id = _require_user(principal)
    response.headers["Cache-Control"] = "no-store"
    return BalanceOut(**billing_service.balance(db, user_id))


@router.get("/orders/{order_id}/pay-params", response_model=OrderCreatedOut)
def get_pay_params(
    order_id: str, request: Request, principal: PrincipalDep, db: DbDep
) -> OrderCreatedOut:
    """回源支付参数（收银台自愈，D-28-25）。

    只读幂等：不建单、不改状态、不写事件。`sessionStorage` 丢失（新标签页 /
    隐私模式）时，收银台靠这一条把二维码找回来 —— 否则真实支付下用户只看到
    「我已完成支付」，根本无从付款。

    不属于本人 → 404（不泄露存在性）；已 paid/expired/closed/refunded →
    422 `order_not_payable`。
    """
    user_id = _require_user(principal)
    order = billing_service.get_order(db, order_id, user_id=user_id)
    device = "mobile" if _is_mobile(request.headers.get("user-agent", "")) else "pc"
    response = billing_service.buy_pay_params(db, order, device=device)
    # `reused=True`：这不是"新建了一张单"，而是"把同一张单的支付参数又给了一次"。
    # 前端据此不会把 `reused` 提示成"已复用最近一张未支付订单"。
    return _created_out(
        billing_service.OrderCreation(order=order, response=response, reused=True), order
    )


@router.get("/orders/{order_id}/receipt", response_model=ReceiptOut)
def get_receipt(order_id: str, principal: PrincipalDep, db: DbDep) -> ReceiptOut:
    """订单对应的订阅凭证。没付过款或订单不是订阅类 → `404 order_not_found`。"""
    user_id = _require_user(principal)
    order = billing_service.get_order(db, order_id, user_id=user_id)
    if order.status != "paid" or order.kind == "credit":
        raise billing_service.OrderNotFound()
    # ★必须先按**订单**找订阅（评审 I-28-7）：反过来（先取当前生效订阅）会让用户
    # 翻到历史订单时看到**另一张**订阅的凭证 —— 订阅号、周期、金额全是别人的周期，
    # 这种凭证交给客服核对就是一次误判。历史行（superseded/cancelled）也要能出凭证。
    subscription = _subscription_of_order(db, order)
    if subscription is None:
        raise billing_service.SubscriptionNotFound()
    return ReceiptOut(**billing_service.receipt(db, subscription))


def _subscription_of_order(db: Session, order: Any) -> Any:
    """按订单找订阅行（已 superseded/cancelled 的历史凭证也要能看）。"""
    from sqlalchemy import select

    from ..models import Subscription

    statement = select(Subscription).where(Subscription.order_id == order.id).limit(1)
    return db.execute(statement).scalars().first()


# ── 订阅 ─────────────────────────────────────────────────────────────────────


@router.post("/subscription/cancel", response_model=EntitlementOut)
def cancel_subscription(
    principal: PrincipalDep, db: DbDep, payload: CancelSubscriptionIn | None = None
) -> EntitlementOut:
    """自助取消：立即失去权益，**不退款**（AC-326：响应里用 `status` 表达，不做退款字段）。"""
    user_id = _require_user(principal)
    billing_service.cancel_subscription(db, user_id=user_id, reason=(payload.reason if payload else None))
    return _entitlement_out(db, user_id)


@router.post("/subscription/change", response_model=OrderCreatedOut, status_code=201)
def change_subscription(payload: ChangePlanIn, principal: PrincipalDep, db: DbDep) -> OrderCreatedOut:
    """换套餐：等价于下"换套餐订单"并走收银台。

    同套餐时服务端会把它当成**续费单**（`kind='renew'`）—— 见
    `billing_service.create_order` 与 §28.2.6 的 P1-8 ①：同套餐 supersede 会让用户
    丢掉整个剩余周期，那是纯粹的资损。
    """
    user_id = _require_user(principal)
    current = billing_entitlements.for_user(db, user_id)
    kind = "renew" if current.plan_id == payload.planId and current.status == "active" else "subscribe"
    creation = billing_service.create_order(db, user_id=user_id, plan_id=payload.planId, kind=kind)
    return _created_out(creation, creation.order)
