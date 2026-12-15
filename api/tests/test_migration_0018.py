"""迁移 `0018_symbol_placeholder_cleanup`：清理「只有形状、没有证据」的占位标的。

缺陷（§任务：落地页搜索把拼音首字母当美股代码）：修复前 `resolve('gzmt')` 会把
任意 1–8 个字母按美股代码形状落库，于是生产上留下了 `US:GZMT` / `US:ZZZZQQQQ`
两行占位标的（`name = symbol`）与它们的别名、行情缓存。代码侧已经不再造这种行，
这条迁移负责把**已经落库**的残留清掉，同时确保真实标的（如 `US:SONY`）一根
头发都不少。

判据（迁移 docstring 同款）：`market='US'` 且 `name = symbol` **且** 没有任何
报告 / run / 自选 / 定时任务 / 流程试运行引用它。有用户数据的（`US:SONY` 有 2 份
报告与 1 条自选）必须保留。
"""

from __future__ import annotations

from pathlib import Path

import pytest
import sqlalchemy as sa
from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory

from app.config import get_settings

MIGRATIONS_DIR = Path(__file__).resolve().parents[1] / "app" / "db" / "migrations"


def _config_for(url: str) -> Config:
    config = Config()
    config.set_main_option("script_location", str(MIGRATIONS_DIR))
    config.set_main_option("sqlalchemy.url", url)
    return config


@pytest.fixture()
def migrated(tmp_path, monkeypatch):  # noqa: ANN001
    url = f"sqlite:///{(tmp_path / 'placeholder.db').as_posix()}"
    monkeypatch.setattr(get_settings(), "database_url", url, raising=False)
    engine = sa.create_engine(url)
    try:
        yield _config_for(url), engine
    finally:
        engine.dispose()


def _insert_instrument(connection, instrument_id: str, symbol: str, name: str, market: str) -> None:
    connection.execute(
        sa.text(
            "INSERT INTO instruments (id, symbol, name, market, currency, tz, created_at, updated_at) "
            "VALUES (:id, :symbol, :name, :market, 'USD', 'America/New_York', 't', 't')"
        ),
        {"id": instrument_id, "symbol": symbol, "name": name, "market": market},
    )


def _placeholder_artifacts(connection, instrument_id: str, symbol: str) -> None:
    """占位标的的三样派生物：别名、行情缓存、检索索引行。"""
    connection.execute(
        sa.text("INSERT INTO symbol_aliases (alias, instrument_id) VALUES (:a, :i)"),
        {"a": symbol.lower(), "i": instrument_id},
    )
    connection.execute(
        sa.text(
            "INSERT INTO bars (instrument_id, timeframe, ts, adjust, open, high, low, close, volume, source) "
            "VALUES (:i, '1d', 1, 'qfq', 1.0, 1.0, 1.0, 1.0, 1.0, 'synthetic-v2')"
        ),
        {"i": instrument_id},
    )
    connection.execute(
        sa.text("INSERT INTO quotes (instrument_id, updated_at, source) VALUES (:i, 't', 'synthetic')"),
        {"i": instrument_id},
    )
    connection.execute(
        sa.text(
            "INSERT INTO instrument_fts (instrument_id, symbol, name, pinyin) VALUES (:i, :s, :s, :s)"
        ),
        {"i": instrument_id, "s": symbol},
    )


def _seed(connection) -> None:
    _insert_instrument(connection, "US:GZMT", "GZMT", "GZMT", "US")
    _insert_instrument(connection, "US:ZZZZQQQQ", "ZZZZQQQQ", "ZZZZQQQQ", "US")
    # 真实标的：名称恰好等于代码，但它有用户数据（一份报告）→ 必须保留。
    _insert_instrument(connection, "US:SONY", "SONY", "SONY", "US")
    connection.execute(
        sa.text(
            "INSERT INTO reports (id, instrument_id, version, status, title, as_of, generated_at, "
            "doc_json, doc_bytes) VALUES ('r1', 'US:SONY', 1, 'ready', 't', 't', 't', '{}', 2)"
        )
    )
    for instrument_id, symbol in (("US:GZMT", "GZMT"), ("US:ZZZZQQQQ", "ZZZZQQQQ"), ("US:SONY", "SONY")):
        _placeholder_artifacts(connection, instrument_id, symbol)


def _ids(connection, table: str) -> set[str]:
    return {str(row[0]) for row in connection.execute(sa.text(f"SELECT instrument_id FROM {table}")).fetchall()}


def test_upgrade_deletes_only_unreferenced_placeholders(migrated) -> None:  # noqa: ANN001
    config, engine = migrated
    command.upgrade(config, "0017_report_professional")
    with engine.begin() as connection:
        _seed(connection)

    command.upgrade(config, "head")

    with engine.connect() as connection:
        instruments = {str(row[0]) for row in connection.execute(sa.text("SELECT id FROM instruments"))}
        assert "US:GZMT" not in instruments
        assert "US:ZZZZQQQQ" not in instruments
        assert "US:SONY" in instruments, "有报告的标的绝不能被当成占位清掉"
        for table in ("symbol_aliases", "bars", "quotes", "instrument_fts"):
            survivors = _ids(connection, table)
            assert "US:GZMT" not in survivors, table
            assert "US:ZZZZQQQQ" not in survivors, table
            assert "US:SONY" in survivors, table


def test_upgrade_is_idempotent_on_a_clean_database(migrated) -> None:  # noqa: ANN001
    config, engine = migrated
    command.upgrade(config, "head")
    with engine.connect() as connection:
        assert connection.execute(sa.text("SELECT count(*) FROM instruments")).scalar_one() == 0


def test_downgrade_is_a_documented_noop(migrated) -> None:  # noqa: ANN001
    """数据清理不可逆：`downgrade()` 回退到 0017 后迁移记录变了，但表与行保持原样。"""
    config, engine = migrated
    command.upgrade(config, "head")
    command.downgrade(config, "0017_report_professional")
    with engine.connect() as connection:
        version = connection.execute(sa.text("SELECT version_num FROM alembic_version")).scalar_one()
    assert version == "0017_report_professional"


def test_the_chain_has_one_head() -> None:
    script = ScriptDirectory.from_config(_config_for("sqlite://"))
    assert script.get_heads() == ["0018_symbol_placeholder_cleanup"]
    assert script.get_revision("0018_symbol_placeholder_cleanup").down_revision == "0017_report_professional"
