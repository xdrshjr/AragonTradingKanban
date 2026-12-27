"""WP ops 静态卫生：行尾 / 守卫 / BOM / 不触碰同机邻项目。

这些是「脚本能不能被生产上的 bash 正确解析、会不会误伤别的项目」的判据，
任何一条破坏了都不是风格问题而是运行事故，所以全部按字节级断言。
"""

from __future__ import annotations

import re

import pytest

from helpers import DEPLOY_PS1, OPS, README, line_ending_report

SHELL_SCRIPTS = [
    OPS / "install.sh",
    OPS / "backup.sh",
    OPS / "status.sh",
    OPS / "smoke.sh",
    OPS / "deploy.sh",
    OPS / "logs.sh",
]

#: 本 WP 要改/新增的四个脚本 + 既有两个同目录脚本，一个都不能落下。
GUARDED = SHELL_SCRIPTS


@pytest.mark.parametrize("script", SHELL_SCRIPTS, ids=lambda p: p.name)
def test_shell_script_uses_lf_only(script) -> None:
    """脚本必须是 LF 行尾：CRLF 的 `#!/usr/bin/env bash\\r` 在 Linux 上直接不可执行。"""
    report = line_ending_report(script)
    assert report["crlf"] == 0, f"{script.name} 含 CRLF 行尾，Linux 上 bash 会报错"
    assert report["lf"] > 0


@pytest.mark.parametrize("script", SHELL_SCRIPTS, ids=lambda p: p.name)
def test_shell_script_has_no_bom(script) -> None:
    """shell 脚本头部不能有 UTF-8 BOM，否则 shebang 失效（exec format error）。"""
    assert line_ending_report(script)["bom"] is False, f"{script.name} 头部有 BOM"


@pytest.mark.parametrize("script", [s for s in SHELL_SCRIPTS if s.name in
                                    {"install.sh", "backup.sh", "status.sh", "smoke.sh"}],
                         ids=lambda p: p.name)
def test_required_scripts_set_strict_mode(script) -> None:
    """四个脚本都必须 `set -euo pipefail`（接受带空格的写法，但必须三项齐全）。"""
    text = script.read_text(encoding="utf-8")
    line = next((ln.strip() for ln in text.splitlines() if ln.strip().startswith("set ")), "")
    assert "-e" in line or "-eu" in line or "-euo" in line, line
    assert "pipefail" in line, f"{script.name} 没有 pipefail：{line!r}"
    assert re.search(r"(^|\s)-[a-z]*u", line), f"{script.name} 没有 -u：{line!r}"


@pytest.mark.parametrize("script", SHELL_SCRIPTS, ids=lambda p: p.name)
def test_shell_script_has_shebang(bash, script) -> None:
    """带 shebang 且能被当前 bash 解析（bash -n 语法检查）。"""
    from helpers import run_shell, to_posix

    first = script.read_text(encoding="utf-8").splitlines()[0]
    assert first.startswith("#!"), f"{script.name} 首行不是 shebang: {first!r}"
    r = run_shell(bash, ["-n", to_posix(script)])
    assert r.returncode == 0, f"{script.name} bash -n 失败:\n{r.stderr}"


def test_deploy_ps1_keeps_utf8_bom() -> None:
    """deploy.ps1 必须保留 UTF-8 BOM：PowerShell 5.1 否则把中文当 ANSI 解析。"""
    raw = DEPLOY_PS1.read_bytes()
    assert raw[:3] == b"\xef\xbb\xbf", "deploy.ps1 丢了 UTF-8 BOM，PS 5.1 会解析坏中文引号"


def test_shell_scripts_do_not_touch_aragon_router() -> None:
    """验收项：脚本里不出现对 aragon-router 的 nginx/端口/systemd/目录的任何操作。

    判据是「脚本命令文本」，不含 README 文档。`aragon-web.tar.gz` 是本项目自己的
    前端包名，因此只匹配 `aragon-web.conf`（邻项目的 nginx site），不匹配 tar 包。
    """
    banned = re.compile(
        r"aragon-router|skillrouter|aragonagent\.com|aragon-web\.conf|"
        r":3100|:3200|:8090|3100\b|3200\b|8090\b|"
        r"sites-(available|enabled)/aragon-(router|web)"
    )
    hits: list[str] = []
    for script in [*SHELL_SCRIPTS, DEPLOY_PS1]:
        for i, line in enumerate(script.read_text(encoding="utf-8").splitlines(), 1):
            if banned.search(line):
                hits.append(f"{script.name}:{i}: {line.strip()[:120]}")
    assert hits == [], "脚本里出现了对 aragon-router / 邻项目的操作:\n" + "\n".join(hits)


def test_install_sh_only_writes_own_units_site_and_cron() -> None:
    """install.sh 只写本项目自己的两个 unit、一个 nginx site 与一个 cron 文件。"""
    text = (OPS / "install.sh").read_text(encoding="utf-8")
    assert "/etc/nginx/sites-available/aragon-trading.conf" in text
    assert "/etc/nginx/sites-enabled/aragon-trading.conf" in text
    # 既没有别的 site，也没有别人的 unit 名。
    assert not re.search(r"sites-available/aragon-(?!trading)", text)
    assert re.findall(r"systemctl\s+(?:restart|stop|start|disable)\s+(\S+)", text) == []


def test_smoke_sh_is_read_only() -> None:
    """只读冒烟的判据：脚本里只有 GET，没有 POST/PUT/PATCH/DELETE，不改文件、不重启服务。"""
    text = (OPS / "smoke.sh").read_text(encoding="utf-8")
    code = "\n".join(ln for ln in text.splitlines() if not ln.lstrip().startswith("#"))
    for verb in ("-X POST", "-X PUT", "-X PATCH", "-X DELETE", "--data", "-d @", "systemctl restart"):
        assert verb not in code, f"smoke.sh 不是只读: 出现 {verb}"
    assert "API_TOKEN" not in code, "smoke.sh 的代码里不应该读/发 API_TOKEN"


def test_readme_documents_cron_smoke_and_predeploy_gate() -> None:
    """README.md 必须同步记录新增的 cron、冒烟与发版前检查。"""
    text = README.read_text(encoding="utf-8")
    for needle in (
        "/etc/cron.d/aragon-trading-backup",
        "30 3 * * *",
        "flock",
        "smoke.sh",
        "/api/v1/health",
        "/pricing",
        "/api/v1/capabilities",
        "REPORT_DEPTH_LEVEL",
        "QUANT_ENABLED",
        "integrity_check",
        "最近备份",
        "cron",
    ):
        assert needle in text, f"README.md 缺少记录：{needle}"
