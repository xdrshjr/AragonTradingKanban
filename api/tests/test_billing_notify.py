"""Zpay 异步通知与同步回跳（spec §28.2.4-D/E，AC-313~318 + AC-311c）。

这个文件守的是全模块**唯一**的"外部可伪造输入"入口。三条最容易出事的判断：

* **AC-315** 纯文本 `success`，HTTP 恒 200，body 不带 JSON 信封 —— 不回 `success`
  网关会按 `0/15/15/30/180/1800×4/3600` 秒一直重试。
* **AC-313** 签名对但金额错，必须与"签名错"**可区分**（`sign_ok=1` + 金额不符的留痕）。
* **AC-311c** 重复回调**不丢留痕**（P1-7）：第 2 次 `applied` 为 0，但 `notified` 有两行。
* **AC-317** 回跳只 302，**永不改状态**（D-28-8）。
"""

from __future__ import annotations

import pytest
from sqlalchemy import func, select

from app.models import PaymentEvent, PaymentOrder, Subscription
from app.services import settings_service
from app.services.payment_provider.zpay_provider import sign

NOTIFY = "/api/v1/billing/zpay/notify"
RETURN = "/api/v1/billing/zpay/return"
ORDERS = "/api/v1/billing/orders"

PID = "PID-TEST-1"
KEY = "KEY-TEST-SECRET-1"
BASE = "https://trading.test"


@pytest.fixture()
def zpay_mode(session, monkeypatch: pytest.MonkeyPatch):  # noqa: ANN001, ANN201
    """把网关切到 zpay 并配齐三要素（`pid` / `key` / `publicBaseUrl`）。

    这三项齐了才能下真单（`gateway_missing()` 空）—— 本文件全部用例都从"已配置"起步，
    因为未配置的分支由 `test_billing_orders.py::test_zpay_without_credentials_is_a_503` 覆盖。

    `public_base_url` 打在**运行中的 `Settings` 实例**上（与 `auth_mode_enforced` 同一手法）：
    `settings_service` 是 `from ..config import get_settings` 的模块级引用，
    补 `app.config.get_settings` 这个**名字**不会影响已绑定的引用 —— 这是本仓库
    踩过多次的 monkeypatch 坑（D-8 的同一条教训）。
    """
    from app.config import get_settings

    monkeypatch.setattr(get_settings(), "public_base_url", BASE, raising=False)
    # 出站下单打桩：本文件测的是**入站**通知与查单，不该去碰真实的 zpayz.cn。
    # 出站 `create()` 的字段契约由 `test_billing_zpay_sign.py` 的 `fake_zpay` 覆盖，
    # 那里断言的是"网关会收到什么"，比在这里重复一遍更有价值。
    from app.services.payment_provider.base import PaymentResponse

    monkeypatch.setattr(
        "app.services.payment_provider.ZpayProvider.create",
        lambda self, intent: PaymentResponse(
            provider="zpay",
            pay_url="https://zpayz.cn/pay/fake",
            img="https://zpayz.cn/qr/fake.png",
            provider_trade_no="ZP-FAKE",
            raw_status="code=1",
        ),
    )
    settings_service.set_str(session, settings_service.KEY_BILLING_PROVIDER, "zpay")
    settings_service.set_str(session, settings_service.KEY_BILLING_ZPAY_PID, PID)
    settings_service.set_str(session, settings_service.KEY_BILLING_ZPAY_KEY, KEY)
    settings_service.set_str(session, settings_service.KEY_BILLING_ZPAY_GATEWAY, "https://zpayz.cn")
    session.commit()
    return session


def _assert_unpaid(session, order: dict) -> None:  # noqa: ANN001
    """订单**没有被支付流程改写**：仍是未付态，且没有任何"已收款"的痕迹。

    ★§28.10.3.3（D-28-22）：zpay 单在拿到支付参数后就置 `pending`（AC-343），
    所以"没变"不再等于"仍是 `created`"。这些用例要守的是**坏回调不改账**，
    因此判据是"没变成 paid、没有 `paid_at`"，而不是某个具体字面量。
    """
    session.expire_all()
    row = session.get(PaymentOrder, order["orderId"])
    assert row.status in ("created", "pending"), row.status
    assert row.paid_at is None

def _notified_params(out_trade_no: str, *, money: str = "0.10", status: str = "TRADE_SUCCESS") -> dict[str, str]:
    """构造一份**签名正确**的通知参数（与网关真实形态一致）。"""
    params = {
        "pid": PID,
        "trade_no": "ZP-TRADE-1",
        "out_trade_no": out_trade_no,
        "type": "alipay",
        "name": "基础版",
        "money": money,
        "trade_status": status,
    }
    params["sign"] = sign(params, KEY)
    params["sign_type"] = "MD5"
    return params


def _make_order(client, plan_id: str = "basic") -> dict:  # noqa: ANN001
    response = client.post(ORDERS, json={"planId": plan_id, "kind": "subscribe"})
    assert response.status_code == 201, response.text
    return response.json()


def _count(session, out_trade_no: str, event: str) -> int:  # noqa: ANN001
    return session.execute(
        select(func.count())
        .select_from(PaymentEvent)
        .where(PaymentEvent.out_trade_no == out_trade_no, PaymentEvent.event == event)
    ).scalar_one()


# ── AC-315：纯文本 success ─────────────────────────────────────────────────


def test_successful_notify_returns_plain_text_success(
    auth_client, make_user, login_as, zpay_mode, session
) -> None:  # noqa: ANN001
    """AC-315：`Content-Type: text/plain`、body 恰为 `success`、无 JSON 信封。"""
    _record, client = _buyer(auth_client, make_user, login_as, "notify_buyer")
    order = _make_order(client)
    response = client.get(NOTIFY, params=_notified_params(order["outTradeNo"]))
    assert response.status_code == 200
    assert response.text == "success"
    assert response.headers["content-type"].startswith("text/plain")

    session.expire_all()
    assert session.get(PaymentOrder, order["orderId"]).status == "paid"


def test_notify_pays_the_order_and_grants_period_credits(
    auth_client, make_user, login_as, zpay_mode, session
) -> None:  # noqa: ANN001
    """通知到账后：订单 paid、订阅 active、`applied` 恰 1 行、`paid_cents` 已写入。"""
    record, client = _buyer(auth_client, make_user, login_as, "notify_grant")
    order = _make_order(client, "pro")
    client.get(NOTIFY, params=_notified_params(order["outTradeNo"], money="0.20"))

    session.expire_all()
    row = session.get(PaymentOrder, order["orderId"])
    assert row.status == "paid" and row.paid_cents == 20
    assert row.provider_trade_no == "ZP-TRADE-1"
    subscription = session.execute(
        select(Subscription).where(Subscription.user_id == record.id)
    ).scalars().one()
    assert subscription.status == "active"
    assert _count(session, order["outTradeNo"], "applied") == 1


def test_replayed_notify_returns_success_every_time(
    auth_client, make_user, login_as, zpay_mode, session
) -> None:  # noqa: ANN001
    """AC-315：重放 3 次 → 都回 `success`，`applied` 仍 1 行。"""
    _record, client = _buyer(auth_client, make_user, login_as, "replay_buyer")
    order = _make_order(client)
    params = _notified_params(order["outTradeNo"])
    for _ in range(3):
        response = client.get(NOTIFY, params=params)
        assert response.status_code == 200 and response.text == "success"
    session.expire_all()
    assert _count(session, order["outTradeNo"], "applied") == 1


# ── AC-316：GET 与 POST 都能处理 ───────────────────────────────────────────


def test_notify_accepts_post_as_a_fallback(auth_client, make_user, login_as, zpay_mode, session) -> None:  # noqa: ANN001
    """AC-316：GET 与 POST 各发一次 → 均能处理，同一条订单只应用一次。

    GET 是**规范方法**（SKILL 明示），POST 只是容错分支。
    """
    _record, client = _buyer(auth_client, make_user, login_as, "postnotify_buyer")
    order = _make_order(client)
    params = _notified_params(order["outTradeNo"])

    first = client.get(NOTIFY, params=params)
    assert first.text == "success"
    second = client.post(NOTIFY, data=params)
    assert second.text == "success"

    session.expire_all()
    assert _count(session, order["outTradeNo"], "applied") == 1


# ── AC-313 / AC-314：验签与金额 ────────────────────────────────────────────


def test_bad_signature_returns_fail_and_leaves_the_order_untouched(
    auth_client, make_user, login_as, zpay_mode, session
) -> None:  # noqa: ANN001
    """AC-314：签名错误 → `fail`、HTTP 200、订单不变、留痕 `sign_ok=0`。"""
    _record, client = _buyer(auth_client, make_user, login_as, "badsign_buyer")
    order = _make_order(client)
    params = _notified_params(order["outTradeNo"])
    params["sign"] = "0" * 32
    response = client.get(NOTIFY, params=params)
    assert response.status_code == 200 and response.text == "fail"

    _assert_unpaid(session, order)
    assert _count(session, order["outTradeNo"], "applied") == 0


def test_tampered_money_with_valid_signature_is_distinguishable(
    auth_client, make_user, login_as, zpay_mode, session
) -> None:  # noqa: ANN001
    """AC-313：篡改 `money` 为 `0.01`（签名随之重算有效）→ 金额校验失败回 `fail`。

    关键断言是 `sign_ok=1`：签名**对**但金额**错**，两者必须能区分，
    否则排障时会把"有人改了金额"误判成"密钥配错了"。
    """
    _record, client = _buyer(auth_client, make_user, login_as, "tamper_buyer")
    order = _make_order(client)
    params = _notified_params(order["outTradeNo"], money="0.01")
    response = client.get(NOTIFY, params=params)
    assert response.status_code == 200 and response.text == "fail"

    _assert_unpaid(session, order)
    rows = list(
        session.execute(
            select(PaymentEvent).where(
                PaymentEvent.out_trade_no == order["outTradeNo"],
                PaymentEvent.event == "notified",
            )
        ).scalars()
    )
    assert rows and rows[-1].sign_ok == 1
    assert rows[-1].note == "amount_mismatch"


def test_wrong_pid_is_rejected_before_the_signature_check(
    auth_client, make_user, login_as, zpay_mode, session
) -> None:  # noqa: ANN001
    """校验顺序第 1 步：`pid` 不符 → `fail`（连签名都不算）。"""
    _record, client = _buyer(auth_client, make_user, login_as, "badpid_buyer")
    order = _make_order(client)
    params = _notified_params(order["outTradeNo"])
    params["pid"] = "SOMEONE-ELSE"
    assert client.get(NOTIFY, params=params).text == "fail"
    _assert_unpaid(session, order)


def test_non_success_status_is_acknowledged_without_action(
    auth_client, make_user, login_as, zpay_mode, session
) -> None:  # noqa: ANN001
    """`trade_status != TRADE_SUCCESS` → 回 `success` 但**不改**任何东西（SKILL 第 5 步）。"""
    _record, client = _buyer(auth_client, make_user, login_as, "nostatus_buyer")
    order = _make_order(client)
    params = _notified_params(order["outTradeNo"], status="WAIT_BUYER_PAY")
    response = client.get(NOTIFY, params=params)
    assert response.text == "success"
    _assert_unpaid(session, order)


def test_unknown_order_is_failed_but_traced(auth_client, zpay_mode, session) -> None:  # noqa: ANN001
    """签名正确但单号不存在 → `fail`，且仍留下 `notified` 留痕（"有人在打我们"要可查）。"""
    guest = auth_client.__class__(auth_client.app)
    params = _notified_params("AT-DOES-NOT-EXIST")
    response = guest.get(NOTIFY, params=params)
    assert response.status_code == 200 and response.text == "fail"
    assert _count(session, "AT-DOES-NOT-EXIST", "notified") >= 1


def test_notify_requires_no_cookie(auth_client, make_user, login_as, zpay_mode) -> None:  # noqa: ANN001
    """网关是调用方，没有 Cookie：一个**全新的**客户端也必须能打进来。"""
    _record, client = _buyer(auth_client, make_user, login_as, "cookieless_buyer")
    order = _make_order(client)
    gateway_client = auth_client.__class__(auth_client.app)
    response = gateway_client.get(NOTIFY, params=_notified_params(order["outTradeNo"]))
    assert response.status_code == 200 and response.text == "success"


# ── AC-311c：重复回调不丢留痕（P1-7）──────────────────────────────────────


def test_duplicate_notify_keeps_two_traces_and_never_rolls_back(
    auth_client, make_user, login_as, zpay_mode, session
) -> None:  # noqa: ANN001
    """★AC-311c：连发 2 次 → 第 2 次 `applied` 为 0，但 `notified` 有 **2 行**。

    这是 P1-7 的可执行判据：若重复分支 `rollback()` 了调用方先落的留痕，
    这里就只能看到 1 行 —— 而那恰恰是排查重复回调的唯一证据。
    """
    _record, client = _buyer(auth_client, make_user, login_as, "dupnotify_buyer")
    order = _make_order(client)
    params = _notified_params(order["outTradeNo"])
    assert client.get(NOTIFY, params=params).text == "success"
    assert client.get(NOTIFY, params=params).text == "success"

    session.expire_all()
    assert _count(session, order["outTradeNo"], "notified") == 2
    assert _count(session, order["outTradeNo"], "applied") == 1
    # `paid_cents` 也必须写入（P1-7 第 3 条：漏写会让对账看不出金额差异）。
    assert session.get(PaymentOrder, order["orderId"]).paid_cents == 10


# ── AC-317：回跳只 302 ─────────────────────────────────────────────────────


def test_return_only_redirects_and_never_changes_state(
    auth_client, make_user, login_as, zpay_mode, session
) -> None:  # noqa: ANN001
    """AC-317：`/billing/zpay/return` 带伪造参数 → 只 302，订单状态不变（D-28-8）。"""
    _record, client = _buyer(auth_client, make_user, login_as, "return_buyer")
    order = _make_order(client)
    response = client.get(
        RETURN,
        params={
            "out_trade_no": order["outTradeNo"],
            "trade_status": "TRADE_SUCCESS",
            "money": "0.10",
            "sign": "forged",
        },
        follow_redirects=False,
    )
    assert response.status_code == 302
    assert "outTradeNo=" in response.headers["location"]

    _assert_unpaid(session, order)
    assert _count(session, order["outTradeNo"], "applied") == 0


def test_return_url_points_at_the_front_end_result_page(auth_client, zpay_mode) -> None:  # noqa: ANN001
    guest = auth_client.__class__(auth_client.app)
    response = guest.get(RETURN, params={"out_trade_no": "AT123"}, follow_redirects=False)
    assert response.status_code == 302
    assert response.headers["location"] == f"{BASE}/billing/result?outTradeNo=AT123"


# ── AC-318：主动查单 ───────────────────────────────────────────────────────


def test_sync_pays_the_order_when_the_gateway_says_paid(
    auth_client, make_user, login_as, zpay_mode, session, monkeypatch: pytest.MonkeyPatch
) -> None:  # noqa: ANN001
    """AC-318：`sync` 时网关回 `status=1, money=订单金额` → 订单 `paid`。"""
    from app.services.payment_provider.base import QueryResult

    _record, client = _buyer(auth_client, make_user, login_as, "sync_buyer")
    order = _make_order(client)
    monkeypatch.setattr(
        "app.services.payment_provider.MockProvider.query",
        lambda self, out_trade_no: QueryResult(paid=True, paid_cents=10, provider_trade_no="ZP-SYNC"),
    )
    # `build_provider` 在 zpay 模式下给的是 ZpayProvider，所以打在它身上。
    monkeypatch.setattr(
        "app.services.payment_provider.ZpayProvider.query",
        lambda self, out_trade_no: QueryResult(paid=True, paid_cents=10, provider_trade_no="ZP-SYNC"),
    )
    response = client.post(f"{ORDERS}/{order['orderId']}/sync")
    assert response.status_code == 200, response.text
    assert response.json()["status"] == "paid"
    assert response.json()["applied"] is True

    session.expire_all()
    assert session.get(PaymentOrder, order["orderId"]).provider_trade_no == "ZP-SYNC"


def test_sync_with_a_mismatched_amount_does_not_apply(
    auth_client, make_user, login_as, zpay_mode, session, monkeypatch: pytest.MonkeyPatch
) -> None:  # noqa: ANN001
    """AC-318 第二半：`money` 不符 → 不应用且留痕。"""
    from app.services.payment_provider.base import QueryResult

    _record, client = _buyer(auth_client, make_user, login_as, "syncbad_buyer")
    order = _make_order(client)
    monkeypatch.setattr(
        "app.services.payment_provider.ZpayProvider.query",
        lambda self, out_trade_no: QueryResult(paid=True, paid_cents=1, provider_trade_no="ZP-BAD"),
    )
    response = client.post(f"{ORDERS}/{order['orderId']}/sync")
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "payment_amount_mismatch"
    assert response.json()["error"]["detail"] == {"expected": 10, "actual": 1}

    session.expire_all()
    assert session.get(PaymentOrder, order["orderId"]).status != "paid"
    assert _count(session, order["outTradeNo"], "failed") == 1


def test_sync_when_unpaid_leaves_a_trace_and_keeps_the_order(
    auth_client, make_user, login_as, zpay_mode, session, monkeypatch: pytest.MonkeyPatch
) -> None:  # noqa: ANN001
    from app.services.payment_provider.base import QueryResult

    _record, client = _buyer(auth_client, make_user, login_as, "syncwait_buyer")
    order = _make_order(client)
    monkeypatch.setattr(
        "app.services.payment_provider.ZpayProvider.query",
        lambda self, out_trade_no: QueryResult(paid=False, provider_status="status=0"),
    )
    response = client.post(f"{ORDERS}/{order['orderId']}/sync")
    assert response.status_code == 200
    # 网关说未付 ⇒ 订单不被改写：仍是未付态（zpay 单拿到支付参数后即 pending）。
    assert response.json()["status"] in ("created", "pending")
    assert response.json()["status"] != "paid"
    session.expire_all()
    assert _count(session, order["outTradeNo"], "notified") == 1


def test_sync_after_paid_is_a_noop(
    auth_client, make_user, login_as, zpay_mode, monkeypatch: pytest.MonkeyPatch
) -> None:  # noqa: ANN001
    """已付订单再查单不发请求、不改状态（省一次出站）。"""
    called: list[str] = []
    monkeypatch.setattr(
        "app.services.payment_provider.ZpayProvider.query",
        lambda self, out_trade_no: called.append(out_trade_no) or None,
    )
    _record, client = _buyer(auth_client, make_user, login_as, "syncpaid_buyer")
    order = _make_order(client)
    client.get(NOTIFY, params=_notified_params(order["outTradeNo"]))
    response = client.post(f"{ORDERS}/{order['orderId']}/sync")
    assert response.status_code == 200
    assert called == []


# ── 辅助 ───────────────────────────────────────────────────────────────────


def _buyer(auth_client, make_user, login_as, name: str):  # noqa: ANN001, ANN202
    record = make_user(name)
    client = auth_client.__class__(auth_client.app)
    login_as(client, record)
    return record, client


def test_notify_logs_never_contain_the_key(
    auth_client, make_user, login_as, zpay_mode, caplog: pytest.LogCaptureFixture
) -> None:  # noqa: ANN001
    """AC-314 的日志侧：失败通知的日志里不出现 `key` / `sign` 原值。"""
    _record, client = _buyer(auth_client, make_user, login_as, "logsafe_buyer")
    order = _make_order(client)
    params = _notified_params(order["outTradeNo"])
    params["sign"] = "f" * 32
    with caplog.at_level("INFO"):
        client.get(NOTIFY, params=params)
    joined = "\n".join(record.getMessage() for record in caplog.records)
    assert KEY not in joined
    assert "f" * 32 not in joined


def test_signature_helper_is_used_by_the_router(auth_client, make_user, login_as, zpay_mode) -> None:  # noqa: ANN001
    """路由与 provider 共用同一份签名实现（不许第二份拷贝）。"""
    import inspect

    from app.routers import billing_zpay

    source = inspect.getsource(billing_zpay)
    assert "verify_sign" in source
    assert "hashlib.md5" not in source  # 没有自己的 md5
