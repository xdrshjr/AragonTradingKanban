"""权益解析：**唯一**真源（spec §28.2.2）。

谁有资格拿到哪一档权益，只在这里回答一次。`quota_service.effective_limit()` 是唯一的
闸门（D-28-5），它只向本模块咨询**一层**：套餐的每日额度。任何"另开一条 if"的实现都会让
某条路径绕过退还、站点上限或管理员覆盖。

依赖方向警告（P1-2，模块头锁死）：**本模块只 import `models/*` 与 `settings_service`，
绝不 import `quota_service`。** 否则
`quota_service.effective_limit → billing_entitlements → quota_service` 会在**首次运行**
时绕回来 —— 那是一个只在真跑起来才炸的隐式循环，静态检查看不出来。它需要的额度资源
常量在 `models/quota.py`（叶子模块），import 它零风险。

两条惰性判定是**真相**，清扫只是卫生：

* 订阅 `status='active'` 但 `period_end <= now` ⇒ 按过期处理（`Entitlement.status='expired'`），
  不依赖 `sweep_once()` 是否已经跑过。否则"额度已经该回落，但用户刷新到的仍是旧值"。

免费版不落库（D-28-4）：没有生效订阅就是 `free`。若给每个用户物化一条 free 订阅，
就会与"一个用户至多一条 active 订阅"的部分唯一索引直接打架，并且每次注册都多写一行
无信息量的数据。
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db.base import iso, parse_iso
from ..logging import get_logger
from ..models import Subscription
from ..models.quota import QUOTA_RESOURCES
from ..security import clock
from ..security.principal import Principal
from . import billing_plans

logger = get_logger("billing.entitlements")

#: 到期前多少天开始提醒（§28.2.8：顶部 amber 提示条）。
EXPIRY_WARN_DAYS = 3


@dataclass(frozen=True, slots=True)
class Entitlement:
    """一个主体的当前权益。字段与 `EntitlementOut` 一一对应。"""

    plan_id: str
    plan_name: str
    tier: int
    #: `free` | `purchase` | `admin_grant`
    source: str
    #: `active` | `expired` | `cancelled` | `none`
    status: str
    subscription_id: str | None
    period_start: str | None
    period_end: str | None
    days_left: int | None
    daily_report_limit: int
    daily_deep_ask_limit: int
    features: tuple[str, ...]


def _days_left(period_end: str | None, now: datetime) -> int | None:
    """到 `period_end` 还剩几天（向上取整；已过期返回 0，不是负数）。

    用 `ceil` 而不是 `floor`：还剩 3.4 天时前端文案应该是「还剩 4 天」而不是「3 天」，
    后者会让用户在"显示 0 天"当天发现订阅还能用。
    """
    end = parse_iso(period_end)
    if end is None:
        return None
    remaining = (end - now).total_seconds() / 86_400
    if remaining <= 0:
        return 0
    return int(remaining) if remaining == int(remaining) else int(remaining) + 1


def active_subscription(db: Session, user_id: str, now: datetime | None = None) -> Subscription | None:
    """该用户 `status='active'` 的订阅行；**已过期但未被清扫的行仍会返回**。

    调用方必须自己看 `period_end`（`for_user` 已经这么做了）。这里不按时间过滤是故意的：
    清扫需要看到"该过期但还标着 active"的行，而权益判定需要看到它才能把它当成过期。
    一个查询服务两个用途，比两个查询各写一份 `now` 边界更难漂移。
    """
    statement = select(Subscription).where(
        Subscription.user_id == user_id,
        Subscription.status == "active",
    )
    row = db.execute(statement).scalars().first()
    if row is None:
        return None
    if now is None:
        return row
    end = parse_iso(row.period_end)
    return row if end is not None and end > now else row


def _is_live(subscription: Subscription, now: datetime) -> bool:
    """惰性判定：状态是 active **且**周期未越界。"""
    if subscription.status != "active":
        return False
    end = parse_iso(subscription.period_end)
    return end is not None and end > now


def free_entitlement(db: Session) -> Entitlement:
    """默认权益：读库里的 `free` 行，缺行用兜底常量（保证 3 次/日永不失守）。"""
    plan = billing_plans.resolve_for_entitlement(db, billing_plans.FREE_PLAN_ID)
    return Entitlement(
        plan_id=plan.id,
        plan_name=plan.name,
        tier=int(plan.tier),
        source="free",
        status="none",
        subscription_id=None,
        period_start=None,
        period_end=None,
        days_left=None,
        daily_report_limit=int(plan.daily_report_limit),
        daily_deep_ask_limit=int(plan.daily_deep_ask_limit),
        features=billing_plans.features_of(plan),
    )


def for_user(db: Session, user_id: str, now: datetime | None = None) -> Entitlement:
    """组装该用户的 `Entitlement`。无订阅 → `free`（D-28-4）。

    订阅指向的套餐被删 → 用兜底常量；连兜底常量都没有 → `free`，并 `logger.warning`
    留痕（AC-300：软下架后订阅行仍在，`plan_snapshot_json` 一字不变，所以凭证不受影响）。

    Args:
        db: 请求级会话。
        user_id: 用户 id。
        now: 用于惰性判定的当前时刻，默认 `clock.now()`。

    Returns:
        该用户的当前权益。
    """
    moment = now or clock.now()
    subscription = active_subscription(db, user_id, moment)
    if subscription is None:
        return free_entitlement(db)
    plan = billing_plans.resolve_for_entitlement(db, subscription.plan_id)
    live = _is_live(subscription, moment)
    # 已过期但尚未被清扫：对外一律显示 `expired`，额度由 `for_user` 的调用方按 free 算。
    status = "active" if live else "expired"
    if not live:
        # 过期后不再按套餐算额度 —— 这是 AC-323 的核心：惰性判定是真相。
        free = free_entitlement(db)
        return Entitlement(
            plan_id=free.plan_id,
            plan_name=free.plan_name,
            tier=free.tier,
            source=free.source,
            status=status,
            subscription_id=subscription.id,
            period_start=subscription.period_start,
            period_end=subscription.period_end,
            days_left=0,
            daily_report_limit=free.daily_report_limit,
            daily_deep_ask_limit=free.daily_deep_ask_limit,
            features=free.features,
        )
    return Entitlement(
        plan_id=plan.id,
        plan_name=plan.name,
        tier=int(plan.tier),
        source=subscription.source,
        status=status,
        subscription_id=subscription.id,
        period_start=subscription.period_start,
        period_end=subscription.period_end,
        days_left=_days_left(subscription.period_end, moment),
        daily_report_limit=int(plan.daily_report_limit),
        daily_deep_ask_limit=int(plan.daily_deep_ask_limit),
        features=billing_plans.features_of(plan),
    )


def for_principal(db: Session, principal: Principal, now: datetime | None = None) -> Entitlement:
    """按主体取权益。`kind != 'user'`（guest / service / system）直接给 `free` 视图。

    省掉这次查询不是微优化：`/billing/plans` 是 `billing.read`（guest 也持），
    让游客的定价页请求去查 `subscriptions` 表毫无意义。
    """
    if principal.kind == "user" and principal.user_id:
        return for_user(db, principal.user_id, now)
    return free_entitlement(db)


def plan_daily_limit(db: Session, user_id: str, resource: str) -> int | None:
    """套餐的每日额度；无生效订阅返回 `None`（让调用方继续往下一层回落）。

    **只被 `quota_service.effective_limit` 调用**（§28.2.2 的 I-1）。返回值 `None`
    与 `0` 的区别是语义性的：`None` = "这一层没有意见"，`0` = "套餐明确禁用"。

    Args:
        db: 请求级会话。
        user_id: 用户 id。
        resource: `report` | `deep_ask`。

    Returns:
        套餐额度，或 `None` 表示无生效订阅。
    """
    if resource not in QUOTA_RESOURCES:
        raise ValueError(f"unknown quota resource: {resource!r}")
    moment = clock.now()
    subscription = active_subscription(db, user_id, moment)
    if subscription is None or not _is_live(subscription, moment):
        return None
    plan = billing_plans.resolve_for_entitlement(db, subscription.plan_id)
    return int(plan.daily_deep_ask_limit if resource == "deep_ask" else plan.daily_report_limit)


def effective_plan_id(db: Session, user_id: str, now: datetime | None = None) -> str:
    """当前生效套餐 id（`free` 兜底）。给后台列表与徽标用，不做额度判定。"""
    return for_user(db, user_id, now).plan_id


def receipt_checksum(subscription_id: str, period_end: str | None) -> str:
    """订阅凭证的校验码：`sha256(subscription_id + period_end)` 前 12 位（§28.2.8）。

    只用于客服核对"这张凭证是不是我们发的"，**不是**安全凭据 —— 它由公开字段推导，
    所以不给它留任何权限含义。
    """
    import hashlib

    digest = hashlib.sha256(f"{subscription_id}{period_end or ''}".encode()).hexdigest()
    return digest[:12]


def iso_period_end(moment: datetime) -> str:
    """`period_end` 的落库形态（UTC 文本）。语义边界由 `billing_service` 算。"""
    return iso(moment)
