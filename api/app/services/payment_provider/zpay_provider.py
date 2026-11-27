"""Zpay（易支付 / EPayAPI 兼容）适配层（spec §28.2.4，P0-1 全节重写后）。

**协议真源是这个模块里的 `ZPAY_CONTRACT` 常量块**，来源是仓库内的 `z-pay-install` SKILL，
而不是猜测。四处最容易写错的地方，全部在下方 `★` 标注：

1. 主路径是 **`mapi.php`**（POST form-data，返回 `img`/`qr_code`/`payurl`），
   `submit.php` 只是页面跳转兜底；
2. `mapi.php` **必填 `clientip`**，且 **不接受 `return_url`**（那是 `submit.php` 的字段）；
3. 查单 `api.php?act=order` **用 `key` 参数直接鉴权，不走 MD5 签名**，
   返回的 `status` 是**整数** `1/0`（不是通知里的 `TRADE_SUCCESS` 字符串）；
4. 异步通知的规范方法是 **GET**（本项目 router 同时接受 POST 只为容错）。

`key` 是最高敏感项：它只能出现在**服务端出站请求**里。本模块保证
`logger` 不含 `key`、`ProviderError.detail` 不含 `key`、出站 URL 在日志前先脱敏。

HTTP 出站只用标准库 `urllib.request`（D-28-12：不引入新依赖），超时 10 s，
重试 2 次、指数退避 1 s / 3 s。
"""

from __future__ import annotations

import hashlib
import hmac
import json
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

from ...logging import get_logger
from .base import PaymentIntent, PaymentResponse, ProviderError, QueryResult

logger = get_logger("billing.zpay")


@dataclass(frozen=True, slots=True)
class ZpayContract:
    """网关契约常量。**实际商户文档有差异时只改这一个块**，不动业务代码。

    这也是通过条件 #1 的落点：拿到真实商户参数后走一笔 0.01 元的真单，
    把 `img`/`qr_code`/`payurl` 的真实形态补记在这里。
    """

    #: 主路径：API 模式，返回二维码/支付链接。
    create_path: str = "/mapi.php"
    #: 兜底：页面跳转模式（移动端 / 微信内置浏览器）。
    page_path: str = "/submit.php"
    #: 查单：用 `key` 直接鉴权，不走签名。`status` 是整数 1/0。
    query_path: str = "/api.php"
    query_action: str = "order"
    #: 通知里的成功状态字符串（与查单的整数 `1` **不可混用**）。
    success_status: str = "TRADE_SUCCESS"
    #: `out_trade_no` 的网关上限（SKILL：max 32 chars）。我方生成 22 字符，留足余量。
    max_out_trade_no_len: int = 32
    #: `name` 字段按 **UTF-8 字节** 截断（按字符截断会产生乱码）。
    max_name_bytes: int = 64
    #: 出站超时与重试（§28.2.1）。
    timeout_sec: float = 10.0
    retries: int = 2
    backoff_sec: tuple[float, ...] = (1.0, 3.0)
    #: 网关通知的重试序列（SKILL 原文）。写在代码里是为了让"幂等锁是必需项"这件事有出处。
    notify_retry_schedule: tuple[int, ...] = (0, 15, 15, 30, 180, 1800, 1800, 1800, 1800, 3600)


ZPAY_CONTRACT = ZpayContract()


def yuan_from_cents(amount_cents: int) -> Decimal:
    """整数分 → 元（两位小数）。**唯一**的金额换算入口（D-28-1）。

    Args:
        amount_cents: 金额，单位分。

    Returns:
        `Decimal` 元值，已量化到 0.01。
    """
    return (Decimal(int(amount_cents)) / Decimal(100)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def money_str(amount_cents: int) -> str:
    """写给网关 `money` 字段的字符串形态（`"0.10"`，不是 `"0.1"`）。"""
    return str(yuan_from_cents(amount_cents))


def cents_from_money(value: object) -> int:
    """报文金额 → 整数分。**禁止** `float`（`0.1 * 100 == 10.000000000000002`）。

    Args:
        value: 网关回报的 `money`（字符串或 `Decimal`）。

    Returns:
        整数分。

    Raises:
        ProviderError: 金额不可解析。
    """
    try:
        parsed = Decimal(str(value).strip())
    except (InvalidOperation, AttributeError, ValueError) as exc:
        raise ProviderError(detail={"reason": "money_unparsable"}) from exc
    cents = (parsed * Decimal(100)).quantize(Decimal("1"), rounding=ROUND_HALF_UP)
    return int(cents)


def truncate_name(name: str) -> str:
    """`name` 按 **UTF-8 字节** 截断到 64 字节，且不切断多字节字符。

    按字符截断在纯 ASCII 时看起来没问题，但中英混排时会超字节上限（SKILL 的限制是字节），
    而按字节硬切会产生乱码。这里逐字符累加字节数。

    Args:
        name: 套餐名。

    Returns:
        不超过 64 字节的合法 UTF-8 字符串。
    """
    encoded = name.encode("utf-8")
    if len(encoded) <= ZPAY_CONTRACT.max_name_bytes:
        return name
    budget = ZPAY_CONTRACT.max_name_bytes
    kept: list[str] = []
    for char in name:
        size = len(char.encode("utf-8"))
        if budget - size < 0:
            break
        kept.append(char)
        budget -= size
    return "".join(kept) or name[:1]


def sign(params: dict[str, object], key: str) -> str:
    """Zpay MD5 签名（C 节，唯一实现）。

    步骤（顺序错一步就是另一串 hex）：

    1. 丢弃 `sign`、`sign_type`、**空值**（`None` / `""`）；
    2. 按 **ASCII 升序** 拼 `k=v&k=v`（**不做 URL 编码**再拼 —— 这是最常见的错法）；
    3. `MD5(拼串 + key)` → **小写** 32 位 hex。

    Args:
        params: 待签参数。
        key: 商户密钥。

    Returns:
        32 位小写 hex。
    """
    filtered = {
        str(name): value
        for name, value in params.items()
        if name not in ("sign", "sign_type") and value is not None and value != ""
    }
    joined = "&".join(f"{name}={filtered[name]}" for name in sorted(filtered))
    return hashlib.md5(f"{joined}{key}".encode()).hexdigest()  # noqa: S324 - 协议规定 MD5


def verify_sign(params: dict[str, object], key: str) -> bool:
    """验签，**时序安全**比较（`hmac.compare_digest`，与 `security/recovery.py` 一致）。

    先比长度再 `compare_digest`：`compare_digest` 对不等长直接返回 `False`，
    先判长度能让日志区分"签名缺失"与"签名错误"。

    Args:
        params: 收到的全部回调参数（含 `sign`）。
        key: 商户密钥。

    Returns:
        签名是否有效。缺失 `sign` 或 `key` 为空一律 `False`。
    """
    provided = params.get("sign")
    if not isinstance(provided, str) or not provided or not key:
        return False
    expected = sign(params, key)
    given = provided.strip().lower()
    if len(given) != len(expected):
        return False
    return hmac.compare_digest(given, expected)


def redact_url(url: str) -> str:
    """把出站 URL 里的 `key=` 值遮掉，用于日志。

    `RedactFilter` 已覆盖 `zpay_key=`，但查单 URL 里的参数名就是裸 `key=`，
    靠过滤器兜不如在这里先自己脱敏一次（RV-Y12 的直接复刻：脱敏表漏一个键名就等于明文落盘）。

    Args:
        url: 出站 URL。

    Returns:
        已脱敏的 URL。
    """
    parsed = urllib.parse.urlsplit(url)
    pairs = urllib.parse.parse_qsl(parsed.query, keep_blank_values=True)
    masked = [(name, "***" if name == "key" else value) for name, value in pairs]
    return urllib.parse.urlunsplit(parsed._replace(query=urllib.parse.urlencode(masked)))


class ZpayProvider:
    """真实通道。构造参数全部来自 `settings` KV（根管理员在设置页配置）。"""

    name = "zpay"

    def __init__(
        self,
        *,
        gateway: str,
        pid: str,
        key: str,
        notify_url: str,
        return_url: str,
        allow_alipay: bool = True,
        allow_wxpay: bool = True,
    ) -> None:
        self.gateway = gateway.rstrip("/")
        self.pid = pid
        self._key = key
        self.notify_url = notify_url
        self.return_url = return_url
        self.allow_alipay = allow_alipay
        self.allow_wxpay = allow_wxpay

    # ── 出站 ────────────────────────────────────────────────────────────────

    def _request(
        self,
        url: str,
        *,
        data: bytes | None = None,
        content_type: str | None = None,
        method: str = "GET",
    ) -> dict[str, object]:
        """带超时与重试的出站请求。返回解析后的 JSON dict。

        Raises:
            ProviderError: 三次都失败，或返回体不可解析。
        """
        attempts = ZPAY_CONTRACT.retries + 1
        last_error: Exception | None = None
        for attempt in range(attempts):
            try:
                request = urllib.request.Request(url, data=data, method=method)
                if content_type:
                    request.add_header("Content-Type", content_type)
                request.add_header("Accept", "application/json")
                with urllib.request.urlopen(request, timeout=ZPAY_CONTRACT.timeout_sec) as response:  # noqa: S310
                    body = response.read().decode("utf-8", errors="replace")
                return self._parse_json(body)
            except ProviderError as exc:
                # 网关明确回了"不可解析/业务失败" —— 重试没有意义。
                raise exc
            except (TimeoutError, urllib.error.URLError, urllib.error.HTTPError, OSError) as exc:
                last_error = exc
                logger.warning(
                    "zpay 出站失败 attempt=%s url=%s err=%s",
                    attempt + 1,
                    redact_url(url),
                    type(exc).__name__,
                )
                if attempt < ZPAY_CONTRACT.retries:
                    time.sleep(ZPAY_CONTRACT.backoff_sec[attempt])
        raise ProviderError(detail={"reason": "unreachable", "error": type(last_error).__name__})

    @staticmethod
    def _parse_json(body: str) -> dict[str, object]:
        """解析网关响应；非 JSON（例如 HTML 错误页）一律 `ProviderError`。

        ★实测（2026-11-27，真实 zpayz.cn）：网关同时把**整个 JSON 再当字符串包一层**，
        响应体形如 `"{\\"code\\":1,\\"msg\\":\\"查询订单号成功！\\"}"`，即双重编码。
        只解一层会拿到 `str` 而不是 `dict`，于是下单与查单**全部**误判为
        `unparsable_response` —— 真实支付在配置正确的情况下也 100% 失败。
        这里对 `str` 再解一层；单层 dict 的响应（测试假网关、部分网关版本）行为不变。
        """
        text = body.strip()
        try:
            parsed = json.loads(text)
        except ValueError as exc:
            # 只回 `reason`：远端返回体可能含 HTML/密钥痕迹，绝不进 detail。
            raise ProviderError(detail={"reason": "unparsable_response"}) from exc
        if isinstance(parsed, str):
            # 双重编码：外层是字符串字面量，内层才是真正的报文。
            try:
                parsed = json.loads(parsed)
            except ValueError as exc:
                raise ProviderError(detail={"reason": "unparsable_response"}) from exc
        if not isinstance(parsed, dict):
            raise ProviderError(detail={"reason": "unparsable_response"})
        return parsed

    # ── 下单 ────────────────────────────────────────────────────────────────

    def create(self, intent: PaymentIntent) -> PaymentResponse:
        """`POST {gateway}/mapi.php`（form-data）。

        `clientip` 必填、`return_url` **不发送**（B-1 / ★v2）。

        Args:
            intent: 下单意图。

        Returns:
            收银台需要的三态字段之一（`img` / `qr_code` / `payurl`）。

        Raises:
            ProviderError: 网关不可达，或 `code != 1`。
        """
        pay_type = self._normalise_pay_type(intent.pay_type)
        fields: dict[str, object] = {
            "pid": self.pid,
            "type": pay_type,
            "out_trade_no": intent.out_trade_no[: ZPAY_CONTRACT.max_out_trade_no_len],
            "notify_url": self.notify_url,
            "name": truncate_name(intent.name),
            "money": money_str(intent.amount_cents),
            # ★v2 必填：v1 缺此字段 ⇒ 真支付必被网关拒。
            "clientip": intent.client_ip or "127.0.0.1",
            "device": intent.device or "pc",
            "sign": "",
            "sign_type": "MD5",
        }
        fields["sign"] = sign(fields, self._key)
        body = urllib.parse.urlencode({name: str(value) for name, value in fields.items()}).encode("utf-8")
        payload = self._request(
            f"{self.gateway}{ZPAY_CONTRACT.create_path}",
            data=body,
            content_type="application/x-www-form-urlencoded",
            method="POST",
        )
        code = str(payload.get("code", "")).strip()
        if code != "1":
            # `msg` 只作 raw_status 留痕，不进 detail（可能含商户参数）。
            logger.warning("zpay 下单被拒 code=%s out_trade_no=%s", code or "?", intent.out_trade_no)
            raise ProviderError(detail={"status": code or "unknown"})
        trade_no = str(payload.get("trade_no") or "") or None
        return PaymentResponse(
            provider=self.name,
            pay_url=_first_str(payload, "payurl"),
            qr_code=_first_str(payload, "qr_code", "qrcode"),
            img=_first_str(payload, "img", "img_url"),
            provider_trade_no=trade_no,
            raw_status="code=1",
        )

    def _normalise_pay_type(self, pay_type: str) -> str:
        """把请求的支付方式夹到"后台已开启"的范围内。

        用户在收银台选的方式若被管理员关掉，退回第一个可用方式而不是报错 ——
        报错会让用户在一个**不能自己修好**的页面上卡住。
        """
        if pay_type == "wxpay" and not self.allow_wxpay:
            return "alipay"
        if pay_type == "alipay" and not self.allow_alipay:
            return "wxpay"
        return pay_type if pay_type in ("alipay", "wxpay") else "alipay"

    def page_form(self, intent: PaymentIntent) -> PaymentResponse:
        """`submit.php` 兜底（B-2）：**去掉 `clientip`、加上 `return_url`**，整页跳转。

        只在移动端 / 微信内置浏览器使用（微信内跳转会被拦，必须整页提交）。

        Args:
            intent: 下单意图。

        Returns:
            带 `submit_url` 与 `submit_fields` 的响应。
        """
        fields: dict[str, str] = {
            "pid": self.pid,
            "type": self._normalise_pay_type(intent.pay_type),
            "out_trade_no": intent.out_trade_no[: ZPAY_CONTRACT.max_out_trade_no_len],
            "notify_url": self.notify_url,
            "return_url": intent.return_url or self.return_url,
            "name": truncate_name(intent.name),
            "money": money_str(intent.amount_cents),
            "sign": "",
            "sign_type": "MD5",
        }
        fields["sign"] = sign(fields, self._key)
        return PaymentResponse(
            provider=self.name,
            submit_url=f"{self.gateway}{ZPAY_CONTRACT.page_path}",
            submit_fields=fields,
            raw_status="page_mode",
        )

    # ── 查单 ────────────────────────────────────────────────────────────────

    def query(self, out_trade_no: str) -> QueryResult:
        """`GET {gateway}/api.php?act=order&pid=&key=&out_trade_no=`。

        ★v2：该接口**用 `key` 参数直接鉴权，不走签名**；返回 `status` 是**整数**
        （`1` 已付 / `0` 未付）。解析时同时兼容字符串 `"1"` —— 不要写
        `data["status"] is True`。

        Args:
            out_trade_no: 我方订单号。

        Returns:
            查单结果。

        Raises:
            ProviderError: 网关不可达或返回不可解析。
        """
        query = urllib.parse.urlencode(
            {
                "act": ZPAY_CONTRACT.query_action,
                "pid": self.pid,
                "key": self._key,
                "out_trade_no": out_trade_no,
            }
        )
        payload = self._request(f"{self.gateway}{ZPAY_CONTRACT.query_path}?{query}")
        status = str(payload.get("status", "")).strip()
        paid = status == "1"
        paid_cents: int | None = None
        if paid:
            money = payload.get("money")
            if money in (None, ""):
                raise ProviderError(detail={"reason": "money_missing"})
            paid_cents = cents_from_money(money)
        return QueryResult(
            paid=paid,
            paid_cents=paid_cents,
            provider_trade_no=str(payload.get("trade_no") or "") or None,
            provider_status=f"status={status}",
        )

    def return_url_for(self, out_trade_no: str) -> str:
        """同步回跳地址。`mapi.php` 主路径不会产生回跳（§28.2.4-E）。"""
        return self.return_url


def _first_str(payload: dict[str, object], *keys: str) -> str | None:
    """按优先级取第一个非空字符串字段（网关版本差异的兼容层）。"""
    for key in keys:
        value = payload.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return None
