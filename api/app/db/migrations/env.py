"""Alembic environment — offline and online modes (spec §6.2)."""

from __future__ import annotations

from logging.config import fileConfig

from alembic import context
from sqlalchemy import engine_from_config, pool

from app.config import get_settings
from app.db.base import Base
from app.models import *  # noqa: F401,F403  - import registers every table on Base.metadata

config = context.config  # type: ignore[attr-defined]

if config.config_file_name is not None:
    # `disable_existing_loggers=False` 是关键：默认值 `True` 会在**进程内**跑迁移时
    # 把此刻已存在的每个 logger（`aragon.*`、`uvicorn*`）置 `disabled = True`，
    # 而 `alembic.ini` 又把 root 降到 WARNING ⇒ 迁移之后整条日志通道静音
    # （生产实测：`startup complete` 一条都没有、500 无栈、无 access 行）。
    fileConfig(config.config_file_name, disable_existing_loggers=False)

settings = get_settings()
config.set_main_option("sqlalchemy.url", settings.database_url)

target_metadata = Base.metadata


def run_migrations_offline() -> None:
    context.configure(
        url=settings.database_url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        render_as_batch=settings.is_sqlite,
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    section = config.get_section(config.config_ini_section, {})
    section["sqlalchemy.url"] = settings.database_url
    connectable = engine_from_config(section, prefix="sqlalchemy.", poolclass=pool.NullPool)

    with connectable.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            render_as_batch=settings.is_sqlite,
            compare_type=True,
        )
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
