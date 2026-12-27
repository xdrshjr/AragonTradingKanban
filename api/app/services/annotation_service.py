"""批注与书签的服务层：输入校验 + 对象级授权 + 读写（WP annotations）。

这一层承担三件路由不负责的事：

1. **输入校验**（`BadRequest`）：`blockId` 非空且不超长、`kind` 只能是
   `note` / `bookmark`、`note` 必须有正文、`quote` / `body` 有上限且不得含控制字符。
   路由层的 Pydantic 模型只负责"字段类型对不对"，内容规则全在这里——只有一份。
2. **对象级授权**（`ReportNotFound` / `NotFound`，一律 404）：报告必须归调用者
   管理（拥有一份报告，或持 `report.manage_any`），批注必须由调用者本人书写。
   "不是你的"与"不存在"必须是同一个响应，否则 404/403 的差异本身就泄露了存在性。
3. **仅本人可见**：列表永远按 `principal.user_id` 过滤；管理员也**不**越过这条
   （批注是私人笔记，不是需要审核的站内内容）。所以越权读/改/删都得到 404。

`block_id` 是不透明锚点（`services/block_text.block_ids()` 的 `sectionId#index`）；
这里不解析、不校验它是否仍存在于文档——块顺序变了锚点会悬空，但笔记正文仍可读。
"""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db.base import iso
from ..errors import BadRequest, Forbidden, NotFound, ReportNotFound, Unauthorized
from ..models import ANNOTATION_KINDS, Report, ReportAnnotation
from ..security import objects
from ..security.principal import Principal
from . import report_service

#: 允许的批注类型。**单一真源**是 `models.annotation.ANNOTATION_KINDS`（与数据库
#: CHECK 同一集合），这里只是本模块的别名，不再抄第二份字面量。
KINDS = ANNOTATION_KINDS

#: 字段上限。`blockId` 必须 <= 列的 `String(80)`，其余是产品级上限。
MAX_BLOCK_ID_CHARS = 80
MAX_QUOTE_CHARS = 500
MAX_BODY_CHARS = 4000

#: PATCH 的"没给 body"哨兵：与"显式给 null（清空书签标签）"是两件事。
UNSET: Any = object()


def new_id() -> str:
    """`ann_` + uuid4 hex（36 字符，落在 `String(40)` 内）。"""
    return f"ann_{uuid.uuid4().hex}"


def _has_control(text: str) -> bool:
    """除 `\\n` / `\\t` 之外的 C0 控制字符与 DEL 一律拒绝（日志与导出都怕它们）。"""
    return any(ord(ch) < 0x20 and ch not in ("\n", "\t") for ch in text) or "\x7f" in text


def _clean_text(value: str) -> str:
    return value.replace("\r\n", "\n").replace("\r", "\n").strip()


def normalize_block_id(value: str) -> str:
    """内容块锚点：去首尾空白后必须非空、不超长、无控制字符。"""
    block_id = (value or "").strip()
    if not block_id:
        raise BadRequest("批注必须锚定到一个内容块", detail={"field": "blockId"})
    if len(block_id) > MAX_BLOCK_ID_CHARS:
        raise BadRequest(
            f"内容块标识不能超过 {MAX_BLOCK_ID_CHARS} 个字符",
            detail={"field": "blockId", "maxChars": MAX_BLOCK_ID_CHARS},
        )
    if _has_control(block_id):
        raise BadRequest("内容块标识包含控制字符", detail={"field": "blockId"})
    return block_id


def normalize_kind(value: str) -> str:
    """`note` 或 `bookmark`，其余一律拒绝（数据库 CHECK 是第二道锁）。"""
    kind = (value or "").strip()
    if kind not in KINDS:
        raise BadRequest(
            "批注类型只能是 note 或 bookmark",
            detail={"field": "kind", "allowed": list(KINDS)},
        )
    return kind


def _normalize_optional_text(value: str | None, *, field: str, max_chars: int) -> str | None:
    if value is None:
        return None
    text = _clean_text(value)
    if not text:
        return None
    if len(text) > max_chars:
        raise BadRequest(
            f"{field} 不能超过 {max_chars} 个字符",
            detail={"field": field, "maxChars": max_chars},
        )
    if _has_control(text):
        raise BadRequest(f"{field} 包含控制字符", detail={"field": field})
    return text


def normalize_body(value: str | None, *, required: bool) -> str | None:
    """正文（note 必填、bookmark 可空）。`required` 由调用方按 kind 决定。"""
    text = _normalize_optional_text(value, field="body", max_chars=MAX_BODY_CHARS)
    if required and not text:
        raise BadRequest("笔记必须包含正文", detail={"field": "body"})
    return text


def _deny_guest(principal: Principal) -> None:
    if principal.kind == "guest":
        raise Unauthorized(reason="no_session")


def _actor_id(principal: Principal) -> str:
    """写入时必须有真实用户身份：批注归属到人，service/system 主体没有"我的"。"""
    _deny_guest(principal)
    if principal.kind != "user" or not principal.user_id:
        raise Forbidden(permission="report.manage_own")
    return principal.user_id


def _load_report(db: Session, principal: Principal, report_id: str) -> Report:
    """调用者能管理的报告，否则与"不存在"同一个 404（不泄露存在性）。"""
    report = report_service.get(db, report_id)
    if report is None or not objects.can_manage_report(principal, report):
        raise ReportNotFound()
    return report


def _load_owned(db: Session, principal: Principal, annotation_id: str) -> ReportAnnotation:
    """调用者自己写的批注，否则 404（管理员也不越过——私人笔记不设审核面）。"""
    row = db.get(ReportAnnotation, annotation_id)
    if row is None or principal.user_id is None or row.user_id != principal.user_id:
        raise NotFound()
    return row


def list_for_report(db: Session, principal: Principal, report_id: str) -> list[ReportAnnotation]:
    """某份报告上**我的**批注（按写入顺序）。读取前先确认报告归调用者管理。"""
    _deny_guest(principal)
    _load_report(db, principal, report_id)
    if not principal.user_id:
        return []
    rows = (
        db.execute(
            select(ReportAnnotation)
            .where(
                ReportAnnotation.report_id == report_id,
                ReportAnnotation.user_id == principal.user_id,
            )
            .order_by(ReportAnnotation.created_at.asc(), ReportAnnotation.id.asc())
        )
        .scalars()
        .all()
    )
    return list(rows)


def create(
    db: Session,
    principal: Principal,
    report_id: str,
    *,
    block_id: str,
    kind: str,
    quote: str | None = None,
    body: str | None = None,
) -> ReportAnnotation:
    """新建一条批注 / 书签并提交。参数校验失败 → `BadRequest`。"""
    _load_report(db, principal, report_id)
    user_id = _actor_id(principal)
    normalized_kind = normalize_kind(kind)
    row = ReportAnnotation(
        id=new_id(),
        user_id=user_id,
        report_id=report_id,
        block_id=normalize_block_id(block_id),
        kind=normalized_kind,
        quote=_normalize_optional_text(quote, field="quote", max_chars=MAX_QUOTE_CHARS),
        body=normalize_body(body, required=normalized_kind == "note"),
        created_at=iso(),
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


def update(
    db: Session,
    principal: Principal,
    annotation_id: str,
    *,
    body: str | None = UNSET,
) -> ReportAnnotation:
    """改正文（PATCH 唯一可改字段）。别人的批注 → 404；空正文的笔记 → `BadRequest`。"""
    _deny_guest(principal)
    row = _load_owned(db, principal, annotation_id)
    if body is UNSET:
        raise BadRequest("缺少要修改的字段", detail={"field": "body"})
    row.body = normalize_body(body, required=row.kind == "note")
    db.commit()
    db.refresh(row)
    return row


def delete(db: Session, principal: Principal, annotation_id: str) -> None:
    """删除自己的批注；别人的批注 → 404（不泄露存在性）。"""
    _deny_guest(principal)
    row = _load_owned(db, principal, annotation_id)
    db.delete(row)
    db.commit()


def to_dict(row: ReportAnnotation) -> dict[str, Any]:
    """出参形状（`annotations-api` 契约）：camelCase，`quote` / `body` 可为 null。"""
    return {
        "id": row.id,
        "reportId": row.report_id,
        "blockId": row.block_id,
        "kind": row.kind,
        "quote": row.quote,
        "body": row.body,
        "createdAt": row.created_at,
    }
