"""支付通道的值对象与协议（spec §28.2.1 / §28.2.4）。

**provider 不认识订单表。** 它只收一个 `PaymentIntent` 值对象，返回一个 `PaymentResponse`。
这条边界不是洁癖：它让 `zpay_provider` 与 `mock_provider` 都能被单测完全脱网驱动，
也让"切到真支付"只是换一个实现，而不是重写一条业务链（D-28-2）。

`ProviderError` 只有一个：网关不可达、返回不可解析、`code != 1`，对外一律映射成
`502 payment_gateway_error`。区分更细的网关错误没有产品意义——用户能做的事只有"稍后重试"。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Protocol


@dataclass(frozen=True, slots=True)
class PaymentIntent:
    """一次下单请求。字段是**所有通道的并集**，各通道只取自己需要的。

    `money` 用 `Decimal` 而不是 `float`：它只在这里作为**字符串**流向网关，
    算术永远在整数分上做（D-28-1）。
    """

    out_trade_no: str
    name: str
    #: 金额（元，`Decimal("0.10")`）。写入网关的 `money` 字段就是这个的两位小数字符串。
    money: object
    amount_cents: int
    pay_type: str
    client_ip: str
    notify_url: str
    return_url: str
    device: str = "pc"


@dataclass(frozen=True, slots=True)
class PaymentResponse:
    """下单响应。收银台按 `img → qr_code → payurl` 优先级取用（§28.2.8 三态）。

    `submit_fields` 非空时表示"页面跳转模式"（`submit.php`），前端用自提交表单整页跳转；
    这是微信内置浏览器的兜底路径（P1-13）。
    """

    #: `mock` / `zpay`
    provider: str
    #: `mock` 模式下是本地收银台地址；`zpay` 模式下可能为空（有 `img` 时不需要）。
    pay_url: str | None = None
    qr_code: str | None = None
    img: str | None = None
    #: 网关侧订单号（`trade_no`）。
    provider_trade_no: str | None = None
    #: `submit.php` 兜底：非空则前端整页跳转。
    submit_url: str | None = None
    submit_fields: dict[str, str] = field(default_factory=dict)
    #: 网关原始返回，供 `payment_events` 留痕（**已剔除密钥**）。
    raw_status: str | None = None


@dataclass(frozen=True, slots=True)
class QueryResult:
    """主动查单（`api.php?act=order`）的结果。

    `paid_cents` 是**从报文解析出的整数分**，不是布尔：对账需要知道"网关说实收多少"，
    只回一个 `paid=True` 就无法发现"报单 0.10、实收 0.01"那批单。
    """

    paid: bool
    paid_cents: int | None = None
    provider_trade_no: str | None = None
    provider_status: str | None = None


class ProviderError(Exception):
    """网关不可达 / 返回不可解析 / `code != 1`。对外映射 `502 payment_gateway_error`。

    `detail` 里**只能**放可公开的字段（`status` / 远端 `code`）；`key`、`sign` 原值
    永远不得出现在这里，也不得进日志（D-28-9）。
    """

    def __init__(self, message: str = "支付网关暂时不可用", *, detail: dict[str, object] | None = None) -> None:
        self.message = message
        self.detail: dict[str, object] = detail or {}
        super().__init__(self.message)


class Provider(Protocol):
    """一个支付通道。`name` 用于订单行的 `provider` 快照。"""

    name: str

    def create(self, intent: PaymentIntent) -> PaymentResponse:
        """下单。失败抛 `ProviderError`。"""
        ...

    def query(self, out_trade_no: str) -> QueryResult:
        """主动查单。失败抛 `ProviderError`（`sync` 路径把它映射成 502）。"""
        ...

    def return_url_for(self, out_trade_no: str) -> str:
        """同步回跳地址（只有 `submit.php` 会产生回跳，§28.2.4-E）。"""
        ...
