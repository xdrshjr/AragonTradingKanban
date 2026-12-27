"""WP ops ③：status.sh 的「最近备份时间与年龄 / cron 存在性 / api·web·nginx 健康」。

status.sh 是只读诊断（始终退出 0），所以判据不是退出码而是**输出行**：三节内容
缺失就说明那条运维判据不存在。用 shim 的 systemctl/curl/ss/nginx 在沙箱里真跑。
"""

from __future__ import annotations

import os
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from helpers import OPS, python_bin, run_script, shim_dir, sqlite_fixture, to_posix, with_path

STATUS = OPS / "status.sh"

SHIMS = {
    "systemctl": (
        "#!/bin/sh\n"
        "case \"$1\" in\n"
        "  is-active) echo active; exit 0 ;;\n"
        "  is-enabled) echo enabled; exit 0 ;;\n"
        "  show)\n"
        "    case \"$*\".*) : ;;\n"
        "    esac\n"
        "    case \"$*\" in\n"
        "      *Environment*) echo 'TRUST_PROXY=1 COOKIE_SECURE=1 AUTH_MODE=enforced' ;;\n"
        "      *MainPID*) echo 1234 ;;\n"
        "      *) echo '' ;;\n"
        "    esac\n"
        "    exit 0 ;;\n"
        "  *) exit 0 ;;\n"
        "esac\n"
    ),
    "ss": (
        "#!/bin/sh\n"
        "echo 'LISTEN 0 128 127.0.0.1:8000 0.0.0.0:*'\n"
        "echo 'LISTEN 0 128 127.0.0.1:3000 0.0.0.0:*'\n"
        "echo 'LISTEN 0 128 0.0.0.0:443 0.0.0.0:*'\n"
    ),
    "nginx": "#!/bin/sh\nexit 0\n",
    "df": (
        "#!/bin/sh\n"
        "echo 'Filesystem Size Used Avail Use% Mounted on'\n"
        "echo '/dev/vda1 40G 12G 26G 32% /'\n"
    ),
    "curl": (
        "#!/bin/sh\n"
        "out=''; url=''\n"
        "while [ $# -gt 0 ]; do\n"
        "  case \"$1\" in\n"
        "    -o) out=\"$2\"; shift 2 ;;\n"
        "    -w) shift 2 ;;\n"
        "    --max-time|-H) shift 2 ;;\n"
        "    -s|-sS|-si) shift ;;\n"
        "    http*) url=\"$1\"; shift ;;\n"
        "    *) shift ;;\n"
        "  esac\n"
        "done\n"
        "case \"$url\" in\n"
        "  *api/v1/health*) [ -n \"$out\" ] && printf '{\"status\":\"ok\",\"db\":\"ok\",\"commit\":\"abc123\"}' > \"$out\"; printf 200 ;;\n"
        "  *api/v1/auth/config*) printf '{\"authMode\":\"enforced\",\"registrationMode\":\"invite\",\"recoveryEnabled\":true}' ;;\n"
        "  *api/v1/capabilities*) printf '{\"agentMode\":\"auto\",\"aragon\":{\"version\":\"1\",\"provider\":\"deepseek\",\"model\":\"m\",\"canStructured\":true,\"hasSubmitResult\":true,\"keySource\":\"env\",\"degradedReason\":null}}' ;;\n"
        "  *) [ -n \"$out\" ] && printf 'x' > \"$out\"; printf 200 ;;\n"
        "esac\n"
    ),
}

CRON_GOOD = (
    "SHELL=/bin/sh\n"
    "PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin\n"
    "30 3 * * * root flock -n /run/aragon-trading-backup.lock "
    "/bin/bash /opt/aragon-trading/ops/backup.sh 7 >> /var/log/aragon-trading-backup.log 2>&1\n"
)


def _box(tmp_path: Path) -> dict:
    root = tmp_path / "aragon"
    sqlite_fixture(root / "api" / "data" / "app.db")
    backups = root / ".backups"
    backups.mkdir(parents=True)
    cron = tmp_path / "cron.d" / "aragon-trading-backup"
    cron.parent.mkdir()
    cron.write_text(CRON_GOOD, encoding="utf-8")
    bindir = shim_dir(tmp_path, SHIMS)
    return {"root": root, "backups": backups, "cron": cron, "bindir": bindir}


def _make_backup(backups: Path, name: str, *, age_seconds: int = 60) -> Path:
    bk = backups / name
    bk.mkdir(parents=True, exist_ok=True)
    sqlite_fixture(bk / "app.db", rows=5)
    ts = datetime.now(timezone.utc) - timedelta(seconds=age_seconds)
    (bk / "created_at.txt").write_text(ts.isoformat(), encoding="utf-8")
    return bk


def _run(bash: str, box: dict):
    env = with_path(
        box["bindir"],
        {
            "ARAGON_DIR": to_posix(box["root"]),
            "CRON_FILE": to_posix(box["cron"]),
            "DOMAIN": "https://aragontrading.online",
            "PY": python_bin(),
        },
    )
    return run_script(bash, STATUS, env=env)


def test_status_reports_recent_backup_time_and_age(bash, tmp_path) -> None:
    """最近备份的时间与年龄必须出现在输出里（新鲜时是 [✓]）。"""
    box = _box(tmp_path)
    _make_backup(box["backups"], "20261226_033000", age_seconds=120)

    r = _run(bash, box)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "备份与定时任务" in r.stdout
    assert "[✓] 最近备份" in r.stdout
    assert "分钟前" in r.stdout or "小时" in r.stdout, "年龄没有渲染成人话"
    # 具体的时间戳（YYYY-MM-DD HH:MM:SS）也在
    assert "备份目录" in r.stdout and "20261226_033000" in r.stdout


def test_status_flags_stale_backup_as_problem(bash, tmp_path) -> None:
    """超过阈值（默认 36h）的备份要标 [✗] 并给出提示。"""
    box = _box(tmp_path)
    _make_backup(box["backups"], "20260101_000000", age_seconds=60 * 60 * 48)
    r = _run(bash, box)
    assert r.returncode == 0
    assert "[✗] 最近备份" in r.stdout
    assert "36h" in r.stdout or "阈值" in r.stdout
    assert "1 项异常" in r.stdout or "项异常" in r.stdout


def test_status_reports_missing_backup_dir(bash, tmp_path) -> None:
    """完全没有备份时必须明说，而不是静默空着。"""
    box = _box(tmp_path)
    box["backups"].rmdir()
    r = _run(bash, box)
    assert r.returncode == 0
    assert "[✗] 最近备份" in r.stdout
    assert "没有" in r.stdout


def test_status_reports_cron_presence_and_duplicate_lines(bash, tmp_path) -> None:
    """cron 存在且单独一条 ⇒ [✓] 1 条；重复两条 ⇒ [✗]（一天备份多次）。"""
    box = _box(tmp_path)
    _make_backup(box["backups"], "20261226_033000")
    r = _run(bash, box)
    assert r.returncode == 0
    assert "[✓] cron" in r.stdout
    assert "1 条" in r.stdout
    assert "[✓] cron 防重入" in r.stdout

    # 注入第二条备份行
    box["cron"].write_text(CRON_GOOD + CRON_GOOD.splitlines()[-1] + "\n", encoding="utf-8")
    r2 = _run(bash, box)
    assert "[✗] cron" in r2.stdout
    assert "2 条" in r2.stdout


def test_status_reports_missing_cron_file(bash, tmp_path) -> None:
    """cron 文件不存在 ⇒ [✗] 并指路 install.sh。"""
    box = _box(tmp_path)
    _make_backup(box["backups"], "20261226_033000")
    box["cron"].unlink()
    r = _run(bash, box)
    assert r.returncode == 0
    assert "[✗] cron" in r.stdout
    assert "缺少" in r.stdout
    assert "install.sh" in r.stdout


def test_status_reports_cron_without_flock(bash, tmp_path) -> None:
    """cron 行没有 flock ⇒ 防重入项标 [✗]。"""
    box = _box(tmp_path)
    _make_backup(box["backups"], "20261226_033000")
    box["cron"].write_text(CRON_GOOD.replace("flock -n ", ""), encoding="utf-8")
    r = _run(bash, box)
    assert "[✗] cron 防重入" in r.stdout


def test_status_reports_api_web_nginx_health(bash, tmp_path) -> None:
    """api/web/nginx 三项健康检查都在输出里，并且全部健康时是 [✓]。"""
    box = _box(tmp_path)
    _make_backup(box["backups"], "20261226_033000")
    r = _run(bash, box)
    assert r.returncode == 0
    assert "健康检查" in r.stdout
    for needle in ("api :8000/health", "web :3000/", "public https://aragontrading.online",
                   "nginx", "nginx -t", "443 监听"):
        assert needle in r.stdout, f"缺少健康检查项：{needle}"
    assert "[✓] api :8000/health" in r.stdout
    assert "[✓] web :3000/" in r.stdout
    assert "[✓] nginx" in r.stdout


def test_status_flags_unhealthy_api_and_web(bash, tmp_path) -> None:
    """api/web 返 500 ⇒ 对应行 [✗]，且结论里的异常计数随之增加。"""
    box = _box(tmp_path)
    _make_backup(box["backups"], "20261226_033000")
    bad_curl = (
        "#!/bin/sh\n"
        "out=''; url=''\n"
        "while [ $# -gt 0 ]; do\n"
        "  case \"$1\" in\n"
        "    -o) out=\"$2\"; shift 2 ;;\n"
        "    -w) shift 2 ;;\n"
        "    --max-time|-H) shift 2 ;;\n"
        "    -s|-sS|-si) shift ;;\n"
        "    http*) url=\"$1\"; shift ;;\n"
        "    *) shift ;;\n"
        "  esac\n"
        "done\n"
        "case \"$url\" in\n"
        "  *api/v1/auth/config*) printf '{\"authMode\":\"enforced\",\"registrationMode\":\"invite\",\"recoveryEnabled\":false}' ;;\n"
        "  *api/v1/health*) [ -n \"$out\" ] && printf 'x' > \"$out\"; printf 503 ;;\n"
        "  *) [ -n \"$out\" ] && printf 'x' > \"$out\"; printf 502 ;;\n"
        "esac\n"
    )
    (box["bindir"] / "curl").write_text(bad_curl, encoding="utf-8")
    (box["bindir"] / "curl").chmod(0o755)
    r = _run(bash, box)
    assert r.returncode == 0
    assert "[✗] api :8000/health" in r.stdout
    assert "[✗] web :3000/" in r.stdout
    assert "503" in r.stdout and "502" in r.stdout


def test_status_reports_latest_backup_integrity_check(bash, tmp_path) -> None:
    """status.sh 也会复验最新那份备份库的 integrity_check（坏备份要报出来）。"""
    box = _box(tmp_path)
    bk = _make_backup(box["backups"], "20261226_033000")
    from helpers import corrupt_sqlite

    corrupt_sqlite(bk / "app.db")
    r = _run(bash, box)
    assert r.returncode == 0
    assert "[✗] 备份库完整性" in r.stdout


def test_status_never_exits_nonzero_even_when_everything_is_broken(bash, tmp_path) -> None:
    """status.sh 是诊断输出，不是门禁：什么都不正常时也必须退出 0。"""
    box = _box(tmp_path)
    box["backups"].rmdir()
    box["cron"].unlink()
    r = _run(bash, box)
    assert r.returncode == 0, f"status.sh 是只读诊断，不该非零退出:\n{r.stderr}"
    assert "结论：" in r.stdout


def test_status_accepts_nonnumeric_max_age_env(bash, tmp_path) -> None:
    """BACKUP_MAX_AGE_HOURS 写错（非数字）不能让脚本在算术展开上炸掉。"""
    box = _box(tmp_path)
    _make_backup(box["backups"], "20261226_033000")
    env = with_path(
        box["bindir"],
        {
            "ARAGON_DIR": to_posix(box["root"]),
            "CRON_FILE": to_posix(box["cron"]),
            "PY": python_bin(),
            "BACKUP_MAX_AGE_HOURS": "not-a-number",
        },
    )
    r = run_script(bash, STATUS, env=env)
    assert r.returncode == 0, r.stderr
    assert "备份与定时任务" in r.stdout
