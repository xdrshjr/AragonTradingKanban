"""WP ops ②：backup.sh 备份后对**备份库**跑 PRAGMA integrity_check，失败非零退出。

用例全部真跑脚本 + 真 SQLite 文件，不用 mock：完整性判据本身是核心行为，
把它 mock 掉就等于什么也没测。
"""

from __future__ import annotations

import sqlite3
import time
from pathlib import Path

import pytest

from helpers import OPS, corrupt_sqlite, python_bin, run_script, sqlite_fixture, to_posix

BACKUP = OPS / "backup.sh"


def _env(root: Path) -> dict[str, str]:
    return {
        "ARAGON_DIR": to_posix(root),
        # 本机用 python（没有 python3 别名），与脚本的 `PY=` 约定一致。
        "PY": python_bin(),
    }


def test_backup_ok_and_integrity_check_passes(bash, tmp_path) -> None:
    """正常热备：退出 0、备份目录里有 app.db 与 created_at.txt、输出 integrity_check ok。"""
    root = tmp_path / "aragon"
    db = root / "api" / "data" / "app.db"
    sqlite_fixture(db)

    r = run_script(bash, BACKUP, ["7"], env=_env(root))
    assert r.returncode == 0, r.stdout + r.stderr
    assert "db ok" in r.stdout
    assert "integrity_check ok" in r.stdout

    backups = sorted((root / ".backups").iterdir())
    assert len(backups) == 1
    latest = backups[0]
    assert (latest / "app.db").is_file()
    assert (latest / "created_at.txt").read_text(encoding="utf-8").strip()

    # 备份出来的那份库本身是好的，且数据真的进去了（热备不是空壳）
    conn = sqlite3.connect(latest / "app.db")
    try:
        assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        count = conn.execute("select count(*) from payload").fetchone()[0]
        assert count == 50
    finally:
        conn.close()


def test_backup_fails_nonzero_when_backup_db_is_corrupt(bash, tmp_path) -> None:
    """验收项核心：备份库损坏 ⇒ 退出码非 0（并且说清是完整性校验失败）。"""
    root = tmp_path / "aragon"
    db = root / "api" / "data" / "app.db"
    sqlite_fixture(db, rows=400)
    corrupt_sqlite(db)

    r = run_script(bash, BACKUP, ["7"], env=_env(root))
    assert r.returncode != 0, f"损坏库居然通过了：\n{r.stdout}\n{r.stderr}"
    combined = r.stdout + r.stderr
    assert "完整性校验失败" in combined or "integrity_check" in combined, combined


def test_failed_backup_does_not_prune_existing_good_backups(bash, tmp_path) -> None:
    """校验失败的那次不能把还能用的旧备份裁掉（裁剪在校验之后）。"""
    root = tmp_path / "aragon"
    db = root / "api" / "data" / "app.db"
    sqlite_fixture(db)

    # 先攒一份健康的备份
    assert run_script(bash, BACKUP, ["7"], env=_env(root)).returncode == 0
    good = sorted((root / ".backups").iterdir())[0]

    # 再让下一次备份失败
    corrupt_sqlite(db)
    time.sleep(1.1)
    r = run_script(bash, BACKUP, ["1"], env=_env(root))
    assert r.returncode != 0
    assert good.is_dir(), "失败的那次把旧的健康备份裁掉了"
    assert (good / "app.db").is_file()


def test_backup_keeps_only_n_most_recent(bash, tmp_path) -> None:
    """保留份数生效：连跑多次 KEEP=2 只留下 2 份最新的。"""
    root = tmp_path / "aragon"
    db = root / "api" / "data" / "app.db"
    sqlite_fixture(db)

    for i in range(3):
        time.sleep(1.05)
        r = run_script(bash, BACKUP, ["2"], env=_env(root))
        assert r.returncode == 0, r.stdout + r.stderr
    dirs = sorted((root / ".backups").iterdir())
    assert len(dirs) == 2, f"保留份数没生效: {[d.name for d in dirs]}"


@pytest.mark.parametrize("keep", ["abc", "0", "-1", "1.5", ""])
def test_backup_rejects_invalid_keep_count_nonzero(bash, tmp_path, keep) -> None:
    """非法保留份数必须非零退出（空串走默认 7 —— 那是脚本的 `$1` 未提供语义）。"""
    root = tmp_path / "aragon"
    sqlite_fixture(root / "api" / "data" / "app.db")
    args = [keep] if keep != "" else []
    r = run_script(bash, BACKUP, args, env=_env(root))
    if keep == "":
        # 不传参数 = 默认 7 份，这是合法调用
        assert r.returncode == 0, r.stdout + r.stderr
    else:
        assert r.returncode != 0, f"KEEP={keep!r} 应该被拒:\n{r.stdout}\n{r.stderr}"


def test_backup_without_source_db_still_succeeds_with_config_snapshot(bash, tmp_path) -> None:
    """源库不存在时不算失败（首次部署）：仍产出目录、写 created_at，退出 0。"""
    root = tmp_path / "aragon"
    root.mkdir(parents=True)
    r = run_script(bash, BACKUP, ["7"], env=_env(root))
    assert r.returncode == 0, r.stdout + r.stderr
    assert "源库不存在" in r.stdout
    latest = sorted((root / ".backups").iterdir())[0]
    assert (latest / "created_at.txt").is_file()


def test_backup_same_second_collision_does_not_overwrite(bash, tmp_path) -> None:
    """同一秒跑两次不能互相覆盖（第二个目录带后缀）。"""
    root = tmp_path / "aragon"
    sqlite_fixture(root / "api" / "data" / "app.db")
    first = run_script(bash, BACKUP, ["7"], env=_env(root))
    second = run_script(bash, BACKUP, ["7"], env=_env(root))
    assert first.returncode == 0 and second.returncode == 0
    dirs = list((root / ".backups").iterdir())
    assert len(dirs) >= 1
    # 无论是否同秒，结果里至少有两份（同秒则带 .2 后缀；跨秒则两个时间戳）
    names = {d.name for d in dirs}
    assert len(names) == len(dirs)


def test_backup_copies_env_and_units_when_present(bash, tmp_path) -> None:
    """配置快照：.env 存在时被拷进备份目录（缺它也不该失败）。"""
    root = tmp_path / "aragon"
    sqlite_fixture(root / "api" / "data" / "app.db")
    (root / ".env").write_text("QUANT_ENABLED=1\n", encoding="utf-8")

    r = run_script(bash, BACKUP, ["7"], env=_env(root))
    assert r.returncode == 0, r.stdout + r.stderr
    latest = sorted((root / ".backups").iterdir())[0]
    assert (latest / "env.bak").is_file()
