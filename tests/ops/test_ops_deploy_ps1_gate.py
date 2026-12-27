"""WP ops ④：deploy.ps1 发版前校验 REPORT_DEPTH_LEVEL=2 与 QUANT_ENABLED=1。

用脚本自带的 `-EnvCheckFile` 离线自检入口真跑 PowerShell（不连 SSH、不构建、不碰
生产）—— 同一套 Assert-RequiredDotEnv 判据，所以这里的结论就是发版闸门的结论。
另外对源码做静态断言：既有三道数据闸与 .next 清理/回环地址扫描必须还在。
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from helpers import (
    DEPLOY_PS1,
    decode_ps,
    find_powershell,
    run_deploy_ps1_envcheck,
)

pytestmark = pytest.mark.skipif(
    find_powershell() is None, reason="需要 Windows PowerShell（deploy.ps1 是 PS 脚本）"
)


def _ps() -> str:
    ps = find_powershell()
    assert ps
    return ps


def _write(tmp_path: Path, name: str, text: str) -> Path:
    p = tmp_path / name
    p.write_text(text, encoding="utf-8")
    return p


def test_gate_passes_when_both_values_are_exactly_right(tmp_path) -> None:
    """两项都显式写成目标值 ⇒ 退出 0，并逐项打印结论。"""
    env = _write(tmp_path, "ok.env", "REPORT_DEPTH_LEVEL=2\nQUANT_ENABLED=1\n")
    r = run_deploy_ps1_envcheck(_ps(), env)
    out = decode_ps(r.stdout) + decode_ps(r.stderr)
    assert r.returncode == 0, out
    assert "REPORT_DEPTH_LEVEL=2" in out
    assert "QUANT_ENABLED=1" in out


def test_gate_aborts_when_depth_is_not_two(tmp_path) -> None:
    """REPORT_DEPTH_LEVEL=1 ⇒ 显式中止（非零退出），并点出需要 2。"""
    env = _write(tmp_path, "d1.env", "REPORT_DEPTH_LEVEL=1\nQUANT_ENABLED=1\n")
    r = run_deploy_ps1_envcheck(_ps(), env)
    out = decode_ps(r.stdout) + decode_ps(r.stderr)
    assert r.returncode != 0, out
    assert "REPORT_DEPTH_LEVEL" in out
    assert "中止" in out


def test_gate_aborts_when_quant_is_zero(tmp_path) -> None:
    """QUANT_ENABLED=0 ⇒ 显式中止。"""
    env = _write(tmp_path, "q0.env", "REPORT_DEPTH_LEVEL=2\nQUANT_ENABLED=0\n")
    r = run_deploy_ps1_envcheck(_ps(), env)
    out = decode_ps(r.stdout) + decode_ps(r.stderr)
    assert r.returncode != 0, out
    assert "QUANT_ENABLED" in out
    assert "中止" in out


def test_gate_aborts_when_key_is_missing(tmp_path) -> None:
    """缺 REPORT_DEPTH_LEVEL ⇒ 不通过（判据是「显式写了这个值」，不是运行期默认值）。"""
    env = _write(tmp_path, "missing.env", "QUANT_ENABLED=1\nAGENT_MODE=auto\n")
    r = run_deploy_ps1_envcheck(_ps(), env)
    out = decode_ps(r.stdout) + decode_ps(r.stderr)
    assert r.returncode != 0, out
    assert "缺失" in out


def test_gate_aborts_when_key_is_commented_out(tmp_path) -> None:
    """被注释掉的 REPORT_DEPTH_LEVEL=2 不算数 ⇒ 中止。"""
    env = _write(tmp_path, "commented.env", "# REPORT_DEPTH_LEVEL=2\nQUANT_ENABLED=1\n")
    r = run_deploy_ps1_envcheck(_ps(), env)
    out = decode_ps(r.stdout) + decode_ps(r.stderr)
    assert r.returncode != 0, out
    assert "缺失" in out


def test_gate_accepts_quotes_and_export_prefix(tmp_path) -> None:
    """.env 里带引号或 `export ` 前缀是合法写法，闸门要认。"""
    env = _write(tmp_path, "quoted.env", "export REPORT_DEPTH_LEVEL=\"2\"\nQUANT_ENABLED='1'\n")
    r = run_deploy_ps1_envcheck(_ps(), env)
    out = decode_ps(r.stdout) + decode_ps(r.stderr)
    assert r.returncode == 0, out


def test_gate_uses_the_last_assignment(tmp_path) -> None:
    """同一键写两次时取最后一次（与 pydantic-settings 的读取顺序一致）。"""
    env = _write(
        tmp_path,
        "override.env",
        "REPORT_DEPTH_LEVEL=1\nQUANT_ENABLED=0\nREPORT_DEPTH_LEVEL=2\nQUANT_ENABLED=1\n",
    )
    r = run_deploy_ps1_envcheck(_ps(), env)
    out = decode_ps(r.stdout) + decode_ps(r.stderr)
    assert r.returncode == 0, out


def test_gate_accepts_the_repo_env_example() -> None:
    """仓库的 .env.example 本身必须能通过闸门（否则文档里的示例就是错的）。"""
    example = DEPLOY_PS1.parents[1] / ".env.example"
    assert example.is_file()
    r = run_deploy_ps1_envcheck(_ps(), example)
    out = decode_ps(r.stdout) + decode_ps(r.stderr)
    assert r.returncode == 0, out


def test_gate_reports_missing_file_nonzero(tmp_path) -> None:
    """给一个不存在的文件 ⇒ 非零退出（不能静默通过）。"""
    r = run_deploy_ps1_envcheck(_ps(), tmp_path / "nope.env")
    assert r.returncode != 0
    out = decode_ps(r.stdout) + decode_ps(r.stderr)
    assert "找不到文件" in out


def test_gate_runs_before_any_packaging_or_upload() -> None:
    """0.5 步的闸门必须在打包/上传/构建之前（不满足时什么都还没发生）。"""
    text = DEPLOY_PS1.read_text(encoding="utf-8-sig")
    gate = text.index("0.5 生产 .env 配置闸门")
    for later in ("1. 源码包", "2. 前端构建", "3. 上传", "4. 远程落盘"):
        assert text.index(later) > gate, f"{later} 出现在闸门之前"
    # 闸门用的是 throw / exit 1（终止性），不是 Warn 之后继续
    assert "Assert-RequiredDotEnv -Lines $remoteEnvLines" in text


def test_existing_next_cleanup_and_loopback_scan_are_preserved() -> None:
    """既有闸门未被本轮改动抹掉：.next 清理 + 回环地址扫描 + 域名内联校验。"""
    text = DEPLOY_PS1.read_text(encoding="utf-8-sig")
    assert "Remove-Item 'web\\.next' -Recurse -Force" in text
    assert "127\\.0\\.0\\.1:8000|localhost:8000" in text
    leak_block = text[text.index("127\\.0\\.0\\.1:8000|localhost:8000") - 400:]
    assert "throw 'NEXT_PUBLIC_API_BASE 未生效'" in leak_block
    assert "NEXT_PUBLIC_API_BASE 未内联" in text


def test_three_data_gates_are_preserved() -> None:
    """三道数据基线闸都还在：打包排除、解包排除、数据指纹比对。"""
    text = DEPLOY_PS1.read_text(encoding="utf-8-sig")
    # 门 1：源码包排除运行态数据
    for excl in ("--exclude=api/data", "--exclude=api/workspace", "--exclude=api/.venv",
                 "--exclude=.env", "--exclude=api/.env"):
        assert excl in text, f"源码包排除项缺失: {excl}"
    # 门 2 / 门 3 在服务器侧 deploy.sh 里（解包 --exclude + 数据指纹比对）
    deploy_sh = (DEPLOY_PS1.parent / "ops" / "deploy.sh").read_text(encoding="utf-8")
    assert "--exclude='./api/data'" in deploy_sh
    assert "--exclude='./api/workspace'" in deploy_sh
    assert "数据指纹" in deploy_sh and "db-fingerprint" in deploy_sh


def test_password_or_token_is_never_echoed_by_the_gate() -> None:
    """闸门只读两项开关：输出里不得出现任何密钥/令牌字样。"""
    text = DEPLOY_PS1.read_text(encoding="utf-8-sig")
    block = text[text.index("function Get-DotEnvValue"):text.index("if (-not (Test-Path $KeyPath))")]
    for secret in ("API_TOKEN", "ARAGON_API_KEY", "SESSION_SECRET", "password"):
        assert secret.lower() not in block.lower(), f"闸门块里出现了敏感键 {secret}"
    assert "REPORT_DEPTH_LEVEL" in block and "QUANT_ENABLED" in block


def test_gate_only_requires_these_two_keys() -> None:
    """闸门的必需键集合恰好是这两项（多加会阻断正常发版，少加会漏闸）。"""
    text = DEPLOY_PS1.read_text(encoding="utf-8-sig")
    m = re.search(r"\$RequiredEnv\s*=\s*\[ordered\]@\{([^}]*)\}", text)
    assert m, "找不到 $RequiredEnv 定义"
    keys = set(re.findall(r"'([A-Z_]+)'", m.group(1)))
    assert keys == {"REPORT_DEPTH_LEVEL", "QUANT_ENABLED"}, keys
