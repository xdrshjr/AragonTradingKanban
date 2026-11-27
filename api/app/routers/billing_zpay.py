"""网关回调路由（spec §28.3.2，前缀 `/api/v1/billing/zpay`，2 条，`public`）。

两条路由**必须**在 `policy.py` 登记为 `public`，并且**不得**挂任何依赖 Cookie 或 `Origin`
的依赖项。此外**不改** `security/csrf.py`：实测 `check_origin()` 的第一条规则就是
"`Origin` 缺失 → 放行"（`if origin is None: return`），服务器之间的调用不带 `Origin`，
本来就不会被拦（E-R15）。少改一个安全模块就少一份回归风险。

三个协议细节（P0-1 ★v2）：

* `notify` 的**规范方法是 GET**（Zpay/EPayAPI 用查询参数回调），这里同时接受 POST 只是容错。
* 成功回**纯文本 `success`**，不是 JSON —— 不回 `success` 网关会一直重试。
  因此 `response_class=PlainTextResponse` 且**绕过**全局错误信封。
* 校验顺序固定：`pid` → 验签 → `trade_status` → 订单与状态 → 金额严格相等 → 应用。
  任一失败都回 `fail`（HTTP **200**），并留下 `notified` 留痕。

★ 留痕的唯一性（AC-311c / P1-7）：**每一次**回调都恰好写一条 `notified`，
无论成功还是失败。它必须落在**独立的已提交事务**里 —— 因为应用事务的重复分支
只 `flush()` 不回滚，而"第 2 次回调"的留痕正是排查重复扣款的唯一证据。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request
from fastapi.responses import PlainTextResponse, RedirectResponse
from sqlalchemy.orm import Session

from ..db.session import get_db
from ..logging import get_logger
from ..security import clock, ratelimit
from ..services import billing_service, payment_provider, settings_service
from ..services.payment_provider import zpay_provider

router = APIRouter(prefix="/billing/zpay", tags=["billing"])
logger = get_logger("billing.notify")

DbDep = Annotated[Session, Depends(get_db)]

SUCCESS = "success"
FAIL = "fail"


#: 三种结论。**必须是三种，不是两种**（SKILL 第 5 步）：非成功状态要回 `success`
#: 但什么都不做 —— 把它归进 `fail` 会让网关对着一条永远不成功的通知重试一整天，
#: 而它本来就已经"收到并正确理解"了。
VERDICT_APPLY = "apply"
VERDICT_ACK = "ack"
VERDICT_FAIL = "fail"


@dataclass(frozen=True, slots=True)
class _Verdict:
    """一次回调的判定结果。**先算完、再留痕、最后才应用** —— 顺序不能换。

    `note` 是留痕里的短标签（`pid_mismatch` / `sign_invalid` / `amount_mismatch` ...）。
    它让"签名错"与"金额错"在排障时一眼可分（AC-313 的核心要求）。
    """

    action: str
    sign_ok: bool
    note: str
    amount_cents: int | None = None
    trade_no: str | None = None
    order: Any = None


def _params_of(request: Request, form: dict[str, str]) -> dict[str, object]:
    """把查询参数与（可选的）表单参数合成一份平铺 dict。

    GET 是规范方法，所以查询参数优先；POST 只在网关某个版本改用表单时才起作用。
    """
    merged: dict[str, object] = dict(request.query_params)
    merged.update(form)
    return merged


async def _read_form(request: Request) -> dict[str, str]:
    """尽力读表单体；不是 form 编码就返回空 dict（`notify` 的规范方法是 GET）。"""
    content_type = request.headers.get("content-type", "")
    if request.method.upper() != "POST" or "form" not in content_type:
        return {}
    try:
        form = await request.form()
    except Exception:  # pragma: no cover - 畸形请求体不该让回调 500
        return {}
    return {str(key): str(value) for key, value in form.items()}


@router.get("/notify", response_class=PlainTextResponse)
async def notify_get(request: Request, db: DbDep) -> PlainTextResponse:
    """异步通知（**规范方法 GET**）。返回纯文本 `success` / `fail`。"""
    return await _handle_notify(request, db, await _read_form(request))


@router.post("/notify", response_class=PlainTextResponse)
async def notify_post(request: Request, db: DbDep) -> PlainTextResponse:
    """异步通知（POST 容错分支）。与 GET 走完全相同的校验与应用路径。"""
    return await _handle_notify(request, db, await _read_form(request))


def _judge(db: Session, params: dict[str, object], key: str) -> _Verdict:
    """纯判据：不写库、不发网络请求。返回该回 `success` 还是 `fail`。

    顺序即优先级（§28.2.4-D）：`pid` → 验签 → `trade_status` → 订单与状态 → 金额。
    每一层都能单独说清"为什么拒"，这是 `note` 存在的理由。
    """
    out_trade_no = str(params.get("out_trade_no") or "")

    if str(params.get("pid") or "") != settings_service.billing_zpay_pid(db):
        return _Verdict(action=VERDICT_FAIL, sign_ok=False, note="pid_mismatch")

    if not zpay_provider.verify_sign(params, key):
        return _Verdict(action=VERDICT_FAIL, sign_ok=False, note="sign_invalid")

    # 到这里签名是对的 —— 之后的所有失败都记 `sign_ok=True`（AC-313 的可区分性）。
    order = billing_service.get_order_by_out_trade_no(db, out_trade_no) if out_trade_no else None
    provider_status = str(params.get("trade_status") or "")

    if provider_status != zpay_provider.ZPAY_CONTRACT.success_status:
        # 非成功状态：确认收到即可，不改任何东西（SKILL 第 5 步）。
        return _Verdict(action=VERDICT_ACK, sign_ok=True, note="status_not_success", order=order)

    if order is None:
        logger.warning("通知指向不存在的订单 out_trade_no=%s", out_trade_no or "-")
        return _Verdict(action=VERDICT_FAIL, sign_ok=True, note="order_missing")

    if order.status == "paid":
        # 幂等：已是 paid 直接回 success（重放 3 次都回 success，AC-315）。
        return _Verdict(action=VERDICT_ACK, sign_ok=True, note="already_paid", order=order)

    if order.status not in ("created", "pending"):
        return _Verdict(action=VERDICT_FAIL, sign_ok=True, note=f"status_{order.status}", order=order)

    try:
        paid_cents = zpay_provider.cents_from_money(params.get("money"))
    except payment_provider.ProviderError:
        return _Verdict(action=VERDICT_FAIL, sign_ok=True, note="money_unparsable", order=order)

    if paid_cents != int(order.amount_cents):
        logger.warning(
            "通知金额与订单不符 out_trade_no=%s expected=%s actual=%s",
            out_trade_no,
            order.amount_cents,
            paid_cents,
        )
        return _Verdict(
            action=VERDICT_FAIL,
            sign_ok=True,
            note="amount_mismatch",
            amount_cents=paid_cents,
            order=order,
        )

    return _Verdict(
        action=VERDICT_APPLY,
        sign_ok=True,
        note="apply",
        amount_cents=paid_cents,
        trade_no=str(params.get("trade_no") or "") or None,
        order=order,
    )


async def _handle_notify(request: Request, db: Session, form: dict[str, str]) -> PlainTextResponse:
    """通知的唯一实现（GET / POST 共用）。

    必须 **5 秒内**响应（SKILL 明示），否则网关判失败并按
    `0/15/15/30/180/1800×4/3600` 秒重试。因此这里只做一次判定、一次留痕、一次应用。

    Returns:
        `PlainTextResponse("success")` 或 `PlainTextResponse("fail")`，HTTP 状态恒 200。
    """
    moment = clock.now()
    # 全站兜底（§28.3.4）：这两条是**唯一无 Cookie、无鉴权**的写路径，每次调用都会
    # 立刻 commit 一行 `payment_events`，而 `out_trade_no` 完全由调用方控制。
    # 按 IP 的 `billing.notify` 只能挡住单机刷，挡不住分布式刷；这一层是全站总量闸。
    # 口径按 spec 写死的：**不按 `out_trade_no` 去重计数** —— 否则一条被反复重试的
    # 坏单会独占预算，反而挡住其他正常单。
    ratelimit.check("billing.notify_global", ratelimit.GLOBAL_KEY)
    params = _params_of(request, form)
    out_trade_no = str(params.get("out_trade_no") or "")
    key = settings_service.billing_zpay_key(db)

    verdict = _judge(db, params, key)
    # ★每一次回调都留一条 `notified`（AC-311c），且**独立提交**（P1-7 第 1 条）。
    _trace(db, verdict, out_trade_no, params=params, at=moment)

    if verdict.action == VERDICT_FAIL:
        return PlainTextResponse(FAIL)
    if verdict.action == VERDICT_ACK:
        # 两种"确认但不动手"：
        # * `already_paid` —— 幂等分支，回 success 否则网关重试到天亮；
        # * `status_not_success` —— SKILL 第 5 步的明确要求（收到即确认）。
        return PlainTextResponse(SUCCESS)

    billing_service.apply_payment(
        db,
        verdict.order,
        provider_trade_no=verdict.trade_no,
        paid_cents=int(verdict.amount_cents or 0),
        at=moment,
        source="notify",
    )
    return PlainTextResponse(SUCCESS)


def _trace(
    db: Session,
    verdict: _Verdict,
    out_trade_no: str,
    *,
    params: dict[str, object],
    at: Any,
) -> None:
    """落一条 `notified` 留痕（**独立事务**，P1-7 第 1 条）。

    日志里**不出现** `key` / `sign` 原值：`logging.RedactFilter` 已覆盖两者，
    这里再显式只打结果标签与订单号，不打印任何报文内容（D-28-9）。
    """
    logger.info(
        "zpay 通知 out_trade_no=%s note=%s sign_ok=%s",
        out_trade_no or "-",
        verdict.note,
        int(verdict.sign_ok),
    )
    billing_service.record_notified(
        db,
        verdict.order,
        out_trade_no=out_trade_no,
        sign_ok=verdict.sign_ok,
        provider_status=str(params.get("trade_status") or "") or None,
        amount_cents=verdict.amount_cents,
        provider_trade_no=verdict.trade_no or (str(params.get("trade_no") or "") or None),
        note=verdict.note,
        at=at,
    )


@router.get("/return")
def return_redirect(request: Request) -> RedirectResponse:
    """同步回跳：**只做 302，绝不改状态**（D-28-8，AC-317）。

    `return_url` 的参数由浏览器带回，可被篡改、可被伪造。把它当支付凭据是最经典的
    上线事故。就算回跳完全丢失，`notify` 仍会到；两者都丢还有 `sync` 主动查单。
    """
    out_trade_no = str(request.query_params.get("out_trade_no") or "")
    base = settings_service.public_base_url()
    target = (
        f"{base}/billing/result?outTradeNo={out_trade_no}"
        if base
        else f"/billing/result?outTradeNo={out_trade_no}"
    )
    return RedirectResponse(target, status_code=302)
