"""`/reports/{report_id}/annotations` 与 `/annotations/{annotation_id}` —— 批注与书签。

`annotations-api` 契约（四条路由，全部登记在 `security/policy.py`，权限复用
`report.manage_own`，不新增权限词）：

* `GET    /api/v1/reports/{report_id}/annotations` → `{items:[...]}`
* `POST   /api/v1/reports/{report_id}/annotations` → 201，body `{blockId, kind, quote?, body?}`
* `PATCH  /api/v1/annotations/{annotation_id}` → 200，body `{body?}`
* `DELETE /api/v1/annotations/{annotation_id}` → 204

路由只做 HTTP 编排：参数校验、对象级授权与读写都在 `services/annotation_service.py`。
两个 404（报告不是你的 / 批注不是你的）与"不存在"同一个响应——差异本身就是泄露。
guest 由 `enforce()` 在进入路由前即 401 `unauthorized`。

请求 / 响应模型定义在本文件而不是 `app/schemas/`：本工作包不改动共享 schema 目录，
而这两组形状只服务于这四条路由（字段名与 `annotation_service.to_dict` 一一对应）。
"""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, Response, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..db.session import get_db
from ..models import ReportAnnotation
from ..security import deps
from ..security.principal import Principal
from ..services import annotation_service

router = APIRouter(tags=["annotations"])


class AnnotationOut(BaseModel):
    """一条批注 / 书签（`annotations-api` 契约的响应项）。"""

    id: str
    reportId: str
    blockId: str
    kind: Literal["note", "bookmark"]
    quote: str | None = None
    body: str | None = None
    createdAt: str


class AnnotationListResponse(BaseModel):
    items: list[AnnotationOut]


class AnnotationCreate(BaseModel):
    """POST 入参。

    长度上限在这里只作**硬顶**（挡住荒谬载荷），产品级规则与错误码由服务层给出，
    这样 `BadRequest`（422）与 pydantic 的 `validation_error` 不会两处打架。
    """

    blockId: str = Field(min_length=1, max_length=annotation_service.MAX_BLOCK_ID_CHARS)
    kind: str = Field(min_length=1, max_length=16)
    quote: str | None = Field(default=None, max_length=4000)
    body: str | None = Field(default=None, max_length=8000)


class AnnotationPatch(BaseModel):
    """PATCH 入参：只有 `body` 可改（批注的锚点与类型不可变）。"""

    body: str | None = Field(default=None, max_length=8000)


def _out(row: ReportAnnotation) -> AnnotationOut:
    return AnnotationOut.model_validate(annotation_service.to_dict(row))


@router.get("/reports/{report_id}/annotations", response_model=AnnotationListResponse)
def list_annotations(
    report_id: str,
    response: Response,
    db: Session = Depends(get_db),
    principal: Principal = Depends(deps.get_principal),
) -> AnnotationListResponse:
    """该报告上**我的**批注（管理员也看不到别人的——批注是私人笔记）。"""
    # 个人数据，且读的一次响应与"谁在问"强相关：绝不能被任何缓存复用（同
    # `routers/watchlist.py` 的 GET，RV-15）。`/api/v1/reports/*` 不在
    # `main._PRIVATE_PREFIXES` 里（那一族里有公开的报告读取），所以在这里钉。
    response.headers["Cache-Control"] = "private, no-store"
    rows = annotation_service.list_for_report(db, principal, report_id)
    return AnnotationListResponse(items=[_out(row) for row in rows])


@router.post(
    "/reports/{report_id}/annotations",
    response_model=AnnotationOut,
    status_code=status.HTTP_201_CREATED,
)
def create_annotation(
    report_id: str,
    payload: AnnotationCreate,
    db: Session = Depends(get_db),
    principal: Principal = Depends(deps.get_principal),
) -> AnnotationOut:
    """新建笔记或书签。报告不是你的 ⇒ 404（`report_not_found`）。"""
    row = annotation_service.create(
        db,
        principal,
        report_id,
        block_id=payload.blockId,
        kind=payload.kind,
        quote=payload.quote,
        body=payload.body,
    )
    return _out(row)


@router.patch("/annotations/{annotation_id}", response_model=AnnotationOut)
def patch_annotation(
    annotation_id: str,
    payload: AnnotationPatch,
    db: Session = Depends(get_db),
    principal: Principal = Depends(deps.get_principal),
) -> AnnotationOut:
    """改正文。别人的批注 ⇒ 404（不泄露存在性）。"""
    fields = payload.model_fields_set
    row = annotation_service.update(
        db,
        principal,
        annotation_id,
        body=payload.body if "body" in fields else annotation_service.UNSET,
    )
    return _out(row)


@router.delete(
    "/annotations/{annotation_id}", status_code=status.HTTP_204_NO_CONTENT
)
def delete_annotation(
    annotation_id: str,
    db: Session = Depends(get_db),
    principal: Principal = Depends(deps.get_principal),
) -> Response:
    """删除自己的批注 / 书签；别人的 ⇒ 404。"""
    annotation_service.delete(db, principal, annotation_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
