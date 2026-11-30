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

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from types import MappingProxyType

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

#: `features_json` 里机器能力的前缀（§28.10.3.1 第 4 条）。
#: **只有**带这个前缀的项参与授权判定；其余任意字符串都是展示文案。
CAP_PREFIX = "cap:"


def display_features(features: Sequence[str]) -> tuple[str, ...]:
    """只保留人读文案：`cap:` 前缀项是授权词表，不属于对外展示面。

    同一个 `features_json` 同时承担「授权判定词表」与「营销展示文案」两种职责，
    靠 `CAP_PREFIX` 前缀区分（见 `parse_features`）。授权侧会跳过非 `cap:` 项，
    展示侧必须有对称的跳过，否则 `cap:export` 会当成一等公民卖点上屏（R5-1）。

    为什么不改 `features_of()`：它同时供 `parse_features`（授权）与本函数（展示）
    使用，在共享读取口过滤会顺手拆掉授权。过滤只能落在展示专用出口。

    为什么管理台不能调用本函数：`admin_billing.py::_plan_row` 的 features 会被
    `BillingPlansPanel` 灌进可编辑框并整体 PATCH 回写（`dumps_features` 是覆盖
    而非合并），过滤后保存一次就会永久抹掉 `cap:` 记号 ⇒ 全站付费用户失去导出。

    Args:
        features: `billing_plans.features_of()` 的结果，可能混装机读记号。

    Returns:
        仅含展示文案的元组，顺序与入参一致。
    """
    return tuple(
        item
        for item in features or ()
        if not str(item).strip().startswith(CAP_PREFIX)
    )


#: 已知能力集合 —— 判定层的**第 0 层**入口校验（P1-5）。
#: 不在这里的能力名一律 `False`（**含** `admin`/`root`）并写 warning。
#: 没有这一层的话「员工恒 True」与「未知恒 False」会互相矛盾，而员工优先级更高，
#: 于是拼错的能力名对管理员也返回 True，默认拒绝形同虚设。
#: 新增能力必须先改这里再上线，不能靠「没写就当有」。
KNOWN_FEATURES: frozenset[str] = frozenset({"export", "concurrency"})


@dataclass(frozen=True, slots=True)
class FeatureSet:
    """解析后的能力集合：`names` 是有的能力，`limits` 是带值能力的限额。"""

    names: frozenset[str]
    limits: Mapping[str, int]

    def has(self, name: str) -> bool:
        return name in self.names


def parse_features(features: Sequence[str]) -> FeatureSet:
    """把 `features_json` 解析成能力集合（§28.10.3.5 (a)）。

    只认两种形态，**无 `cap:` 前缀的项一律不产生 name**：

    | 项的形态 | 结果 |
    | --- | --- |
    | `cap:export` | `names` 收 `export` |
    | `cap:concurrency:2` | `names` 收 `concurrency`，`limits` 里 `concurrency` = 2 |
    | 其余（中文散文、空串、裸名 `export`） | 纯展示文案，`names` 里不出现 |

    根规则一句话：**改一句定价页文案，不应当改变任何人的授权。** 这正是本函数存在的
    理由 —— 既有种子的 features 是中文散文，若把每项都当能力名，`has_feature(export)`
    会对所有套餐返回 False，加闸门就等于全站禁止导出（含已付费用户）。

    带值解析失败**不抛异常**，降级为「有能力但没限额」并写 warning：一个写错的
    features 字符串不该让整个定价页 500（AC-350）。

    Args:
        features: `billing_plans.features_of()` 的结果。

    Returns:
        `FeatureSet`（`limits` 是只读映射）。
    """
    names: set[str] = set()
    limits: dict[str, int] = {}
    for raw in features or ():
        item = str(raw).strip()
        if not item.startswith(CAP_PREFIX):
            continue
        body = item[len(CAP_PREFIX) :]
        name, separator, value = body.partition(":")
        name = name.strip()
        if not name:
            continue
        names.add(name)
        if not separator:
            continue
        try:
            limits[name] = int(value.strip())
        except ValueError:
            logger.warning("能力限额不是整数，按无上限处理 item=%r", item)
    return FeatureSet(names=frozenset(names), limits=MappingProxyType(limits))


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


# ── 能力判定层（D-28-24 / §28.10.3.5 (b)）──────────────────────────────────


def _role_of(db: Session, user_id: str) -> str | None:
    """该用户的角色；查不到（已被匿名化）返回 `None`。

    只读 `users.role` 一列：判定层没有别的信息来源，也不该有。
    """
    from ..models import User

    return db.execute(select(User.role).where(User.id == user_id)).scalar_one_or_none()


def _feature_set_for(db: Session, user_id: str | None, now: datetime | None) -> FeatureSet:
    """该用户当前套餐的能力集合（`free` 兜底，已过期按 `free`）。

    复用 `for_user()` 的惰性判定结论，**不另开一条判定链**：AC-354 要求
    "订阅已过期 → 导出 403"，若这里自己读订阅行，就会与额度层看到两种不同的现实。
    """
    if not user_id:
        return parse_features(free_entitlement(db).features)
    return parse_features(for_user(db, user_id, now).features)


def has_feature(db: Session, user_id: str | None, feature: str, *, now: datetime | None = None) -> bool:
    """主体是否拥有某项能力（四层优先级，与 `quota_service.effective_limit` **同构**）。

    顺序写死为 **0 → 1 → 2/3**，不可调换：

    | 层 | 规则 | 依据 |
    | --- | --- | --- |
    | 0 | `feature not in KNOWN_FEATURES` → `False`（**含**员工） | 默认拒绝；
      `admin` 问 `has_feature('bogus')` 必须 `False`（AC-349b） |
    | 1 | `role in ('admin','root')` → `True` | 与 `effective_limit` 第 2 层一致：
      员工不该因为没订阅就导不出报告（AC-353） |
    | 2 | 无生效订阅 → `free` 的能力 | 继承 `for_user()` 的既有结论 |
    | 3 | 有生效订阅 → 该套餐的能力（已过期按 `free`） | 同上 |

    Args:
        db: 请求级会话。
        user_id: 用户 id；`None`（guest / service）走第 0 层后直接按 `free` 判定。
        feature: 能力名（不含 `cap:` 前缀），如 `export`。
        now: 当前时刻。

    Returns:
        是否拥有该能力。
    """
    if feature not in KNOWN_FEATURES:
        # 第 0 层：未知能力一律拒绝，且**先于**员工短路 —— 否则拼错的名字对管理员也是 True。
        logger.warning("未知能力查询被拒 feature=%r user_id=%s", feature, user_id)
        return False
    if user_id and _role_of(db, user_id) in ("admin", "root"):
        return True
    return _feature_set_for(db, user_id, now).has(feature)


def feature_limit(
    db: Session,
    user_id: str | None,
    feature: str,
    default: int = 1,
    *,
    now: datetime | None = None,
) -> int:
    """某项带值能力的上限（如 `concurrency`）；没有该能力返回 `default`。

    `admin` / `root` 返回一个足够大的值（`MAX_CONCURRENT_RUNS` 量级的全局上限），
    与 `has_feature` 的员工短路对称：员工恒有该能力，所以也恒为"不受套餐限制"。
    真正的全站上限仍由 `run_manager` 的全局信号量守住（AC-357）。

    Args:
        db: 请求级会话。
        user_id: 用户 id。
        feature: 能力名。
        default: 没有该能力时的返回值（默认 1）。
        now: 当前时刻。

    Returns:
        上限值（正整数）。
    """
    if feature not in KNOWN_FEATURES:
        return default
    if user_id and _role_of(db, user_id) in ("admin", "root"):
        # 员工的"上限"是全局上限本身：他们不受套餐约束，但仍撞全站信号量。
        return 10_000
    features = _feature_set_for(db, user_id, now)
    if not features.has(feature):
        return default
    return int(features.limits.get(feature, default))


def require_feature(
    db: Session, principal: Principal, feature: str, *, now: datetime | None = None
) -> None:
    """闸门：主体不拥有该能力时抛 `403 feature_not_in_plan`（D-28-24）。

    guest 的处理**不需要特判**：`user_id` 为 `None` ⇒ 走第 0 层后按 `free` 判定 ⇒
    `free` 没有 `cap:export` ⇒ 默认拒绝。断言（AC-351c）要求它是 `403` 而不是 500，
    也不是静默放行，且 `detail.planId == 'free'`。

    ★实施期发现的方案缺陷（I-28-14，见 spec 文末《实施过程发现的方案缺陷》）：
    `service` / `system` 主体必须短路放行。§28.10.3.5 (b) 的表只写了
    `role in ('admin','root')`，但这两类主体**根本没有 `user_id`**，按 free 判定会把
    所有 API 令牌的自动化退化成免费版 —— 它们的权限面在 `policy.py` 里是
    `ALL_PERMISSIONS`（`AUTH_MODE=open` 更是全量），把令牌降级成付费用户与既有
    权限模型直接冲突，也会让所有服务端导出（`AUTH_MODE=open` 下的全部 `export`）
    变成 403。这与 AC-353「员工不该因为没订阅就导不出」是同一条判断，只是漏了一行。

    Args:
        db: 请求级会话。
        principal: 当前主体。
        feature: 能力名。
        now: 当前时刻。

    Raises:
        FeatureNotInPlan: 当前套餐不含该能力（403）。
    """
    from .billing_errors import FeatureNotInPlan

    # 令牌 / 系统主体不受套餐约束（见 docstring 的 I-28-14）：它们的权限面由
    # `policy.py` 决定，而套餐是**人**的商品。
    if principal.kind in ("service", "system"):
        return
    user_id = principal.user_id if principal.kind == "user" else None
    if has_feature(db, user_id, feature, now=now):
        return
    plan_id = for_principal(db, principal, now).plan_id if user_id else billing_plans.FREE_PLAN_ID
    raise FeatureNotInPlan(
        feature=feature,
        plan_id=plan_id,
        required_plan_id=billing_plans.first_plan_with_feature(db, feature),
    )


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
