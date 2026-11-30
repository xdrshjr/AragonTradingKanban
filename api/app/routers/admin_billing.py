"""后台计费路由（spec §28.3.3，前缀 `/api/v1/admin/billing`，14 条）。

两类权限面**必须分清**（D-28-10 / P1-4）：

* `admin.billing.manage` —— 概览、套餐、订阅、订单。`admin` 持有。
* **`billing.gateway.manage`** —— 仅网关设置两条。**只授予 `root`**，因为需求原文是
  "留给根管理员在设置页面中配置"，而 `admin` 也握着 `admin.settings.manage`；
  若网关设置复用后者，需求当场失效。

审计只记**管理员动作**（附录 C 的 10 条）。用户侧支付不写 `audit_log`：它高频，
且 `payment_events` 已经是可追溯账本。这条分工写在这里，是因为它是全模块唯一
"看起来漏了"的地方。
"""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db.base import iso
from ..db.session import get_db
from ..models import PaymentOrder, Subscription
from ..schemas.billing_admin import (
    AdminBillingSettingsOut,
    AdminBillingSettingsPatch,
    AdminOrderListOut,
    AdminOrderRow,
    AdminPlanIn,
    AdminPlanListOut,
    AdminPlanPatch,
    AdminPlanRow,
    AdminRefundIn,
    AdminSubscriptionIn,
    AdminSubscriptionListOut,
    AdminSubscriptionPatch,
    AdminSubscriptionRow,
    BillingOverviewOut,
)
from ..security import deps
from ..security.principal import Principal
from ..services import (
    audit_service,
    billing_plans,
    billing_service,
    payment_provider,
    settings_service,
)
from ..services.audit_service import AuditTarget

router = APIRouter(prefix="/admin/billing", tags=["admin"])

PrincipalDep = Annotated[Principal, Depends(deps.get_principal)]
DbDep = Annotated[Session, Depends(get_db)]


def _audit(
    db: Session,
    principal: Principal,
    action: str,
    target: AuditTarget,
    detail: dict[str, Any] | None = None,
) -> None:
    """记一条审计（**不加** `db.commit()`：与它描述的动作同事务，既有纪律）。"""
    audit_service.record(db, principal, action, target, detail)


# ── 概览 ─────────────────────────────────────────────────────────────────────


@router.get("/overview", response_model=BillingOverviewOut)
def overview(db: DbDep) -> dict[str, object]:
    """今日/本月收入、生效订阅、转化率、14 天收入序列、待处理计数。"""
    return billing_service.admin_stats(db)


# ── 套餐 ─────────────────────────────────────────────────────────────────────


def _plan_row(plan: Any) -> AdminPlanRow:
    return AdminPlanRow(
        id=plan.id,
        name=plan.name,
        kind=billing_plans.kind_of(plan),
        tier=int(plan.tier),
        priceCents=int(plan.price_cents),
        periodDays=int(plan.period_days),
        dailyReportLimit=int(plan.daily_report_limit),
        dailyDeepAskLimit=int(plan.daily_deep_ask_limit),
        periodGrantReport=int(plan.period_grant_report),
        periodGrantDeepAsk=int(plan.period_grant_deep_ask),
        # ⚠️ **禁止**在这里过滤 `cap:` 前缀（不要改成 display_features()）。
        # 这串 features 会被 `BillingPlansPanel` 灌进可编辑文本框，保存时原样 PATCH
        # 回来，而 `patch_plan()` 用 `dumps_features` **整体覆盖** features_json。
        # 一旦过滤，管理员下次保存任何套餐都会永久抹掉 `cap:export` /
        # `cap:concurrency:2` ⇒ `parse_features` 解析不出 export ⇒ 全站付费用户
        # 导出 403 `feature_not_in_plan`，且无报错、无审计痕迹。
        # 后台的 `cap:` 是合法术语（`copy.billing.ts` 的 `featuresHint` 明说）。
        features=list(billing_plans.features_of(plan)),
        isActive=bool(plan.is_active),
        sortOrder=int(plan.sort_order),
        createdAt=plan.created_at,
        updatedAt=plan.updated_at,
    )


@router.get("/plans", response_model=AdminPlanListOut)
def list_plans(db: DbDep) -> AdminPlanListOut:
    """含下架项（后台要能编辑它们）。"""
    return AdminPlanListOut(items=[_plan_row(plan) for plan in billing_plans.list_all(db)])


@router.post("/plans", status_code=201, response_model=AdminPlanRow)
def create_plan(payload: AdminPlanIn, db: DbDep, principal: PrincipalDep) -> AdminPlanRow:
    """新建套餐。`id` 由服务端按名称 slug 化；冲突 → `409 plan_id_taken`；`free` 是保留字。"""
    plan_id = billing_plans.slugify(payload.name)
    if plan_id == billing_plans.FREE_PLAN_ID or billing_plans.get(db, plan_id) is not None:
        raise billing_service.PlanIdTaken(plan_id=plan_id)
    now = iso()
    from ..models import Plan

    # ★§28.10.3.1 第 1 条：`kind='credit'` 的行 `daily_*_limit` 必须为 0。
    # 额度包不是订阅，它不该有"每日额度"的含义；非 0 会让一张误单得到一条奇怪的订阅。
    is_credit = payload.kind == "credit"
    plan = Plan(
        id=plan_id,
        name=payload.name,
        kind=payload.kind,
        tier=payload.tier,
        price_cents=payload.priceCents,
        period_days=payload.periodDays,
        daily_report_limit=0 if is_credit else payload.dailyReportLimit,
        daily_deep_ask_limit=0 if is_credit else payload.dailyDeepAskLimit,
        period_grant_report=payload.periodGrantReport,
        period_grant_deep_ask=payload.periodGrantDeepAsk,
        features_json=billing_plans.dumps_features(payload.features),
        is_active=1 if payload.isActive else 0,
        sort_order=payload.sortOrder,
        created_at=now,
        updated_at=now,
    )
    db.add(plan)
    _audit(
        db,
        principal,
        "billing.plan.create",
        AuditTarget("plan", plan_id, plan.name),
        {"tier": plan.tier, "kind": plan.kind},
    )
    db.commit()
    return _plan_row(plan)


@router.patch("/plans/{plan_id}", response_model=AdminPlanRow)
def patch_plan(plan_id: str, payload: AdminPlanPatch, db: DbDep, principal: PrincipalDep) -> AdminPlanRow:
    """部分更新。`free` 不可改名 / 改价 / 下架 → `422 free_plan_locked`（AC-299）。"""
    plan = billing_plans.get(db, plan_id)
    if plan is None:
        raise billing_service.PlanNotFound(plan_id=plan_id)
    patch = payload.model_dump(exclude_unset=True)
    if plan.id == billing_plans.FREE_PLAN_ID:
        forbidden = {"priceCents", "name", "isActive"} & set(patch)
        if forbidden:
            raise billing_service.FreePlanLocked(field=sorted(forbidden)[0])
    changes: dict[str, object] = {}
    mapping = {
        "name": "name",
        "tier": "tier",
        "priceCents": "price_cents",
        "periodDays": "period_days",
        "dailyReportLimit": "daily_report_limit",
        "dailyDeepAskLimit": "daily_deep_ask_limit",
        "periodGrantReport": "period_grant_report",
        "periodGrantDeepAsk": "period_grant_deep_ask",
        "sortOrder": "sort_order",
    }
    for wire, column in mapping.items():
        if wire in patch:
            setattr(plan, column, patch[wire])
            changes[wire] = patch[wire]
    if "features" in patch:
        plan.features_json = billing_plans.dumps_features(patch["features"])
        changes["features"] = patch["features"]
    if "isActive" in patch:
        plan.is_active = 1 if patch["isActive"] else 0
        changes["isActive"] = patch["isActive"]
    plan.updated_at = iso()
    _audit(db, principal, "billing.plan.update", AuditTarget("plan", plan.id, plan.name), {"changes": changes})
    db.commit()
    return _plan_row(plan)


@router.delete("/plans/{plan_id}", status_code=204)
def delete_plan(plan_id: str, response: Response, db: DbDep, principal: PrincipalDep) -> Response:
    """删除：**恒软下架**（`is_active=0`），行仍在。

    `free` 不可删（`422 free_plan_locked`）。被订单/订阅引用时同样只下架 ——
    AC-300 要求"行仍在且订阅与凭证的 `plan_snapshot_json` 一字不变"，
    而快照本来就在订单/订阅行上，所以下架天然满足它。
    """
    plan = billing_plans.get(db, plan_id)
    if plan is None:
        raise billing_service.PlanNotFound(plan_id=plan_id)
    if plan.id == billing_plans.FREE_PLAN_ID:
        raise billing_service.FreePlanLocked(field="isActive")
    plan.is_active = 0
    plan.updated_at = iso()
    _audit(db, principal, "billing.plan.delete", AuditTarget("plan", plan.id, plan.name), {"soft": True})
    db.commit()
    response.headers["X-Soft-Deleted"] = "1"
    return Response(status_code=204, headers={"X-Soft-Deleted": "1"})


# ── 订阅 ─────────────────────────────────────────────────────────────────────


def _subscription_row(db: Session, subscription: Subscription) -> AdminSubscriptionRow:
    snapshot = billing_plans.loads_snapshot(subscription.plan_snapshot_json)
    return AdminSubscriptionRow(
        id=subscription.id,
        userId=subscription.user_id,
        username=billing_service.user_display_name(db, subscription.user_id),
        planId=subscription.plan_id,
        planName=str(snapshot.get("name") or subscription.plan_id),
        status=subscription.status,
        source=subscription.source,
        periodStart=subscription.period_start,
        periodEnd=subscription.period_end,
        orderId=subscription.order_id,
        note=subscription.note,
        createdAt=subscription.created_at,
    )


@router.get("/subscriptions", response_model=AdminSubscriptionListOut)
def list_subscriptions(
    db: DbDep,
    status: str | None = Query(default=None),
    planId: str | None = Query(default=None),
    q: str | None = Query(default=None),
    limit: int = Query(default=20, ge=1, le=100),
    before: str | None = Query(default=None),
) -> dict[str, Any]:
    """筛选表：用户 / 套餐 / 状态 / 来源。`(created_at, id)` 倒序 keyset 分页。"""
    statement = select(Subscription)
    if status:
        statement = statement.where(Subscription.status == status)
    if planId:
        statement = statement.where(Subscription.plan_id == planId)
    if before:
        cursor_at, _, cursor_id = before.partition("|")
        statement = statement.where(
            (Subscription.created_at < cursor_at)
            | ((Subscription.created_at == cursor_at) & (Subscription.id < cursor_id))
        )
    rows = list(
        db.execute(statement.order_by(Subscription.created_at.desc(), Subscription.id.desc()).limit(limit + 1))
        .scalars()
    )
    if q:
        needle = q.strip().lower()
        rows = [
            row
            for row in rows
            if needle in row.user_id.lower()
            or needle in billing_service.user_display_name(db, row.user_id).lower()
            or needle in row.plan_id.lower()
        ]
    next_cursor = f"{rows[limit - 1].created_at}|{rows[limit - 1].id}" if len(rows) > limit else None
    return {
        "items": [_subscription_row(db, row) for row in rows[:limit]],
        "nextCursor": next_cursor,
    }


@router.post("/subscriptions", status_code=201, response_model=AdminSubscriptionRow)
def create_subscription(
    payload: AdminSubscriptionIn, db: DbDep, principal: PrincipalDep
) -> AdminSubscriptionRow:
    """管理员开卡（`source='admin_grant'`，无订单）。已有生效订阅 → `409 subscription_conflict`。"""
    subscription = billing_service.admin_create_subscription(
        db,
        user_id=payload.userId,
        plan_id=payload.planId,
        days=payload.days,
        note=payload.note,
    )
    _audit(
        db,
        principal,
        "billing.subscription.create",
        AuditTarget("subscription", subscription.id, payload.userId),
        {"planId": payload.planId, "days": payload.days},
    )
    db.commit()
    return _subscription_row(db, subscription)


@router.patch("/subscriptions/{subscription_id}", response_model=AdminSubscriptionRow)
def patch_subscription(
    subscription_id: str, payload: AdminSubscriptionPatch, db: DbDep, principal: PrincipalDep
) -> AdminSubscriptionRow:
    """改套餐 / 改到期日 / 复活（`status='active'`）。"""
    subscription = db.get(Subscription, subscription_id)
    if subscription is None:
        raise billing_service.SubscriptionNotFound()
    patch = payload.model_dump(exclude_unset=True)
    billing_service.admin_update_subscription(
        db,
        subscription,
        plan_id=patch.get("planId"),
        period_end=patch.get("periodEnd"),
        status=patch.get("status"),
        note=patch.get("note"),
    )
    _audit(
        db,
        principal,
        "billing.subscription.update",
        AuditTarget("subscription", subscription.id, subscription.user_id),
        {"changes": patch},
    )
    db.commit()
    return _subscription_row(db, subscription)


@router.delete("/subscriptions/{subscription_id}", status_code=204)
def delete_subscription(
    subscription_id: str, db: DbDep, principal: PrincipalDep
) -> Response:
    """软取消：保留行供审计（不删）。"""
    subscription = db.get(Subscription, subscription_id)
    if subscription is None:
        raise billing_service.SubscriptionNotFound()
    billing_service.admin_cancel_subscription(db, subscription, reason="admin_cancel")
    _audit(
        db,
        principal,
        "billing.subscription.cancel",
        AuditTarget("subscription", subscription.id, subscription.user_id),
        {},
    )
    db.commit()
    return Response(status_code=204)


# ── 订单 ─────────────────────────────────────────────────────────────────────


def _order_row(db: Session, order: PaymentOrder) -> AdminOrderRow:
    snapshot = billing_plans.loads_snapshot(order.plan_snapshot_json)
    return AdminOrderRow(
        id=order.id,
        outTradeNo=order.out_trade_no,
        userId=order.user_id,
        username=billing_service.user_display_name(db, order.user_id),
        planId=order.plan_id,
        planName=str(snapshot.get("name") or order.plan_id),
        kind=order.kind,
        amountCents=int(order.amount_cents),
        paidCents=order.paid_cents,
        status=order.status,
        provider=order.provider,
        payType=order.pay_type,
        providerTradeNo=order.provider_trade_no,
        createdAt=order.created_at,
        paidAt=order.paid_at,
        applied=billing_service.is_applied(db, order.out_trade_no),
    )


@router.get("/orders", response_model=AdminOrderListOut)
def list_orders(
    db: DbDep,
    status: str | None = Query(default=None),
    q: str | None = Query(default=None),
    limit: int = Query(default=20, ge=1, le=100),
    before: str | None = Query(default=None),
) -> dict[str, Any]:
    """全部订单，`(created_at, id)` 倒序 keyset 分页。"""
    statement = select(PaymentOrder)
    if status:
        statement = statement.where(PaymentOrder.status == status)
    if before:
        cursor_at, _, cursor_id = before.partition("|")
        statement = statement.where(
            (PaymentOrder.created_at < cursor_at)
            | ((PaymentOrder.created_at == cursor_at) & (PaymentOrder.id < cursor_id))
        )
    rows = list(
        db.execute(
            statement.order_by(PaymentOrder.created_at.desc(), PaymentOrder.id.desc()).limit(limit + 1)
        ).scalars()
    )
    if q:
        needle = q.strip().lower()
        rows = [row for row in rows if needle in row.out_trade_no.lower() or needle in row.user_id.lower()]
    next_cursor = f"{rows[limit - 1].created_at}|{rows[limit - 1].id}" if len(rows) > limit else None
    return {"items": [_order_row(db, row) for row in rows[:limit]], "nextCursor": next_cursor}


@router.post("/orders/{order_id}/mark-paid", response_model=AdminOrderRow)
def mark_paid(order_id: str, db: DbDep, principal: PrincipalDep) -> AdminOrderRow:
    """对账兜底：手工标记已付。走同一个 `apply_payment`（P1-12：四条路径统一）。"""
    order = billing_service.get_order(db, order_id)
    billing_service.admin_mark_paid(db, order)
    _audit(
        db,
        principal,
        "billing.order.mark_paid",
        AuditTarget("order", order.id, order.out_trade_no),
        {"amountCents": int(order.amount_cents)},
    )
    db.commit()
    return _order_row(db, order)


@router.post("/orders/{order_id}/refund", response_model=AdminOrderRow)
def refund_order(
    order_id: str, db: DbDep, principal: PrincipalDep, payload: AdminRefundIn | None = None
) -> AdminOrderRow:
    """标记退款 + 撤销权益 + 审计。**不打款**（§28.9-1，钱由运维在商户后台手工退）。"""
    order = billing_service.get_order(db, order_id)
    reason = payload.reason if payload else None
    billing_service.admin_refund(db, order, reason=reason)
    _audit(
        db,
        principal,
        "billing.order.refund",
        AuditTarget("order", order.id, order.out_trade_no),
        {"reason": reason or ""},
    )
    db.commit()
    return _order_row(db, order)


# ── 网关设置（root 专属，`billing.gateway.manage`）─────────────────────────────


def _settings_out(db: Session) -> AdminBillingSettingsOut:
    """网关设置出参。**不含密钥值**（D-28-9 / AC-329）。"""
    payload = settings_service.billing_settings(db)
    return AdminBillingSettingsOut(
        **payload,
        missing=payment_provider.gateway_missing(db),
    )


@router.get("/settings", response_model=AdminBillingSettingsOut)
def get_gateway_settings(db: DbDep) -> AdminBillingSettingsOut:
    """读网关设置。密钥只回 `zpayKeySet` 与 `zpayKeyMasked`。"""
    return _settings_out(db)


@router.patch("/settings", response_model=AdminBillingSettingsOut)
def patch_gateway_settings(
    payload: AdminBillingSettingsPatch, db: DbDep, principal: PrincipalDep
) -> AdminBillingSettingsOut:
    """写网关设置。`zpayKey` 留空 = **保持不变**（不是清空，AC-328d）。

    切到 `zpay` 而 `pid`/`key`/`publicBaseUrl` 任一缺失 → `422 billing_gateway_incomplete`，
    不允许出现"显示已切真、实际下不了单"的半状态（§28.2.9）。
    """
    patch = payload.model_dump(exclude_unset=True, exclude_none=True)
    changes = settings_service.update_billing(db, patch)
    # 保存后立刻校验一致性：这一步放在写入**之后、提交之前**，
    # 所以不合法的组合会整批回滚，库里不会留下半状态。
    if patch.get("billingProvider") == "zpay":
        missing = payment_provider.gateway_missing(db)
        if missing:
            db.rollback()
            raise billing_service.BillingGatewayIncomplete(missing=missing)
    if changes:
        _audit(
            db,
            principal,
            "billing.gateway.update",
            AuditTarget("settings", None, None),
            # changes 里只有 set/unset 与公开值，**绝无**密钥原值（settings_service 保证）。
            {"changes": changes},
        )
    if "billingOrdersEnabled" in patch:
        _audit(
            db,
            principal,
            "billing.orders.toggle",
            AuditTarget("settings", None, None),
            {"enabled": bool(patch["billingOrdersEnabled"])},
        )
    db.commit()
    return _settings_out(db)
