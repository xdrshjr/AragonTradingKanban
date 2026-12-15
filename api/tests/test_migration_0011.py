"""迁移 `0011_workflow_trials_routes`（report-workflow-graph §10.7.1，M66；AC-W73）。

升降级往返无损、老 `runs` 行不变（新列恒为 NULL，不回填）、单头，以及**ORM 模型与迁移一致**——尤其是偏索引
`ix_runs_trial`（`sqlite_where` 与 `postgresql_where` 都要在模型里给，否则 `create_all` 测试库里是全索引，
RW2-13）和 `workflow_routes.market` 的 CHECK。
"""

from __future__ import annotations

from pathlib import Path

import pytest
import sqlalchemy as sa
from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory

from app.config import get_settings
from app.db.base import Base

MIGRATIONS_DIR = Path(__file__).resolve().parents[1] / "app" / "db" / "migrations"
NEW_TABLES = {"workflow_trials", "workflow_routes"}
RUN_COLUMNS = {"workflow_trial_id", "workflow_trace_json"}


def _config_for(url: str) -> Config:
    config = Config()
    config.set_main_option("script_location", str(MIGRATIONS_DIR))
    config.set_main_option("sqlalchemy.url", url)
    return config


@pytest.fixture()
def migrated(tmp_path, monkeypatch):  # noqa: ANN001
    url = f"sqlite:///{(tmp_path / 'trials.db').as_posix()}"
    monkeypatch.setattr(get_settings(), "database_url", url, raising=False)
    engine = sa.create_engine(url)
    try:
        yield _config_for(url), engine
    finally:
        engine.dispose()


def _index_sql(engine: sa.Engine, name: str) -> str:
    with engine.connect() as connection:
        return str(
            connection.execute(sa.text("SELECT sql FROM sqlite_master WHERE name = :n"), {"n": name}).scalar_one()
        )


def test_upgrade_creates_the_tables_columns_and_partial_index(migrated) -> None:  # noqa: ANN001
    config, engine = migrated
    command.upgrade(config, "head")
    inspector = sa.inspect(engine)
    assert set(inspector.get_table_names()) >= NEW_TABLES
    runs = {column["name"]: column for column in inspector.get_columns("runs")}
    for name in RUN_COLUMNS:
        assert runs[name]["nullable"] is True and runs[name]["default"] is None
    chat = {column["name"] for column in inspector.get_columns("workflow_chat_messages")}
    assert "findings_json" in chat
    assert "WHERE" in _index_sql(engine, "ix_runs_trial").upper()
    assert "UNIQUE" in _index_sql(engine, "ux_workflow_trials_run").upper()


def test_the_route_market_check_rejects_other_markets(migrated) -> None:  # noqa: ANN001
    config, engine = migrated
    command.upgrade(config, "head")
    with engine.begin() as connection:
        connection.execute(
            sa.text(
                "INSERT INTO workflow_templates (id, name, draft_doc_json, created_at, updated_at) "
                "VALUES ('t1', 'n', '{}', 't', 't')"
            )
        )
        connection.execute(
            sa.text("INSERT INTO workflow_routes (market, template_id, updated_at) VALUES ('HK','t1','t')")
        )
    with pytest.raises(sa.exc.IntegrityError), engine.begin() as connection:
        connection.execute(
            sa.text("INSERT INTO workflow_routes (market, template_id, updated_at) VALUES ('JP','t1','t')")
        )


def test_existing_runs_are_not_backfilled(migrated) -> None:  # noqa: ANN001
    config, engine = migrated
    command.upgrade(config, "0010_workflow_graph")
    with engine.begin() as connection:
        connection.execute(
            sa.text(
                "INSERT INTO instruments (id, symbol, market, name, currency, created_at, updated_at) "
                "VALUES ('i1', '600519', 'CN', 'x', 'CNY', 't', 't')"
            )
        )
        connection.execute(
            sa.text("INSERT INTO runs (id, instrument_id, status, started_at) VALUES ('r1', 'i1', 'succeeded', 't')")
        )
    command.upgrade(config, "head")
    with engine.connect() as connection:
        row = connection.execute(
            sa.text("SELECT status, workflow_trial_id, workflow_trace_json FROM runs WHERE id='r1'")
        ).one()
    assert tuple(row) == ("succeeded", None, None)


def test_upgrade_downgrade_upgrade_leaves_no_trace(migrated) -> None:  # noqa: ANN001
    config, engine = migrated
    command.upgrade(config, "head")
    command.downgrade(config, "0010_workflow_graph")
    inspector = sa.inspect(engine)
    assert not (NEW_TABLES & set(inspector.get_table_names()))
    assert not (RUN_COLUMNS & {column["name"] for column in inspector.get_columns("runs")})
    command.upgrade(config, "head")
    assert set(sa.inspect(engine).get_table_names()) >= NEW_TABLES


def test_the_chain_has_one_head_and_no_create_all_in_the_app() -> None:
    script = ScriptDirectory.from_config(_config_for("sqlite://"))
    assert script.get_heads() == ["0018_symbol_placeholder_cleanup"]
    app_dir = Path(__file__).resolve().parents[1] / "app"
    offenders = [p.name for p in app_dir.rglob("*.py") if "create_all" in p.read_text(encoding="utf-8")]
    assert offenders == []


def test_orm_models_and_the_migration_agree(migrated) -> None:  # noqa: ANN001
    config, engine = migrated
    command.upgrade(config, "head")
    inspector = sa.inspect(engine)
    for table in sorted(NEW_TABLES | {"runs", "workflow_chat_messages"}):
        model = Base.metadata.tables[table]
        reflected = {column["name"]: column for column in inspector.get_columns(table)}
        assert set(model.columns.keys()) == set(reflected), table
        model_indexes = {(ix.name, bool(ix.unique), tuple(c.name for c in ix.columns)) for ix in model.indexes}
        real_indexes = {
            (ix["name"], bool(ix["unique"]), tuple(ix["column_names"])) for ix in inspector.get_indexes(table)
        }
        assert model_indexes <= real_indexes, (table, model_indexes - real_indexes)
    trial_index = next(ix for ix in Base.metadata.tables["runs"].indexes if ix.name == "ix_runs_trial")
    assert "workflow_trial_id IS NOT NULL" in str(trial_index.dialect_options["sqlite"]["where"])
    assert "workflow_trial_id IS NOT NULL" in str(trial_index.dialect_options["postgresql"]["where"])


def test_the_test_database_has_the_partial_index_too(engine) -> None:  # noqa: ANN001
    """`create_all` 库里的 `ix_runs_trial` 也必须是偏索引（RW2-13）。"""
    with engine.connect() as connection:
        sql = connection.execute(sa.text("SELECT sql FROM sqlite_master WHERE name = 'ix_runs_trial'")).scalar_one()
    assert "WHERE" in str(sql).upper()
