"""支付通道工厂：按设置分派（对齐 `agent/build_runner` 的既有风格）。

**通道是每次读库现算的**，不缓存：根管理员在设置页把 `mock` 切到 `zpay` 之后，
下一张订单就必须走真通道（AC-199 同义：改设置无需重启）。缓存一个 provider 实例
会让"切真支付"变成"重启后才生效"，而重启这件事没人会记得做。

默认永远是 `mock`（D-28-2）：全新库不点任何按钮就能跑完整个支付流程。
"""

from __future__ import annotations

from sqlalchemy.orm import Session

from .. import settings_service
from .base import PaymentIntent, PaymentResponse, Provider, ProviderError, QueryResult
from .mock_provider import MockProvider
from .zpay_provider import (
    ZPAY_CONTRACT,
    ZpayProvider,
    cents_from_money,
    money_str,
    redact_url,
    sign,
    truncate_name,
    verify_sign,
    yuan_from_cents,
)

__all__ = [
    "ZPAY_CONTRACT",
    "MockProvider",
    "PaymentIntent",
    "PaymentResponse",
    "Provider",
    "ProviderError",
    "QueryResult",
    "ZpayProvider",
    "build_provider",
    "cents_from_money",
    "current_provider_name",
    "gateway_missing",
    "money_str",
    "redact_url",
    "sign",
    "truncate_name",
    "verify_sign",
    "yuan_from_cents",
]


def current_provider_name(db: Session) -> str:
    """当前通道名（`mock` / `zpay`）。非法值一律当 `mock`（安全侧：不至于让站点不可下单）。"""
    name = settings_service.billing_provider(db)
    return name if name in ("mock", "zpay") else "mock"


def gateway_missing(db: Session) -> list[str]:
    """真实支付还缺哪些配置。空列表 = 可以下真单。

    三个都必须有：`pid`、`key`、`public_base_url`（拼 `notify_url`）。
    少任何一个，下出来的都是一张**永远不会确认到账**的单 —— 那比直接拒单更糟，
    所以调用方拿它做 `503 billing_gateway_incomplete`（R-10）。

    Args:
        db: 请求级会话。

    Returns:
        缺失项的名字（前端直接显示这一列）。
    """
    missing: list[str] = []
    if not settings_service.billing_zpay_pid(db):
        missing.append("zpayPid")
    if not settings_service.billing_zpay_key(db):
        missing.append("zpayKey")
    if not settings_service.public_base_url():
        missing.append("publicBaseUrl")
    return missing


def build_provider(db: Session) -> Provider:
    """按当前设置构造 provider。

    Args:
        db: 请求级会话。

    Returns:
        `MockProvider` 或 `ZpayProvider`。真实通道缺配置时**仍然**返回实例 ——
        拦截在 `billing_service.create_order` 里做，因为那里才能给出
        `billing_gateway_incomplete` 的 `missing` 列表（构造期抛错会让设置页存不了半成品配置）。
    """
    if current_provider_name(db) == "zpay":
        base = settings_service.public_base_url().rstrip("/")
        return ZpayProvider(
            gateway=settings_service.billing_zpay_gateway(db),
            pid=settings_service.billing_zpay_pid(db),
            key=settings_service.billing_zpay_key(db),
            notify_url=f"{base}/api/v1/billing/zpay/notify" if base else "",
            return_url=f"{base}/api/v1/billing/zpay/return" if base else "",
            allow_alipay=settings_service.billing_zpay_alipay(db),
            allow_wxpay=settings_service.billing_zpay_wxpay(db),
        )
    return MockProvider()
