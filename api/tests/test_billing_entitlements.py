"""权益解析与额度引擎融合（spec §28.2.2，AC-319~323 + AC-307b/c）。

这组用例锁的是**四层优先级**（P1-1）与**两条 `source` 规则**（P1-14）。它们各自守着一个
"错一次就是资损"的判断，所以每条都写成可判定的等式而不是"大约如此"：

* AC-319：无订阅 → 与改动前完全一致（3/10）。任何改动都必须让这条先绿。
* AC-321：管理员逐人覆盖**优先于**套餐（7 > 100）。
* AC-322：`admin` 持 `pro` 仍 `-1`（员工短路，永远不查套餐）。
* AC-323：越过 `period_end` 后**不跑清扫**也立即回落（惰性判定是真相）。
"""

from __future__ import annotations

from datetime import datetime, timedelta

import pytest

from app.db.base import iso
from app.models import Plan, Subscription
from app.models import QuotaLedger as QuotaLedgerRow
from app.security import clock
from app.security.principal import Principal, user_principal
from app.services import billing_entitlements, billing_grants, quota_service, settings_service


def principal_of(record):  # noqa: ANN001, ANN201
    return user_principal(
        user_id=record.id,
        username=record.username,
        role=record.role,
        session_id=None,
        must_change_password=False,
    )


def _subscribe(
    session,  # noqa: ANN001
    user_id: str,
    plan_id: str,
    *,
    period_end: datetime | None = None,
    status: str = "active",
) -> Subscription:
    """直接落一条订阅行（绕过支付，只为构造被测状态）。"""
    now = clock.now()
    row = Subscription(
        id=f"sub_{user_id[-8:]}_{plan_id}",
        user_id=user_id,
        plan_id=plan_id,
        plan_snapshot_json="{}",
        status=status,
        source="purchase",
        period_start=iso(now),
        period_end=iso(period_end or now + timedelta(days=30)),
        order_id=None,
        created_at=iso(now),
        updated_at=iso(now),
    )
    session.add(row)
    session.commit()
    return row


# ── AC-319：无订阅用户与改动前完全一致 ───────────────────────────────────────


def test_no_subscription_matches_the_site_default(session, make_user) -> None:  # noqa: ANN001
    """AC-319：`role=user` 无订阅 → 全站默认（3/10），与改动前**完全一致**。"""
    alice = make_user("ent_alice")
    assert quota_service.effective_limit(session, alice.id, "report") == 3
    assert quota_service.effective_limit(session, alice.id, "deep_ask") == 10
    assert quota_service.effective_limit(session, alice.id, "report") == settings_service.default_daily(
        session, "report"
    )


# ── AC-320：套餐层生效 ───────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("plan_id", "report", "deep"),
    [
        ("free", 3, 10),
        ("basic", 20, 50),
        ("pro", 100, 200),
        ("enterprise", -1, -1),
    ],
)
def test_active_subscription_supplies_the_limits(session, make_user, plan_id, report, deep) -> None:  # noqa: ANN001
    """AC-320：生效中的订阅把 `effective_limit` 换成套餐值。"""
    bob = make_user(f"ent_bob_{plan_id}")
    _subscribe(session, bob.id, plan_id)
    assert quota_service.effective_limit(session, bob.id, "report") == report
    assert quota_service.effective_limit(session, bob.id, "deep_ask") == deep


def test_entitlement_out_carries_plan_and_days_left(session, make_user) -> None:  # noqa: ANN001
    """AC-320 的第二半：`/billing/me` 的 `planId` 与 `daysLeft`。"""
    carol = make_user("ent_carol")
    _subscribe(session, carol.id, "basic", period_end=clock.now() + timedelta(days=10))
    entitlement = billing_entitlements.for_user(session, carol.id)
    assert entitlement.plan_id == "basic"
    assert entitlement.status == "active"
    assert entitlement.days_left is not None and 9 <= entitlement.days_left <= 10


# ── AC-321：管理员逐人覆盖优先于套餐 ────────────────────────────────────────


def test_per_user_override_wins_over_the_plan(session, make_user) -> None:  # noqa: ANN001
    """AC-321：覆盖 7 + `pro` 套餐 → 仍是 7（优先级第 1 层）。"""
    dave = make_user("ent_dave", quota_daily_limit=7)
    _subscribe(session, dave.id, "pro")
    assert quota_service.effective_limit(session, dave.id, "report") == 7


def test_per_user_override_of_zero_disables_even_with_a_plan(session, make_user) -> None:  # noqa: ANN001
    """`0` = 禁用，也是合法覆盖值：不能被套餐层"救回来"。"""
    eve = make_user("ent_eve", quota_daily_limit=0)
    _subscribe(session, eve.id, "enterprise")
    assert quota_service.effective_limit(session, eve.id, "report") == 0


# ── AC-322：员工短路，永远不查套餐 ──────────────────────────────────────────


@pytest.mark.parametrize("role", ["admin", "root"])
def test_staff_short_circuit_ignores_the_plan(session, make_user, role) -> None:  # noqa: ANN001
    """AC-322：`admin`/`root` 持 `pro` 仍 `-1` —— 第 2 层是短路而不是默认值。"""
    staff = make_user(f"ent_staff_{role}", role=role)
    _subscribe(session, staff.id, "pro")
    assert quota_service.effective_limit(session, staff.id, "report") == -1
    assert quota_service.effective_limit(session, staff.id, "deep_ask") == -1


def test_plan_layer_is_never_consulted_for_staff(session, make_user, monkeypatch: pytest.MonkeyPatch) -> None:
    """更强的断言：员工的路径上 `plan_daily_limit` **根本不被调用**（P1-1 的"不得"）。"""
    calls: list[tuple[str, str]] = []
    original = billing_entitlements.plan_daily_limit

    def spy(db, user_id, resource):  # noqa: ANN001, ANN202
        calls.append((user_id, resource))
        return original(db, user_id, resource)

    monkeypatch.setattr(billing_entitlements, "plan_daily_limit", spy)
    staff = make_user("ent_spy_admin", role="admin")
    _subscribe(session, staff.id, "pro")
    quota_service.effective_limit(session, staff.id, "report")
    assert calls == []


# ── AC-323：惰性判定是真相 ──────────────────────────────────────────────────


def test_expired_period_falls_back_without_running_the_sweep(session, make_user) -> None:  # noqa: ANN001
    """AC-323：越过 `period_end` 后（不跑清扫）立即回落，`status="expired"`。"""
    frank = make_user("ent_frank")
    _subscribe(session, frank.id, "pro", period_end=clock.now() - timedelta(seconds=5))
    entitlement = billing_entitlements.for_user(session, frank.id)
    assert entitlement.status == "expired"
    assert entitlement.plan_id == "free"
    assert quota_service.effective_limit(session, frank.id, "report") == 3
    # 库里仍是 active —— 惰性判定不写库，清扫才写（这是设计，不是 bug）。
    row = session.query(Subscription).filter_by(user_id=frank.id).one()
    assert row.status == "active"


def test_sweep_marks_the_row_expired(session, make_user) -> None:  # noqa: ANN001
    """清扫把"该过期但还标着 active"的行改掉（卫生，不是真相）。"""
    from app.services import billing_service

    grace = make_user("ent_grace")
    _subscribe(session, grace.id, "basic", period_end=clock.now() - timedelta(minutes=1))
    counts = billing_service.sweep_once(session, now=clock.now())
    assert counts["subscriptionsExpired"] == 1
    session.expire_all()
    row = session.query(Subscription).filter_by(user_id=grace.id).one()
    assert row.status == "expired"


# ── 依赖方向（P1-2）────────────────────────────────────────────────────────


def test_entitlements_never_imports_quota_service() -> None:
    """`billing_entitlements` **不得** import `quota_service`，否则首次运行就成环。

    这是 §28.2.2 那条警告的可执行版本：静态读源码比"跑起来没报错"可靠得多。
    """
    import inspect

    source = inspect.getsource(billing_entitlements)
    code_lines = [
        line for line in source.splitlines() if line.strip().startswith(("import ", "from "))
    ]
    assert not any("quota_service" in line for line in code_lines), code_lines


def test_quota_service_imports_entitlements_lazily() -> None:
    """反方向箭头必须**在函数体内**：模块顶层 import 会让初始化顺序变脆。"""
    import inspect

    source = inspect.getsource(quota_service)
    head = source.split("def effective_limit", 1)[0]
    assert "billing_entitlements" not in head
    assert "from . import billing_entitlements" in source


# ── 充值 vs 周期赠送的 source 规则（P1-14 / AC-307b / AC-307c）───────────────


def test_period_grant_writes_daily_rows_and_does_not_accumulate_across_periods(
    session, make_user
) -> None:  # noqa: ANN001
    """AC-307b：两个周期各发一次，第 2 周期当日额度**仍是套餐值**，不是累加值。

    `source='daily'` 的赠送行随 `day_key` 翻页失效 —— 所以第二个周期（不同日期）里，
    第一个周期的赠送行不再贡献额度。
    """
    day1 = clock.now()
    day2 = day1 + timedelta(days=30)
    holder = make_user("grant_holder")
    _subscribe(session, holder.id, "pro", period_end=day2 + timedelta(days=30))

    billing_grants.grant_period_credits(
        session, user_id=holder.id, idempotency_ref="ord_p1", report_credits=50, deep_ask_credits=100, now=day1
    )
    billing_grants.grant_period_credits(
        session, user_id=holder.id, idempotency_ref="ord_p2", report_credits=50, deep_ask_credits=100, now=day2
    )
    session.commit()

    # 所有周期赠送行都是 daily（写 bonus 就会跨天累计，那是 P1-14 的核心错误）。
    from sqlalchemy import select

    from app.models import QuotaLedger

    rows = list(
        session.execute(select(QuotaLedger).where(QuotaLedger.reason == "plan_grant")).scalars()
    )
    assert rows and all(row.source == "daily" and row.delta > 0 for row in rows)

    # 第 2 周期当天：只剩第 2 周期那一行可见（`day_key` 不同 ⇒ 第 1 周期的不参与）。
    from sqlalchemy import func

    from app.services import quota_service as qs

    day2_key = clock.local_day_key(day2, "Asia/Shanghai")
    visible = session.execute(
        select(func.coalesce(func.sum(QuotaLedger.delta), 0)).where(
            QuotaLedger.user_id == holder.id,
            QuotaLedger.resource == "report",
            QuotaLedger.reason == "plan_grant",
            QuotaLedger.day_key == day2_key,
        )
    ).scalar_one()
    # 关键断言：本周期只有 50，**不是** 100（跨周期累加就是 P1-14 要防的那个错误）。
    assert int(visible) == 50

    limit = quota_service.effective_limit(session, holder.id, "report")
    balance = qs._balance(session, holder.id, "report", day2_key)
    # AC-307b 的字面判据：第 2 周期当日额度 = 套餐值 100，不是 100+50+50。
    assert qs._remaining(limit, balance) == 100

    # 这一行 `daily` 的作用是"抵扣当天已用"，所以它真的能兑现：用完 100 次之后还剩 50。
    session.add(
        QuotaLedgerRow(
            user_id=holder.id,
            resource="report",
            delta=-100,
            reason="run",
            source="daily",
            day_key=day2_key,
            ref_id="run_exhaust",
            created_at=iso(day2),
        )
    )
    session.commit()
    spent = qs._balance(session, holder.id, "report", day2_key)
    assert qs._remaining(limit, spent) == 50


def test_credit_purchase_writes_bonus_rows_that_survive_across_days(session, make_user) -> None:  # noqa: ANN001
    """AC-307c：充值写 `bonus`，三天后仍在（bonus 不过期）。"""
    from app.services import quota_service as qs

    buyer = make_user("credit_holder")
    now = clock.now()
    billing_grants.grant_credits(
        session, user_id=buyer.id, order_id="po_credit_1", report_credits=10, deep_ask_credits=5, now=now
    )
    session.commit()

    three_days = now + timedelta(days=3)
    balance = qs._balance(session, buyer.id, "report", clock.local_day_key(three_days, "Asia/Shanghai"))
    assert balance.bonus == 10


def test_credit_grant_is_idempotent_on_ref_id(session, make_user) -> None:  # noqa: ANN001
    """同一 `(ref_id, reason, resource)` 只发一次（`ux_quota_purchase_reason`）。"""
    buyer = make_user("credit_idem")
    now = clock.now()
    first = billing_grants.grant_credits(
        session, user_id=buyer.id, order_id="po_dup", report_credits=10, deep_ask_credits=5, now=now
    )
    session.commit()
    second = billing_grants.grant_credits(
        session, user_id=buyer.id, order_id="po_dup", report_credits=10, deep_ask_credits=5, now=now
    )
    assert (first, second) == (2, 0)


def test_period_grant_needs_two_resources_under_one_ref_id(session, make_user) -> None:  # noqa: ANN001
    """一次发放写 report + deep_ask **两行**（同一 `ref_id`）。

    这条是实施期发现的 spec 缺陷的回归护栏：索引若只按 `(ref_id, reason)`，
    第二条行会被自己的唯一索引挡住 —— 那样周期赠送永远只发一半。
    """
    holder = make_user("grant_pair")
    written = billing_grants.grant_period_credits(
        session,
        user_id=holder.id,
        idempotency_ref="sub_pair",
        report_credits=50,
        deep_ask_credits=100,
        now=clock.now(),
    )
    assert written == 2
    session.commit()


def test_for_principal_gives_free_view_to_non_users(session, make_user) -> None:  # noqa: ANN001
    """guest / service / system 只拿 `free` 视图，不查 `subscriptions`（省一次无意义查询）。"""
    from app.security.principal import GUEST, SYSTEM

    service = Principal(
        kind="service",
        user_id=None,
        username="api-token",
        role="service",
        permissions=frozenset(),
    )
    for principal in (GUEST, service, SYSTEM):
        entitlement = billing_entitlements.for_principal(session, principal)
        assert entitlement.plan_id == "free" and entitlement.subscription_id is None


def test_plan_daily_limit_returns_none_without_a_subscription(session, make_user) -> None:  # noqa: ANN001
    """`None` 与 `0` 语义不同：`None` = 这一层没有意见，`0` = 套餐明确禁用。"""
    user = make_user("no_plan")
    assert billing_entitlements.plan_daily_limit(session, user.id, "report") is None
    plan = session.get(Plan, "basic")
    plan.daily_report_limit = 0
    session.commit()
    _subscribe(session, user.id, "basic")
    assert billing_entitlements.plan_daily_limit(session, user.id, "report") == 0


def test_unknown_resource_is_a_value_error(session, make_user) -> None:  # noqa: ANN001
    with pytest.raises(ValueError):
        billing_entitlements.plan_daily_limit(session, make_user("bad_res").id, "nope")


def test_principal_round_trip_uses_the_real_user(session, make_user) -> None:  # noqa: ANN001
    """`for_principal` 对 user 主体走真实订阅（与 `for_user` 同值）。"""
    holder = make_user("principal_user")
    _subscribe(session, holder.id, "basic")
    via_principal = billing_entitlements.for_principal(session, principal_of(holder))
    via_id = billing_entitlements.for_user(session, holder.id)
    assert via_principal == via_id
