"""WP commitpush 的仓储卫生护栏（只读 git 查询，零网络、零外部依赖）。

这个工作包交付的是一条提交 + 一次推送，本身没有业务代码；能被「悄悄做坏」的
恰恰是把运行态/敏感文件送进版本库，或者把本轮交付漏在提交之外。所以这里用
**可重复运行的断言**守住五条验收：

1. 工作区没有未提交改动（本文件自身视为审查期新增，见下面 docstring）；
2. `.gitignore` 覆盖 `.env` / `api/data` / `api/workspace` / `.run/` / `.next` /
   `node_modules` / `.agentmesh` 等运行态路径，且这些路径**确实没有**被跟踪；
3. 本轮交付的文件（研报/阅读/批注/运维/测试资产）真的在 HEAD 的树里；
4. 本轮提交的 message 概括了四块交付与门禁数字（246.2/250 kB、CI、0019）；
5. 提交没有夹带密钥类字面量，且本地 master 没有未推送的提交。

运行：``python -m pytest tests/commitpush -q``（仓库根目录）。
"""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]

#: 一旦被跟踪就是事故的运行态/敏感前缀（`.env.example` 例外，它是文档）。
FORBIDDEN_PREFIXES = (
    "api/data/",
    "api/workspace/runs/",
    "api/workspace/asks/",
    "api/workspace/.tmp/",
    ".run/",
    ".next/",
    "node_modules/",
    "web/node_modules/",
    "web/.next/",
    ".agentmesh/",
    ".deploy-backups/",
    ".backups/",
    ".aragon-home/",
    "web-dist/",
)
#: 允许留在版本库里的两个「看起来像禁区」的占位文件。
ALLOWED_TRACKED = {"api/workspace/runs/.gitkeep"}

SECRET_PATTERNS = (
    r"sk-[A-Za-z0-9]{20,}",
    r"ghp_[A-Za-z0-9]{20,}",
    r"-----BEGIN [A-Z ]*PRIVATE KEY",
    r"AKIA[0-9A-Z]{16}",
)

#: 本轮 spec 点名的交付物（提交里缺任何一条，就是「改动没入库」）。
ROUND_DELIVERABLES = (
    # ① 研报质量与预测
    "api/app/services/depth_runtime.py",
    "api/app/services/quant/forecast.py",
    "api/app/agent/cross_validation.py",
    # ② 阅读交互
    "web/lib/readingPrefs.ts",
    "web/lib/reportFind.ts",
    "web/lib/copy.reader.ts",
    "web/components/report/ReadingControls.tsx",
    "web/components/report/SelectionAsk.tsx",
    # ③ 批注书签
    "api/app/db/migrations/versions/0019_report_annotations.py",
    "api/app/models/annotation.py",
    "api/app/services/annotation_service.py",
    "api/app/routers/annotations.py",
    "web/components/report/annotations/AnnotationDock.tsx",
    "api/tests/test_annotations.py",
    # ④ 运维加固
    "deploy/ops/backup.sh",
    "deploy/ops/status.sh",
    "deploy/ops/smoke.sh",
    "deploy/ops/install.sh",
    "deploy/deploy.ps1",
    # ⑤ 拆包与门禁范围
    "web/components/chart/chartControllerModel.ts",
    "scripts/check-code-budget.mjs",
    "api/tests/test_quality_v2_boundaries.py",
    # ⑥ 测试资产
    "tests/ops/conftest.py",
    "tests/ops/helpers.py",
    "tests/ops/test_ops_hygiene.py",
    "tests/ops/test_ops_boundaries.py",
    "tests/release/test_release_gates.py",
)

#: 本轮提交的 message 必须涵盖的四块交付 + 门禁数字。
MESSAGE_TOKENS = ("研报", "阅读", "批注", "运维", "246.2", "250", "0019", "CI")


def _git(*args: str) -> str:
    """在仓库根目录跑一条只读 git 命令，返回 UTF-8 文本（失败即抛错，不静默）。"""
    proc = subprocess.run(
        ["git", *args],
        cwd=str(REPO),
        capture_output=True,
        timeout=60,
    )
    assert proc.returncode == 0, (
        f"git {' '.join(args)} 失败 rc={proc.returncode}: "
        f"{proc.stderr.decode('utf-8', errors='replace')[:400]}"
    )
    return proc.stdout.decode("utf-8", errors="replace")


def _round_commit() -> str:
    """在最近 10 条历史里定位本轮提交（不写死 SHA，HEAD 前进也不会误判）。"""
    log = _git("log", "-n", "10", "--format=%H%x00%B%x01")
    for record in log.split("\x01"):
        sha, _, body = record.strip("\n").partition("\x00")
        if sha and all(token in body for token in MESSAGE_TOKENS):
            return sha.strip()
    raise AssertionError(
        "最近 10 条提交里找不到概括四块交付 + 门禁数字（246.2/250、CI、0019）的提交"
    )


# ── ① .gitignore 覆盖运行态/敏感路径 ─────────────────────────────────────────


def test_gitignore_covers_runtime_and_secret_paths() -> None:
    """被忽略的运行态与密钥路径必须写在 .gitignore 里（否则下一次 add -A 就带上车）。"""
    patterns = {
        line.strip()
        for line in (REPO / ".gitignore").read_text(encoding="utf-8").splitlines()
    }
    for required in (
        "node_modules/",
        ".next/",
        ".env",
        ".env.local",
        "api/data/*.db",
        "api/workspace/runs/*",
        "api/workspace/asks/*",
        "api/workspace/.tmp/",
        "/.run/",
        ".agentmesh/",
        ".deploy-backups/",
        ".backups/",
        ".aragon-home/",
    ):
        assert required in patterns, f".gitignore 丢了 {required!r}"
    # .env.example 是文档，必须显式反忽略，否则它会被 .env 规则吞掉。
    assert "!.env.example" in patterns


def test_no_runtime_or_secret_file_is_tracked() -> None:
    """`git ls-files` 里不能有任何运行态/敏感文件；.env* 只允许 .env.example。"""
    tracked = _git("ls-files").splitlines()
    assert tracked, "git ls-files 返回空 —— 不在仓库里跑 pytest？"
    offenders = [
        path
        for path in tracked
        if path not in ALLOWED_TRACKED
        and (path.startswith(FORBIDDEN_PREFIXES) or path.endswith(".db"))
    ]
    assert offenders == [], f"运行态/数据库文件被跟踪：{offenders}"

    env_like = [p for p in tracked if Path(p).name.startswith(".env")]
    assert env_like == [".env.example"], f"版本库里出现了不该有的 .env 文件：{env_like}"


# ── ② 本轮交付物真的在 HEAD 的树里 ───────────────────────────────────────────


def test_round_deliverables_are_committed_to_head() -> None:
    """六块交付点名的文件必须都在 HEAD 的树里（提交漏文件 = 交付没入库）。"""
    in_head = set(_git("ls-tree", "-r", "--name-only", "HEAD").splitlines())
    missing = [path for path in ROUND_DELIVERABLES if path not in in_head]
    assert missing == [], f"本轮交付物没进 HEAD：{missing}"


def test_head_tree_has_no_binary_runtime_artifacts() -> None:
    """提交里不该混进 .db / zip / tar 之类二进制产物（本轮全是文本改动）。"""
    numstat = _git("show", "--numstat", "--format=", "HEAD").splitlines()
    binary = [
        row.split("\t")[-1]
        for row in numstat
        if row.strip() and row.split("\t")[0] == "-"
    ]
    assert binary == [], f"HEAD 提交里混进了二进制产物：{binary}"


# ── ③ 提交 message 与安全扫描 ────────────────────────────────────────────────


def test_round_commit_message_summarises_deliverables_and_gates() -> None:
    """提交 message 必须能当交付摘要读：四块交付 + 门禁数字 + 已知的 health 快照说明。"""
    sha = _round_commit()
    body = _git("log", "-n", "1", "--format=%B", sha)
    for token in MESSAGE_TOKENS:
        assert token in body, f"{sha[:7]} 的 message 缺少 {token!r}"
    assert "9cae55c" in body, "message 应说明 /api/v1/health 的 commit 仍是旧快照"
    assert len(body.strip()) > 200, "message 过短，读不出本轮交付摘要"


def test_head_diff_adds_no_secret_like_literals() -> None:
    """新增行里不能出现密钥类字面量（私钥/PAT/云凭据）。"""
    diff = _git("show", "--format=", "HEAD")
    added = "\n".join(
        line for line in diff.splitlines() if line.startswith("+") and not line.startswith("+++")
    )
    hits = [pat for pat in SECRET_PATTERNS if re.search(pat, added)]
    assert hits == [], f"HEAD 的新增内容命中密钥模式 {hits}"


# ── ④ 推送状态与工作区干净 ───────────────────────────────────────────────────


def test_local_master_has_nothing_unpushed() -> None:
    """验收：本地 HEAD 与 origin/master 一致 —— 用本地远端跟踪引用即可判定，无需联网。"""
    unpushed = _git("rev-list", "--count", "origin/master..master").strip()
    assert unpushed == "0", f"master 还有 {unpushed} 个提交没推到 origin"

    local = _git("rev-parse", "master").strip()
    remote = _git("rev-parse", "origin/master").strip()
    assert local == remote, f"本地 master {local[:7]} != origin/master {remote[:7]}"


def test_round_commit_is_a_plain_fast_forward_child() -> None:
    """本轮提交是单亲提交（未 merge / 未产生 rebase 痕迹）：push 是快进，不是强推改写。"""
    sha = _round_commit()
    parents = _git("rev-list", "--parents", "-n", "1", sha).split()
    assert len(parents) == 2, f"{sha[:7]} 不是单亲提交（parents={parents[1:]}）"
    assert parents[1] == "9cae55c271266a056d66f4fe0eb918b2e5dc9aff", (
        f"{sha[:7]} 的父提交不是本轮起点 9cae55c，历史上被改写过或跳过了提交"
    )


def test_worktree_has_no_uncommitted_changes_besides_this_test_file() -> None:
    """验收：`git status --short` 干净。

    本文件是审查期新增的护栏、尚未入库，因此把自己排除在判据之外（否则这条断言
    永远无法在「先提交、后补护栏」的顺序下成立）；任何别的未追踪/已修改文件都会红。
    """
    own = ("tests/commitpush/", "tests/commitpush/test_git_hygiene.py")
    porcelain = [
        line
        for line in _git("status", "--porcelain").splitlines()
        if line.strip() and not line.endswith(own)
    ]
    assert porcelain == [], "工作区存在未提交改动：\n" + "\n".join(porcelain)
