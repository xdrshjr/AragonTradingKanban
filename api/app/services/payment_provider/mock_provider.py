"""模拟支付通道（出厂默认，D-28-2 / D-28-3）。

**它不是旁路。** 它与 `zpay_provider` 实现同一个 `Provider` 协议、走同一条
`billing_service` 业务链；区别只有两点：

* `create()` 不访问网络，返回一个本地收银台地址（前端因此**没有** `submit_fields`，
  不会跳去任何外部站点）；
* `query()` 恒返回"未支付" —— 模拟支付的动作由**显式端点** `POST .../mock-pay` 驱动，
  不由轮询驱动。这一点很重要：如果 `query()` 也能把订单变已付，那么"点一下查单就能白拿套餐"
  就成立，而 `sync` 端点在生产里对 mock 单仍是开放的。

真实支付切换后本通道仍然存在（历史 mock 单要能被正确处理），但 `mock-pay` 端点会
**重读** `billing.provider` 并 403 —— 这是本功能唯一的"免费升级"漏洞，护栏在
`billing_service.assert_mock_payable()`。
"""

from __future__ import annotations

from .base import PaymentIntent, PaymentResponse, QueryResult


class MockProvider:
    """本地模拟支付。无网络、无状态、无副作用。"""

    name = "mock"

    def create(self, intent: PaymentIntent) -> PaymentResponse:
        """返回本地收银台地址。`submit_fields` 恒空（不跳外部站点）。

        Args:
            intent: 下单意图。

        Returns:
            只有 `pay_url` 与回跳地址填充的响应。
        """
        return PaymentResponse(
            provider=self.name,
            pay_url=self.return_url_for(intent.out_trade_no),
            provider_trade_no=f"MOCK{intent.out_trade_no}",
            raw_status="MOCK_PENDING",
        )

    def query(self, out_trade_no: str) -> QueryResult:
        """恒"未支付"：模拟支付只由显式 `mock-pay` 端点驱动。

        Args:
            out_trade_no: 我方订单号（本通道不使用，仅为满足协议）。

        Returns:
            永远 `paid=False`。
        """
        return QueryResult(paid=False, provider_status="MOCK_PENDING")

    def return_url_for(self, out_trade_no: str) -> str:
        """本地收银台路径（前端路由，不是 API 路径）。"""
        return f"/billing/checkout/{out_trade_no}"
