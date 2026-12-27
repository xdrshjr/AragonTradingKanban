"""ReportAnnotation — 一份报告上的个人批注 / 书签（迁移 `0019_report_annotations`）。

三条结构性约束，不是风格偏好：

* **这是个人数据。** 每一行都有归属（`user_id NOT NULL`），任何读路径都只返回
  本人的行；"不是你写的"与"不存在"由服务层归一成同一个 404，不泄露存在性。
* **`block_id` 是派生值**（`services/block_text.block_ids()` 的 `sectionId#index`，
  前端镜像在 `web/lib/blocks.ts`），这里把它当**不透明锚点**存下来：从不解析它。
  块顺序日后变了锚点会悬空，但批注正文仍然可读——这比拒绝保存更有用。
* **`quote` 是摘录、`body` 是正文**，两者都允许 `NULL`：书签可以只有位置，
  笔记必须至少有一段正文（服务层校验）。
"""

from __future__ import annotations

from sqlalchemy import CheckConstraint, ForeignKey, Index, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from ..db.base import Base

#: 允许的 `kind` 取值；数据库侧由 CHECK 约束守住同一份集合。
ANNOTATION_KINDS = ("note", "bookmark")


class ReportAnnotation(Base):
    __tablename__ = "report_annotations"

    #: `ann_` + uuid4 hex（40 字符，与 `report_asks.id` 同形）。
    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    user_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    report_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("reports.id", ondelete="CASCADE"), nullable=False
    )
    block_id: Mapped[str] = mapped_column(String(80), nullable=False)
    #: note | bookmark —— CHECK 约束同库面，见 `__table_args__`。
    kind: Mapped[str] = mapped_column(String(16), nullable=False)
    #: 被批注的原文摘录（可空）。
    quote: Mapped[str | None] = mapped_column(Text)
    #: 批注正文 / 书签标签（可空；note 必填由服务层保证）。
    body: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[str] = mapped_column(Text, nullable=False)

    __table_args__ = (
        # 命名约定 `ck_%(table_name)s_%(constraint_name)s` 把 `kind` 渲染成
        # `ck_report_annotations_kind`，与 0019 迁移里显式写的名字一致。
        CheckConstraint("kind IN ('note','bookmark')", name="kind"),
        # 列表查询的唯一形态：某份报告 × 某个人。业务上不会出现"全站批注列表"。
        Index("ix_report_annotations_report_user", "report_id", "user_id"),
        # 账号注销 / 个人数据导出 "我的全部批注"。
        Index("ix_report_annotations_user", "user_id"),
    )

    def __repr__(self) -> str:  # pragma: no cover
        return f"<ReportAnnotation {self.id} {self.kind} {self.block_id}>"
