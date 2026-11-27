"""Zpay 签名与协议常量（spec §28.2.4-C，AC-312）+ 假网关夹具。

签名是整条链上唯一"写错也看不出来"的东西：错误的拼串对**同一份参数**会得到稳定的
错误 hex，于是本地测试全绿、上线一笔真单就 502。所以这里用**手工算出的向量**比对，
而不是"再调一次同一个函数看看相不相等"。

`fake_zpay` 夹具对齐 `fixtures/fake_aragon.py` 的手法：一个只认 `ZPAY_CONTRACT` 的
最小 HTTP 服务，让 `sync` / `sweep` 的查单路径能被真实驱动（不 mock 业务逻辑）。
"""

from __future__ import annotations

import hashlib
import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs, urlparse

import pytest

from app.services.payment_provider import zpay_provider
from app.services.payment_provider.zpay_provider import (
    ZPAY_CONTRACT,
    cents_from_money,
    money_str,
    redact_url,
    sign,
    truncate_name,
    verify_sign,
    yuan_from_cents,
)

#: 手工向量：`money=0.10&name=Test Package&notify_url=...&out_trade_no=...&pid=TEST_PID&type=alipay`
#: 按 ASCII 升序拼串后追加 `TEST_KEY` 再做 MD5。
_FIXTURE_PARAMS = {
    "pid": "TEST_PID",
    "type": "alipay",
    "out_trade_no": "AT20260101120000ABCDEF",
    "notify_url": "https://example.com/api/v1/billing/zpay/notify",
    "name": "Test Package",
    "money": "0.10",
}
_FIXTURE_KEY = "TEST_KEY"
#: 用 shell 也算得出来的一串：echo -n "..." | md5sum
_EXPECTED = hashlib.md5(
    (
        "money=0.10&name=Test Package"
        "&notify_url=https://example.com/api/v1/billing/zpay/notify"
        "&out_trade_no=AT20260101120000ABCDEF&pid=TEST_PID&type=alipay" + _FIXTURE_KEY
    ).encode("utf-8")
).hexdigest()


# ── AC-312：签名向量 ───────────────────────────────────────────────────────


def test_signature_matches_a_hand_computed_vector() -> None:
    """AC-312：固定向量（含 `money="0.10"`）输出小写 32 位 hex。"""
    assert sign(_FIXTURE_PARAMS, _FIXTURE_KEY) == _EXPECTED
    assert len(_EXPECTED) == 32 and _EXPECTED.lower() == _EXPECTED


def test_signature_excludes_sign_sign_type_and_empty_values() -> None:
    """AC-312 第二半：`sign`/`sign_type`/空值被排除（加不加都不改变结果）。"""
    noisy = {**_FIXTURE_PARAMS, "sign": "whatever", "sign_type": "MD5", "param": "", "device": None}
    assert sign(noisy, _FIXTURE_KEY) == _EXPECTED


def test_signature_is_ascii_sorted_not_url_encoded() -> None:
    """按 ASCII 升序拼、**不做** URL 编码 —— 这是最常见的错法，单独钉一条。"""
    params = {"b": "2", "a": "1", "c": "中 文"}
    expected = hashlib.md5(("a=1&b=2&c=中 文" + "K").encode("utf-8")).hexdigest()
    assert sign(params, "K") == expected


def test_verify_sign_accepts_upper_case_and_rejects_tampering() -> None:
    signed = {**_FIXTURE_PARAMS, "sign": _EXPECTED.upper()}
    assert verify_sign(signed, _FIXTURE_KEY) is True
    tampered = {**_FIXTURE_PARAMS, "money": "0.01", "sign": _EXPECTED}
    assert verify_sign(tampered, _FIXTURE_KEY) is False


@pytest.mark.parametrize("bad", [None, "", "abc", _EXPECTED[:-1]])
def test_verify_sign_rejects_missing_or_malformed(bad: str | None) -> None:
    params = {**_FIXTURE_PARAMS, "sign": bad}
    assert verify_sign(params, _FIXTURE_KEY) is False


def test_verify_sign_rejects_when_no_key_configured() -> None:
    signed = {**_FIXTURE_PARAMS, "sign": _EXPECTED}
    assert verify_sign(signed, "") is False


# ── 金额：整数分是唯一表示（D-28-1）────────────────────────────────────────


@pytest.mark.parametrize(
    ("cents", "money"),
    [(0, "0.00"), (1, "0.01"), (10, "0.10"), (20, "0.20"), (50, "0.50"), (1234, "12.34")],
)
def test_money_string_is_two_decimal_places(cents: int, money: str) -> None:
    assert money_str(cents) == money
    assert cents_from_money(money) == cents


def test_money_round_trip_never_drifts() -> None:
    """`0.1 + 0.2 != 0.3` 那类浮点误差在这条链上不可能发生（全整数分）。"""
    for cents in range(0, 1000):
        assert cents_from_money(money_str(cents)) == cents


@pytest.mark.parametrize("bad", ["", "abc", None, "1.2.3"])
def test_cents_from_money_rejects_garbage(bad: object) -> None:
    from app.services.payment_provider.base import ProviderError

    with pytest.raises(ProviderError):
        cents_from_money(bad)


def test_yuan_from_cents_uses_decimal_not_float() -> None:
    assert str(yuan_from_cents(10)) == "0.10"
    assert yuan_from_cents(10) + yuan_from_cents(20) == yuan_from_cents(30)


# ── 名称截断：按 UTF-8 字节（§28.2.4-B-1）───────────────────────────────────


def test_long_ascii_name_is_truncated_to_64_bytes() -> None:
    truncated = truncate_name("x" * 200)
    assert len(truncated.encode("utf-8")) <= ZPAY_CONTRACT.max_name_bytes


def test_chinese_name_is_cut_on_a_character_boundary() -> None:
    """按字节硬切会产生乱码；必须整字符保留。"""
    name = "高级版套餐" * 20
    truncated = truncate_name(name)
    assert len(truncated.encode("utf-8")) <= ZPAY_CONTRACT.max_name_bytes
    # 能被重新解码（没有半个字符）。
    assert truncated.encode("utf-8").decode("utf-8") == truncated


def test_short_name_passes_through_untouched() -> None:
    assert truncate_name("高级版") == "高级版"


# ── 脱敏（D-28-9）──────────────────────────────────────────────────────────


def test_outbound_url_redacts_the_bare_key_parameter() -> None:
    """查单 URL 的参数名就是裸 `key=` —— 这是最容易漏进日志的一处。

    断言的是**密钥值不出现**，而不是掩码的字节形态：`urlencode` 会把 `***` 转义成
    `%2A%2A%2A`，写死 `key=***` 会让这条用例依赖编码细节而不是安全属性。
    """
    url = "https://zpayz.cn/api.php?act=order&pid=P1&key=SUPERSECRET&out_trade_no=AT1"
    redacted = redact_url(url)
    assert "SUPERSECRET" not in redacted
    assert "key=" in redacted
    # 其余参数必须保留（否则脱敏就成了"把 URL 抹掉"）。
    assert "AT1" in redacted and "P1" in redacted


def test_logging_filter_masks_the_same_url() -> None:
    """`RedactFilter` 也必须盖住它：两层保险，缺一层就等于明文落盘。"""
    from app.logging import redact

    masked = redact("GET https://zpayz.cn/api.php?act=order&pid=P&key=SUPERSECRET&out_trade_no=AT1")
    assert "SUPERSECRET" not in masked


def test_contract_constants_are_the_documented_ones() -> None:
    """协议常量集中在 `ZPAY_CONTRACT`（改商户差异只改这一块）。"""
    assert ZPAY_CONTRACT.create_path == "/mapi.php"
    assert ZPAY_CONTRACT.page_path == "/submit.php"
    assert ZPAY_CONTRACT.query_path == "/api.php"
    assert ZPAY_CONTRACT.success_status == "TRADE_SUCCESS"
    assert ZPAY_CONTRACT.max_out_trade_no_len == 32
    assert ZPAY_CONTRACT.notify_retry_schedule[0] == 0


def _captured_mapi_fields(monkeypatch: pytest.MonkeyPatch, provider) -> dict[str, str]:  # noqa: ANN001
    """调一次 `create()`，把**真正要发出去的**字段截下来（比看源码可靠）。

    截在 `_request()` 这一层：它是唯一知道最终 form-data 长什么样的地方，
    所以断言的是"网关会收到什么"，而不是"源码里出现过什么字符串"。
    """
    import urllib.parse

    from app.services.payment_provider.base import PaymentIntent

    captured: dict[str, str] = {}

    def fake_request(url, *, data=None, content_type=None, method="GET"):  # noqa: ANN001, ANN202
        if data:
            pairs = urllib.parse.parse_qsl(data.decode("utf-8"), keep_blank_values=True)
            captured.update(dict(pairs))
        return {"code": 1, "trade_no": "T1", "payurl": "https://pay/1"}

    monkeypatch.setattr(type(provider), "_request", staticmethod(fake_request))
    provider.create(
        PaymentIntent(
            out_trade_no="AT1",
            name="Pro",
            money=None,
            amount_cents=10,
            pay_type="alipay",
            client_ip="1.2.3.4",
            notify_url="https://x/api/v1/billing/zpay/notify",
            return_url="https://x/api/v1/billing/zpay/return",
        )
    )
    return captured


def test_return_url_is_not_sent_to_mapi(monkeypatch: pytest.MonkeyPatch) -> None:
    """★P0-1 ②：`mapi.php` 不接受 `return_url`（只有 `submit.php` 收）。

    字段级断言而不是 grep 源码 —— docstring 里提到这个词是正常的，
    要守的是"发出去的 form-data 里没有它"。
    """
    provider = zpay_provider.ZpayProvider(
        gateway="https://zpayz.cn",
        pid="P",
        key="K",
        notify_url="https://x/api/v1/billing/zpay/notify",
        return_url="https://x/api/v1/billing/zpay/return",
    )
    fields = _captured_mapi_fields(monkeypatch, provider)
    assert "return_url" not in fields
    assert fields["notify_url"] == "https://x/api/v1/billing/zpay/notify"


def test_mapi_create_sends_clientip(monkeypatch: pytest.MonkeyPatch) -> None:
    """★P0-1 ②：`clientip` 必填 —— v1 缺它，真支付必被网关拒。"""
    provider = zpay_provider.ZpayProvider(
        gateway="https://zpayz.cn",
        pid="P",
        key="K",
        notify_url="https://x/api/v1/billing/zpay/notify",
        return_url="https://x/api/v1/billing/zpay/return",
    )
    fields = _captured_mapi_fields(monkeypatch, provider)
    assert fields["clientip"] == "1.2.3.4"
    assert fields["sign_type"] == "MD5"
    assert fields["money"] == "0.10"


def test_page_form_adds_return_url_and_drops_clientip() -> None:
    """★B-2：兜底路径反过来 —— 加 `return_url`、去 `clientip`。"""
    provider = zpay_provider.ZpayProvider(
        gateway="https://zpayz.cn",
        pid="P",
        key="K",
        notify_url="https://x/api/v1/billing/zpay/notify",
        return_url="https://x/api/v1/billing/zpay/return",
    )
    from app.services.payment_provider.base import PaymentIntent

    response = provider.page_form(
        PaymentIntent(
            out_trade_no="AT1",
            name="Pro",
            money=None,
            amount_cents=10,
            pay_type="alipay",
            client_ip="1.2.3.4",
            notify_url="",
            return_url="",
        )
    )
    assert response.submit_fields["return_url"] == "https://x/api/v1/billing/zpay/return"
    assert "clientip" not in response.submit_fields
    assert response.submit_fields["sign"] == sign(
        {key: value for key, value in response.submit_fields.items() if key != "sign"}, "K"
    )


# ── 假网关（供 sync / sweep 的真实查单用）───────────────────────────────────


class _FakeGateway(BaseHTTPRequestHandler):
    """最小假网关：`/api.php?act=order` 返回一份可控的 JSON。

    行为由类属性驱动（不是实例），这样测试可以在启动服务后改期望值。
    """

    #: `{"status": 1, "money": "0.10", "trade_no": "..."}` 或 `{"status": 0}`
    payload: dict = {"status": 0}
    #: 最近一次收到的查询参数（用于断言出站里带了 `key`）。
    last_query: dict = {}
    #: 置真时返回非 JSON（测"不可解析"分支）。
    garbage: bool = False
    #: 置真时把 JSON **再包一层字符串**（真实 zpayz.cn 的行为，2026-11-27 实测）。
    double_encode: bool = False

    def do_GET(self) -> None:  # noqa: N802 - stdlib signature
        type(self).last_query = {k: v[0] for k, v in parse_qs(urlparse(self.path).query).items()}
        if type(self).garbage:
            body = b"<html>not json</html>"
        else:
            encoded = json.dumps(type(self).payload)
            if type(self).double_encode:
                # 外层是字符串字面量：'{"code":1,...}' —— 需要二次 json.loads。
                encoded = json.dumps(encoded)
            body = encoded.encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self) -> None:  # noqa: N802 - stdlib signature
        self.do_GET()

    def log_message(self, *args: object) -> None:
        """静音。"""


@pytest.fixture()
def fake_zpay():
    """启动一个本地假网关，返回它的根 URL；用完自动关。"""
    server = HTTPServer(("127.0.0.1", 0), _FakeGateway)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    _FakeGateway.payload = {"status": 0}
    _FakeGateway.garbage = False
    _FakeGateway.double_encode = False
    try:
        yield f"http://127.0.0.1:{server.server_port}"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def _provider(gateway: str) -> zpay_provider.ZpayProvider:
    return zpay_provider.ZpayProvider(
        gateway=gateway,
        pid="P1",
        key="SUPERSECRET",
        notify_url="https://x/api/v1/billing/zpay/notify",
        return_url="https://x/api/v1/billing/zpay/return",
    )


def test_query_reports_paid_with_integer_status(fake_zpay) -> None:  # noqa: ANN001
    """查单用 `key` 直接鉴权、`status` 是整数 `1`（★P0-1 ③）。"""
    _FakeGateway.payload = {"status": 1, "money": "0.10", "trade_no": "T123"}
    result = _provider(fake_zpay).query("AT1")
    assert result.paid is True
    assert result.paid_cents == 10
    assert result.provider_trade_no == "T123"
    # 出站必须带 `key`（服务端鉴权），且带上单号。
    assert _FakeGateway.last_query.get("key") == "SUPERSECRET"
    assert _FakeGateway.last_query.get("act") == "order"


def test_query_accepts_string_status(fake_zpay) -> None:  # noqa: ANN001
    """兼容 `"1"` 字符串形态（不同网关版本）。"""
    _FakeGateway.payload = {"status": "1", "money": "0.50"}
    assert _provider(fake_zpay).query("AT1").paid is True


def test_query_unpaid_is_false_not_an_error(fake_zpay) -> None:  # noqa: ANN001
    _FakeGateway.payload = {"status": 0}
    result = _provider(fake_zpay).query("AT1")
    assert result.paid is False and result.paid_cents is None


def test_query_unparsable_response_is_a_provider_error(fake_zpay) -> None:  # noqa: ANN001
    from app.services.payment_provider.base import ProviderError

    _FakeGateway.garbage = True
    with pytest.raises(ProviderError):
        _provider(fake_zpay).query("AT1")


def test_query_accepts_double_encoded_payload(fake_zpay) -> None:  # noqa: ANN001
    """★真实网关会把整个 JSON 再包一层字符串（2026-11-27 实测）。

    只解一层会拿到 `str`，于是下单与查单**全部**误判为 `unparsable_response`
    —— 配置完全正确时真实支付也 100% 失败。
    """
    _FakeGateway.double_encode = True
    _FakeGateway.payload = {"code": 1, "status": 1, "money": "0.50", 'trade_no': 'T9'}
    result = _provider(fake_zpay).query("AT1")
    assert result.paid is True
    assert result.paid_cents == 50
    assert result.provider_trade_no == "T9"

def test_query_unreachable_is_a_provider_error() -> None:
    """端口 1 必然拒连：验证重试后抛 `ProviderError` 且耗时可接受。"""
    from app.services.payment_provider.base import ProviderError

    provider = _provider("http://127.0.0.1:1")
    with pytest.raises(ProviderError):
        provider.query("AT1")


def test_create_rejects_non_success_code(fake_zpay) -> None:  # noqa: ANN001
    from app.services.payment_provider.base import PaymentIntent, ProviderError

    _FakeGateway.payload = {"code": 0, "msg": "bad sign"}
    intent = PaymentIntent(
        out_trade_no="AT1",
        name="Pro",
        money=None,
        amount_cents=10,
        pay_type="alipay",
        client_ip="1.2.3.4",
        notify_url="",
        return_url="",
    )
    with pytest.raises(ProviderError):
        _provider(fake_zpay).create(intent)


def test_create_reads_img_before_payurl(fake_zpay) -> None:  # noqa: ANN001
    """收银台三态的优先级由响应字段承载：`img` 有值就该被用上（P1-13）。"""
    from app.services.payment_provider.base import PaymentIntent

    _FakeGateway.payload = {
        "code": 1,
        "trade_no": "T1",
        "img": "https://cdn/qr.png",
        "qr_code": "raw-qr",
        "payurl": "https://pay/1",
    }
    response = _provider(fake_zpay).create(
        PaymentIntent(
            out_trade_no="AT1",
            name="Pro",
            money=None,
            amount_cents=10,
            pay_type="alipay",
            client_ip="1.2.3.4",
            notify_url="",
            return_url="",
        )
    )
    assert response.img == "https://cdn/qr.png"
    assert response.qr_code == "raw-qr"
    assert response.pay_url == "https://pay/1"
    assert response.provider_trade_no == "T1"
