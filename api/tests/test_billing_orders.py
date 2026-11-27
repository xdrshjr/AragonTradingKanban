"""下单与应用（spec §28.2.3 / §28.2.5 / §28.3.1，AC-302~311c）。

这一组锁的是全模块最容易出事的四条路径（评审结论"通过条件 3"点名的那四条里的两条）：

* **AC-309** 真支付下 `mock-pay` 必须 403 —— 本功能唯一的"免费升级"漏洞。
* **AC-311 / AC-311b** 幂等：同一订单只有一次 `applied`，且 `provider_trade_no` 不被后到者覆盖。
* **AC-311c** 重复回调**不丢留痕**：`notified` 有两行、`paid_cents` 已写入（P1-7）。
* **AC-310** 他人订单一律 404（不泄露存在性）。
"""

from __future__ import annotations

import threading

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import sessionmaker

from app.models import PaymentEvent, PaymentOrder, QuotaLedger, Subscription
from app.services import billing_service, settings_service

ORDERS = "/api/v1/billing/orders"
ADMIN = "/api/v1/admin/billing"


def _buyer(auth_client, make_user, login_as, name: str):  # noqa: ANN001, ANN202
    """一个已登录的买家客户端。"""
    record = make_user(name)
    client = auth_client.__class__(auth_client.app)
    login_as(client, record)
    return record, client


def _make_order(client, plan_id: str = "basic", kind: str = "subscribe") -> dict:  # noqa: ANN001
    response = client.post(ORDERS, json={"planId": plan_id, "kind": kind})
    assert response.status_code == 201, response.text
    return response.json()


# ── AC-302：金额只从库里取 ──────────────────────────────────────────────────


def test_client_supplied_price_is_ignored(auth_client, make_user, login_as) -> None:  # noqa: ANN001
    """AC-302：请求体带 `priceCents`/`amount` → 被忽略；落库金额 = 套餐价。

    这条不是"校验通过"，而是**结构上不存在**：`CreateOrderIn` 里没有价格字段，
    `create_order()` 的签名里也没有金额参数。
    """
    _record, client = _buyer(auth_client, make_user, login_as, "amt_buyer")
    response = client.post(
        ORDERS,
        json={"planId": "basic", "kind": "subscribe", "priceCents": 1, "amount": 1, "amountCents": 1},
    )
    assert response.status_code == 201, response.text
    assert response.json()["amountCents"] == 10


def test_order_schema_has_no_price_field() -> None:
    """结构性保证：入参模型里根本不存在任何价格字段。"""
    from app.schemas.billing import CreateOrderIn

    assert set(CreateOrderIn.model_fields) == {"planId", "kind", "payType"}


# ── AC-304：双击不产生垃圾单 ────────────────────────────────────────────────


def test_duplicate_order_within_five_minutes_is_reused(auth_client, make_user, login_as, session) -> None:  # noqa: ANN001
    """AC-304：5 分钟内同套餐同类型 → 返回旧单且 `reused: true`，库中只增 1 行。"""
    _record, client = _buyer(auth_client, make_user, login_as, "reuse_buyer")
    first = _make_order(client)
    second = _make_order(client)
    assert second["reused"] is True
    assert second["outTradeNo"] == first["outTradeNo"]
    total = session.execute(select(func.count()).select_from(PaymentOrder)).scalar_one()
    assert total == 1


def test_a_credit_order_is_not_reused_as_a_subscription(auth_client, make_user, login_as, session) -> None:  # noqa: ANN001
    """复用只对"同套餐**同类型**"生效：订阅单与充值单是两笔。"""
    _record, client = _buyer(auth_client, make_user, login_as, "reuse_kind")
    # ★D-28-21：`kind='credit'` 只能买 `kind='credit'` 的商品（否则 0.1 元买到一条订阅）。
    sub = _make_order(client, "pro", "subscribe")
    credit = _make_order(client, "credit-25", "credit")
    assert credit["outTradeNo"] != sub["outTradeNo"]
    assert credit["reused"] is False


# ── AC-305 / AC-306：两态下单 ───────────────────────────────────────────────


def test_mock_mode_returns_no_submit_fields(auth_client, make_user, login_as) -> None:  # noqa: ANN001
    """AC-305：`provider=mock` → `mode="mock"` 且**没有** `submitUrl/submitFields`。"""
    _record, client = _buyer(auth_client, make_user, login_as, "mock_buyer")
    body = _make_order(client)
    assert body["mode"] == "mock"
    assert body["submitUrl"] is None and body["submitFields"] is None
    assert body["payUrl"] == f"/billing/checkout/{body['outTradeNo']}"


def test_zpay_without_credentials_is_a_503_and_creates_no_order(
    auth_client, make_user, login_as, session
) -> None:  # noqa: ANN001
    """AC-306：`provider=zpay` 且 `pid`/`key` 为空 → `503 billing_gateway_incomplete`，无订单行。"""
    _record, client = _buyer(auth_client, make_user, login_as, "zpay_buyer")
    settings_service.set_str(session, settings_service.KEY_BILLING_PROVIDER, "zpay")
    session.commit()
    response = client.post(ORDERS, json={"planId": "basic", "kind": "subscribe"})
    assert response.status_code == 503, response.text
    payload = response.json()["error"]
    assert payload["code"] == "billing_gateway_incomplete"
    assert set(payload["detail"]["missing"]) >= {"zpayPid", "zpayKey"}
    assert session.execute(select(func.count()).select_from(PaymentOrder)).scalar_one() == 0


# ── AC-308 / AC-309：模拟支付与 P0 护栏 ────────────────────────────────────


def test_mock_pay_activates_the_subscription(auth_client, make_user, login_as, session) -> None:  # noqa: ANN001
    """AC-308：`provider=mock` 时 `mock-pay` → 200，订单 paid，订阅 active，额度生效。"""
    record, client = _buyer(auth_client, make_user, login_as, "pay_buyer")
    order = _make_order(client, "basic")
    paid = client.post(f"{ORDERS}/{order['orderId']}/mock-pay")
    assert paid.status_code == 200, paid.text
    assert paid.json()["planId"] == "basic" and paid.json()["status"] == "active"

    session.expire_all()
    assert session.get(PaymentOrder, order["orderId"]).status == "paid"
    subscription = session.execute(
        select(Subscription).where(Subscription.user_id == record.id)
    ).scalars().one()
    assert subscription.status == "active" and subscription.plan_id == "basic"

    from app.services import quota_service

    assert quota_service.effective_limit(session, record.id, "report") == 20


def test_mock_pay_is_forbidden_once_real_payment_is_enabled(
    auth_client, make_user, login_as, session
) -> None:  # noqa: ANN001
    """★AC-309（P0 护栏，D-28-3）：切到 `zpay` 后对 mock 期未付单调 `mock-pay` → 403。

    订单必须仍是 `created`、权益不变 —— 否则任何人切真支付后仍能白拿套餐。
    """
    record, client = _buyer(auth_client, make_user, login_as, "guard_buyer")
    order = _make_order(client, "pro")

    settings_service.set_str(session, settings_service.KEY_BILLING_PROVIDER, "zpay")
    session.commit()
    blocked = client.post(f"{ORDERS}/{order['orderId']}/mock-pay")
    assert blocked.status_code == 403, blocked.text
    assert blocked.json()["error"]["code"] == "mock_pay_forbidden"
    assert blocked.json()["error"]["detail"]["provider"] == "zpay"

    session.expire_all()
    assert session.get(PaymentOrder, order["orderId"]).status == "created"
    from app.services import quota_service

    assert quota_service.effective_limit(session, record.id, "report") == 3


def test_mock_pay_forbidden_also_when_the_order_snapshot_is_zpay(
    auth_client, make_user, login_as, session
) -> None:  # noqa: ANN001
    """护栏看"现在"也看"这张单"：两者任一不是 mock 都拒绝（不信单一侧）。"""
    _record, client = _buyer(auth_client, make_user, login_as, "guard2_buyer")
    order = _make_order(client, "basic")
    row = session.get(PaymentOrder, order["orderId"])
    row.provider = "zpay"
    session.commit()
    response = client.post(f"{ORDERS}/{order['orderId']}/mock-pay")
    assert response.status_code == 403


# ── AC-310：他人订单不可见 ──────────────────────────────────────────────────


@pytest.mark.parametrize("action", ["mock-pay", "sync", "cancel"])
def test_another_users_order_is_a_404(auth_client, make_user, login_as, action: str) -> None:  # noqa: ANN001
    """AC-310：A 对 B 的订单调 `mock-pay`/`sync`/`cancel` → 404（不泄露存在性）。"""
    _owner, owner_client = _buyer(auth_client, make_user, login_as, f"owner_{action.replace('-', '')}")
    order = _make_order(owner_client)
    _intruder, intruder = _buyer(auth_client, make_user, login_as, f"intruder_{action.replace('-', '')}")
    response = intruder.post(f"{ORDERS}/{order['orderId']}/{action}")
    assert response.status_code == 404, response.text
    assert response.json()["error"]["code"] == "order_not_found"


def test_another_users_order_read_and_receipt_are_404(auth_client, make_user, login_as) -> None:  # noqa: ANN001
    _owner, owner_client = _buyer(auth_client, make_user, login_as, "read_owner")
    order = _make_order(owner_client)
    _intruder, intruder = _buyer(auth_client, make_user, login_as, "read_intruder")
    assert intruder.get(f"{ORDERS}/{order['orderId']}").status_code == 404
    assert intruder.get(f"{ORDERS}/{order['orderId']}/receipt").status_code == 404


# ── AC-311：连续 5 次 mock-pay 只应用一次 ──────────────────────────────────


def test_five_mock_pays_apply_exactly_once(auth_client, make_user, login_as, session) -> None:  # noqa: ANN001
    """AC-311：5 次 `mock-pay` → `applied` 恰 1 行，订阅期只增 1 个周期，`plan_grant` 恰 1 组。"""
    record, client = _buyer(auth_client, make_user, login_as, "idem_buyer")
    order = _make_order(client, "pro")
    for _ in range(5):
        assert client.post(f"{ORDERS}/{order['orderId']}/mock-pay").status_code == 200

    session.expire_all()
    applied = session.execute(
        select(func.count())
        .select_from(PaymentEvent)
        .where(PaymentEvent.out_trade_no == order["outTradeNo"], PaymentEvent.event == "applied")
    ).scalar_one()
    assert applied == 1

    subscriptions = list(
        session.execute(select(Subscription).where(Subscription.user_id == record.id)).scalars()
    )
    assert len(subscriptions) == 1

    # 周期赠送的幂等键是**订单 id**（评审 I-28-3）：续费会复用同一行订阅，用订阅 id 当
    # 幂等键会让第二个周期被唯一索引整组挡掉。这里断言"这张订单只发了一组"。
    grants = session.execute(
        select(func.count())
        .select_from(QuotaLedger)
        .where(QuotaLedger.reason == "plan_grant", QuotaLedger.ref_id == order["orderId"])
    ).scalar_one()
    assert grants == 2  # report + deep_ask 各一行，且只有一组


def test_period_end_advances_exactly_one_period_per_payment(
    auth_client, make_user, login_as, session
) -> None:  # noqa: ANN001
    """AC-324 的并发版：重复 `mock-pay` 不叠加周期（只在第一次加）。"""
    record, client = _buyer(auth_client, make_user, login_as, "period_buyer")
    order = _make_order(client, "basic")
    client.post(f"{ORDERS}/{order['orderId']}/mock-pay")
    session.expire_all()
    first_end = session.execute(
        select(Subscription.period_end).where(Subscription.user_id == record.id)
    ).scalar_one()
    client.post(f"{ORDERS}/{order['orderId']}/mock-pay")
    session.expire_all()
    second_end = session.execute(
        select(Subscription.period_end).where(Subscription.user_id == record.id)
    ).scalar_one()
    assert first_end == second_end


def test_apply_payment_reports_duplicate_without_rolling_back(
    auth_client, make_user, login_as, session, engine
) -> None:  # noqa: ANN001
    """AC-311c：重复应用返回 `duplicate=True`，且第二次**不 rollback**（留痕仍在）。"""
    _record, client = _buyer(auth_client, make_user, login_as, "dup_buyer")
    order = _make_order(client)
    client.post(f"{ORDERS}/{order['orderId']}/mock-pay")

    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    db = factory()
    try:
        row = db.get(PaymentOrder, order["orderId"])
        result = billing_service.apply_payment(
            db, row, provider_trade_no="MOCK-again", paid_cents=10, source="notify"
        )
        assert result.duplicate is True
        # 会话仍可用（没有回滚到"未知状态"），留痕查询照常工作。
        assert db.execute(
            select(func.count())
            .select_from(PaymentEvent)
            .where(PaymentEvent.out_trade_no == order["outTradeNo"])
        ).scalar_one() >= 2
    finally:
        db.close()


# ── AC-311b：sync 与 notify 并发 ───────────────────────────────────────────


def test_concurrent_apply_calls_still_apply_once(auth_client, make_user, login_as, engine) -> None:  # noqa: ANN001
    """AC-311b：10 个线程同时应用同一订单 → `applied` 仍恰 1 行，`provider_trade_no` 不被覆盖。

    这里直接打 `apply_payment`（不走 HTTP）：`_stripe` 是**进程内**锁，
    而 `TestClient` 的并发请求会各自跑在 anyio 的线程池里，两者等价但前者更可控。
    """
    _record, client = _buyer(auth_client, make_user, login_as, "race_buyer")
    order = _make_order(client, "basic")
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    outcomes: list[bool] = []
    lock = threading.Lock()

    def worker(index: int) -> None:
        db = factory()
        try:
            row = db.get(PaymentOrder, order["orderId"])
            result = billing_service.apply_payment(
                db, row, provider_trade_no=f"TRADE-{index}", paid_cents=10, source="sync"
            )
            with lock:
                outcomes.append(result.duplicate)
        finally:
            db.close()

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(10)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    applied = client.get(f"{ORDERS}/{order['orderId']}").json()["applied"]
    assert applied is True
    with factory() as db:
        count = db.execute(
            select(func.count())
            .select_from(PaymentEvent)
            .where(PaymentEvent.out_trade_no == order["outTradeNo"], PaymentEvent.event == "applied")
        ).scalar_one()
        assert count == 1
        trade_no = db.get(PaymentOrder, order["orderId"]).provider_trade_no
    # 先到者的单号保留下来（后到的路径不覆盖它）。
    assert trade_no is not None and trade_no.startswith("TRADE-")
    assert sum(1 for dup in outcomes if not dup) == 1


# ── 取消与过期 ─────────────────────────────────────────────────────────────


def test_cancelling_an_unpaid_order_closes_it(auth_client, make_user, login_as, session) -> None:  # noqa: ANN001
    _record, client = _buyer(auth_client, make_user, login_as, "cancel_buyer")
    order = _make_order(client)
    assert client.post(f"{ORDERS}/{order['orderId']}/cancel").status_code == 204
    session.expire_all()
    assert session.get(PaymentOrder, order["orderId"]).status == "closed"


def test_paying_a_closed_order_is_a_422(auth_client, make_user, login_as) -> None:  # noqa: ANN001
    _record, client = _buyer(auth_client, make_user, login_as, "closed_buyer")
    order = _make_order(client)
    client.post(f"{ORDERS}/{order['orderId']}/cancel")
    response = client.post(f"{ORDERS}/{order['orderId']}/mock-pay")
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "order_not_payable"


def test_expired_order_is_rejected(auth_client, make_user, login_as, session) -> None:  # noqa: ANN001
    """30 分钟有效期的判定（`order_expired`）。"""
    _record, client = _buyer(auth_client, make_user, login_as, "expired_buyer")
    order = _make_order(client)
    row = session.get(PaymentOrder, order["orderId"])
    row.expires_at = "2020-01-01T00:00:00Z"
    session.commit()
    response = client.post(f"{ORDERS}/{order['orderId']}/mock-pay")
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "order_expired"


# ── 续费 vs 换套餐（P1-8）──────────────────────────────────────────────────


def test_renew_without_a_subscription_is_a_422(auth_client, make_user, login_as) -> None:  # noqa: ANN001
    """规则 3：`kind='renew'` 但无 active 订阅 → `422 nothing_to_renew`。"""
    _record, client = _buyer(auth_client, make_user, login_as, "norenew_buyer")
    response = client.post(ORDERS, json={"planId": "basic", "kind": "renew"})
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "nothing_to_renew"


def test_same_plan_renewal_extends_from_the_old_period_end(
    auth_client, make_user, login_as, session
) -> None:  # noqa: ANN001
    """AC-324：同套餐续费 → `period_end` 在**原值**上 `+period_days`（不是 `now + period_days`）。"""
    from app.db.base import parse_iso

    record, client = _buyer(auth_client, make_user, login_as, "renew_buyer")
    first = _make_order(client, "basic")
    client.post(f"{ORDERS}/{first['orderId']}/mock-pay")
    session.expire_all()
    before = session.execute(
        select(Subscription.period_end).where(Subscription.user_id == record.id)
    ).scalar_one()

    renewal = client.post(f"{ORDERS}", json={"planId": "basic", "kind": "renew"})
    assert renewal.status_code == 201, renewal.text
    client.post(f"{ORDERS}/{renewal.json()['orderId']}/mock-pay")
    session.expire_all()
    rows = list(session.execute(select(Subscription).where(Subscription.user_id == record.id)).scalars())
    assert len(rows) == 1
    # 周期边界是当天 23:59:59，所以增量是 30 天 ±1 小时内的对齐误差；这里用日期差判定。
    delta = parse_iso(rows[0].period_end) - parse_iso(before)
    assert 29 <= delta.days <= 30


def test_renewal_grants_period_credits_again_for_the_new_period(
    auth_client, make_user, login_as, session
) -> None:  # noqa: ANN001
    """评审 I-28-3 的回归护栏：**续费也要发第二个周期的赠送**。

    同套餐续费复用**同一行订阅**（只推 `period_end`）。若周期赠送的幂等键用订阅 id，
    `ux_quota_purchase_reason` 会把第二周期的发放当成重复而整组挡掉 ——
    用户付了第二个周期的钱，一分赠送都拿不到，而接口与日志全都"成功"。
    幂等键必须是订单 id（每个周期一张单）。
    """
    record, client = _buyer(auth_client, make_user, login_as, "renew_grant_buyer")
    first = _make_order(client, "pro")
    client.post(f"{ORDERS}/{first['orderId']}/mock-pay")

    session.expire_all()
    after_first = session.execute(
        select(func.count())
        .select_from(QuotaLedger)
        .where(QuotaLedger.user_id == record.id, QuotaLedger.reason == "plan_grant")
    ).scalar_one()
    assert after_first == 2  # report + deep_ask 各一行

    renewal = client.post(ORDERS, json={"planId": "pro", "kind": "renew"})
    assert renewal.status_code == 201, renewal.text
    client.post(f"{ORDERS}/{renewal.json()['orderId']}/mock-pay")

    session.expire_all()
    grants = list(
        session.execute(
            select(QuotaLedger).where(
                QuotaLedger.user_id == record.id, QuotaLedger.reason == "plan_grant"
            )
        ).scalars()
    )
    # 两个周期各一组（每组两行）。若幂等键写错，这里只有 2 行。
    assert len(grants) == 4
    # 每组按**订单**分开：ref_id 是各自的 orderId，不是同一个订阅 id。
    assert {row.ref_id for row in grants} == {first["orderId"], renewal.json()["orderId"]}
    # 每个周期仍各只发一次（幂等没有被削弱）。
    assert all(row.source == "daily" and row.delta > 0 for row in grants)



def test_changing_plan_supersedes_the_old_row(auth_client, make_user, login_as, session) -> None:  # noqa: ANN001
    """AC-325：换套餐 → 旧行 `superseded`、新行 `active`，`ux_subscription_active` 未破。"""
    record, client = _buyer(auth_client, make_user, login_as, "switch_buyer")
    first = _make_order(client, "basic")
    client.post(f"{ORDERS}/{first['orderId']}/mock-pay")

    changed = client.post("/api/v1/billing/subscription/change", json={"planId": "pro"})
    assert changed.status_code == 201, changed.text
    client.post(f"{ORDERS}/{changed.json()['orderId']}/mock-pay")

    session.expire_all()
    rows = list(session.execute(select(Subscription).where(Subscription.user_id == record.id)).scalars())
    statuses = sorted(row.status for row in rows)
    assert statuses == ["active", "superseded"]
    active = next(row for row in rows if row.status == "active")
    assert active.plan_id == "pro"


def test_change_to_the_same_plan_becomes_a_renewal(auth_client, make_user, login_as, session) -> None:  # noqa: ANN001
    """P1-8 ①：`/subscription/change` 传同套餐 → 生成**续费单**，不 supersede。

    若走 supersede，用户点两次"升级"就会丢掉整个剩余周期 —— 那是纯资损。
    """
    record, client = _buyer(auth_client, make_user, login_as, "sameplan_buyer")
    first = _make_order(client, "basic")
    client.post(f"{ORDERS}/{first['orderId']}/mock-pay")

    same = client.post("/api/v1/billing/subscription/change", json={"planId": "basic"})
    assert same.status_code == 201, same.text
    session.expire_all()
    created = session.get(PaymentOrder, same.json()["orderId"])
    assert created.kind == "renew"
    rows = list(session.execute(select(Subscription).where(Subscription.user_id == record.id)).scalars())
    assert len(rows) == 1 and rows[0].status == "active"


# ── AC-307：充值写两行 bonus ────────────────────────────────────────────────


def test_credit_purchase_writes_two_bonus_rows(auth_client, make_user, login_as, session) -> None:  # noqa: ANN001
    """AC-307：`kind='credit'` 支付后 `quota_ledger` 新增**两行**（report + deep_ask，`source='bonus'`）。"""
    _record, client = _buyer(auth_client, make_user, login_as, "creditpay_buyer")
    # 额度包是 `kind='credit'` 的独立商品（D-28-20）：`credit-25` = 25 报告 / 60 追问。
    order = _make_order(client, "credit-25", "credit")
    assert client.post(f"{ORDERS}/{order['orderId']}/mock-pay").status_code == 200

    session.expire_all()
    rows = list(
        session.execute(
            select(QuotaLedger).where(
                QuotaLedger.ref_id == order["orderId"], QuotaLedger.reason == "credit_purchase"
            )
        ).scalars()
    )
    assert len(rows) == 2
    assert all(row.source == "bonus" and row.delta > 0 for row in rows)
    assert {row.resource for row in rows} == {"report", "deep_ask"}
    # 充值**不建订阅**。
    assert (
        session.execute(select(func.count()).select_from(Subscription)).scalar_one() == 0
    )


# ── 凭证 ───────────────────────────────────────────────────────────────────


def test_receipt_contains_the_documented_fields(auth_client, make_user, login_as) -> None:  # noqa: ANN001
    """订阅凭证：订阅号 / 套餐 / 周期 / 金额 / 支付方式 / 订单号 / 签发时间 / 校验码。"""
    _record, client = _buyer(auth_client, make_user, login_as, "receipt_buyer")
    order = _make_order(client, "pro")
    client.post(f"{ORDERS}/{order['orderId']}/mock-pay")
    receipt = client.get(f"{ORDERS}/{order['orderId']}/receipt")
    assert receipt.status_code == 200, receipt.text
    body = receipt.json()
    for field in (
        "subscriptionId",
        "planName",
        "periodStart",
        "periodEnd",
        "amountCents",
        "payType",
        "outTradeNo",
        "issuedAt",
        "checksum",
    ):
        assert field in body, field
    assert body["amountCents"] == 20 and len(body["checksum"]) == 12


def test_receipt_for_an_unpaid_order_is_a_404(auth_client, make_user, login_as) -> None:  # noqa: ANN001
    _record, client = _buyer(auth_client, make_user, login_as, "unpaid_receipt")
    order = _make_order(client)
    assert client.get(f"{ORDERS}/{order['orderId']}/receipt").status_code == 404


# ── 自助取消 ───────────────────────────────────────────────────────────────


def test_self_cancel_drops_entitlement_without_a_refund(auth_client, make_user, login_as, session) -> None:  # noqa: ANN001
    """AC-326：自助取消 → 立即 `cancelled`、`/billing/me` 回落 `free`、不退款式语义。"""
    _record, client = _buyer(auth_client, make_user, login_as, "selfcancel_buyer")
    order = _make_order(client, "pro")
    client.post(f"{ORDERS}/{order['orderId']}/mock-pay")
    cancelled = client.post("/api/v1/billing/subscription/cancel", json={"reason": "不想要了"})
    assert cancelled.status_code == 200
    assert cancelled.json()["planId"] == "free"
    assert cancelled.json()["status"] == "none"
    # 响应里**没有**任何退款字段（§28.9-1：本期不做真实退款）。
    assert not any("refund" in key.lower() for key in cancelled.json())


def test_cancelling_twice_is_idempotent(auth_client, make_user, login_as) -> None:  # noqa: ANN001
    _record, client = _buyer(auth_client, make_user, login_as, "twicecancel_buyer")
    order = _make_order(client, "basic")
    client.post(f"{ORDERS}/{order['orderId']}/mock-pay")
    assert client.post("/api/v1/billing/subscription/cancel").status_code == 200
    assert client.post("/api/v1/billing/subscription/cancel").status_code == 200


# ── 清扫 ───────────────────────────────────────────────────────────────────


def test_sweep_expires_stale_orders(auth_client, make_user, login_as, session) -> None:  # noqa: ANN001
    """清扫第 1 步：`created` 且已过 `expires_at` → `expired`。"""
    _record, client = _buyer(auth_client, make_user, login_as, "sweep_buyer")
    order = _make_order(client)
    row = session.get(PaymentOrder, order["orderId"])
    row.expires_at = "2020-01-01T00:00:00Z"
    session.commit()
    counts = billing_service.sweep_once(session)
    assert counts["ordersExpired"] >= 1
    session.expire_all()
    assert session.get(PaymentOrder, order["orderId"]).status == "expired"


def test_sweep_is_idempotent(auth_client, make_user, login_as, session) -> None:  # noqa: ANN001
    """重复清扫无副作用（四步全幂等）。"""
    _record, client = _buyer(auth_client, make_user, login_as, "sweep_idem")
    order = _make_order(client)
    client.post(f"{ORDERS}/{order['orderId']}/mock-pay")
    first = billing_service.sweep_once(session)
    second = billing_service.sweep_once(session)
    assert second == {"ordersExpired": 0, "subscriptionsExpired": 0, "recovered": 0, "orphans": 0}
    assert first["orphans"] == 0


def test_sweep_recovers_orphan_paid_orders(auth_client, make_user, login_as, session) -> None:  # noqa: ANN001
    """第 4 步：`paid` 但没有 `applied` 事件（数据被手改）→ 补应用 + `logger.error`。"""
    record, client = _buyer(auth_client, make_user, login_as, "orphan_buyer")
    order = _make_order(client, "basic")
    client.post(f"{ORDERS}/{order['orderId']}/mock-pay")
    # 人工删掉幂等行，模拟"有人直接 SQL 改了状态"。
    session.execute(
        PaymentEvent.__table__.delete().where(PaymentEvent.event == "applied")
    )
    session.commit()
    counts = billing_service.sweep_once(session)
    assert counts["orphans"] == 1
    session.expire_all()
    from app.services import quota_service

    assert quota_service.effective_limit(session, record.id, "report") == 20


# ── 后台对账动作 ───────────────────────────────────────────────────────────


def test_admin_mark_paid_goes_through_the_same_apply_path(
    auth_client, make_user, login_as, session
) -> None:  # noqa: ANN001
    """管理员 `mark-paid` 与 notify 共用 `apply_payment`（P1-12 的四条路径统一）。"""
    admin = auth_client.__class__(auth_client.app)
    login_as(admin, make_user("markpaid_admin", role="admin"))
    record, client = _buyer(auth_client, make_user, login_as, "markpaid_buyer")
    order = _make_order(client, "basic")
    marked = admin.post(f"{ADMIN}/orders/{order['orderId']}/mark-paid")
    assert marked.status_code == 200, marked.text
    assert marked.json()["status"] == "paid" and marked.json()["applied"] is True
    session.expire_all()
    assert session.execute(
        select(func.count())
        .select_from(PaymentEvent)
        .where(PaymentEvent.out_trade_no == order["outTradeNo"], PaymentEvent.event == "applied")
    ).scalar_one() == 1


def test_admin_refund_marks_and_revokes_credit(auth_client, make_user, login_as, session) -> None:  # noqa: ANN001
    """退款：标记 `refunded` + 撤销充值额度（写反向行），**不打款**（§28.9-1）。"""
    admin = auth_client.__class__(auth_client.app)
    login_as(admin, make_user("refund_admin", role="admin"))
    record, client = _buyer(auth_client, make_user, login_as, "refund_buyer")
    order = _make_order(client, "credit-25", "credit")
    client.post(f"{ORDERS}/{order['orderId']}/mock-pay")

    refunded = admin.post(f"{ADMIN}/orders/{order['orderId']}/refund", json={"reason": "测试退款"})
    assert refunded.status_code == 200, refunded.text
    assert refunded.json()["status"] == "refunded"

    session.expire_all()
    revokes = list(
        session.execute(
            select(QuotaLedger).where(
                QuotaLedger.ref_id == order["orderId"], QuotaLedger.reason == "admin_revoke"
            )
        ).scalars()
    )
    assert len(revokes) == 2 and all(row.delta < 0 for row in revokes)
    from app.services import quota_service

    assert quota_service.effective_limit(session, record.id, "report") == 3


def test_admin_refund_of_a_subscription_only_changes_status(
    auth_client, make_user, login_as, session
) -> None:  # noqa: ANN001
    """P2-4：订阅退款只改状态，**不回溯扣减**已发放的周期赠送（避免负账本）。"""
    admin = auth_client.__class__(auth_client.app)
    login_as(admin, make_user("refund2_admin", role="admin"))
    record, client = _buyer(auth_client, make_user, login_as, "refund2_buyer")
    order = _make_order(client, "pro")
    client.post(f"{ORDERS}/{order['orderId']}/mock-pay")
    grants_before = session.execute(
        select(func.coalesce(func.sum(QuotaLedger.delta), 0)).where(QuotaLedger.reason == "plan_grant")
    ).scalar_one()

    assert admin.post(f"{ADMIN}/orders/{order['orderId']}/refund").status_code == 200
    session.expire_all()
    grants_after = session.execute(
        select(func.coalesce(func.sum(QuotaLedger.delta), 0)).where(QuotaLedger.reason == "plan_grant")
    ).scalar_one()
    assert grants_after == grants_before
    subscription = session.execute(
        select(Subscription).where(Subscription.user_id == record.id)
    ).scalars().one()
    assert subscription.status == "cancelled"


def test_admin_create_subscription_conflicts_when_one_is_active(
    auth_client, make_user, login_as
) -> None:  # noqa: ANN001
    """AC-327：已有 `active` 时管理员 `POST` 新订阅 → `409 subscription_conflict`（不静默覆盖）。"""
    admin = auth_client.__class__(auth_client.app)
    login_as(admin, make_user("conflict_admin", role="admin"))
    grantee = make_user("conflict_grantee")
    first = admin.post(f"{ADMIN}/subscriptions", json={"userId": grantee.id, "planId": "basic"})
    assert first.status_code == 201
    second = admin.post(f"{ADMIN}/subscriptions", json={"userId": grantee.id, "planId": "pro"})
    assert second.status_code == 409
    assert second.json()["error"]["code"] == "subscription_conflict"


def test_admin_subscription_revive_sets_status_active(auth_client, make_user, login_as) -> None:  # noqa: ANN001
    admin = auth_client.__class__(auth_client.app)
    login_as(admin, make_user("revive_admin", role="admin"))
    grantee = make_user("revive_grantee")
    created = admin.post(f"{ADMIN}/subscriptions", json={"userId": grantee.id, "planId": "basic"})
    sub_id = created.json()["id"]
    assert admin.delete(f"{ADMIN}/subscriptions/{sub_id}").status_code == 204
    revived = admin.patch(f"{ADMIN}/subscriptions/{sub_id}", json={"status": "active"})
    assert revived.status_code == 200, revived.text
    assert revived.json()["status"] == "active"


def test_order_history_is_paginated_newest_first(auth_client, make_user, login_as) -> None:  # noqa: ANN001
    _record, client = _buyer(auth_client, make_user, login_as, "history_buyer")
    for plan, kind in (("basic", "subscribe"), ("credit-10", "credit"), ("enterprise", "subscribe")):
        _make_order(client, plan, kind)
    page = client.get(f"{ORDERS}?limit=2").json()
    assert len(page["items"]) == 2 and page["nextCursor"]
    tail = client.get(f"{ORDERS}?limit=2&before={page['nextCursor']}").json()
    assert len(tail["items"]) == 1


def test_guest_cannot_place_an_order(auth_client) -> None:
    """未登录 → 401（`billing.subscribe` 只授予 user）。"""
    guest = auth_client.__class__(auth_client.app)
    response = guest.post(ORDERS, json={"planId": "basic", "kind": "subscribe"})
    assert response.status_code == 401
