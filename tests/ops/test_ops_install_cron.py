"""WP ops ①：install.sh 幂等安装 /etc/cron.d/aragon-trading-backup。

真跑脚本（沙箱 ARAGON_DIR / CRON_FILE + shim 的 id/flock/crontab/systemctl），
判据全在落盘文件的字节与 mtime 上 —— 「重复执行不产生重复行」是可观测事实，
不是源码里看一眼 `>` 而不是 `>>` 就算数。
"""

from __future__ import annotations

import os
import time
from pathlib import Path

import pytest

from helpers import OPS, REPO, run_script, shim_dir, to_posix, with_path

CRON_LINE_KEY = "ops/backup.sh"


def _sandbox(tmp_path: Path) -> dict[str, Path | str]:
    """一个最小的生产目录：deploy/ops 下五个脚本 + 空 cron.d + shim bin。"""
    root = tmp_path / "aragon"
    ops_src = root / "deploy" / "ops"
    ops_src.mkdir(parents=True)
    for name in ("install.sh", "backup.sh", "status.sh", "smoke.sh", "deploy.sh", "logs.sh"):
        (ops_src / name).write_bytes((OPS / name).read_bytes())

    cron_dir = tmp_path / "cron.d"
    cron_dir.mkdir()
    cron_file = cron_dir / "aragon-trading-backup"

    bindir = shim_dir(
        tmp_path,
        {
            # 真 root：脚本的 `[ "$(id -u)" -eq 0 ]` 闸门需要过。
            "id": "#!/bin/sh\necho 0\n",
            # flock 只是被写进 cron 行，不在本机真跑。
            "flock": "#!/bin/sh\nexit 0\n",
            # root 的 crontab 里没有旧备份行（也不该有）。
            "crontab": "#!/bin/sh\necho 'no crontab for root' >&2\nexit 1\n",
            # cron 守护进程在跑。
            "systemctl": "#!/bin/sh\ncase \"$1\" in\n is-active) echo active; exit 0 ;;\n *) exit 0 ;;\nesac\n",
        },
    )
    return {
        "root": root,
        "cron_file": cron_file,
        "cron_log": tmp_path / "aragon-trading-backup.log",
        "cron_lock": tmp_path / "aragon-trading-backup.lock",
        "bindir": bindir,
    }


def _install(bash: str, box: dict[str, Path | str], *extra: str):
    env = with_path(
        box["bindir"],
        {
            "ARAGON_DIR": to_posix(box["root"]),
            "CRON_FILE": to_posix(box["cron_file"]),
            "CRON_LOG": to_posix(box["cron_log"]),
            "CRON_LOCK": to_posix(box["cron_lock"]),
        },
    )
    return run_script(
        bash,
        Path(box["root"]) / "deploy" / "ops" / "install.sh",
        ["--no-units", "--no-nginx", *extra],
        env=env,
    )


def test_self_test_passes(bash) -> None:
    """脚本自带的 `--self-test`（不碰 /etc、不需要 root）必须过。"""
    r = run_script(bash, OPS / "install.sh", ["--self-test"])
    assert r.returncode == 0, r.stdout + r.stderr
    assert "cron 自检通过" in r.stdout


def test_install_writes_one_cron_line_with_schedule_and_flock(bash, tmp_path) -> None:
    """新装：/etc/cron.d 里恰好 1 条备份行，含 30 3 * * * 与 flock 防重入。"""
    box = _sandbox(tmp_path)
    r = _install(bash, box)
    assert r.returncode == 0, r.stdout + r.stderr

    cron_text = box["cron_file"].read_text(encoding="utf-8")
    lines = cron_text.splitlines()
    backup_lines = [ln for ln in lines if CRON_LINE_KEY in ln]
    assert len(backup_lines) == 1, f"备份行不是 1 条:\n{cron_text}"
    assert backup_lines[0].startswith("30 3 * * * "), backup_lines[0]
    assert "flock -n " in backup_lines[0], backup_lines[0]
    # cron.d 的判据：0644，且 SHELL/PATH 指定（cron 的最小环境里 PATH 不继承登录 shell）
    # 权限必须用 bash 的 stat 读 —— Windows 上 Python 的 st_mode 一律是 0o666。
    from helpers import run_shell

    r_perm = run_shell(bash, ["-c", f"stat -c %a {to_posix(box['cron_file'])}"])
    assert r_perm.stdout.strip() == "644", f"cron 文件权限不是 644: {r_perm.stdout!r} {r_perm.stderr!r}"
    assert "SHELL=/bin/sh" in cron_text
    assert "PATH=" in cron_text


def test_install_is_idempotent_byte_for_byte_and_keeps_mtime(bash, tmp_path) -> None:
    """重复执行结果逐字节一致，且文件不被重写（mtime 不变）。"""
    box = _sandbox(tmp_path)
    assert _install(bash, box).returncode == 0
    first = box["cron_file"].read_bytes()
    first_mtime = box["cron_file"].stat().st_mtime

    time.sleep(1.1)  # mtime 的分辨率
    r = _install(bash, box)
    assert r.returncode == 0, r.stdout + r.stderr
    assert box["cron_file"].read_bytes() == first
    assert box["cron_file"].stat().st_mtime == first_mtime, "重复安装重写了 cron 文件（幂等应不重写）"
    assert "内容未变化" in r.stdout
    assert sum(1 for ln in box["cron_file"].read_text(encoding="utf-8").splitlines()
               if CRON_LINE_KEY in ln) == 1


def test_install_converges_duplicate_legacy_lines_to_one(bash, tmp_path) -> None:
    """历史遗留了第二条备份行：再装一次必须整份替换收敛回一条（不是追加）。"""
    box = _sandbox(tmp_path)
    assert _install(bash, box).returncode == 0
    good = box["cron_file"].read_bytes()

    # 注入一条重复行（模拟旧手册 `crontab`/手工编辑留下的第二条）
    dup_extra = [ln for ln in good.decode("utf-8").splitlines() if CRON_LINE_KEY in ln][0]
    box["cron_file"].write_bytes(good + (dup_extra + "\n").encode("utf-8"))
    assert box["cron_file"].read_text(encoding="utf-8").count(CRON_LINE_KEY) == 2

    r = _install(bash, box)
    assert r.returncode == 0, r.stdout + r.stderr
    assert box["cron_file"].read_bytes() == good, "重复行没有被收敛回单行"
    assert box["cron_file"].read_text(encoding="utf-8").count(CRON_LINE_KEY) == 1


def test_install_repairs_cron_that_lost_its_flock(bash, tmp_path) -> None:
    """有人手工把 flock 从 cron 行删掉后，再装一次必须把它修回来（不是保留坏行）。

    行为判据是落盘字节：重装后的内容必须与原样的好文件逐字节一致，且真的带上 flock。
    """
    box = _sandbox(tmp_path)
    assert _install(bash, box).returncode == 0
    good = box["cron_file"].read_bytes()

    box["cron_file"].write_text(
        good.decode("utf-8").replace("flock -n ", ""), encoding="utf-8"
    )
    r = _install(bash, box)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "flock -n " in box["cron_file"].read_text(encoding="utf-8")
    assert box["cron_file"].read_bytes() == good, "缺 flock 的 cron 没有被修回原样"


def test_assert_one_backup_line_rejects_bad_samples_via_self_test(bash) -> None:
    """install.sh 的 --self-test 自带坏样本断言（重复行 + 缺 flock），必须真跑过。"""
    r = run_script(bash, OPS / "install.sh", ["--self-test"])
    assert r.returncode == 0, r.stdout + r.stderr
    text = (OPS / "install.sh").read_text(encoding="utf-8")
    assert "assert_one_backup_line" in text and "flock -n" in text
    assert "重复行没有被断言拦住" in text and "缺 flock 的 cron 没有被拦住" in text


def test_install_installs_ops_scripts_with_exec_bit(bash, tmp_path) -> None:
    """deploy/ops/*.sh 必须落盘到 $DIR/ops/*.sh 并带可执行位（cron 就指着它）。"""
    box = _sandbox(tmp_path)
    r = _install(bash, box)
    assert r.returncode == 0, r.stdout + r.stderr
    ops_dir = Path(box["root"]) / "ops"
    for name in ("install.sh", "status.sh", "backup.sh", "smoke.sh", "deploy.sh", "logs.sh"):
        dest = ops_dir / name
        assert dest.is_file(), f"{name} 没有落盘到 ops/"
        assert os.access(dest, os.X_OK) or (dest.stat().st_mode & 0o111), f"{name} 没有可执行位"
    # 落盘内容与仓库里那份一致
    assert (ops_dir / "backup.sh").read_bytes() == (OPS / "backup.sh").read_bytes()


def test_install_ops_sync_is_idempotent(bash, tmp_path) -> None:
    """落盘重复执行结果一致（内容与可执行位相同；rename 换 inode 是刻意的安全做法）。

    cron 文件的幂等判据是「mtime 不变」（`cmp` 相同就不重写），ops 脚本则是
    「装到 .new 再 rename」（正在执行 install.sh 自身时不能原地截断），所以这里
    只断言内容与权限一致。
    """
    box = _sandbox(tmp_path)
    assert _install(bash, box).returncode == 0
    dest = Path(box["root"]) / "ops" / "backup.sh"
    before = dest.read_bytes()
    mode_before = (dest.stat().st_mode & 0o111) != 0

    time.sleep(1.1)
    assert _install(bash, box).returncode == 0
    assert dest.read_bytes() == before, "重复安装改变了落盘脚本内容"
    assert ((dest.stat().st_mode & 0o111) != 0) == mode_before
    # 仓库里那份与落盘那份必须逐字节相同
    assert before == (OPS / "backup.sh").read_bytes()


def test_no_cron_flag_leaves_cron_untouched(bash, tmp_path) -> None:
    """--no-cron 时不写 cron 文件（只刷新脚本落盘）。"""
    box = _sandbox(tmp_path)
    r = _install(bash, box, "--no-cron")
    assert r.returncode == 0, r.stdout + r.stderr
    assert not box["cron_file"].exists()


def test_non_root_install_refuses_to_run(bash, tmp_path) -> None:
    """非 root 运行必须拒绝（不能半装）。"""
    box = _sandbox(tmp_path)
    bindir = shim_dir(tmp_path / "nonroot", {"id": "#!/bin/sh\necho 1000\n"})
    env = with_path(bindir, {"ARAGON_DIR": to_posix(box["root"])})
    r = run_script(bash, Path(box["root"]) / "deploy" / "ops" / "install.sh",
                   ["--no-units", "--no-nginx", "--no-cron"], env=env)
    assert r.returncode != 0
    assert "root" in (r.stdout + r.stderr)


def test_install_cron_points_at_installed_backup_script(bash, tmp_path) -> None:
    """cron 行必须指向 $DIR/ops/backup.sh（安装后的路径），并且该文件真的存在。

    这是跨模块契约：cron 指向的路径与 sync_ops_scripts 落盘的路径必须一致，
    否则「定时任务在，备份从不跑」——静默失效。
    """
    box = _sandbox(tmp_path)
    assert _install(bash, box).returncode == 0
    line = next(ln for ln in box["cron_file"].read_text(encoding="utf-8").splitlines()
                if CRON_LINE_KEY in ln)
    expected = f"{to_posix(box['root'])}/ops/backup.sh"
    assert expected in line, f"cron 行没有指向落盘后的 backup.sh: {line}"
    assert (Path(box["root"]) / "ops" / "backup.sh").is_file()
    # 也带上了保留份数参数与日志重定向
    assert line.rstrip().endswith("2>&1"), line
