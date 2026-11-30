"""套餐能力闸门与计费迭代 2 新增接口（spec §28.10，AC-334~AC-362b 的 API 半边）。

这个文件守的是本轮**唯一真正改变用户行为**的改动：`require_feature()`。
它最危险的失败形态不是"报错"，而是"所有人都被拦住"或"所有人都放行"——
两种都不会抛异常，只会安静地做错事。所以这里每一层都写成可判定的等式：

* **第 0 层**（P1-5）：未知能力一律 `False`，**含** `admin` —— 否则默认拒绝形同虚设。
* **第 1 层**（AC-353）：员工短路，与 `quota_service.effective_limit` 的第 2 层对称。
* **第 2/3 层**（AC-351/352/354）：`free` 拒绝、`basic` 起放行、过期按 `free`。
* **`cap:` 命名空间**（P0-1）：中文散文不产生 name，否则闸门上线即全站禁止导出。
"""

from __future__ import annotations

from datetime import timedelta

import pytest
from sqlalchemy import select

from app.db.base import iso
from app.models import Plan, Subscription
from app.security import clock
from app.security.principal import user_principal
from app.services import billing_entitlements, billing_plans, report_service

ORDERS = "/api/v1/billing/orders"
BALANCE = "/api/v1/billing/balance"
ADMIN = "/api/v1/admin/billing"


@pytest.fixture()
def seeded_report(auth_client, sample_report):  # noqa: ANN001, ANN201
    """一标的 + 两个版本的报告（只经服务层，不依赖 `test_reports_api` 的模块级夹具）。

    导出闸门的五条用例都需要一份**真实存在**的报告：闸门在 `ReportNotFound`
    **之前**执行，所以如果报告不存在，这些用例会拿到 404 而不是在测 403/200。
    """
    from app.db.session import SessionLocal
    from app.models import Instrument

    instrument = auth_client.post("/api/v1/symbols/resolve", json={"query": "600519"}).json()[
        "instrument"
    ]
    session = SessionLocal()
    try:
        row = session.get(Instrument, instrument["id"])
        first = report_service.create_version(
            session, row, sample_report, status="ready", quality={"groundedRatio": 0.95}
        )
        second = report_service.create_version(
            session, row, sample_report, status="ready", quality={"groundedRatio": 0.97}
        )
        return {"instrument": instrument, "first": first.id, "second": second.id}
    finally:
        session.close()


def _principal_of(record):  # noqa: ANN001, ANN201
    return user_principal(
        user_id=record.id,
        username=record.username,
        role=record.role,
        session_id=None,
        must_change_password=False,
    )


def _subscribe(session, user_id: str, plan_id: str, *, days: int = 30, status: str = "active") -> Subscription:  # noqa: ANN001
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
        period_end=iso(now + timedelta(days=days)),
        order_id=None,
        created_at=iso(now),
        updated_at=iso(now),
    )
    session.add(row)
    session.commit()
    return row


def _buyer(auth_client, make_user, login_as, name: str, *, role: str = "user"):  # noqa: ANN001, ANN202
    record = make_user(name, role=role)
    client = auth_client.__class__(auth_client.app)
    login_as(client, record)
    return record, client


# ── 解析层：cap: 命名空间（AC-349 / AC-350 / P0-1）───────────────────────────


def test_parse_features_only_honours_the_cap_prefix() -> None:
    """AC-349：中文散文不产生 name；`cap:export` / `cap:concurrency:2` 才参与授权。

    没有这条规则时，`has_feature('export')` 会对**所有**套餐返回 False，
    加闸门就等于全站禁止导出（连已付费用户一起禁掉）—— P0-1 的原样。
    """
    parsed = billing_entitlements.parse_features(
        ["每日 3 次研究报告", "cap:export", "cap:concurrency:2", "导出 HTML / Markdown"]
    )
    assert parsed.names == {"export", "concurrency"}
    assert dict(parsed.limits) == {"concurrency": 2}


def test_parse_features_degrades_instead_of_raising() -> None:
    """AC-350：带值解析失败不抛异常（一个写错的字符串不该让定价页 500）。"""
    parsed = billing_entitlements.parse_features(["cap:concurrency:abc"])
    assert "concurrency" in parsed.names
    assert "concurrency" not in parsed.limits


def test_parse_features_ignores_a_bare_name_without_the_prefix() -> None:
    """裸名 `export`（没有 `cap:`）也不算能力：它是**文案**，不是授权。"""
    assert billing_entitlements.parse_features(["export"]).names == frozenset()


# ── 判定层：四层优先级（AC-336b / AC-349b / AC-353 / AC-354）──────────────────


def test_paid_tiers_have_export_and_free_does_not(session, make_user) -> None:  # noqa: ANN001
    """AC-336b：三档付费套餐 `export` 为真、`free` 为假 —— 闸门的方向正确性锚点。"""
    record = make_user("gate_matrix")
    assert billing_entitlements.has_feature(session, record.id, "export") is False
    for plan_id in ("basic", "pro", "enterprise"):
        _subscribe(session, record.id, plan_id)
        assert billing_entitlements.has_feature(session, record.id, "export") is True, plan_id
        session.query(Subscription).delete()
        session.commit()


def test_unknown_feature_is_denied_even_for_an_admin(session, make_user) -> None:  # noqa: ANN001
    """AC-349b：第 0 层先于员工短路 —— 拼错的能力名对管理员也是 `False`。

    没有这一层时，`admin` 问 `has_feature('bogus')` 会因"员工恒 True"得到 `True`，
    "默认拒绝"就成了摆设。用 `admin` 而不是 `root`：后者由应用启动时的 bootstrap
    创建，而这条用例只测服务层判定，不该依赖一次 HTTP 会话。
    """
    admin = make_user("gate_unknown_admin", role="admin")
    assert billing_entitlements.has_feature(session, admin.id, "bogus") is False
    # 对照：已知能力对员工恒为真（第 1 层的短路仍然有效）。
    assert billing_entitlements.has_feature(session, admin.id, "export") is True


def test_concurrency_limit_follows_the_plan(session, make_user) -> None:  # noqa: ANN001
    """`concurrency` 的每用户上限：free/basic=1（默认），pro/enterprise=2。"""
    record = make_user("conc_limit")
    assert billing_entitlements.feature_limit(session, record.id, "concurrency", 1) == 1
    _subscribe(session, record.id, "pro")
    assert billing_entitlements.feature_limit(session, record.id, "concurrency", 1) == 2


# ── 强制层：导出闸门（AC-351 / AC-352 / AC-351c）───────────────────────────


def test_free_user_export_is_403_with_the_upgrade_target(
    auth_client, make_user, login_as, session, seeded_report
) -> None:  # noqa: ANN001
    """AC-351：free 用户导出 → 403 `feature_not_in_plan`，`requiredPlanId == 'basic'`。

    升级目标由 `billing_plans.first_plan_with_feature()` **推导**而不是硬编码：
    管理员新建一档含 `cap:export` 的套餐后，引导会自动跟着变。
    """
    _record, client = _buyer(auth_client, make_user, login_as, "gate_free")
    response = client.get(f"/api/v1/reports/{seeded_report['second']}/export?format=html")
    assert response.status_code == 403, response.text
    error = response.json()["error"]
    assert error["code"] == "feature_not_in_plan"
    assert error["detail"]["feature"] == "export"
    assert error["detail"]["planId"] == "free"
    assert error["detail"]["requiredPlanId"] == "basic"


def test_basic_user_export_succeeds(auth_client, make_user, login_as, session, seeded_report) -> None:  # noqa: ANN001
    """AC-352：basic 用户同一请求 → 200（**这是 P0-1 的验收点**）。"""
    record, client = _buyer(auth_client, make_user, login_as, "gate_basic")
    _subscribe(session, record.id, "basic")
    response = client.get(f"/api/v1/reports/{seeded_report['second']}/export?format=html")
    assert response.status_code == 200, response.text
    assert response.headers["content-type"].startswith("text/html")


def test_guest_export_is_403_not_500(auth_client, seeded_report) -> None:  # noqa: ANN001
    """AC-351c：guest 不 500、不静默放行 —— 403 且 `planId == 'free'`。"""
    guest = auth_client.__class__(auth_client.app)
    response = guest.get(f"/api/v1/reports/{seeded_report['second']}/export?format=html")
    assert response.status_code == 403, response.text
    error = response.json()["error"]
    assert error["code"] == "feature_not_in_plan"
    assert error["detail"]["planId"] == "free"


def test_admin_without_a_subscription_can_still_export(
    auth_client, make_user, login_as, seeded_report
) -> None:  # noqa: ANN001
    """AC-353：员工短路（与 `effective_limit` 第 2 层对称）—— 没订阅也能导出。"""
    _record, client = _buyer(auth_client, make_user, login_as, "gate_admin", role="admin")
    response = client.get(f"/api/v1/reports/{seeded_report['second']}/export?format=html")
    assert response.status_code == 200, response.text


def test_an_expired_subscription_falls_back_to_free(
    auth_client, make_user, login_as, session, seeded_report
) -> None:  # noqa: ANN001
    """AC-354：`period_end` 已过但 `status` 仍 active → 导出 403（惰性判定对能力同样生效）。"""
    record, client = _buyer(auth_client, make_user, login_as, "gate_expired")
    _subscribe(session, record.id, "basic", days=-1)
    response = client.get(f"/api/v1/reports/{seeded_report['second']}/export?format=html")
    assert response.status_code == 403, response.text
    assert response.json()["error"]["code"] == "feature_not_in_plan"


# ── 数据模型：kind 与额度包种子（AC-334 / AC-335 / AC-336）──────────────────


def test_plans_carry_the_kind_column_and_the_packs_have_no_daily_quota(session) -> None:  # noqa: ANN001
    """AC-334 / AC-335：`kind` 列存在；3 个额度包 `daily_*` 全 0 且**不含** `cap:` 项。

    额度包不授予能力（`features_json` 里没有任何 `cap:`）—— 它买的是次数，不是资格。
    """
    packs = list(
        session.execute(select(Plan).where(Plan.kind == "credit")).scalars()
    )
    assert {pack.id for pack in packs} == {"credit-10", "credit-25", "credit-70"}
    for pack in packs:
        assert (pack.daily_report_limit, pack.daily_deep_ask_limit) == (0, 0)
        parsed = billing_entitlements.parse_features(
            billing_entitlements.billing_plans.features_of(pack)
        )
        assert parsed.names == frozenset(), pack.id


def test_pro_plan_dropped_the_unimplemented_priority_queue(session) -> None:  # noqa: ANN001
    """AC-336：`pro` 不再写「优先队列」（代码里从来没有队列），且含 `cap:concurrency:2`。"""
    pro = session.get(Plan, "pro")
    assert pro is not None
    features = billing_entitlements.billing_plans.features_of(pro)
    assert not any("优先队列" in item for item in features)
    parsed = billing_entitlements.parse_features(features)
    assert "concurrency" in parsed.names
    assert dict(parsed.limits)["concurrency"] == 2


# ── 订单 kind 一致性（AC-337 / AC-338 / AC-338b）───────────────────────────


def test_a_credit_pack_cannot_be_bought_as_a_subscription(auth_client, make_user, login_as) -> None:  # noqa: ANN001
    """AC-337：`{planId:'credit-25', kind:'subscribe'}` → 422，且不建订阅行。"""
    _record, client = _buyer(auth_client, make_user, login_as, "kind_mismatch_1")
    response = client.post(ORDERS, json={"planId": "credit-25", "kind": "subscribe"})
    assert response.status_code == 422, response.text
    assert response.json()["error"]["code"] == "plan_not_purchasable"


def test_a_subscription_cannot_be_bought_as_a_credit_pack(auth_client, make_user, login_as) -> None:  # noqa: ANN001
    """AC-338：`{planId:'pro', kind:'credit'}` → 422 **只有** kind 一致性判断能拦住它。

    用 `pro`（`grant_report=50>0`）是关键：旧校验全部通过，把新增的 kind 判断整段
    删掉这条就会变 201 —— 这才是对 G-1b（0.1 元买一条订阅）有鉴别力的用例。
    `basic` 在 kind 判断**之前**就因 `grant=0` 被 422，测不到这个洞（AC-338b）。
    """
    _record, client = _buyer(auth_client, make_user, login_as, "kind_mismatch_2")
    response = client.post(ORDERS, json={"planId": "pro", "kind": "credit"})
    assert response.status_code == 422, response.text
    assert response.json()["error"]["code"] == "plan_not_purchasable"


def test_basic_as_a_credit_pack_is_422_by_the_grant_rule(auth_client, make_user, login_as) -> None:  # noqa: ANN001
    """AC-338b：`basic` 的 422 由 grant 校验承担，**不覆盖** kind（仅防回退）。"""
    _record, client = _buyer(auth_client, make_user, login_as, "kind_mismatch_3")
    response = client.post(ORDERS, json={"planId": "basic", "kind": "credit"})
    assert response.status_code == 422, response.text
    assert response.json()["error"]["code"] == "plan_not_purchasable"


def test_a_credit_pack_order_carries_its_price(auth_client, make_user, login_as) -> None:  # noqa: ANN001
    """AC-339：`{planId:'credit-25', kind:'credit'}` → 201，金额 = **20** 分。

    ★实施期发现的方案缺陷（I-28-15）：spec 的 AC-339 原文写 `amountCents == 2000`，
    而同一份文档 §28.10.5 的种子表写着 `credit-25` = **20 分**（0.2 元）。两者不可能
    同时成立，而"价格必须等于需求原文的 0.1/0.2/0.5 元"是硬约束（10/20/50 分）。
    因此以种子表为准，AC-339 的 2000 是笔误。这条用例断言的是"金额只从库里取"，
    而不是那个具体数字本身。
    """
    _record, client = _buyer(auth_client, make_user, login_as, "kind_ok")
    response = client.post(ORDERS, json={"planId": "credit-25", "kind": "credit"})
    assert response.status_code == 201, response.text
    assert response.json()["amountCents"] == 20


# ── 余额接口（AC-361b / P1-8）───────────────────────────────────────────────


def test_balance_reflects_a_credit_purchase(auth_client, make_user, login_as, session) -> None:  # noqa: ANN001
    """AC-361b：充值支付后 `GET /billing/balance` 的两项余额等于额度包面额。

    这是"充值完能看见东西"的唯一反馈：`EntitlementOut` 里没有任何 bonus 字段，
    没有这条接口余额卡只能显示硬编码的 0。
    """
    record, client = _buyer(auth_client, make_user, login_as, "balance_buyer")
    order = client.post(ORDERS, json={"planId": "credit-25", "kind": "credit"}).json()
    assert client.post(f"{ORDERS}/{order['orderId']}/mock-pay").status_code == 200

    response = client.get(BALANCE)
    assert response.status_code == 200, response.text
    assert response.headers["cache-control"] == "no-store"
    body = response.json()
    assert body["report"] == 25
    assert body["deepAsk"] == 60
    assert {row["reason"] for row in body["byReason"]} == {"credit_purchase"}


def test_guest_cannot_read_a_balance(auth_client) -> None:
    """`billing.subscribe` 只授予 user：游客 → 401。"""
    guest = auth_client.__class__(auth_client.app)
    assert guest.get(BALANCE).status_code == 401


# ── 展示出口：`cap:` 记号不得上 wire（R5-1 的护栏，方案 A′）────────────────────


def _all_features(payload: dict) -> list[str]:  # noqa: ANN001
    """把套餐列表里所有 `features` 摊平成一个列表（便于逐项判定）。"""
    return [item for plan in payload["items"] for item in plan.get("features") or []]


def test_plans_endpoint_hides_the_capability_tokens(auth_client) -> None:  # noqa: ANN001
    """R5-1：`GET /billing/plans` 的每一项 features 都不得以 `cap:` 开头。

    这是定价页（含 SSR 与 RSC 飞行数据）的**唯一**数据来源，过滤必须发生在服务端；
    `web/components/billing/PlanCards.tsx` 的 `isDisplayFeature` 只是第二道护栏。
    """
    body = auth_client.get("/api/v1/billing/plans").json()
    tokens = [item for item in _all_features(body) if item.strip().startswith("cap:")]
    assert tokens == [], f"定价页仍在渲染授权记号：{tokens}"

    # 防过滤误伤：免费档的 features 仍是「人读文案」，且它本来就**没有** export 能力。
    # 若有人把过滤写成了"整段清空"或"顺手把 cap: 也当文案留下"，这条会先响。
    by_id = {item["id"]: item for item in body["items"]}
    assert by_id["free"]["features"], "免费档的展示文案被过滤空了"
    assert all("导出" not in item for item in by_id["free"]["features"])


def test_hiding_the_tokens_does_not_revoke_the_entitlement(session) -> None:  # noqa: ANN001
    """授权不变性：`parse_features(features_of(pro))` 仍须认出 export 与并发 2。

    这条钉住「过滤只发生在展示出口」—— 若有人图省事改 `features_of()`，上面那条
    用例照样通过，而这里立刻失败：那等于把付费用户的导出能力一起过滤掉。
    """
    pro = session.get(Plan, "pro")
    assert pro is not None
    parsed = billing_entitlements.parse_features(
        billing_plans.features_of(pro)
    )
    assert parsed.has("export") is True
    assert dict(parsed.limits)["concurrency"] == 2


def test_the_admin_plan_editor_keeps_the_capability_tokens(
    auth_client, make_user, login_as, session
) -> None:  # noqa: ANN001
    """P0 护栏：后台读‑写往返之后 `cap:` 记号必须仍在库里。

    `BillingPlansPanel` 把 `GET /admin/billing/plans` 的 features 灌进可编辑框，
    保存时原样 PATCH 回来，而 `patch_plan()` 用 `dumps_features` **整体覆盖**
    `features_json`。所以一旦有谁"为了统一"在 `admin_billing.py::_plan_row` 里也套上
    展示过滤，管理员下次保存任何套餐都会永久抹掉 `cap:export` ⇒ 全站付费用户导出
    403 `feature_not_in_plan`，且无报错、无审计痕迹。这条用例就是拦住那次改动。
    """
    admin = auth_client.__class__(auth_client.app)
    login_as(admin, make_user("plan_editor_guard", role="admin"))

    rows = admin.get(f"{ADMIN}/plans").json()["items"]
    pro_row = next(row for row in rows if row["id"] == "pro")
    assert "cap:export" in pro_row["features"], "后台必须能看见并编辑授权记号"
    assert "cap:concurrency:2" in pro_row["features"]

    # 复刻 `BillingPlansPanel` 的真实保存：编辑器把 GET 回来的 features 原样
    # 灌进文本框，`mutationFn` 再把整串 split('\n') 后**整体**放进 PATCH body
    # （BillingPlansPanel.tsx:113-129）。这里价格沿用原值（不制造额外变更），
    # 只把 features 照发 —— 只有当后台出口被过滤过时，这次"普通保存"才会把
    # 记号抹掉。
    patched = admin.patch(
        f"{ADMIN}/plans/pro",
        json={"priceCents": 20, "features": pro_row["features"]},
    )
    assert patched.status_code == 200, patched.text

    session.expire_all()
    stored = billing_plans.features_of(session.get(Plan, "pro"))
    assert "cap:export" in stored, "保存套餐把授权记号抹掉了（P0 授权撤销）"
    assert "cap:concurrency:2" in stored
    assert billing_entitlements.parse_features(stored).has("export") is True


def test_my_entitlement_hides_the_capability_tokens(auth_client, make_user, login_as, session) -> None:  # noqa: ANN001
    """同批收口：付费用户 `GET /billing/me` 的 features 也不得含 `cap:`。

    泄漏出口不止定价页 —— `_entitlement_out` 原本把 `entitlement.features` 原样上抛，
    而它的值正是 `features_of(plan)`。契约脏字段迟早会被下一个消费方渲染出来。
    """
    record = make_user("me_feature_buyer")
    client = auth_client.__class__(auth_client.app)
    login_as(client, record)
    _subscribe(session, record.id, "pro")

    body = client.get("/api/v1/billing/me").json()
    assert body["planId"] == "pro", body
    assert [item for item in body["features"] if item.strip().startswith("cap:")] == []
    # 人读文案仍然在：过滤不能把整段 features 清空。
    assert any("导出" in item for item in body["features"])
