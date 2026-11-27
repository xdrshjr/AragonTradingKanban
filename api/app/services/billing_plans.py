"""套餐目录：读取、校验、slug 化，以及出厂兜底常量（spec §28.1.2 / §28.4.1-A）。

**`BUILTIN_PLANS` 是兜底真源，不是影子真源。** 库里的 `plans` 行才是运行时真源（管理员可改价、
可下架）；但当某一行被删掉、或库里根本没有 `free` 行时，`billing_entitlements` 需要一组
常量来保证"没有人会因为一次后台误删而失去 3 次/日的基础能力"。所以这里双写：迁移种同样的值，
`BUILTIN_PLANS` 留一份同样的值。两者不一致时**以库为准**，`BUILTIN_PLANS` 只在查不到行时用。

`slugify()` 是 `plans.id` 字符集契约的唯一实现（P1-11）。没有它，中文套餐名 slug 化后会是
空串或超 32 字符，而 `payment_orders.plan_id` / `subscriptions.plan_id` 都是 `String(32)`。
"""

from __future__ import annotations

import json
import re
import secrets
from dataclasses import dataclass
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db.base import iso
from ..logging import get_logger
from ..models import Plan
from ..models.billing import PLAN_KINDS

logger = get_logger("billing.plans")

#: `plans.id` 的字符集契约（§28.4.1-A）：1–32 字符，首字符不能是 `-`/`_`。
PLAN_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,31}$")
#: `free` 是保留字：新建套餐时 slug 化结果等于它一律 `409 plan_id_taken`，不是覆盖。
FREE_PLAN_ID = "free"
#: `plans.id` 的最大长度（两处 `String(32)` 的下游列都是这个宽度）。
MAX_PLAN_ID_LEN = 32
#: 商品类型的默认值（D-28-20）。`plan` = 订阅套餐，`credit` = 一次性额度包。
DEFAULT_KIND = "plan"


@dataclass(frozen=True, slots=True)
class BuiltinPlan:
    """兜底套餐定义。字段与 `Plan` 行一一对应，`entitlements` 只用它填 `Entitlement`。"""

    id: str
    name: str
    tier: int
    price_cents: int
    period_days: int
    daily_report_limit: int
    daily_deep_ask_limit: int
    period_grant_report: int
    period_grant_deep_ask: int
    features: tuple[str, ...]
    #: 兜底常量恒为 `'plan'`（额度包不值得留一份兜底：它没有"没了会伤人"的语义）。
    kind: str = DEFAULT_KIND

    def snapshot(self) -> dict[str, Any]:
        """订单/订阅行上的套餐快照（D-28-11）。字段名与前端 `PlanSnapshot` 镜像一致。"""
        return {
            "id": self.id,
            "name": self.name,
            "kind": self.kind,
            "tier": self.tier,
            "priceCents": self.price_cents,
            "periodDays": self.period_days,
            "dailyReportLimit": self.daily_report_limit,
            "dailyDeepAskLimit": self.daily_deep_ask_limit,
            "periodGrantReport": self.period_grant_report,
            "periodGrantDeepAsk": self.period_grant_deep_ask,
        }


#: 出厂 4 档（价格严格按需求：0 / 0.1 / 0.2 / 0.5 元 → 0 / 10 / 20 / 50 分）。
BUILTIN_PLANS: dict[str, BuiltinPlan] = {
    "free": BuiltinPlan(
        id="free",
        name="免费版",
        tier=0,
        price_cents=0,
        period_days=30,
        daily_report_limit=3,
        daily_deep_ask_limit=10,
        period_grant_report=0,
        period_grant_deep_ask=0,
        # `free` 显式**不带** `cap:export`：它就是闸门要拦的那一档（§28.10.5）。
        features=("每日 3 次研究报告", "每日 10 次深度追问"),
    ),
    "basic": BuiltinPlan(
        id="basic",
        name="基础版",
        tier=1,
        price_cents=10,
        period_days=30,
        daily_report_limit=20,
        daily_deep_ask_limit=50,
        period_grant_report=0,
        period_grant_deep_ask=0,
        features=(
            "每日 20 次研究报告",
            "每日 50 次深度追问",
            "导出 HTML / Markdown",
            "cap:export",
        ),
    ),
    "pro": BuiltinPlan(
        id="pro",
        name="高级版",
        tier=2,
        price_cents=20,
        period_days=30,
        daily_report_limit=100,
        daily_deep_ask_limit=200,
        period_grant_report=50,
        period_grant_deep_ask=100,
        features=(
            "每日 100 次研究报告",
            "每日 200 次深度追问",
            "每用户并发 2 个生成",
            "导出 HTML / Markdown",
            "cap:export",
            "cap:concurrency:2",
        ),
    ),
    "enterprise": BuiltinPlan(
        id="enterprise",
        name="企业版",
        tier=3,
        price_cents=50,
        period_days=30,
        daily_report_limit=-1,
        daily_deep_ask_limit=-1,
        period_grant_report=0,
        period_grant_deep_ask=0,
        features=(
            "研究报告不限量",
            "深度追问不限量",
            "每用户并发 2 个生成",
            "导出 HTML / Markdown",
            "cap:export",
            "cap:concurrency:2",
        ),
    ),
}

#: 出厂 3 个额度包（`kind='credit'`，§28.10.5 的种子表）。
#:
#: 与 `BUILTIN_PLANS` 分开两个常量，因为它们**不参与权益兜底**：
#: 订阅行指向一个额度包是语义错误（额度包不建订阅），所以 `resolve_for_entitlement()`
#: 只该在 `BUILTIN_PLANS` 里找。测试夹具用这个常量采集种子。
BUILTIN_CREDIT_PACKS: dict[str, BuiltinPlan] = {
    "credit-10": BuiltinPlan(
        id="credit-10",
        name="轻量额度包",
        tier=0,
        price_cents=10,
        period_days=1,
        # 不变量（§28.10.3.1 第 1 条）：额度包没有「每日额度」的含义。
        daily_report_limit=0,
        daily_deep_ask_limit=0,
        period_grant_report=10,
        period_grant_deep_ask=20,
        features=("10 次研究报告", "20 次深度追问", "额度永久有效", "可与套餐叠加"),
        kind="credit",
    ),
    "credit-25": BuiltinPlan(
        id="credit-25",
        name="标准额度包",
        tier=1,
        price_cents=20,
        period_days=1,
        daily_report_limit=0,
        daily_deep_ask_limit=0,
        period_grant_report=25,
        period_grant_deep_ask=60,
        features=("25 次研究报告", "60 次深度追问", "额度永久有效", "不锁定周期"),
        kind="credit",
    ),
    "credit-70": BuiltinPlan(
        id="credit-70",
        name="专业额度包",
        tier=2,
        price_cents=50,
        period_days=1,
        daily_report_limit=0,
        daily_deep_ask_limit=0,
        period_grant_report=70,
        period_grant_deep_ask=200,
        features=("70 次研究报告", "200 次深度追问", "额度永久有效", "大额更划算"),
        kind="credit",
    ),
}

#: 兜底用的免费版（`BUILTIN_PLANS['free']` 的别名，供 entitlements 少写一层下标）。
FREE_PLAN: BuiltinPlan = BUILTIN_PLANS[FREE_PLAN_ID]


def slugify(name: str) -> str:
    """把套餐名转成合法 `plans.id`（§28.4.1-A / P1-11）。

    规则：小写 → 非 `[a-z0-9_-]` 折叠为 `-` → 连续 `-` 合一 → 去首尾 `-` → 截断 32。
    **整串非 ASCII 时回退 `plan_<6hex>`**：中文套餐名 slug 化后会是空串，而空串既是
    非法 PK 语义，也会让"新建第二个中文套餐"直接撞车。

    Args:
        name: 管理员输入的显示名。

    Returns:
        合法 slug（`PLAN_ID_RE` 必然匹配）。
    """
    folded = re.sub(r"[^a-z0-9_-]+", "-", name.strip().lower())
    folded = re.sub(r"-{2,}", "-", folded).strip("-_")
    if not folded:
        # 非 ASCII（或纯符号）名称：不猜拼音，直接给一个稳定可读的前缀 + 随机后缀。
        # 不猜拼音是因为猜错的 id 比随机 id 更难辨认（"yueka" 到底是月卡还是悦卡？）。
        return f"plan_{secrets.token_hex(3)}"
    trimmed = folded[:MAX_PLAN_ID_LEN].strip("-_")
    if not trimmed or not PLAN_ID_RE.match(trimmed):
        return f"plan_{secrets.token_hex(3)}"
    return trimmed


def is_valid_plan_id(plan_id: str) -> bool:
    """`plans.id` 是否满足字符集契约。"""
    return bool(PLAN_ID_RE.match(plan_id))


def features_of(plan: Plan | BuiltinPlan) -> tuple[str, ...]:
    """读出 `features_json`；脏数据不抛错，退化为空元组（展示字段不值得让接口 500）。"""
    if isinstance(plan, BuiltinPlan):
        return plan.features
    raw = plan.features_json
    try:
        parsed = json.loads(raw or "[]")
    except ValueError:
        logger.warning("套餐 features_json 不是合法 JSON，按空处理 plan_id=%s", plan.id)
        return ()
    if not isinstance(parsed, list):
        return ()
    return tuple(str(item) for item in parsed)


def snapshot_of(plan: Plan | BuiltinPlan) -> dict[str, Any]:
    """订单/订阅行上的套餐快照（D-28-11：改价后历史账目仍显示当时的值）。

    ★P1-10（v4）：**两个分支都要写 `kind`**。`BuiltinPlan` 走的是独立分支
    （`isinstance` 判断），只改 `Plan` 那一支会让兜底路径的快照缺字段，
    而 `default_free_snapshot()` 也走这里 ⇒ 消费方按新契约读 `snapshot['kind']`
    会在"套餐被删"的路径上 KeyError。
    """
    if isinstance(plan, BuiltinPlan):
        return plan.snapshot()
    return {
        "id": plan.id,
        "name": plan.name,
        # `getattr` 兜底：迁移 0014 之前的 `Plan` 行还没有这一列（P0-2 的部署窗口）。
        "kind": str(getattr(plan, "kind", DEFAULT_KIND) or DEFAULT_KIND),
        "tier": int(plan.tier),
        "priceCents": int(plan.price_cents),
        "periodDays": int(plan.period_days),
        "dailyReportLimit": int(plan.daily_report_limit),
        "dailyDeepAskLimit": int(plan.daily_deep_ask_limit),
        "periodGrantReport": int(plan.period_grant_report),
        "periodGrantDeepAsk": int(plan.period_grant_deep_ask),
    }


def dumps_snapshot(plan: Plan | BuiltinPlan) -> str:
    """快照的落库形态（`Text` 列）。`ensure_ascii=False` 让中文在库里可读。"""
    return json.dumps(snapshot_of(plan), ensure_ascii=False, sort_keys=True)


def loads_snapshot(raw: str | None) -> dict[str, Any]:
    """读回快照；坏数据返回空 dict（凭证页降级为"未知套餐"，不 500）。

    ★P1-10（v4）：0013 时期落的快照没有 `kind` 字段，那些行是**既成事实**，
    不能改库（历史凭证必须一字不变），只能在这里回填 `'plan'`。不回填的话，
    任何按新契约读 `snapshot['kind']` 的消费方（订单详情、后台订单行、
    `_grant_credits`）都会在历史订单上 KeyError。
    """
    if not raw:
        return {}
    try:
        parsed = json.loads(raw)
    except ValueError:
        return {}
    if not isinstance(parsed, dict):
        return {}
    parsed.setdefault("kind", DEFAULT_KIND)
    return parsed


def dumps_features(features: list[str] | tuple[str, ...] | None) -> str:
    """`features_json` 的落库形态。`ensure_ascii=False` 让中文在库里可读，
    截断到 20 条与 `AdminPlanIn.features` 的 `max_length` 对齐。"""
    items = [str(item)[:120] for item in (features or [])][:20]
    return json.dumps(items, ensure_ascii=False)


# ── 读库 ─────────────────────────────────────────────────────────────────────


def get(db: Session, plan_id: str) -> Plan | None:
    """按 id 取一行（不过滤 `is_active`：后台编辑下架项也要能看到它）。"""
    return db.get(Plan, plan_id)


def get_active(db: Session, plan_id: str) -> Plan | None:
    """按 id 取一行**且**在架。下单路径只认这个（下架套餐不可购买）。"""
    plan = db.get(Plan, plan_id)
    if plan is None or not int(plan.is_active):
        return None
    return plan


def list_active(db: Session, kind: str | None = DEFAULT_KIND) -> list[Plan]:
    """在架商品，按 `sort_order` → `tier` → `id` 排序（定价页的顺序即此）。

    Args:
        db: 请求级会话。
        kind: `plan` | `credit`；`None` 表示两类都返回（后台/兼容调用）。
            默认 `plan`：定价页一开始只该看到订阅套餐（向后兼容 —— 既有调用点
            不传参数就是原来的行为）。

    Returns:
        在架商品列表。
    """
    statement = select(Plan).where(Plan.is_active == 1)
    if kind is not None:
        statement = statement.where(Plan.kind == kind)
    return list(db.execute(statement.order_by(Plan.sort_order, Plan.tier, Plan.id)).scalars())


def list_by_kind(db: Session, kind: str, *, active_only: bool = True) -> list[Plan]:
    """按类型取商品（`kind='credit'` 即充值页的目录）。

    Raises:
        ValueError: `kind` 不在封闭词表里。
    """
    if kind not in PLAN_KINDS:
        raise ValueError(f"unknown plan kind: {kind!r}")
    statement = select(Plan).where(Plan.kind == kind)
    if active_only:
        statement = statement.where(Plan.is_active == 1)
    return list(db.execute(statement.order_by(Plan.sort_order, Plan.tier, Plan.id)).scalars())


def first_plan_with_feature(db: Session, feature: str) -> str | None:
    """按 `tier` 升序找第一个**含该 `cap:` 能力**的在架套餐 id（`requiredPlanId` 的推导）。

    不硬编码 `'basic'`：管理员新建一档套餐并写上 `cap:export` 就能自动成为升级目标。
    解析交给 `billing_entitlements.parse_features`（唯一实现），这里只做筛选。

    Args:
        db: 请求级会话。
        feature: 能力名（不含 `cap:` 前缀），如 `export`。

    Returns:
        套餐 id；没有任何套餐含该能力时 `None`。
    """
    # 延迟导入：`billing_entitlements` 反向 import 本模块（顶层 import 会成环）。
    from .billing_entitlements import parse_features

    for plan in list_active(db, kind="plan"):
        if feature in parse_features(features_of(plan)).names:
            return plan.id
    return None


def list_all(db: Session) -> list[Plan]:
    """含下架项（后台套餐页需要）。顺序同上。"""
    statement = select(Plan).order_by(Plan.sort_order, Plan.tier, Plan.id)
    return list(db.execute(statement).scalars())


def kind_of(plan: Plan | BuiltinPlan) -> str:
    """套餐的类型（`plan` | `credit`）。`getattr` 兜底覆盖"列还不存在"的部署窗口。"""
    return str(getattr(plan, "kind", DEFAULT_KIND) or DEFAULT_KIND)


def resolve_for_entitlement(db: Session, plan_id: str | None) -> Plan | BuiltinPlan:
    """`entitlements` 用的解析：库里找不到（被删）就用兜底常量，最后退到 `free`。

    这是"库里没有 `free` 行也不会让任何人失去 3 次/日"这条保证的唯一落点。
    """
    if plan_id:
        plan = db.get(Plan, plan_id)
        if plan is not None:
            return plan
        builtin = BUILTIN_PLANS.get(plan_id)
        if builtin is not None:
            logger.warning("订阅指向的套餐不在库里，回落兜底常量 plan_id=%s", plan_id)
            return builtin
        logger.warning("订阅指向的套餐既不在库里也无兜底常量，回落 free plan_id=%s", plan_id)
    return FREE_PLAN


def default_free_snapshot() -> str:
    """新建订阅行时若拿不到 `free` 行，用它落快照。"""
    return dumps_snapshot(FREE_PLAN)


def now_iso() -> str:
    """`plans` 行的 `created_at` / `updated_at`。"""
    return iso()
