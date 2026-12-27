"""WP ops 跨模块边界：脚本断言的东西，必须和后端/前端真源对得上。

这里测的不是「脚本自己能不能跑」，而是「脚本读的字段名、路径、端口、阈值是否与
它依赖的那一端一致」—— 脚本写对了但字段名漂了，冒烟/发版闸门就会静默失效。
"""

from __future__ import annotations

import re
import sqlite3
from pathlib import Path

import pytest

from helpers import DEPLOY_PS1, OPS, REPO, python_bin, run_script, sqlite_fixture, to_posix

API_APP = REPO / "api" / "app"
SMOKE = OPS / "smoke.sh"
STATUS = OPS / "status.sh"
BACKUP = OPS / "backup.sh"
INSTALL = OPS / "install.sh"


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


# ── ① smoke.sh ⇄ API 响应模型 ───────────────────────────────────────────────


def test_smoke_health_fields_exist_in_the_response_model() -> None:
    """smoke.sh 断言 `status`/`db` 且读 `commit` —— 三个键必须真在 HealthResponse 里。"""
    smoke = _read(SMOKE)
    for key in ("'status'", "'db'", "'commit'", "status", "db"):
        assert key in smoke

    model = _read(API_APP / "schemas" / "common.py")
    body = model[model.index("class HealthResponse"):]
    for field in ("status: str", "version: str", "db: str", "commit: str | None"):
        assert field in body, f"HealthResponse 缺少 {field}（smoke.sh 依赖它）"


def test_smoke_capabilities_fields_exist_in_the_response_model() -> None:
    """smoke.sh 解析 `agentMode` 与 `aragon` 对象（含 canStructured/degradedReason）。"""
    smoke = _read(SMOKE)
    assert "agentMode" in smoke and "aragon" in smoke
    assert "canStructured" in smoke and "degradedReason" in smoke

    caps = _read(API_APP / "schemas" / "capabilities.py")
    assert "class CapabilitiesResponse" in caps
    assert "agentMode:" in caps
    assert "aragon: AragonAragonOut" in caps
    inner = caps[caps.index("class AragonAragonOut"):]
    for field in ("canStructured: bool", "degradedReason: str | None"):
        assert field in inner, f"AragonAragonOut 缺少 {field}"


def test_smoke_endpoints_are_publicly_allowed_by_the_policy_table() -> None:
    """冒烟是匿名请求：/health 与 /capabilities 在 policy.py 里必须是 public。

    如果哪天它们被收紧成需要鉴权，smoke.sh 会全红 —— 这个边界必须被显式钉住。
    """
    import sys

    sys.path.insert(0, str(REPO / "api"))
    from app.security.policy import POLICIES

    assert POLICIES[("GET", "/api/v1/health")].permission == "public"
    assert POLICIES[("GET", "/api/v1/capabilities")].permission == "public"


def test_smoke_paths_match_the_router_prefixes() -> None:
    """三个 API 路径的字面量要能在 app 的路由里找到（前缀/版本号不能写错）。"""
    smoke = _read(SMOKE)
    assert "/api/v1/health" in smoke
    assert "/api/v1/capabilities" in smoke

    main = _read(API_APP / "main.py")
    assert "/api/v1" in main, "路由前缀不是 /api/v1 —— smoke.sh 的路径会 404"
    health_router = _read(API_APP / "routers" / "health.py")
    assert '@router.get("/health"' in health_router


def test_smoke_page_paths_exist_in_the_web_app() -> None:
    """`/` 与 `/pricing` 两个页面路由必须真存在（Next app router 目录即路由）。"""
    web_app = REPO / "web" / "app"
    assert (web_app / "page.tsx").is_file()
    assert (web_app / "pricing" / "page.tsx").is_file()
    smoke = _read(SMOKE)
    assert '"$BASE/pricing"' in smoke or "{BASE}/pricing" in smoke
    assert '"$BASE/"' in smoke or "{BASE}/" in smoke


def test_smoke_does_not_require_the_token_status_sh_uses() -> None:
    """status.sh 用 API_TOKEN 读受保护面；smoke.sh 不看它 —— 两边的边界必须分开。"""
    assert "API_TOKEN" in _read(STATUS)
    smoke_body = _read(SMOKE)
    code_lines = [ln for ln in smoke_body.splitlines() if not ln.lstrip().startswith("#")]
    assert not any("API_TOKEN" in ln for ln in code_lines), "smoke.sh 不该读 API_TOKEN"


# ── ② status.sh ⇄ 端口/单元/数据库真源 ──────────────────────────────────────


def test_status_port_and_unit_names_match_the_systemd_units() -> None:
    """status.sh 探的 3000/8000 与两个 unit 名必须与 deploy/systemd 里的真源一致。"""
    status = _read(STATUS)
    assert "http://127.0.0.1:8000/api/v1/health" in status
    assert "http://127.0.0.1:3000/" in status

    web_unit = _read(REPO / "deploy" / "systemd" / "aragon-trading-web.service")
    api_unit = _read(REPO / "deploy" / "systemd" / "aragon-trading-api.service")
    assert "PORT=3000" in web_unit
    assert "HOSTNAME=127.0.0.1" in web_unit
    assert "--port 8000" in api_unit and "--host 127.0.0.1" in api_unit
    assert "aragon-trading-api" in status and "aragon-trading-web" in status


def test_status_checks_the_same_cron_path_that_install_writes() -> None:
    """status.sh 与 install.sh 的 CRON_FILE 默认值必须是同一个路径。"""
    install = _read(INSTALL)
    status = _read(STATUS)
    assert "/etc/cron.d/aragon-trading-backup" in install
    assert "/etc/cron.d/aragon-trading-backup" in status
    # status.sh 里的 grep 锚点写作 `ops/backup\.sh`（转义点），install.sh 写的是真路径
    assert re.search(r"ops/backup\\?\.sh", status), "status.sh 的行数统计锚点必须和 install.sh 写的那行一致"
    assert "ops/backup.sh" in install
    # 两边都认 flock 这项
    assert "flock" in install and "flock" in status


def test_status_and_backup_agree_on_the_backup_directory_and_marker() -> None:
    """status.sh 从 created_at.txt 读时间、从 .backups/ 找最新 —— backup.sh 必须写这两样。"""
    status = _read(STATUS)
    backup = _read(BACKUP)
    assert ".backups" in status and ".backups" in backup
    assert "created_at.txt" in status, "status.sh 依赖 created_at.txt 算年龄"
    assert 'created_at.txt' in backup, "backup.sh 必须写 created_at.txt"

    # status.sh 读的那些表名，必须是真库里的表（迁移建的表，不是编的）
    models_dir = API_APP / "models"
    declared = set()
    for f in models_dir.glob("*.py"):
        declared |= set(re.findall(r'__tablename__ = "([a-z_]+)"', _read(f)))
    for table in ("instruments", "watchlist", "reports", "runs", "cost_ledger", "users"):
        assert table in declared, f"status.sh 查的 {table} 不是真实表名"
        assert table in status


def test_status_reads_the_same_env_keys_the_units_declare() -> None:
    """status.sh 查 TRUST_PROXY / COOKIE_SECURE —— 这两个键必须真在 unit 里设置。"""
    status = _read(STATUS)
    api_unit = _read(REPO / "deploy" / "systemd" / "aragon-trading-api.service")
    for key in ("TRUST_PROXY", "COOKIE_SECURE"):
        assert key in status
        assert f"Environment={key}=" in api_unit, f"unit 里没有 {key} —— status.sh 会永远报错"


def test_status_auth_config_shape_matches_the_auth_schema() -> None:
    """status.sh 从 /auth/config 读 authMode / registrationMode / recoveryEnabled。"""
    status = _read(STATUS)
    schema = _read(API_APP / "schemas" / "auth.py")
    for key in ("authMode", "registrationMode", "recoveryEnabled"):
        assert key in status
        assert f"{key}:" in schema, f"auth schema 里没有 {key}"


# ── ③ install.sh ⇄ backup.sh：cron 命令行契约 ────────────────────────────────


def test_cron_command_invokes_backup_sh_with_keep_count_and_log_redirect() -> None:
    """install.sh 写的 cron 行调的正是 backup.sh 的 CLI 契约（$1 = 保留份数）。"""
    install = _read(INSTALL)
    backup = _read(BACKUP)
    assert 'CRON_FILE="${CRON_FILE:-/etc/cron.d/aragon-trading-backup}"' in install
    assert "30 3 * * * root flock -n" in install
    assert "ops/backup.sh" in install
    # backup.sh 的 $1 是保留份数
    assert 'KEEP="${1:-7}"' in backup
    # cron 行把日志重定向到 CRON_LOG，install.sh 会顺手创建它
    assert "CRON_LOG" in install and ">> $CRON_LOG" in install


def test_install_cron_lock_matches_the_documented_lock_path() -> None:
    """flock 的锁文件路径在 install.sh / README 里必须一致（文档照抄的那条命令要能用）。"""
    install = _read(INSTALL)
    readme = _read(OPS / "README.md")
    assert "/run/aragon-trading-backup.lock" in install
    assert "/run/aragon-trading-backup.lock" in readme


def test_install_syncs_every_script_the_readme_tells_operators_to_run() -> None:
    """README 的日常命令表提到的 ops/*.sh，install.sh 必须都落盘（否则文档里的命令会 404）。"""
    install = _read(INSTALL)
    readme = _read(OPS / "README.md")
    named = set(re.findall(r"/opt/aragon-trading/ops/([a-z]+\.sh)", readme))
    named |= set(re.findall(r"ops/([a-z]+\.sh)", readme))
    assert named, "README 里没找到任何 ops/*.sh 引用"
    for name in sorted(named):
        assert name in install, f"README 让运维跑 ops/{name}，但 install.sh 不装它"


# ── ④ deploy.ps1 ⇄ api 配置：字段名与「显式」语义 ──────────────────────────


def test_predeploy_gate_env_names_match_the_settings_fields() -> None:
    """deploy.ps1 闸门的两个环境变量名必须真的被后端 Settings 读取。"""
    ps = DEPLOY_PS1.read_text(encoding="utf-8-sig")
    assert "REPORT_DEPTH_LEVEL" in ps and "QUANT_ENABLED" in ps

    config = _read(API_APP / "config.py")
    assert "report_depth_level: int = Field(default=2, ge=0, le=2)" in config
    assert "quant_enabled: bool = True" in config

    # 名称映射由 pydantic-settings 的 env 读取完成：大写同名即生效（大小写不敏感）
    import sys

    sys.path.insert(0, str(REPO / "api"))
    from app.config import Settings

    s = Settings(_env_file=None)
    assert s.report_depth_level == 2 and s.quant_enabled is True
    # 闸门要的两个值恰好是代码默认值 —— 所以只有「显式写了」才有意义
    assert "恰好也是 2 / 1" in ps or "2 / 1" in ps


def test_env_example_documents_both_gate_keys_with_the_required_values() -> None:
    """仓库 .env.example 里必须写着 REPORT_DEPTH_LEVEL=2 与 QUANT_ENABLED=1。"""
    example = _read(REPO / ".env.example")
    values = dict(re.findall(r"^([A-Z_]+)=(.*)$", example, flags=re.M))
    assert values.get("REPORT_DEPTH_LEVEL") == "2"
    assert values.get("QUANT_ENABLED") == "1"


def test_env_reading_order_matches_settings_env_file_order() -> None:
    """闸门读「根 .env 后 api/.env 覆盖前者」，与 SettingsConfigDict 的 env_file 顺序一致。"""
    config = _read(API_APP / "config.py")
    ps = DEPLOY_PS1.read_text(encoding="utf-8-sig")
    assert "env_file=(REPO_DIR / \".env\", API_DIR / \".env\")" in config
    assert "cat /opt/aragon-trading/.env /opt/aragon-trading/api/.env" in ps


# ── ⑤ 备份完整性 ⇄ 真实 SQLite 行为 ────────────────────────────────────────


def test_backup_passes_a_real_roundtrip_that_a_reader_can_open(bash, tmp_path) -> None:
    """跨模块：backup.sh 产出的 app.db 必须能被普通只读连接直接打开并查到数据。"""
    root = tmp_path / "aragon"
    sqlite_fixture(root / "api" / "data" / "app.db", rows=120)
    r = run_script(bash, BACKUP, ["7"], env={"ARAGON_DIR": to_posix(root), "PY": python_bin()})
    assert r.returncode == 0, r.stdout + r.stderr

    latest = sorted((root / ".backups").iterdir())[0]
    conn = sqlite3.connect(f"file:{latest / 'app.db'}?mode=ro", uri=True)
    try:
        assert conn.execute("PRAGMA integrity_check").fetchall() == [("ok",)]
        assert conn.execute("select count(*) from payload").fetchone()[0] == 120
        assert conn.execute("select symbol from instruments").fetchone()[0] == "AAPL"
    finally:
        conn.close()


def test_status_integrity_probe_agrees_with_backup_on_a_good_file(bash, tmp_path) -> None:
    """status.sh 复验的判据（PRAGMA 单行 ok）与 backup.sh 的判据必须同一个。"""
    status = _read(STATUS)
    backup = _read(BACKUP)
    assert "PRAGMA integrity_check" in status
    assert "PRAGMA integrity_check" in backup
    # 两边都要求单行 ok（不是「有输出就算过」）
    assert '= "ok"' in status, "status.sh 必须把 PRAGMA 结果与 ok 精确比对"
    assert "['ok']" in backup, "backup.sh 必须要求 PRAGMA 输出恰为单行 ok"


def test_gate_text_in_readme_matches_the_implemented_values() -> None:
    """README 的发版前配置闸门表写的值（2 / 1）与 deploy.ps1 的实现一致。"""
    readme = _read(OPS / "README.md")
    ps = DEPLOY_PS1.read_text(encoding="utf-8-sig")
    assert "`REPORT_DEPTH_LEVEL` | 显式等于 `2`" in readme or "REPORT_DEPTH_LEVEL | 显式等于 2" in readme
    assert "REPORT_DEPTH_LEVEL" in ps and "QUANT_ENABLED" in ps
    assert "'REPORT_DEPTH_LEVEL' = '2'" in ps
    assert "'QUANT_ENABLED' = '1'" in ps
    assert "QUANT_ENABLED" in readme and "显式等于 `1`" in readme
