"""试运行的出口与隔离（spec §10.3.2.4 / §10.3.2.6；AC-W43/W44/W46/W49；评审条件 1、3）。

引擎用桩（不 spawn、不联网），断言的是**编排**：三条出口（成功 / 失败 / 取消）run 都到终态、各恰好一个终止事件、
同标的名额释放；`reports` 与各标的 `is_latest` 不变；生产读者不含试运行；并保留"强制置空 `workflow_trial_id`
即红"的反向守卫（证明测试真的能检出污染，而不是空转）。
"""

from __future__ import annotations

import asyncio
import copy
import re
from datetime import UTC, datetime
from pathlib import Path

import pytest
from sqlalchemy import func, select

from app.agent.runner_base import AgentResult
from app.models import CostLedger, Report, Run, RunEvent, WorkflowTrial
from app.schemas.workflow_trial import StartTrialRequest
from app.security.permissions import expand_role
from app.security.principal import Principal
from app.services import cost_service, run_diagnostics, workflow_trial
from app.services import run_manager as run_manager_module
from app.services import snapshot as snapshot_service
from app.services.market_data.base import SourceRef
from app.services.workflow_service import get_row

ACTIVE = ("queued", "running", "cancelling")


class StubRunner:
    name = "stub"
    source = "mock"

    def __init__(self, doc: dict, error: str | None = None) -> None:
        self.doc, self.error = doc, error

    async def stream(self, request, on_event=None):  # noqa: ANN001, ANN201
        if False:  # pragma: no cover
            yield None

    async def run(self, request, on_event=None) -> AgentResult:  # noqa: ANN001
        if self.error:
            return AgentResult(doc=None, error_code=self.error, error_message="stub", source="mock", text="")
        return AgentResult(doc=copy.deepcopy(self.doc), source="mock", exit_code=0, text="")

    async def cancel(self) -> None:
        return None


ADMIN = Principal(
    kind="user",
    user_id="u_trial_admin",
    username="trial_admin",
    role="admin",
    permissions=frozenset(expand_role("admin")),
)


class World:
    def __init__(self, session, instrument, sample, state, tmp) -> None:  # noqa: ANN001
        self.session, self.instrument, self.sample, self.state, self.tmp = session, instrument, sample, state, tmp
        self.manager = run_manager_module.RunManager()

    def start(self, source="builtin") -> Run:  # noqa: ANN001
        template = get_row(self.session, "wf_builtin_standard")
        request = StartTrialRequest(source=source, symbol=self.instrument.symbol)
        _row, run = workflow_trial.start_trial(self.session, ADMIN, template.id, request, self.instrument, self.manager)
        return run

    def drive(self, run: Run, *, error: str | None = None) -> Run:
        self.state["runner"] = StubRunner(self.sample, error)
        asyncio.run(self.manager._pipeline(self.session, run, self.instrument, force=False))  # noqa: SLF001
        self.session.expire_all()
        return self.session.get(Run, run.id)

    def count(self, model) -> int:  # noqa: ANN001
        return int(self.session.execute(select(func.count()).select_from(model)).scalar_one())

    def terminal_events(self, run_id: str) -> list[str]:
        rows = self.session.execute(select(RunEvent.type).where(RunEvent.run_id == run_id)).scalars().all()
        return [t for t in rows if t in ("run.done", "run.error")]

    def active_runs(self) -> int:
        return int(
            self.session.execute(select(func.count()).select_from(Run).where(Run.status.in_(ACTIVE))).scalar_one()
        )


@pytest.fixture()
def world(session, instrument, sample_report, snapshot_payload, monkeypatch, tmp_path) -> World:  # noqa: ANN001
    bundle = snapshot_service.SnapshotBundle(
        snapshot=snapshot_payload,
        bars=[],
        fundamentals=[],
        sources=[SourceRef("S1", "行情快照", "synthetic", datetime(2026, 2, 10, tzinfo=UTC).date())],
        warnings=[],
    )

    async def fake_build_snapshot(*_a, **_k):  # noqa: ANN002, ANN003
        return bundle

    monkeypatch.setattr(snapshot_service, "build_snapshot", fake_build_snapshot)
    state: dict = {"runner": None}
    monkeypatch.setattr(run_manager_module, "build_runner", lambda *_a, **_k: state["runner"])
    from app.services import workflow_service

    workflow_service.ensure_builtin(session)
    session.commit()
    return World(session, instrument, sample_report, state, tmp_path)


def test_success_closes_the_run_emits_one_done_and_frees_the_slot(world) -> None:  # noqa: ANN001
    reports = world.count(Report)
    run = world.start()
    assert world.active_runs() == 1
    run = world.drive(run)
    assert run.status == "succeeded" and run.finished_at and run.report_id is None
    assert world.terminal_events(run.id) == ["run.done"]
    assert world.active_runs() == 0, "ux_runs_active 必须已释放（RW2-1）"
    assert world.count(Report) == reports
    trial = world.session.execute(select(WorkflowTrial).where(WorkflowTrial.run_id == run.id)).scalar_one()
    assert trial.status == "succeeded" and trial.result_doc_json and trial.finished_at


def test_failure_has_no_provisional_report_but_still_ends_the_run(world) -> None:  # noqa: ANN001
    reports = world.count(Report)
    run = world.drive(world.start(), error="result_missing")
    assert run.status == "failed" and run.error_code == "result_missing"
    assert world.terminal_events(run.id) == ["run.error"]
    assert world.active_runs() == 0
    assert world.count(Report) == reports, "失败不得产生 provisional 报告（C-20）"
    trial = world.session.execute(select(WorkflowTrial).where(WorkflowTrial.run_id == run.id)).scalar_one()
    assert trial.status == "failed" and trial.error_code == "result_missing"


def test_cancel_goes_through_finalize_failure_and_closes_everything(world) -> None:  # noqa: ANN001
    reports = world.count(Report)
    run = world.start()
    world.manager._finalize_failure(world.session, run, "cancelled", "用户取消了本次生成", {"instrument": {}})  # noqa: SLF001
    world.session.expire_all()
    run = world.session.get(Run, run.id)
    assert run.status == "cancelled" and world.terminal_events(run.id) == ["run.error"]
    assert world.active_runs() == 0 and world.count(Report) == reports
    trial = world.session.execute(select(WorkflowTrial).where(WorkflowTrial.run_id == run.id)).scalar_one()
    assert trial.status == "cancelled"


def test_cost_is_booked_on_success_exactly_once(world) -> None:  # noqa: ANN001
    run = world.drive(world.start())
    rows = world.session.execute(select(CostLedger).where(CostLedger.ref_id == run.id)).scalars().all()
    assert [r.kind for r in rows] == ["workflow_trial"]
    assert rows[0].user_id == ADMIN.user_id and rows[0].report_id is None


def test_negative_control_the_fork_is_what_protects_reports(world) -> None:  # noqa: ANN001
    """把 `workflow_trial_id` 强制置空后，同一条管线**会**新增 reports —— 证明上面的断言不是空转。"""
    run = world.start()
    run.workflow_trial_id = None
    world.session.commit()
    before = world.count(Report)
    world.drive(run)
    assert world.count(Report) == before + 1


def test_production_readers_do_not_see_trials(world) -> None:  # noqa: ANN001
    """§10.3.2.6 B 表：造一个成功 + 一个失败的试运行后，生产口径的数字不变。"""
    from app.services import admin_overview

    now = datetime.now(UTC)
    windows = [
        (
            "today",
            (now.replace(hour=0, minute=0, second=0, microsecond=0)).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "9999-01-01T00:00:00Z",
        )
    ]
    before_runs = admin_overview.runs_block(world.session, windows)
    before_estimate = cost_service.estimate(world.session, world.instrument.symbol, "run")
    before_repeat = run_diagnostics.fingerprint_repeat_count(world.session, world.instrument.id, "abc")
    world.drive(world.start())
    world.drive(world.start(), error="result_missing")
    assert admin_overview.runs_block(world.session, windows) == before_runs
    assert cost_service.estimate(world.session, world.instrument.symbol, "run") == before_estimate
    assert run_diagnostics.fingerprint_repeat_count(world.session, world.instrument.id, "abc") == before_repeat
    assert run_diagnostics.recent_failure(world.session) is None


#: 每个引用 `Run.<列>` 的模块都必须登记：要么已过滤 `Run.is_production`，要么写明为什么有意不过滤。
#: 新增读者而未登记即红 —— 防止后人新增读者时再次漏过滤（RW2-5）。
FILTERED = {
    "app/routers/admin.py",
    "app/routers/reports.py",
    # 迭代 3（workflow-entry-visibility §11.3.3.1）：报告 → run 的回查带 `Run.is_production`
    # ——试运行不产出报告，把它算进来只会得到"看似确定、实则错配"的逐步骤状态（R-V9）。
    "app/routers/reports_workflow.py",
    "app/services/admin_overview.py",
    "app/services/admin_user_service.py",
    "app/services/cost_service.py",
    "app/services/report_library.py",
    "app/services/run_diagnostics.py",
    "app/services/workflow_effect.py",
    "app/services/workflow_run_history.py",
    "app/services/workflow_views.py",
}
INTENTIONALLY_UNFILTERED = {
    "app/models/run.py": "定义 is_production 本身",
    "app/services/quota_service.py": "只按 quota_ledger.ref_id 对账；试运行从不预留额度",
    "app/services/report_service.py": "active_run_for / count_active_runs：试运行必须占用同标名额与全局并发（C-18）",
    "app/services/run_manager.py": "编排本身：恢复 / 清扫 / 取消必须处理试运行",
    "app/services/workflow_trial.py": "试运行自己的读写",
}


def test_every_run_reader_is_registered() -> None:
    root = Path(__file__).resolve().parents[1]
    found: set[str] = set()
    for path in (root / "app").rglob("*.py"):
        if "migrations" in path.parts:
            continue
        if re.search(r"\bRun\.[a-z_]+\b", path.read_text(encoding="utf-8")):
            found.add(path.relative_to(root).as_posix())
    registered = FILTERED | set(INTENTIONALLY_UNFILTERED)
    assert found == registered, f"未登记 / 过期的 Run 读者：{sorted(found ^ registered)}"
    for name in FILTERED:
        assert "Run.is_production" in (root / name).read_text(encoding="utf-8"), name


# ── 互斥（AC-W45）、回退（AC-W48）、轨迹与记录接口（AC-W52/W53） ──────────────────────────────


def test_a_user_start_during_a_trial_is_refused_without_leaking_the_run_id(world) -> None:  # noqa: ANN001
    from app.errors import WorkflowTrialInProgress

    trial_run = world.start()
    with pytest.raises(WorkflowTrialInProgress) as caught:
        world.manager.start(world.session, world.instrument)
    assert "activeRunId" not in caught.value.detail and caught.value.detail["retryable"] is True
    assert trial_run.id not in str(caught.value.detail)


def test_a_trial_during_a_user_run_is_refused_as_instrument_busy(world) -> None:  # noqa: ANN001
    from app.errors import WorkflowTrialInstrumentBusy

    world.manager.start(world.session, world.instrument)
    with pytest.raises(WorkflowTrialInstrumentBusy):
        world.start()
    assert world.count(WorkflowTrial) == 0, "被拒绝的试运行不得留下孤行（RW2-4）"


def test_a_corrupt_trial_document_falls_back_to_the_builtin_and_says_so(world) -> None:  # noqa: ANN001
    run = world.start()
    trial = world.session.execute(select(WorkflowTrial).where(WorkflowTrial.run_id == run.id)).scalar_one()
    trial.source_kind, trial.doc_json = "draft", "{not json"
    world.session.commit()
    run = world.drive(run)
    assert run.status == "succeeded"
    world.session.expire_all()
    stored = world.session.get(WorkflowTrial, trial.id)
    import json

    workflow = json.loads(stored.quality_json)["workflow"]
    assert workflow["source"] == "trial-fallback" and workflow["fallbackReason"] == "doc_corrupt"


def test_trace_is_written_for_production_and_trial_runs_and_replays_the_frozen_doc(world) -> None:  # noqa: ANN001
    import json

    from app.services import workflow_run_history

    production = world.manager.start(world.session, world.instrument)
    production = world.drive(production)
    assert production.workflow_trace_json and json.loads(production.workflow_trace_json)["v"] == 1
    trial_run = world.drive(world.start())
    trace = workflow_run_history.get_trace(world.session, trial_run.id)
    assert trace.trialId and trace.run.kind == "trial" and len(trace.doc.nodes) > 2
    assert {s["state"] for s in trace.trace["steps"]} <= {"done", "skip", "start", "unseen"}
    page = workflow_run_history.list_runs(world.session, "wf_builtin_standard", kind="all", limit=30, cursor=None)
    assert {item.kind for item in page.items} == {"trial", "production"}
    only_trials = workflow_run_history.list_runs(
        world.session, "wf_builtin_standard", kind="trial", limit=30, cursor=None
    )
    assert [item.kind for item in only_trials.items] == ["trial"]


def test_a_run_without_a_workflow_has_no_trace(world) -> None:  # noqa: ANN001
    from app.errors import WorkflowNotFound
    from app.services import settings_service, workflow_run_history

    settings_service.set_value(world.session, settings_service.KEY_WORKFLOW_ENABLED, "0")
    world.session.commit()
    run = world.drive(world.manager.start(world.session, world.instrument))
    assert run.workflow_trace_json is None and run.workflow_label is None
    with pytest.raises(WorkflowNotFound):
        workflow_run_history.get_trace(world.session, run.id)


def test_an_in_flight_trial_replays_with_a_null_trace(world) -> None:  # noqa: ANN001
    from app.services import workflow_run_history

    run = world.start()
    trace = workflow_run_history.get_trace(world.session, run.id)
    assert trace.trace is None and trace.trialId and len(trace.doc.nodes) > 2
