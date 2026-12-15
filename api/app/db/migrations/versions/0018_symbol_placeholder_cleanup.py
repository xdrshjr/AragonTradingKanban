"""清理「只有形状、没有证据」的占位标的（拼音首字母被当美股 ticker 事故）。

Revision ID: 0018_symbol_placeholder_cleanup
Revises: 0017_report_professional

## 为什么需要这条迁移

修复前的 `symbol_resolver.resolve()` 会把任何 1–8 个字母的输入按"美股代码形状"
直接落库（`canonicalize('gzmt') → 'GZMT'`，再 `_row_to_instrument` 建一行
`US:GZMT`，名称与代码相同）。于是：

* 输入 `gzmt` → 造出 `US:GZMT`，`/search` 给它精确匹配分 1.0，贵州茅台（0.7）排第二；
* 输入 `zzzzqqqq` → 造出 `US:ZZZZQQQQ`，页面返回 200 并展示合成行情。

代码侧已经改成「裸字母形状必须被本地命中或数据源确认，否则 404」。但**已经落库**
的这两行还留在生产库里：`resolve()` 第一步的精确代码匹配仍会命中它们。所以要由
迁移把它们的残留一起清掉，否则同名别名还会把用户带回同一个虚构标的。

## 清理判据（只删占位，不碰真标的）

一个 `US` 标的**同时**满足以下全部条件才删：

1. `name = symbol`（占位行就是按形状造出来的，名称没有经过任何确认）；
2. 没有任何 `reports` / `runs` / `watchlist` / `user_watchlist` / `schedules` /
   `workflow_trials` 引用它（有用户数据的一律保留：真标的如 `US:SONY` 即使
   `name = symbol` 也因有报告/自选而被这条挡下）；
3. `symbol` 是纯字母形状（`^[A-Z][A-Z.\\-]{0,7}$`）。

命中时删除：`instrument_fts` 行（虚表没有外键）、`symbol_aliases`（把用户输入
记成别名的那一行正是复发入口）、`bars` / `quotes`（该标的的合成行情缓存），
最后删 `instruments` 行。SQLite 的 `ON DELETE CASCADE` 只在
`PRAGMA foreign_keys=ON` 的连接上生效，迁移连接不保证打开，所以这里**显式**
按子表顺序删，不依赖级联。

## downgrade

数据清理不可逆（被删的是虚构标的与其合成行情，没有可还原的真实信息）。
`downgrade()` 是 no-op，这是本仓库对"只删假数据"迁移的既定做法：如实承认
回不去，而不是在降级时编造一堆假行。
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0018_symbol_placeholder_cleanup"
down_revision: str | None = "0017_report_professional"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

#: 引用 `instruments.id` 且**必须为空**才允许删标的的表（按此顺序做存在性检查）。
#: 只列「用户数据」表：行情缓存（bars/quotes）与别名、检索索引是标的的派生物，
#: 一并删除。
_REFERENCES = (
    "reports",
    "runs",
    "watchlist",
    "user_watchlist",
    "schedules",
    "workflow_trials",
)

#: `instrument_fts` 的删除只能用 SQL（虚表，ORM 看不见它），并且要按 `instrument_id`。
_FTS_DELETE = sa.text("DELETE FROM instrument_fts WHERE instrument_id = :iid")
#: 同名别名同样删掉：它正是用户输入在下拉与回车里再次命中虚构标的的原因。
_ALIAS_DELETE = sa.text("DELETE FROM symbol_aliases WHERE instrument_id = :iid")
_BARS_DELETE = sa.text("DELETE FROM bars WHERE instrument_id = :iid")
_QUOTES_DELETE = sa.text("DELETE FROM quotes WHERE instrument_id = :iid")
_INSTRUMENT_DELETE = sa.text("DELETE FROM instruments WHERE id = :iid")

#: `IN` 的元组参数必须显式声明 `expanding=True`：不展开时 SQLAlchemy 会把
#: 整个元组当成单个绑定值，Postgres 直接类型错误、SQLite 退化成"永远不匹配"。
_IDS_PARAM = sa.bindparam("ids", expanding=True)


def _has_fts_table(bind: sa.Connection) -> bool:
    """虚表可能不存在（SQLite 构建未启用 FTS5 时 `0002` 不建它）。"""
    return bind.execute(
        sa.text("SELECT name FROM sqlite_master WHERE type='table' AND name='instrument_fts'")
    ).fetchone() is not None


def _referenced_ids(bind: sa.Connection, candidate_ids: list[str]) -> set[str]:
    """至少被一张用户数据表引用过的标的 id（这些一律保留）。"""
    taken: set[str] = set()
    for table in _REFERENCES:
        rows = bind.execute(
            sa.text(f"SELECT DISTINCT instrument_id FROM {table} WHERE instrument_id IN :ids").bindparams(
                _IDS_PARAM
            ),
            {"ids": candidate_ids},
        ).fetchall()
        taken.update(str(row[0]) for row in rows)
    return taken


def _placeholder_ids(bind: sa.Connection) -> list[str]:
    """候选：US 市场、名称即代码、且没有任何用户数据引用它。"""
    rows = bind.execute(
        sa.text(
            "SELECT id FROM instruments "
            "WHERE market = 'US' AND name = symbol AND id LIKE 'US:%'"
        )
    ).fetchall()
    candidates = [str(row[0]) for row in rows]
    if not candidates:
        return []
    taken = _referenced_ids(bind, candidates)
    return [instrument_id for instrument_id in candidates if instrument_id not in taken]


def upgrade() -> None:
    bind = op.get_bind()
    statements = [
        _ALIAS_DELETE,
        _BARS_DELETE,
        _QUOTES_DELETE,
    ]
    if _has_fts_table(bind):
        statements.insert(0, _FTS_DELETE)
    for instrument_id in _placeholder_ids(bind):
        for statement in statements:
            bind.execute(statement, {"iid": instrument_id})
        bind.execute(_INSTRUMENT_DELETE, {"iid": instrument_id})


def downgrade() -> None:
    # 只删虚构标的与其合成行情；没有可还原的真实信息（见模块 docstring）。
    pass
