"""Per-user watchlist over the legacy "featured" table (spec §24.3.9(d), RV-15).

Two tables, two meanings:

* `watchlist` (legacy, one list for the whole site) is now the **platform featured list** —
  read-only for everybody here, maintained by admins through `/admin/featured-watchlist`.
* `user_watchlist` is a person's own list, primary key `(user_id, instrument_id)`.

A guest sees the featured list (read-only). A signed-in user sees their own; the **first**
time they ask and have nothing, the featured list is copied into theirs once, so a new
account does not open to an empty left rail. Seeding is a write inside a `GET`, so it must be
idempotent under concurrency (RV-15): the `settings` flag is inserted with
`INSERT … ON CONFLICT DO NOTHING` first and **only the request whose insert succeeded** copies
— two simultaneous first `GET`s cannot double-seed. The copy itself is `ON CONFLICT DO NOTHING`
as well.

Non-`user` principals that reach the write routes (only `AUTH_MODE=open`, whose service
principal holds the whole vocabulary) keep the pre-§24 behaviour: they edit the legacy table.
That preserves the single-user "local-first" mode byte for byte.
"""

from __future__ import annotations

from typing import Literal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..db.base import iso
from ..models import Instrument, UserWatchlistItem, WatchlistItem
from ..security.principal import Principal
from . import settings_service

Scope = Literal["personal", "featured"]

#: Row shape shared by both tables: `(sort_order, pinned, added_at, instrument)`.
Row = tuple[int, bool, str, Instrument]


def _insert_ignore(db: Session):  # noqa: ANN202 - the dialect's `insert` constructor
    if db.get_bind().dialect.name == "postgresql":
        from sqlalchemy.dialects.postgresql import insert as pg_insert

        return pg_insert
    from sqlalchemy.dialects.sqlite import insert as sqlite_insert

    return sqlite_insert


def personal_user_id(principal: Principal) -> str | None:
    return principal.user_id if principal.kind == "user" else None


def featured_rows(db: Session) -> list[Row]:
    rows = db.execute(
        select(WatchlistItem, Instrument)
        .join(Instrument, Instrument.id == WatchlistItem.instrument_id)
        .order_by(WatchlistItem.pinned.desc(), WatchlistItem.sort_order.asc(), WatchlistItem.added_at.asc())
    ).all()
    return [(item.sort_order, bool(item.pinned), item.added_at, instrument) for item, instrument in rows]


def personal_rows(db: Session, user_id: str) -> list[Row]:
    rows = db.execute(
        select(UserWatchlistItem, Instrument)
        .join(Instrument, Instrument.id == UserWatchlistItem.instrument_id)
        .where(UserWatchlistItem.user_id == user_id)
        .order_by(
            UserWatchlistItem.pinned.desc(), UserWatchlistItem.sort_order.asc(), UserWatchlistItem.added_at.asc()
        )
    ).all()
    return [(item.sort_order, bool(item.pinned), item.added_at, instrument) for item, instrument in rows]


def ensure_seeded(db: Session, user_id: str) -> bool:
    """Copy the featured list into an empty personal list **once**; True iff this call did.

    The flag row is the arbiter: only the caller whose `INSERT … ON CONFLICT DO NOTHING`
    inserted it may copy. A user who already has entries when the flag is first set (they
    added something before ever listing) is not seeded — the spec seeds an *empty* list.

    ★§E（`symbol-rail-report-history-not-persisted`）：**复制了 0 行时必须把旗标一起回滚。**
    旗标先写、再数、再复制，如果此刻平台精选表是空的（新部署 / 管理员清空过精选），
    旧实现会「置旗标 + 复制 0 行 + commit」⇒ 此后 `insert_if_absent` 永远返回 `False`，
    该用户的 `user_watchlist` **永久为空**，即使精选后来补齐了也不会再播种。
    回滚让下一次 `GET /watchlist` 仍会重试，于是「精选先空后满」不再是单向门。
    """
    flag = f"{settings_service.KEY_WATCHLIST_SEEDED_PREFIX}{user_id}"
    if not settings_service.insert_if_absent(db, flag, "1"):
        db.rollback()  # nothing was written; do not hold the (read) transaction open
        return False
    already = db.execute(
        select(func.count()).select_from(UserWatchlistItem).where(UserWatchlistItem.user_id == user_id)
    ).scalar_one()
    if already:
        db.commit()
        return False
    if _copy_featured(db, user_id) == 0:
        # ★§E：精选为空 ⇒ 什么都没复制。回滚连同旗标一起撤掉，留下一次重试的机会。
        db.rollback()
        return False
    db.commit()
    return True


def _copy_featured(db: Session, user_id: str) -> int:
    """把平台精选整份复制进个人自选，返回**实际遍历到的精选行数**。

    必须计数：调用方要区分「精选为空（0）」与「精选非空但都被跳过」。原实现只有
    `on_conflict_do_nothing()`、拿不到影响行数，于是没法判断。

    `sort_order=order` 是精选的既有序（`pinned desc, sort_order asc, added_at asc`），
    个人自选的展示序由 `orderRailEntries` 重新按 `addedAt` 倒序决定，这里只负责保底有序。
    """
    stamp = iso()
    insert = _insert_ignore(db)
    copied = 0
    for order, (item,) in enumerate(
        db.execute(
            select(WatchlistItem).order_by(
                WatchlistItem.pinned.desc(), WatchlistItem.sort_order.asc(), WatchlistItem.added_at.asc()
            )
        ).all()
    ):
        db.execute(
            insert(UserWatchlistItem)
            .values(
                user_id=user_id,
                instrument_id=item.instrument_id,
                sort_order=order,
                pinned=1 if item.pinned else 0,
                added_at=stamp,
            )
            .on_conflict_do_nothing()
        )
        copied += 1
    return copied


def list_for(db: Session, principal: Principal) -> tuple[Scope, list[Row]]:
    user_id = personal_user_id(principal)
    if user_id is None:
        return "featured", featured_rows(db)
    ensure_seeded(db, user_id)
    return "personal", personal_rows(db, user_id)


def add(db: Session, principal: Principal, instrument: Instrument) -> None:
    user_id = personal_user_id(principal)
    if user_id is None:
        if db.get(WatchlistItem, instrument.id) is None:
            orders = db.execute(select(WatchlistItem.sort_order)).scalars().all()
            db.add(
                WatchlistItem(
                    instrument_id=instrument.id,
                    sort_order=(max(orders) + 1) if orders else 0,
                    pinned=0,
                    added_at=iso(),
                )
            )
            db.commit()
        return
    ensure_seeded(db, user_id)
    if db.get(UserWatchlistItem, (user_id, instrument.id)) is None:
        orders = db.execute(
            select(UserWatchlistItem.sort_order).where(UserWatchlistItem.user_id == user_id)
        ).scalars().all()
        statement = (
            _insert_ignore(db)(UserWatchlistItem)
            .values(
                user_id=user_id,
                instrument_id=instrument.id,
                sort_order=(max(orders) + 1) if orders else 0,
                pinned=0,
                added_at=iso(),
            )
            .on_conflict_do_nothing()
        )
        db.execute(statement)
        db.commit()


def remove(db: Session, principal: Principal, instrument_id: str) -> bool:
    """True if a row was removed."""
    user_id = personal_user_id(principal)
    item = db.get(WatchlistItem, instrument_id) if user_id is None else db.get(
        UserWatchlistItem, (user_id, instrument_id)
    )
    if item is None:
        return False
    db.delete(item)
    db.commit()
    return True


def reorder(db: Session, principal: Principal, ids: list[str]) -> str | None:
    """Apply `ids` as the new order; returns the first id that is not in the list (nothing is
    changed in that case), else `None`."""
    user_id = personal_user_id(principal)
    items = []
    for instrument_id in ids:
        item = db.get(WatchlistItem, instrument_id) if user_id is None else db.get(
            UserWatchlistItem, (user_id, instrument_id)
        )
        if item is None:
            return instrument_id
        items.append(item)
    for order, item in enumerate(items):
        item.sort_order = order
    db.commit()
    return None
