"""`/asks` — report Q&A: `cite` (free, sync) and `deep` (paid, SSE) (§18.5.1).

★V4-P1-4: `deep` streams over `GET /asks/{id}/events?token=` and issues its own
short signature from `POST /asks/{id}/events-token`. Re-using
`/runs/{id}/events-token` was impossible — that endpoint checks run existence first,
so an ask id would always 404.

C-12: an ask never creates a `runs` row. Its lifecycle lives in `AskRegistry` and
its event log is `ask_events`.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from typing import Literal

from fastapi import APIRouter, Depends, Query, Request, Response, status
from fastapi.responses import StreamingResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import get_settings
from ..db.session import get_db
from ..errors import Forbidden, InvalidAskContext, ReportNotFound, Unauthorized
from ..models import Report, ReportAsk
from ..schemas.ask import AskListResponse, AskOut, AskQueuedResponse, AskRequest
from ..schemas.run import CancelResponse, EventsTokenResponse
from ..security import deps, objects
from ..security.principal import Principal
from ..services import ask_context, ask_service, quota_service, report_service
from ..services.sse_token import TOKEN_TTL_SEC, issue_sse_token, verify_sse_token

router = APIRouter(tags=["asks"])


def _is_failure_transcript(report: Report) -> bool:
    """这份报告是不是"失败说明书"（`provisional`）——`deep` 的唯一拒绝条件。

    判据落在**文档事实**上，而不是 `status` 字符串：`status` 会漂移
    （`report_service.py` 把被新版本顶下来的那一版改写成 `superseded`、把被扶正的旧版
    改写成 `ready`），而文档不会。两个判据都在 `report_doc.schema.json` 里，不需要新字段：
    `provisional`（持久标记）与 `sources`（失败说明书的来源清单必然是空数组）。

    `degraded` **不是**失败说明书：它有名副其实的正文与来源清单，只是接地率低于门限
    （`report_validator.GROUNDED_THRESHOLD`）；`run_deep()` 从不读 `status`，所以放行它
    不引入新的幻觉路径。

    读文档必须走 `load_doc_safe()`——它是 doc 的**唯一**读入口（`report_service.py`
    模块头的不变量 2）。这条门会在**任意一份历史报告**上求值，其中可能已经有 `doc_json`
    损坏的行；裸 `report.doc` 会在那里抛 `JSONDecodeError`，把一次干净的 409 变成 500。
    损坏行被换成"损坏壳"后自身就是 `provisional: True` + 空 `sources`，于是仍然落进
    "没有正文可问"，语义与用户看到的文案一致。
    """
    doc, _integrity = report_service.load_doc_safe(report)
    return doc.get("provisional") is True or not (doc.get("sources") or [])


def _load_report(db: Session, report_id: str) -> Report:
    report = report_service.get(db, report_id)
    if report is None:
        raise ReportNotFound()
    return report


def _load_ask(db: Session, ask_id: str) -> ReportAsk:
    ask = db.get(ReportAsk, ask_id)
    if ask is None:
        from ..errors import NotFound

        raise NotFound("该追问不存在")
    return ask


@router.post(
    "/reports/{report_id}/ask",
    response_model=AskOut | AskQueuedResponse,
    status_code=status.HTTP_200_OK,
)
async def ask_report(
    report_id: str,
    payload: AskRequest,
    response: Response,
    db: Session = Depends(get_db),
    principal: Principal = Depends(deps.get_principal),
) -> AskOut | AskQueuedResponse:
    """`cite` answers inline (200) — `deep` queues a task and returns 202 (§18.5.1)."""
    # ★v15：`cite` 公开（零成本、不计额度、按 IP 限速）；`deep` 要 `ask.deep`（guest → 401）+ `deep_ask` 额度。
    if payload.mode == "deep" and not principal.can("ask.deep"):
        if principal.kind == "guest":
            raise Unauthorized(reason="no_session")
        raise Forbidden(permission="ask.deep")
    report = _load_report(db, report_id)
    question = ask_service.normalize_question(payload.question)
    settings = get_settings()

    if payload.mode == "cite" and payload.contextAskIds:
        raise InvalidAskContext(detail={"reason": "mode_mismatch"})

    if payload.mode == "cite":
        ask = ask_service.ask_cite(db, report, question, user_id=principal.user_id)
        return ask_service.to_ask_out(ask)

    # ── deep ────────────────────────────────────────────────────────────────
    from ..errors import ReportNotReady, TooManyAsks

    if _is_failure_transcript(report):
        # 只拒"没有正文可问"的那一种；`suggestMode` 是"下一步做什么"，不是命令。
        raise ReportNotReady(detail={"status": report.status, "suggestMode": "cite"})
    context = ask_context.load_context(
        db, report, payload.contextAskIds, principal
    )
    # 额度是用户级、确定的，排在"每报告每日上限"这类名额类错误之前（与生成同一条优先级纪律）。
    quota_service.precheck(db, principal, "deep_ask")
    # ★v15：每 (报告, 用户) 计数；非 `user` 主体（service/open 模式）保持旧的全站口径。
    used = ask_service.daily_count(
        db, report.id, mode="deep", user_id=principal.user_id if principal.kind == "user" else None
    )
    if used >= settings.ask_daily_limit:
        raise TooManyAsks(
            detail={
                "limit": settings.ask_daily_limit,
                "used": used,
                "retryAfterMs": 24 * 60 * 60 * 1000,
                "suggestMode": "cite",
            }
        )

    ask = await asyncio.to_thread(
        ask_service.create_deep_ask, db, report, question, principal,
        context_ask_ids=context.ids,
    )
    ask_service.schedule_deep(ask.id)
    # Deep is asynchronous: 202 is the contract, and a client branching on it must
    # never see 200 (§18.5.1).
    response.status_code = status.HTTP_202_ACCEPTED
    return AskQueuedResponse(
        id=ask.id,
        askId=ask.id,
        status="queued",
        streamUrl=f"/api/v1/asks/{ask.id}/events",
        contextAskIds=ask.context_ask_ids,
    )


@router.get("/reports/{report_id}/asks", response_model=AskListResponse)
def list_asks(
    report_id: str,
    limit: int = Query(default=20, ge=1, le=100),
    db: Session = Depends(get_db),
    principal: Principal = Depends(deps.get_principal),
    scope: Literal["mine"] | None = Query(default=None),
) -> AskListResponse:
    _load_report(db, report_id)
    query = select(ReportAsk).where(ReportAsk.report_id == report_id)
    if scope == "mine":
        if principal.kind == "user":
            query = query.where(ReportAsk.user_id == principal.user_id)
        elif principal.open_mode:
            query = query.where(ReportAsk.user_id.is_(None))
        else:
            return AskListResponse(items=[], total=0)
    elif not principal.is_admin:
        # ★v15：只返回"我的"；guest 没有"我的" ⇒ 空列表 200。`user_id IS NULL` 的历史追问仅管理员可见。
        if principal.user_id is None:
            return AskListResponse(items=[], total=0)
        query = query.where(ReportAsk.user_id == principal.user_id)
    rows = db.execute(query.order_by(
        ReportAsk.created_at.desc(), ReportAsk.id.desc()
    ).limit(limit)).scalars().all()
    return AskListResponse(items=[ask_service.to_ask_out(row) for row in rows], total=len(rows))


@router.get("/asks/{ask_id}", response_model=AskOut)
def get_ask(
    ask_id: str, db: Session = Depends(get_db), principal: Principal = Depends(deps.get_principal)
) -> AskOut:
    ask = _load_ask(db, ask_id)
    objects.assert_can_access_ask(principal, ask)  # 他人 → 404（不泄露"存在但不是你的"）
    return ask_service.to_ask_out(ask)


@router.post("/asks/{ask_id}/events-token", response_model=EventsTokenResponse)
def ask_events_token(
    ask_id: str, db: Session = Depends(get_db), principal: Principal = Depends(deps.get_principal)
) -> EventsTokenResponse:
    """Bound to the **ask** id (★V4-P1-4). ★v15（RV-5）：对象级校验**只在这里**做一次——
    非拥有者拿不到令牌就拿不到流；`/events` 本身只验令牌（EventSource 不能带 Authorization）。"""
    objects.assert_can_access_ask(principal, _load_ask(db, ask_id))
    token, expires_in = issue_sse_token(ask_id)
    return EventsTokenResponse(token=token, expiresIn=expires_in or TOKEN_TTL_SEC)


def _sse_frame(event: dict[str, object]) -> str:
    return f"id: {event['seq']}\nevent: {event['type']}\ndata: {json.dumps(event['payload'], ensure_ascii=False)}\n\n"


@router.get("/asks/{ask_id}/events")
async def ask_events(
    ask_id: str,
    request: Request,
    after: int = Query(default=0, ge=0),
    token: str = Query(default=""),
    db: Session = Depends(get_db),
) -> StreamingResponse:
    _load_ask(db, ask_id)
    if not verify_sse_token(ask_id, token):
        raise Unauthorized("SSE token 无效或已过期（ask 流只接受绑定该 askId 的签名）")

    async def event_stream() -> AsyncIterator[str]:
        async for event in ask_service.stream_ask_events(ask_id, after):
            if event is None:
                yield ": ping\n\n"
                continue
            if await request.is_disconnected():  # pragma: no cover - client gone
                return
            yield _sse_frame(event)
            if event.get("type") in ("ask.done", "ask.error"):
                return

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache, no-transform",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.post("/asks/{ask_id}/cancel", response_model=CancelResponse)
def cancel_ask(
    ask_id: str, db: Session = Depends(get_db), principal: Principal = Depends(deps.get_principal)
) -> CancelResponse:
    ask = _load_ask(db, ask_id)
    objects.assert_can_access_ask(principal, ask)
    ask_service.request_cancel(db, ask)
    return CancelResponse(status="cancelling", runId=ask.id)
