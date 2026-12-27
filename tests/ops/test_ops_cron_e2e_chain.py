"""WP ops 跨脚本端到端：install.sh → cron 行 → backup.sh → status.sh 同一条链。

前面几个文件各自测「一个脚本做对了什么」；这里测的是**它们拼起来是否闭环**：
install.sh 落盘的 cron 命令真的能照原样跑通 backup.sh，而 backup.sh 写出的东西
又恰好是 status.sh 判「健康」的那几项。任何一环的路径、参数或标记漂移都会在这
一条用例里露出来 —— 那正是「cron 在、备份从不跑」这类静默失效的样子。
"""

from __future__ import annotations

import shlex
from pathlib import Path

import pytest

from helpers import OPS, python_bin, run_script, shim_dir, sqlite_fixture, to_posix, with_path
from test_ops_status_sections import SHIMS

CRON_KEY = "ops/backup.sh"

INSTALL_SHIMS = {
    "id": "#!/bin/sh\necho 0\n",
    "flock": "#!/bin/sh\nexit 0\n",
    "crontab": "#!/bin/sh\necho 'no crontab for root' >&2\nexit 1\n",
    "systemctl": "#!/bin/sh\ncase \"$1\" in\n is-active) echo active; exit 0 ;;\n *) exit 0 ;;\nesac\n",
}


def _parse_cron_line(line: str) -> list[str]:
    """把 cron 行拆成「要执行的 argv」：5 个时间字段 + user + 命令。

    末尾的 `>> $LOG 2>&1` 是 shell 重定向，不属于 argv，用换行切在外面。
    """
    head = line.split(">>", 1)[0].rstrip()
    parts = shlex.split(head)
    return parts[6:]


def test_install_cron_command_runs_end_to_end_and_status_sees_a_healthy_backup(
    bash, tmp_path
) -> None:
    """装 → 按 cron 行原样跑一次备份 → status.sh 报「备份新鲜 + cron 正常 + 库完整」。"""
    root = tmp_path / "aragon"
    ops_src = root / "deploy" / "ops"
    ops_src.mkdir(parents=True)
    for name in ("install.sh", "backup.sh", "status.sh", "smoke.sh", "deploy.sh", "logs.sh"):
        (ops_src / name).write_bytes((OPS / name).read_bytes())
    sqlite_fixture(root / "api" / "data" / "app.db", rows=30)

    cron_dir = tmp_path / "cron.d"
    cron_dir.mkdir()
    cron_file = cron_dir / "aragon-trading-backup"

    install_bin = shim_dir(tmp_path / "install-shims", INSTALL_SHIMS)
    env = with_path(
        install_bin,
        {
            "ARAGON_DIR": to_posix(root),
            "CRON_FILE": to_posix(cron_file),
            "CRON_LOG": to_posix(tmp_path / "aragon-trading-backup.log"),
            "CRON_LOCK": to_posix(tmp_path / "aragon-trading-backup.lock"),
        },
    )
    r = run_script(
        bash,
        ops_src / "install.sh",
        ["--no-units", "--no-nginx"],
        env=env,
    )
    assert r.returncode == 0, r.stdout + r.stderr

    line = next(
        ln for ln in cron_file.read_text(encoding="utf-8").splitlines() if CRON_KEY in ln
    )
    argv = _parse_cron_line(line)
    assert len(argv) >= 3, f"cron 行拆不出可执行命令: {line}"
    # `flock -n /run/....lock /bin/bash <脚本> <保留份数>` —— 跳过
    # `flock -n <锁文件> <解释器>` 这四段，直接按 cron 里写的路径与参数跑脚本
    # （flock 本身由 install.sh 的 command -v 检查与其它用例的 shim 验过）。
    if argv[0].endswith("flock"):
        # argv = [flock, -n, <lock>, <interpreter>, <script>, <keep>...]
        interpreter, script_path, *script_args = argv[3:]
    else:
        interpreter, script_path, *script_args = argv
    assert interpreter.endswith("bash"), f"cron 行没走 bash 解释器: {line}"
    installed_script = Path(str(script_path).replace(to_posix(root), str(root)))
    assert installed_script.is_file(), f"cron 指向的脚本不存在: {installed_script}"

    backup_env = {"ARAGON_DIR": to_posix(root), "PY": python_bin()}
    rb = run_script(bash, installed_script, script_args, env=backup_env)
    assert rb.returncode == 0, rb.stdout + rb.stderr
    assert "integrity_check ok" in rb.stdout

    # status.sh 现在必须看到这份刚写出来的备份是新鲜的、cron 是好的、库是完整的。
    status_bin = shim_dir(tmp_path / "status-shims", SHIMS)
    status_env = with_path(
        status_bin,
        {
            "ARAGON_DIR": to_posix(root),
            "CRON_FILE": to_posix(cron_file),
            "DOMAIN": "https://aragontrading.online",
            "PY": python_bin(),
        },
    )
    rs = run_script(bash, OPS / "status.sh", env=status_env)
    assert rs.returncode == 0, rs.stdout + rs.stderr
    assert "[✓] 最近备份" in rs.stdout, rs.stdout
    assert "[✓] cron" in rs.stdout
    assert "[✓] cron 防重入" in rs.stdout
    assert "[✓] 备份库完整性" in rs.stdout
    # 结论行把「异常项计数」渲染出来：备份/cron 三项的健康不依赖于本机的 systemd 探针，
    # 因此这里只断言那三项是 ✓（整机 0 异常需要真服务器环境，不属于跨脚本契约）。
    assert "项异常" in rs.stdout or "全部检查项正常" in rs.stdout, rs.stdout


def test_status_turns_red_when_backup_made_by_backup_sh_is_corrupted(bash, tmp_path) -> None:
    """故障路径：backup.sh 产出的库被改坏后，status.sh 的完整性项必须转 [✗]。"""
    from helpers import corrupt_sqlite

    root = tmp_path / "aragon"
    sqlite_fixture(root / "api" / "data" / "app.db", rows=200)
    rb = run_script(
        bash,
        OPS / "backup.sh",
        ["7"],
        env={"ARAGON_DIR": to_posix(root), "PY": python_bin()},
    )
    assert rb.returncode == 0, rb.stdout + rb.stderr

    latest = sorted((root / ".backups").iterdir())[-1]
    corrupt_sqlite(latest / "app.db")

    cron_dir = tmp_path / "cron.d"
    cron_dir.mkdir()
    cron_file = cron_dir / "aragon-trading-backup"
    cron_file.write_text(
        "30 3 * * * root flock -n /run/aragon-trading-backup.lock "
        "/bin/bash /opt/aragon-trading/ops/backup.sh 7 >> /var/log/x.log 2>&1\n",
        encoding="utf-8",
    )
    status_bin = shim_dir(tmp_path / "status-shims", SHIMS)
    status_env = with_path(
        status_bin,
        {
            "ARAGON_DIR": to_posix(root),
            "CRON_FILE": to_posix(cron_file),
            "DOMAIN": "https://aragontrading.online",
            "PY": python_bin(),
        },
    )
    rs = run_script(bash, OPS / "status.sh", env=status_env)
    assert rs.returncode == 0, "status.sh 是诊断，不该非零退出"
    assert "[✗] 备份库完整性" in rs.stdout, rs.stdout
