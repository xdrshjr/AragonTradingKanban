"""计费域错误码（spec user-subscription-payment 附录 A）。

稳定码纪律：这些 `code` 字符串是对外契约，**更名等同破坏性变更**。
`HTTP` 状态与 `detail` 形状同样固定 —— 前端靠它们分支，不靠 message 文案。

集中在一个文件而不是散在 `errors.py`：`errors.py` 已经 800+ 行、装着全站错误码，
再往里塞 17 个计费错误会让它变成谁也读不完的巨石。而"计费域的错误码在这里"
本身就是一个有用的路标。
"""

from __future__ import annotations

from ..errors import AppError, Conflict, NotFound, Unavailable

# ── 错误码（附录 A）────────────────────────────────────────────────────────────


class BillingDisabled(Unavailable):
    code = "billing_disabled"
    message = "计费功能暂时关闭"


class BillingGatewayIncomplete(Unavailable):
    """provider=zpay 但缺 `pid`/`key`/`publicBaseUrl`。**拒绝下真单**而不是下坏单（R-10）。"""

    code = "billing_gateway_incomplete"
    status_code = 503
    message = "支付网关尚未配置完整"

    def __init__(self, message: str | None = None, *, missing: list[str] | None = None, **kwargs) -> None:
        super().__init__(message, detail={"missing": missing or []}, **kwargs)


class PlanNotFound(NotFound):
    code = "plan_not_found"
    message = "套餐不存在或已下架"

    def __init__(self, message: str | None = None, *, plan_id: str = "", **kwargs) -> None:
        super().__init__(message, detail={"planId": plan_id}, **kwargs)


class PlanNotPurchasable(AppError):
    code = "plan_not_purchasable"
    status_code = 422
    message = "该套餐不可购买"

    def __init__(self, message: str | None = None, *, plan_id: str = "", **kwargs) -> None:
        super().__init__(message, detail={"planId": plan_id}, **kwargs)


class FreePlanLocked(AppError):
    code = "free_plan_locked"
    status_code = 422
    message = "免费版是保留套餐，不可修改价格或下架"

    def __init__(self, message: str | None = None, *, field: str = "", **kwargs) -> None:
        super().__init__(message, detail={"field": field}, **kwargs)


class PlanIdTaken(Conflict):
    code = "plan_id_taken"
    message = "套餐标识已被占用"

    def __init__(self, message: str | None = None, *, plan_id: str = "", **kwargs) -> None:
        super().__init__(message, detail={"id": plan_id}, **kwargs)


class PlanInUse(Conflict):
    code = "plan_in_use"
    message = "套餐正在被使用"

    def __init__(self, message: str | None = None, *, plan_id: str = "", **kwargs) -> None:
        super().__init__(message, detail={"planId": plan_id}, **kwargs)


class OrderNotFound(NotFound):
    code = "order_not_found"
    message = "订单不存在"

    def __init__(self, message: str | None = None, **kwargs) -> None:
        super().__init__(message, detail={}, **kwargs)


class OrderNotPayable(AppError):
    code = "order_not_payable"
    status_code = 422
    message = "该订单当前不可支付"

    def __init__(self, message: str | None = None, *, status: str = "", **kwargs) -> None:
        super().__init__(message, detail={"status": status}, **kwargs)


class OrderExpired(AppError):
    code = "order_expired"
    status_code = 422
    message = "订单已过期，请重新下单"

    def __init__(self, message: str | None = None, *, expires_at: str = "", **kwargs) -> None:
        super().__init__(message, detail={"expiresAt": expires_at}, **kwargs)


class NothingToRenew(AppError):
    code = "nothing_to_renew"
    status_code = 422
    message = "当前没有可续费的订阅"

    def __init__(self, message: str | None = None, **kwargs) -> None:
        super().__init__(message, detail={}, **kwargs)


class MockPayForbidden(AppError):
    """**P0 护栏**（D-28-3）：真实支付下调用模拟支付 = 白拿套餐。

    判定必须**重读** `billing.provider`，不信 token、不信缓存、不信订单上的 provider 快照：
    快照记录的是"下单时"的通道，而护栏要守的是"现在"的通道。
    """

    code = "mock_pay_forbidden"
    status_code = 403
    message = "当前已启用真实支付，模拟支付不可用"

    def __init__(self, message: str | None = None, *, provider: str = "", **kwargs) -> None:
        super().__init__(message, detail={"provider": provider}, **kwargs)


class PaymentSignInvalid(AppError):
    code = "payment_sign_invalid"
    status_code = 400
    message = "支付签名校验失败"

    def __init__(self, message: str | None = None, **kwargs) -> None:
        super().__init__(message, detail={}, **kwargs)


class PaymentAmountMismatch(AppError):
    code = "payment_amount_mismatch"
    status_code = 400
    message = "支付金额与订单不一致"

    def __init__(
        self, message: str | None = None, *, expected: int = 0, actual: int = 0, **kwargs
    ) -> None:
        super().__init__(message, detail={"expected": expected, "actual": actual}, **kwargs)


class PaymentGatewayError(AppError):
    code = "payment_gateway_error"
    status_code = 502
    message = "支付网关暂时不可用"

    def __init__(self, message: str | None = None, *, detail: dict | None = None, **kwargs) -> None:
        super().__init__(message, detail=detail or {}, **kwargs)


class SubscriptionNotFound(NotFound):
    code = "subscription_not_found"
    message = "订阅不存在"

    def __init__(self, message: str | None = None, **kwargs) -> None:
        super().__init__(message, detail={}, **kwargs)


class SubscriptionConflict(Conflict):
    code = "subscription_conflict"
    message = "该用户已有生效中的订阅"

    def __init__(self, message: str | None = None, *, active_id: str = "", **kwargs) -> None:
        super().__init__(message, detail={"activeId": active_id}, **kwargs)


class FeatureNotInPlan(AppError):
    """当前套餐不含该能力（403 `feature_not_in_plan`，D-28-24 / §28.10.3.5）。

    `detail` 三个字段固定：`feature`（哪个能力）、`planId`（你现在是什么套餐，
    guest 恒为 `free`）、`requiredPlanId`（升到哪一档就有，由 `billing_plans`
    按 `tier` 升序**推导**，不硬编码 —— 管理员新建一档套餐就能自动成为升级目标）。

    落在计费域而不是 `errors.py`：后者是通用域且已 804 行，而计费域的 19 个错误类
    全在本模块（P1-1）。新类还必须进 `billing_service.__all__` 才能被路由导入。
    """

    code = "feature_not_in_plan"
    status_code = 403
    message = "当前套餐不包含该功能"

    def __init__(
        self,
        message: str | None = None,
        *,
        feature: str = "",
        plan_id: str = "free",
        required_plan_id: str | None = None,
        **kwargs,
    ) -> None:
        super().__init__(
            message,
            detail={
                "feature": feature,
                "planId": plan_id,
                "requiredPlanId": required_plan_id,
            },
            **kwargs,
        )

