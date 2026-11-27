"""套餐目录（spec user-subscription-payment §28.1.2 / AC-298~301）。

覆盖三个层次：

* **种子**：迁移种的 4 行价格与需求逐字一致（`0/10/20/50` 分）。
* **slug 化**：`plans.id` 的字符集契约（P1-11）—— 中文名回退、冲突、`free` 保留字。
* **后台 CRUD 的边界**：`free` 锁定、删除恒软下架、改价不动历史快照。
"""

from __future__ import annotations

import pytest
from sqlalchemy import select

from app.models import Plan
from app.services import billing_plans

ADMIN = "/api/v1/admin/billing"


# ── 种子与出厂值 ─────────────────────────────────────────────────────────────


def test_seeded_catalogue_matches_the_required_prices(session) -> None:  # noqa: ANN001
    """AC-298：四档**订阅套餐**价格 = free/0, basic/10, pro/20, enterprise/50。

    ★§28.10.5：`plans` 现在同时装订阅套餐与额度包（D-28-20），所以必须按
    `kind='plan'` 过滤 —— 否则额度包的 10/20/50 分会混进来，让这条"需求原文价格"
    的断言失去意义（AC-361 覆盖额度包自己的口径）。
    """
    rows = list(
        session.execute(
            select(Plan).where(Plan.kind == "plan").order_by(Plan.tier)
        ).scalars()
    )
    assert [(row.id, row.price_cents) for row in rows] == [
        ("free", 0),
        ("basic", 10),
        ("pro", 20),
        ("enterprise", 50),
    ]


def test_free_plan_grants_the_documented_defaults(session) -> None:  # noqa: ANN001
    """免费版就是全站默认（3 次/日报告、10 次/日追问），与 `settings.default_daily` 同值。"""
    free = billing_plans.get(session, "free")
    assert free is not None
    assert (free.daily_report_limit, free.daily_deep_ask_limit) == (3, 10)


def test_builtin_fallback_matches_the_database_seed(session) -> None:  # noqa: ANN001
    """兜底常量与库里种子同值：两者漂移就等于"删了 free 行会掉能力"。"""
    for plan_id, builtin in billing_plans.BUILTIN_PLANS.items():
        row = billing_plans.get(session, plan_id)
        assert row is not None, f"库里缺 {plan_id}"
        assert (row.price_cents, row.daily_report_limit, row.daily_deep_ask_limit) == (
            builtin.price_cents,
            builtin.daily_report_limit,
            builtin.daily_deep_ask_limit,
        )


# ── slug 化契约（P1-11）──────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("Enterprise Plan", "enterprise-plan"),
        ("高级版 Pro", "pro"),
        ("Basic", "basic"),
        ("a  b__c", "a-b__c"),
    ],
)
def test_slugify_produces_a_legal_plan_id(name: str, expected: str) -> None:
    assert billing_plans.slugify(name) == expected


@pytest.mark.parametrize("name", ["企业版", "★★★", "", "   "])
def test_non_ascii_names_fall_back_to_a_random_prefix(name: str) -> None:
    """整串非 ASCII 时 slug 化会是空串 —— 必须回退，不能产出非法 PK。"""
    slug = billing_plans.slugify(name)
    assert slug.startswith("plan_") and len(slug) == 11
    assert billing_plans.is_valid_plan_id(slug)


def test_slugify_is_always_a_legal_id_and_fits_32_chars() -> None:
    for name in ("x" * 200, "长" * 50, "---", "A" * 40):
        slug = billing_plans.slugify(name)
        assert billing_plans.is_valid_plan_id(slug), slug
        assert len(slug) <= billing_plans.MAX_PLAN_ID_LEN


# ── 后台 CRUD 边界 ───────────────────────────────────────────────────────────


def test_free_plan_cannot_be_reprised_or_deactivated(auth_client, make_user, login_as) -> None:  # noqa: ANN001
    """AC-299：`free` 改价/下架 → `422 free_plan_locked`，库里不变。"""
    admin = auth_client.__class__(auth_client.app)
    login_as(admin, make_user("plan_admin", role="admin"))
    for payload in ({"priceCents": 5}, {"isActive": False}, {"name": "改名"}):
        response = admin.patch(f"{ADMIN}/plans/free", json=payload)
        assert response.status_code == 422, response.text
        assert response.json()["error"]["code"] == "free_plan_locked"


def test_deleting_a_referenced_plan_only_deactivates_it(auth_client, make_user, login_as, session) -> None:  # noqa: ANN001
    """AC-300：删除被引用的套餐 → 行仍在且 `is_active=0`；快照一字不变。"""
    admin = auth_client.__class__(auth_client.app)
    login_as(admin, make_user("plan_admin2", role="admin"))
    grantee = make_user("plan_grantee")
    created = admin.post(
        f"{ADMIN}/subscriptions", json={"userId": grantee.id, "planId": "pro", "days": 30}
    )
    assert created.status_code == 201, created.text
    snapshot_before = created.json()["planName"]

    deleted = admin.delete(f"{ADMIN}/plans/pro")
    assert deleted.status_code == 204
    assert deleted.headers.get("X-Soft-Deleted") == "1"

    session.expire_all()
    row = billing_plans.get(session, "pro")
    assert row is not None and row.is_active == 0
    # 订阅与凭证的快照不受影响。
    refreshed = admin.get(f"{ADMIN}/subscriptions").json()["items"]
    assert refreshed[0]["planName"] == snapshot_before


def test_creating_a_plan_slugifies_the_name_and_rejects_collisions(
    auth_client, make_user, login_as
) -> None:  # noqa: ANN001
    admin = auth_client.__class__(auth_client.app)
    login_as(admin, make_user("plan_admin3", role="admin"))
    body = {
        "name": "Team Plan",
        "tier": 2,
        "priceCents": 25,
        "periodDays": 30,
        "dailyReportLimit": 50,
        "dailyDeepAskLimit": 100,
        "periodGrantReport": 0,
        "periodGrantDeepAsk": 0,
        "features": ["团队协作"],
    }
    first = admin.post(f"{ADMIN}/plans", json=body)
    assert first.status_code == 201, first.text
    assert first.json()["id"] == "team-plan"

    duplicate = admin.post(f"{ADMIN}/plans", json=body)
    assert duplicate.status_code == 409
    assert duplicate.json()["error"]["code"] == "plan_id_taken"

    # `free` 是保留字：slug 化撞上它也是 409（不是覆盖）。
    reserved = admin.post(f"{ADMIN}/plans", json={**body, "name": "Free"})
    assert reserved.status_code == 409


def test_historical_orders_keep_their_snapshot_after_a_price_change(
    auth_client, make_user, login_as, session
) -> None:  # noqa: ANN001
    """AC-301：改价后历史订单的 `amount_cents` 与快照金额不变（D-28-11）。"""
    admin = auth_client.__class__(auth_client.app)
    login_as(admin, make_user("plan_admin4", role="admin"))
    buyer = make_user("plan_buyer")
    buyer_client = auth_client.__class__(auth_client.app)
    login_as(buyer_client, buyer)

    order = buyer_client.post("/api/v1/billing/orders", json={"planId": "basic", "kind": "subscribe"})
    assert order.status_code == 201, order.text
    assert order.json()["amountCents"] == 10

    assert admin.patch(f"{ADMIN}/plans/basic", json={"priceCents": 99}).status_code == 200

    session.expire_all()
    from app.models import PaymentOrder

    row = session.get(PaymentOrder, order.json()["orderId"])
    assert row is not None
    assert row.amount_cents == 10
    assert billing_plans.loads_snapshot(row.plan_snapshot_json)["priceCents"] == 10


def test_unknown_plan_is_a_404(auth_client, make_user, login_as) -> None:  # noqa: ANN001
    admin = auth_client.__class__(auth_client.app)
    login_as(admin, make_user("plan_admin5", role="admin"))
    response = admin.patch(f"{ADMIN}/plans/nope", json={"priceCents": 1})
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "plan_not_found"


def test_free_plan_cannot_be_deleted(auth_client, make_user, login_as) -> None:  # noqa: ANN001
    admin = auth_client.__class__(auth_client.app)
    login_as(admin, make_user("plan_admin6", role="admin"))
    response = admin.delete(f"{ADMIN}/plans/free")
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "free_plan_locked"


def test_plan_out_marks_free_and_zero_price_as_unpurchasable(auth_client) -> None:  # noqa: ANN001
    """定价页的 `purchasable` 由服务端判定：`free` 不可买，其余三档可买。"""
    items = auth_client.get("/api/v1/billing/plans").json()["items"]
    by_id = {item["id"]: item for item in items}
    assert by_id["free"]["purchasable"] is False
    for plan_id in ("basic", "pro", "enterprise"):
        assert by_id[plan_id]["purchasable"] is True


def test_credit_order_requires_a_purchasable_pack(auth_client, make_user, login_as) -> None:  # noqa: ANN001
    """AC-307d：`kind='credit'` 指向没有赠送额度的套餐 → `422 plan_not_purchasable`。"""
    buyer = make_user("credit_buyer")
    client = auth_client.__class__(auth_client.app)
    login_as(client, buyer)
    # `basic` 有价格但没有周期赠送 ⇒ 不能当额度包卖。
    response = client.post("/api/v1/billing/orders", json={"planId": "basic", "kind": "credit"})
    assert response.status_code == 422, response.text
    assert response.json()["error"]["code"] == "plan_not_purchasable"
    # `free` 也一样（价格 0 已经在规则 2 被挡）。
    free = client.post("/api/v1/billing/orders", json={"planId": "free", "kind": "subscribe"})
    assert free.status_code == 422


def test_plan_id_is_never_null_on_orders(session) -> None:  # noqa: ANN001
    """AC-307d 的第二半：`payment_orders.plan_id` 有 NOT NULL（迁移与模型都声明）。"""
    from app.models import PaymentOrder

    column = PaymentOrder.__table__.c.plan_id
    assert column.nullable is False


def test_service_exposes_the_plan_resolver_fallback(session) -> None:  # noqa: ANN001
    """套餐被删后 `resolve_for_entitlement` 回落到兜底常量，不会抛错。"""
    resolved = billing_plans.resolve_for_entitlement(session, "does-not-exist")
    assert resolved.id == billing_plans.FREE_PLAN_ID


def test_orders_disabled_switch_blocks_new_orders(auth_client, make_user, login_as, session) -> None:  # noqa: ANN001
    """AC-303：`billing.orders_enabled=0` → `503 billing_disabled`；恢复后同请求成功。"""
    from app.services import settings_service

    buyer = make_user("switch_buyer")
    client = auth_client.__class__(auth_client.app)
    login_as(client, buyer)
    settings_service.set_str(session, settings_service.KEY_BILLING_ORDERS_ENABLED, "0")
    session.commit()

    blocked = client.post("/api/v1/billing/orders", json={"planId": "basic", "kind": "subscribe"})
    assert blocked.status_code == 503
    assert blocked.json()["error"]["code"] == "billing_disabled"

    settings_service.set_str(session, settings_service.KEY_BILLING_ORDERS_ENABLED, "1")
    session.commit()
    ok = client.post("/api/v1/billing/orders", json={"planId": "basic", "kind": "subscribe"})
    assert ok.status_code == 201, ok.text


def test_plan_not_found_when_inactive(auth_client, make_user, login_as, session) -> None:  # noqa: ANN001
    """下架套餐不可购买（`404 plan_not_found`）。"""
    buyer = make_user("inactive_buyer")
    client = auth_client.__class__(auth_client.app)
    login_as(client, buyer)
    plan = billing_plans.get(session, "basic")
    plan.is_active = 0
    session.commit()
    response = client.post("/api/v1/billing/orders", json={"planId": "basic", "kind": "subscribe"})
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "plan_not_found"


def test_plans_endpoint_hides_inactive_rows(auth_client, session) -> None:  # noqa: ANN001
    billing_plans.get(session, "pro").is_active = 0
    session.commit()
    items = auth_client.get("/api/v1/billing/plans").json()["items"]
    assert "pro" not in {item["id"] for item in items}


def test_snapshot_round_trip_keeps_chinese_readable(session) -> None:  # noqa: ANN001
    """快照落库用 `ensure_ascii=False`：中文在库里可读（运维直接 SQL 查也能看懂）。"""
    plan = billing_plans.get(session, "pro")
    raw = billing_plans.dumps_snapshot(plan)
    assert "高级版" in raw
    assert billing_plans.loads_snapshot(raw)["name"] == "高级版"


def test_features_of_survives_corrupt_json(session) -> None:  # noqa: ANN001
    """`features_json` 脏数据不该让接口 500（展示字段）。"""
    plan = billing_plans.get(session, "basic")
    plan.features_json = "not-json"
    session.commit()
    assert billing_plans.features_of(plan) == ()


def test_receipt_checksum_is_derived_not_stored(session) -> None:  # noqa: ANN001
    """校验码由 `(subscription_id, period_end)` 推导：同样的输入必得同样的 12 位。"""
    from app.services import billing_entitlements

    first = billing_entitlements.receipt_checksum("sub_1", "2026-12-31T15:59:59Z")
    second = billing_entitlements.receipt_checksum("sub_1", "2026-12-31T15:59:59Z")
    assert first == second and len(first) == 12
    assert first != billing_entitlements.receipt_checksum("sub_1", "2027-01-31T15:59:59Z")


def test_billing_service_re_exports_the_error_taxonomy() -> None:
    """附录 A 的错误码必须都是稳定的 `AppError` 子类（更名等同破坏性变更）。"""
    for name in ("billing_disabled", "plan_not_found", "mock_pay_forbidden", "order_not_found"):
        assert name in {cls.code for cls in _all_error_classes()}


def _all_error_classes() -> list[type]:
    from app.errors import AppError

    seen: list[type] = []
    stack = [AppError]
    while stack:
        cls = stack.pop()
        for sub in cls.__subclasses__():
            seen.append(sub)
            stack.append(sub)
    return seen
