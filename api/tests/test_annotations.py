"""WP annotations：迁移 `0019_report_annotations`、服务层校验与四条批注路由。

覆盖验收要求：

1. **迁移往返**：空库 `upgrade head` 建出 `report_annotations`（列、两个索引、`kind`
   的 CHECK），`downgrade 0018_symbol_placeholder_cleanup` 拆掉它，再 `upgrade head`
   原样回来；`alembic heads` 唯一且为 `0019_report_annotations`，父节点是
   `0018_symbol_placeholder_cleanup`。ORM 模型与迁移逐列/逐索引一致。
2. **服务层校验**：`kind` 只能是 `note` / `bookmark`、`note` 必须有正文、`blockId`
   非空、`quote` / `body` 有上限且拒绝控制字符。
3. **对象级授权**：报告不是你的、批注不是你的，与"不存在"同一个 404；管理员也不
   越过"仅本人"（批注是私人笔记）。
4. **四条路由**：guest 401；本人能 GET 列表、POST 新建、PATCH 改正文、DELETE 删除；
   跨对象读/改/删 404 且不泄露存在性。
"""

from __future__ import annotations

import uuid
from pathlib import Path

import pytest
import sqlalchemy as sa
from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory
from fastapi.testclient import TestClient
from sqlalchemy.orm import sessionmaker

from app.config import get_settings
from app.db.base import Base, iso
from app.errors import BadRequest, NotFound, ReportNotFound
from app.models import Report, ReportAnnotation
from app.security.principal import user_principal
from app.services import annotation_service

MIGRATIONS_DIR = Path(__file__).resolve().parents[1] / "app" / "db" / "migrations"
API = "/api/v1"
NEW_TABLE = "report_annotations"
COLUMNS = {"id", "user_id", "report_id", "block_id", "kind", "quote", "body", "created_at"}
INDEXES = {"ix_report_annotations_report_user", "ix_report_annotations_user"}


def _config_for(url: str) -> Config:
    config = Config()
    config.set_main_option("script_location", str(MIGRATIONS_DIR))
    config.set_main_option("sqlalchemy.url", url)
    return config


@pytest.fixture()
def migrated(tmp_path, monkeypatch):  # noqa: ANN001, ANN201
    url = f"sqlite:///{(tmp_path / 'annotations.db').as_posix()}"
    monkeypatch.setattr(get_settings(), "database_url", url, raising=False)
    engine = sa.create_engine(url)
    try:
        yield _config_for(url), engine
    finally:
        engine.dispose()


def _revision(engine: sa.Engine) -> str:
    with engine.connect() as connection:
        return str(connection.execute(sa.text("SELECT version_num FROM alembic_version")).scalar_one())


# ── 1. 迁移往返与 ORM 一致 ───────────────────────────────────────────────────


def test_upgrade_creates_table_columns_indexes_and_kind_check(migrated) -> None:  # noqa: ANN001
    config, engine = migrated
    command.upgrade(config, "head")
    inspector = sa.inspect(engine)

    assert NEW_TABLE in inspector.get_table_names()
    assert {column["name"] for column in inspector.get_columns(NEW_TABLE)} == COLUMNS
    assert {index["name"] for index in inspector.get_indexes(NEW_TABLE)} >= INDEXES

    # `kind` 的 CHECK 真的拒绝第三个值（SQLite 不需要外键检查就能验到）。
    with engine.begin() as connection:
        connection.execute(
            sa.text(
                "INSERT INTO report_annotations "
                "(id, user_id, report_id, block_id, kind, quote, body, created_at) "
                "VALUES ('ann_ok', 'u1', 'r1', 'business#0', 'note', NULL, 'x', 't')"
            )
        )
    with pytest.raises(sa.exc.IntegrityError), engine.begin() as connection:
        connection.execute(
            sa.text(
                "INSERT INTO report_annotations "
                "(id, user_id, report_id, block_id, kind, quote, body, created_at) "
                "VALUES ('ann_bad', 'u1', 'r1', 'business#0', 'sticker', NULL, 'x', 't')"
            )
        )


def test_downgrade_to_0018_removes_the_table_and_upgrade_brings_it_back(migrated) -> None:  # noqa: ANN001
    config, engine = migrated
    command.upgrade(config, "head")
    command.downgrade(config, "0018_symbol_placeholder_cleanup")

    assert _revision(engine) == "0018_symbol_placeholder_cleanup"
    assert NEW_TABLE not in sa.inspect(engine).get_table_names()

    command.upgrade(config, "head")
    assert _revision(engine) == "0019_report_annotations"
    assert NEW_TABLE in sa.inspect(engine).get_table_names()


def test_the_chain_has_one_head_at_0019_with_the_right_parent() -> None:
    script = ScriptDirectory.from_config(_config_for("sqlite://"))
    assert script.get_heads() == ["0019_report_annotations"]
    assert script.get_revision("0019_report_annotations").down_revision == "0018_symbol_placeholder_cleanup"


def test_orm_model_and_the_migration_agree_column_by_column(migrated) -> None:  # noqa: ANN001
    config, engine = migrated
    command.upgrade(config, "head")
    inspector = sa.inspect(engine)

    model = Base.metadata.tables[NEW_TABLE]
    reflected = {column["name"]: column for column in inspector.get_columns(NEW_TABLE)}
    assert set(model.columns.keys()) == set(reflected)
    assert reflected["kind"]["nullable"] is False
    assert reflected["user_id"]["nullable"] is False
    assert reflected["report_id"]["nullable"] is False

    model_indexes = {
        (ix.name, bool(ix.unique), tuple(c.name for c in ix.columns)) for ix in model.indexes
    }
    real_indexes = {
        (ix["name"], bool(ix["unique"]), tuple(ix["column_names"]))
        for ix in inspector.get_indexes(NEW_TABLE)
    }
    assert model_indexes <= real_indexes, (NEW_TABLE, model_indexes - real_indexes)

    checks = [str(constraint["sqltext"]) for constraint in inspector.get_check_constraints(NEW_TABLE)]
    assert any("kind" in sql and "bookmark" in sql for sql in checks), checks


# ── 2. 服务层校验与授权（直接调用 service，不经 HTTP）────────────────────────


def _principal(user_id: str, *, role: str = "user"):  # noqa: ANN202
    return user_principal(
        user_id=user_id,
        username=f"u_{user_id}",
        role=role,
        session_id=None,
        must_change_password=False,
    )


def _add_report(engine: sa.Engine, instrument_id: str, owner: str, *, version: int = 1) -> str:  # noqa: ANN001
    report_id = uuid.uuid4().hex
    with sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)() as db:
        db.add(
            Report(
                id=report_id,
                instrument_id=instrument_id,
                version=version,
                status="ready",
                title="t",
                as_of="2026-02-10T00:00:00Z",
                generated_at=iso(),
                doc_json="{}",
                doc_bytes=2,
                created_by=owner,
            )
        )
        db.commit()
    return report_id


@pytest.fixture()
def db_session(engine):  # noqa: ANN001, ANN201
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    session = factory()
    try:
        yield session
    finally:
        session.close()


def _owner_report(db_session, instrument, user):  # noqa: ANN001, ANN202
    """一份归 `user` 所有的报告 + 一个带真实 `users.id` 的 Principal（`user_id` 有外键）。"""
    report_id = uuid.uuid4().hex
    db_session.add(
        Report(
            id=report_id,
            instrument_id=instrument.id,
            version=1,
            status="ready",
            title="t",
            as_of="2026-02-10T00:00:00Z",
            generated_at=iso(),
            doc_json="{}",
            doc_bytes=2,
            created_by=user.id,
        )
    )
    db_session.commit()
    return report_id, user.id


@pytest.mark.parametrize(
    ("kind", "block_id", "quote", "body"),
    [
        ("sticker", "business#0", None, "x"),  # 未知 kind
        ("note", "   ", None, "x"),  # 空 blockId
        ("note", "business#0", None, "   "),  # note 没有正文
        ("note", "business#0", None, "x" * 4001),  # body 超长
        ("note", "business#0", "q" * 501, "x"),  # quote 超长
        ("note", "business\x00#0", None, "x"),  # 控制字符
    ],
)
def test_service_rejects_bad_input(db_session, instrument, make_user, kind, block_id, quote, body) -> None:
    report_id, owner = _owner_report(db_session, instrument, make_user())
    with pytest.raises(BadRequest):
        annotation_service.create(
            db_session,
            _principal(owner),
            report_id,
            block_id=block_id,
            kind=kind,
            quote=quote,
            body=body,
        )


def test_service_bookmark_may_omit_body_but_note_must_have_one(db_session, instrument, make_user) -> None:
    report_id, owner = _owner_report(db_session, instrument, make_user("svc_ok"))
    alice = _principal(owner)
    bookmark = annotation_service.create(
        db_session, alice, report_id, block_id="valuation#0", kind="bookmark"
    )
    assert bookmark.kind == "bookmark" and bookmark.body is None
    note = annotation_service.create(
        db_session, alice, report_id, block_id="business#0", kind="note", body="毛利率是关键"
    )
    assert note.kind == "note" and note.body == "毛利率是关键"


def test_service_cross_object_is_404_and_never_leaks_existence(
    db_session, instrument, make_user
) -> None:
    report_id, owner = _owner_report(db_session, instrument, make_user("svc_alice"))
    bob_user = make_user("svc_bob")
    alice, bob = _principal(owner), _principal(bob_user.id)
    note = annotation_service.create(
        db_session, alice, report_id, block_id="business#0", kind="note", body="我的笔记"
    )

    # 读：别人的报告 → ReportNotFound（与不存在同形）
    with pytest.raises(ReportNotFound):
        annotation_service.list_for_report(db_session, bob, report_id)
    with pytest.raises(ReportNotFound):
        annotation_service.create(db_session, bob, report_id, block_id="x#0", kind="note", body="x")

    # 改 / 删：别人的批注 → NotFound（与不存在的 id 同形）
    with pytest.raises(NotFound):
        annotation_service.update(db_session, bob, note.id, body="篡改")
    with pytest.raises(NotFound):
        annotation_service.delete(db_session, bob, note.id)
    with pytest.raises(NotFound):
        annotation_service.update(db_session, bob, "ann_missing", body="x")

    # 列表只返回本人的行；bob 连"别人的报告上的列表"都读不到（404，与不存在同形）
    assert [row.id for row in annotation_service.list_for_report(db_session, alice, report_id)] == [
        note.id
    ]
    with pytest.raises(ReportNotFound):
        annotation_service.list_for_report(db_session, bob, report_id)


def test_service_admin_does_not_bypass_the_private_notes_rule(
    db_session, instrument, make_user
) -> None:
    report_id, owner = _owner_report(db_session, instrument, make_user("svc_owner"))
    note = annotation_service.create(
        db_session, _principal(owner), report_id, block_id="business#0", kind="note", body="私人笔记"
    )
    admin_user = make_user("svc_admin", role="admin")
    admin = _principal(admin_user.id, role="admin")
    # 管理员对别人的批注：看不到、改不了、删不了（管理员也不越过"仅本人"）。
    assert annotation_service.list_for_report(db_session, admin, report_id) == []
    with pytest.raises(NotFound):
        annotation_service.update(db_session, admin, note.id, body="x")
    with pytest.raises(NotFound):
        annotation_service.delete(db_session, admin, note.id)


def test_service_patch_rejects_empty_note_body_but_clears_bookmark_label(
    db_session, instrument, make_user
) -> None:
    report_id, owner = _owner_report(db_session, instrument, make_user("svc_patch"))
    alice = _principal(owner)
    note = annotation_service.create(
        db_session, alice, report_id, block_id="business#0", kind="note", body="正文"
    )
    bookmark = annotation_service.create(
        db_session, alice, report_id, block_id="valuation#0", kind="bookmark", body="标签"
    )
    with pytest.raises(BadRequest):
        annotation_service.update(db_session, alice, note.id, body="   ")
    cleared = annotation_service.update(db_session, alice, bookmark.id, body="")
    assert cleared.body is None


# ── 3. 四条路由：401 / 404 / 增查改删 ──────────────────────────────────────


@pytest.fixture()
def world(auth_client, make_user, login_as, instrument, engine):  # noqa: ANN001, ANN201
    class World:
        pass

    w = World()
    w.app = auth_client.app
    w.engine = engine
    alice = make_user("ann_alice")
    bob = make_user("ann_bob")
    boss = make_user("ann_boss", role="admin")
    w.alice_report = _add_report(engine, instrument.id, alice.id, version=1)
    w.bob_report = _add_report(engine, instrument.id, bob.id, version=2)
    w.clients = {}
    for name, record in (("alice", alice), ("bob", bob), ("boss", boss)):
        client = TestClient(auth_client.app)
        login_as(client, record)
        w.clients[name] = client
    w.guest = TestClient(auth_client.app)
    return w


def _item(**overrides):  # noqa: ANN003, ANN202
    payload = {"blockId": "business#2", "kind": "note", "quote": "引用原文", "body": "我的批注"}
    payload.update(overrides)
    return payload


def _create(client: TestClient, report_id: str, **overrides):  # noqa: ANN003, ANN202
    return client.post(f"{API}/reports/{report_id}/annotations", json=_item(**overrides))


def test_guest_gets_401_on_all_four_routes(world) -> None:  # noqa: ANN001
    annotation_id = _create(world.clients["alice"], world.alice_report).json()["id"]
    responses = [
        world.guest.get(f"{API}/reports/{world.alice_report}/annotations"),
        world.guest.post(f"{API}/reports/{world.alice_report}/annotations", json=_item()),
        world.guest.patch(f"{API}/annotations/{annotation_id}", json={"body": "x"}),
        world.guest.delete(f"{API}/annotations/{annotation_id}"),
    ]
    for response in responses:
        assert response.status_code == 401, response.text
        assert response.json()["error"]["code"] == "unauthorized"


def test_owner_lifecycle_get_post_patch_delete(world) -> None:  # noqa: ANN001
    client = world.clients["alice"]
    base = f"{API}/reports/{world.alice_report}/annotations"

    created = _create(client, world.alice_report, kind="bookmark", body=None)
    assert created.status_code == 201, created.text
    item = created.json()
    assert item["kind"] == "bookmark" and item["blockId"] == "business#2"
    assert set(item) == {"id", "reportId", "blockId", "kind", "quote", "body", "createdAt"}

    listed = client.get(base)
    assert listed.status_code == 200 and listed.json()["items"][0]["id"] == item["id"]
    # 个人数据、与 `principal` 强相关：绝不进任何共享缓存（`main._PRIVATE_PREFIXES`
    # 不含 `/api/v1/reports/*`，所以在路由里钉，同 `routers/watchlist.py` 的 GET）。
    assert listed.headers["cache-control"] == "private, no-store"

    patched = client.patch(f"{API}/annotations/{item['id']}", json={"body": "改过的正文"})
    assert patched.status_code == 200 and patched.json()["body"] == "改过的正文"

    deleted = client.delete(f"{API}/annotations/{item['id']}")
    assert deleted.status_code == 204
    assert client.get(base).json()["items"] == []


def test_fe_note_requires_body_is_400_with_a_stable_code(world) -> None:  # noqa: ANN001
    response = _create(world.clients["alice"], world.alice_report, kind="note", body=None)
    assert response.status_code == 400, response.text
    assert response.json()["error"]["code"] == "bad_request"


def test_cross_user_read_returns_404_for_the_report_and_the_list_stays_private(world) -> None:  # noqa: ANN001
    alice_client, bob_client = world.clients["alice"], world.clients["bob"]
    _create(alice_client, world.alice_report)

    # bob 读 alice 的报告：报告不是他的 ⇒ 404（与不存在的报告同形）
    cross = bob_client.get(f"{API}/reports/{world.alice_report}/annotations")
    missing = bob_client.get(f"{API}/reports/does-not-exist/annotations")
    assert cross.status_code == missing.status_code == 404
    assert cross.json()["error"]["code"] == missing.json()["error"]["code"]

    # alice 自己看得见；bob 看不到别人的行
    assert len(alice_client.get(f"{API}/reports/{world.alice_report}/annotations").json()["items"]) == 1
    assert bob_client.get(f"{API}/reports/{world.bob_report}/annotations").json()["items"] == []


def test_cross_user_patch_and_delete_are_404_not_403(world) -> None:  # noqa: ANN001
    alice_client, bob_client = world.clients["alice"], world.clients["bob"]
    annotation_id = _create(alice_client, world.alice_report).json()["id"]

    patched = bob_client.patch(f"{API}/annotations/{annotation_id}", json={"body": "篡改"})
    deleted = bob_client.delete(f"{API}/annotations/{annotation_id}")
    missing = bob_client.delete(f"{API}/annotations/ann_does_not_exist")
    for response in (patched, deleted, missing):
        assert response.status_code == 404, response.text
        assert response.json()["error"]["code"] == "not_found"
    assert patched.json()["error"]["code"] == missing.json()["error"]["code"]

    # alice 的批注一行未动
    items = alice_client.get(f"{API}/reports/{world.alice_report}/annotations").json()["items"]
    assert [row["id"] for row in items] == [annotation_id]
    assert items[0]["body"] == "我的批注"


def test_admin_does_not_see_or_touch_someone_elses_annotations(world) -> None:  # noqa: ANN001
    alice_client, boss_client = world.clients["alice"], world.clients["boss"]
    annotation_id = _create(alice_client, world.alice_report).json()["id"]

    assert boss_client.get(f"{API}/reports/{world.alice_report}/annotations").json()["items"] == []
    assert boss_client.patch(f"{API}/annotations/{annotation_id}", json={"body": "x"}).status_code == 404
    assert boss_client.delete(f"{API}/annotations/{annotation_id}").status_code == 404


def test_not_owner_creating_on_someone_elses_report_is_404(world) -> None:  # noqa: ANN001
    response = _create(world.clients["bob"], world.alice_report)
    assert response.status_code == 404, response.text
    assert response.json()["error"]["code"] == "report_not_found"


def test_patch_without_body_field_is_400(world) -> None:  # noqa: ANN001
    alice_client = world.clients["alice"]
    annotation_id = _create(alice_client, world.alice_report).json()["id"]
    response = alice_client.patch(f"{API}/annotations/{annotation_id}", json={})
    assert response.status_code == 400, response.text
    assert response.json()["error"]["code"] == "bad_request"


def test_orm_row_is_owned_and_persisted_with_a_fresh_id(world) -> None:  # noqa: ANN001
    created = _create(world.clients["alice"], world.alice_report).json()
    assert created["id"].startswith("ann_") and len(created["id"]) <= 40
    assert created["reportId"] == world.alice_report
    factory = sessionmaker(bind=world.engine, autoflush=False, expire_on_commit=False)
    with factory() as db:
        row = db.get(ReportAnnotation, created["id"])
        assert row is not None and row.block_id == "business#2" and row.kind == "note"


def test_patch_clears_a_bookmark_label_and_rejects_an_over_long_body(world) -> None:  # noqa: ANN001
    """PATCH 的两个边界：书签标签可清空（字符串 → NULL），正文上限在 HTTP 层也是 400 而不是 201/500。"""
    alice = world.clients["alice"]
    bookmark_id = _create(alice, world.alice_report, kind="bookmark", body="标签").json()["id"]

    cleared = alice.patch(f"{API}/annotations/{bookmark_id}", json={"body": "   "})
    assert cleared.status_code == 200, cleared.text
    assert cleared.json()["body"] is None

    too_long = alice.patch(f"{API}/annotations/{bookmark_id}", json={"body": "x" * 4001})
    assert too_long.status_code == 400, too_long.text
    assert too_long.json()["error"]["code"] == "bad_request"
    items = alice.get(f"{API}/reports/{world.alice_report}/annotations").json()["items"]
    assert [row["body"] for row in items if row["id"] == bookmark_id] == [None]


# ── 4. 边界长度、软删报告与策略登记（跨模块）────────────────────────────────


@pytest.mark.parametrize(
    ("block_id", "quote", "body"),
    [
        ("b" * annotation_service.MAX_BLOCK_ID_CHARS, "q" * annotation_service.MAX_QUOTE_CHARS,
         "x" * annotation_service.MAX_BODY_CHARS),
        ("business#0", None, "  正文  "),
    ],
)
def test_service_accepts_text_exactly_at_the_documented_limits(
    db_session, instrument, make_user, block_id, quote, body  # noqa: ANN001
) -> None:
    """上限是闭区间：取满能存，正文首尾空白裁掉（同一个入口里的归一化）。"""
    report_id, owner = _owner_report(db_session, instrument, make_user())
    row = annotation_service.create(
        db_session, _principal(owner), report_id, block_id=block_id, kind="note", quote=quote, body=body
    )
    assert row.block_id == block_id and row.quote == quote and row.body == body.strip()


def test_service_rejects_a_block_id_one_char_over_the_column(db_session, instrument, make_user) -> None:
    """`block_id` 列是 `String(80)`：81 个字符必须在服务层被拦，而不是落库时才炸。"""
    report_id, owner = _owner_report(db_session, instrument, make_user())
    over = "b" * (annotation_service.MAX_BLOCK_ID_CHARS + 1)
    with pytest.raises(BadRequest):
        annotation_service.create(db_session, _principal(owner), report_id, block_id=over, kind="bookmark")


def test_service_hides_annotations_while_the_report_is_soft_deleted(
    db_session, instrument, make_user
) -> None:
    """跨模块边界（批注 × 报告软删）：报告进回收站 → 读/写都 404；报告恢复可见后批注原样回来。"""
    report_id, owner = _owner_report(db_session, instrument, make_user())
    alice = _principal(owner)
    note = annotation_service.create(
        db_session, alice, report_id, block_id="business#0", kind="note", body="我的笔记"
    )

    report = db_session.get(Report, report_id)
    report.deleted_at = iso()
    db_session.commit()

    with pytest.raises(ReportNotFound):
        annotation_service.list_for_report(db_session, alice, report_id)
    with pytest.raises(ReportNotFound):
        annotation_service.create(
            db_session, alice, report_id, block_id="business#0", kind="note", body="删了还写"
        )
    # 自己的批注仍在（软删只是隐藏报告，不删个人笔记）。
    assert db_session.get(ReportAnnotation, note.id) is not None

    report.deleted_at = None
    db_session.commit()
    assert [row.id for row in annotation_service.list_for_report(db_session, alice, report_id)] == [note.id]


ANNOTATION_ROUTES = (
    ("GET", "/api/v1/reports/{report_id}/annotations"),
    ("POST", "/api/v1/reports/{report_id}/annotations"),
    ("PATCH", "/api/v1/annotations/{annotation_id}"),
    ("DELETE", "/api/v1/annotations/{annotation_id}"),
)


def test_all_four_routes_are_in_the_policy_table_under_the_shared_permission() -> None:
    """跨模块边界（路由 × 策略表）：四条批注路由逐条在册，权限词复用 `report.manage_own`、不新增。"""
    from app.security.policy import POLICIES

    assert set(ANNOTATION_ROUTES) <= set(POLICIES)
    assert {POLICIES[key].permission for key in ANNOTATION_ROUTES} == {"report.manage_own"}
    # 策略表里没有以 `annotation` 开头的新权限词（契约：复用既有词表）。
    assert not [key for key, row in POLICIES.items() if row.permission.startswith("annotation")]
