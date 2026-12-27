"""WP release：门禁不变量护栏（只读静态断言，秒级、零外部依赖）。

release 工作包不再改业务逻辑，最需要守住的恰恰是「已交付的门禁没有被悄悄放宽」：
budget 250 kB、MUST_BE_LOADABLE 面板清单、策略表 160 条、迁移 head 0019、
`api/app` 无 `create_all`，以及 `npm run ci` 真的会把 check-bundle 当门禁跑。

运行：``python -m pytest tests/release -q``（仓库根目录）。
"""

from __future__ import annotations

import re
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
BUNDLE = REPO / "web" / "scripts" / "check-bundle.mjs"
CI = REPO / "scripts" / "ci.mjs"
POLICY = REPO / "api" / "app" / "security" / "policy.py"
MIGRATIONS = REPO / "api" / "app" / "db" / "migrations" / "versions"


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def test_bundle_budget_is_pinned_at_250kb() -> None:
    """首屏预算被改大就等于把门禁关掉：默认值必须仍是 250 kB。"""
    m = re.search(r"const DEFAULT_BUDGET_KB\s*=\s*(\d+)", _read(BUNDLE))
    assert m, "找不到 DEFAULT_BUDGET_KB"
    assert int(m.group(1)) == 250, f"首屏预算被改成了 {m.group(1)} kB（应为 250）"


def test_must_be_loadable_panels_are_still_asserted() -> None:
    """三块面板必须仍被证明住在 async chunk 里（双向判据不能被删）。"""
    text = _read(BUNDLE)
    assert "const MUST_BE_LOADABLE" in text
    for panel in ("AskPanel", "ReadingView", "RangeHint", "CostPanel",
                  "KeyDrawer", "EndpointBadge", "SalvageNotice"):
        assert panel in text, f"MUST_BE_LOADABLE 丢了 {panel}"
    assert "react-loadable-manifest.json" in text


def test_editor_route_budget_is_pinned_at_230kb() -> None:
    """编辑器路由预算同样只能收紧：默认 230 kB。"""
    m = re.search(r"const EDITOR_BUDGET_KB\s*=\s*(\d+)", _read(BUNDLE))
    assert m and int(m.group(1)) == 230, m.group(1) if m else "找不到 EDITOR_BUDGET_KB"


def test_ci_runs_bundle_gate_as_a_step() -> None:
    """`npm run ci` 必须真的执行 `web · bundle`，否则预算门禁与 CI 无关。"""
    assert "web · bundle" in _read(CI)
    assert "'run', 'bundle'" in _read(CI)


def test_policy_table_has_160_entries_and_all_four_annotation_routes() -> None:
    """策略表计数是固定断言；批注四条路由都必须登记（默认拒绝不能漏）。"""
    import sys

    sys.path.insert(0, str(REPO / "api"))
    from app.security.policy import POLICIES

    assert len(POLICIES) == 160
    for key in (
        ("GET", "/api/v1/reports/{report_id}/annotations"),
        ("POST", "/api/v1/reports/{report_id}/annotations"),
        ("PATCH", "/api/v1/annotations/{annotation_id}"),
        ("DELETE", "/api/v1/annotations/{annotation_id}"),
    ):
        assert key in POLICIES, f"策略表缺少批注路由 {key}"


def test_single_alembic_head_is_0019_report_annotations() -> None:
    """迁移只有一个 head，且是 0019；库里不能再出现 create_all。"""
    heads = []
    for path in MIGRATIONS.glob("*.py"):
        text = path.read_text(encoding="utf-8")
        ident = re.search(r'^revision(?::[^=]+)?\s*=\s*"([^"]+)"', text, re.M)
        if ident:
            heads.append((ident.group(1), path.name))
    revisions = {name for name, _ in heads}
    assert "0019_report_annotations" in revisions
    downstream = [
        p.name for p in MIGRATIONS.glob("*.py")
        if re.search(r'down_revision\s*(?::[^=]+)?=\s*"0019_report_annotations"',
                     p.read_text(encoding="utf-8"))
    ]
    assert downstream == [], f"0019 之后又有新迁移：{downstream}"

    app_offenders = [
        p.relative_to(REPO).as_posix()
        for p in (REPO / "api" / "app").rglob("*.py")
        if "create_all" in p.read_text(encoding="utf-8")
    ]
    assert app_offenders == [], f"api/app 里出现了 create_all：{app_offenders}"


def test_deploy_keeps_three_data_gates_and_env_gate() -> None:
    """deploy.ps1 的三道数据闸、.next 清理、回环扫描、发版前 .env 闸门都得在。"""
    ps = (REPO / "deploy" / "deploy.ps1").read_text(encoding="utf-8-sig")
    for needle in (
        "Remove-Item 'web\\.next' -Recurse -Force",
        "127\\.0\\.0\\.1:8000|localhost:8000",
        "NEXT_PUBLIC_API_BASE 未内联",
        "REPORT_DEPTH_LEVEL",
        "QUANT_ENABLED",
        "--exclude=api/data",
        "--exclude=api/workspace",
        "--exclude=.env",
    ):
        assert needle in ps, f"deploy.ps1 缺少既有闸门：{needle}"
    assert "--exclude=*.log" in ps and "--exclude=tst1_*" in ps
    # 数据指纹闸属于服务器侧 deploy.sh（deploy.ps1 只负责调它）。
    deploy_sh = (REPO / "deploy" / "ops" / "deploy.sh").read_text(encoding="utf-8")
    assert "db_snapshot" in deploy_sh and "数据指纹" in deploy_sh
    assert "db-fingerprint.txt" in deploy_sh
