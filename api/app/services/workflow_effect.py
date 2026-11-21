"""Effect board aggregation + the assistant's evidence (spec `report-workflow-graph` §10.3.4 / §10.3.6.1).

Everything here is a **pure read** over `runs`, `reports` and `workflow_trials`:

* `extend_usage` — per-version cost / duration / grounding / step-heat on top of the iteration-1
  `usage` keys (which are never changed). **Production runs only** (`Run.is_production`); trials get
  their own `trials` block so the two are never confused (AC-W46).
* `evidence_payload` — the numbers the AI assistant may see (D6 / C-19). It carries ids, counts, error
  *codes* and the titles of the admin's own draft nodes — **never** a progress-marker `note`, a report
  body or an error message, because those originate in a session that read external material and would
  make a second-order prompt-injection chain (web → research agent → assistant → draft prompts that every
  user's generation then reads).

Percentiles are the nearest-rank kind (`ceil(p·n)`-th smallest): SQLite has no `percentile_cont`, a
template/window has at most a few hundred rows, and an integer-valued answer is easier to explain
than an interpolation. Corrupt `workflow_trace_json` rows are counted (`corruptTraces`), never a 500.
"""

from __future__ import annotations

import json
import math
from collections import defaultdict
from collections.abc import Iterable, Sequence
from datetime import timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db.base import iso, parse_iso, utcnow
from ..logging import get_logger
from ..models import Report, Run, WorkflowTrial, WorkflowVersion
from ..schemas.workflow import WorkflowDoc, doc_from_json
from . import workflow_contract as C

logger = get_logger("workflow_effect")

_CONTRACT = C.load_contract()
LOW_SAMPLE_BELOW: int = int(_CONTRACT.get("effect", {}).get("lowSampleBelow", 5))
USAGE_ROW_LIMIT: int = int(_CONTRACT.get("effect", {}).get("usageRowLimit", 2000))
EVIDENCE_MAX_BYTES: int = int(_CONTRACT.get("review", {}).get("evidenceMaxBytes", 6144))
EVIDENCE_MAX_STEPS: int = int(_CONTRACT.get("review", {}).get("evidenceMaxSteps", 30))
EVIDENCE_WINDOW_DAYS = 30
EVIDENCE_VERSIONS = 3
EVIDENCE_FAILURE_CODES = 3

_FAILED = ("failed", "timeout", "budget_exceeded")
_ADHERENCE = ("full", "partial", "none")
#: Strings the evidence may carry besides a draft title: ids and enum-like codes.
SAFE_LEAF = r"^[A-Za-z0-9_.\-:]+$"


# ── small numeric helpers ────────────────────────────────────────────────────


def _mean(values: Sequence[float]) -> float | None:
    return sum(values) / len(values) if values else None


def _percentile(values: Sequence[float], p: float) -> float | None:
    """Nearest-rank percentile (`p` in 0..1)."""
    if not values:
        return None
    ordered = sorted(values)
    return ordered[max(0, math.ceil(p * len(ordered)) - 1)]


def _round(value: float | None, digits: int) -> float | None:
    return None if value is None else round(value, digits)


def _duration_sec(run: Any) -> float | None:
    started, finished = parse_iso(run.started_at), parse_iso(run.finished_at)
    if started is None or finished is None:
        return None
    return max(0.0, (finished - started).total_seconds())


# ── trace parsing ────────────────────────────────────────────────────────────


def parse_trace(text: str | None) -> list[dict[str, Any]] | None:
    """The `steps` of one trace, or `None` for NULL / corrupt / wrongly shaped JSON."""
    if not text:
        return None
    try:
        data = json.loads(text)
        steps = data["steps"]
    except (ValueError, TypeError, KeyError):
        return None
    if not isinstance(steps, list):
        return None
    return [s for s in steps if isinstance(s, dict) and isinstance(s.get("nodeId"), str)]


class _StepTally:
    __slots__ = ("done", "key", "observed", "skipped", "unseen")

    def __init__(self, key: str) -> None:
        self.key, self.observed, self.done, self.skipped, self.unseen = key, 0, 0, 0, 0

    def add(self, state: object) -> None:
        self.observed += 1
        if state == "done":
            self.done += 1
        elif state == "skip":
            self.skipped += 1
        elif state == "unseen":
            self.unseen += 1


def _tally_traces(rows: Iterable[Any]) -> tuple[dict[str, _StepTally], int, int]:
    """`({nodeId: tally}, traced_runs, corrupt)` over the rows' `workflow_trace_json`."""
    tallies: dict[str, _StepTally] = {}
    traced = corrupt = 0
    for row in rows:
        text = row.workflow_trace_json
        if not text:
            continue
        steps = parse_trace(text)
        if steps is None:
            corrupt += 1
            continue
        traced += 1
        for step in steps:
            tally = tallies.setdefault(step["nodeId"], _StepTally(str(step.get("key") or "")))
            tally.add(step.get("state"))
    return tallies, traced, corrupt


def _version_titles(version: WorkflowVersion) -> dict[str, str]:
    try:
        doc = doc_from_json(version.doc_json)
    except ValueError:
        return {}
    return {node.id: node.title for node in doc.nodes if node.kind in ("step", "gate")}


# ── per-version aggregation ──────────────────────────────────────────────────


def _production_rows(db: Session, version_ids: list[str], cutoff: str) -> list[Any]:
    stmt = (
        select(
            Run.id,
            Run.workflow_version_id,
            Run.status,
            Run.started_at,
            Run.finished_at,
            Run.tokens_in,
            Run.tokens_out,
            Run.cost_usd,
            Run.cost_known,
            Run.workflow_trace_json,
            Report.grounded_ratio,
        )
        .outerjoin(Report, Report.run_id == Run.id)
        .where(Run.is_production, Run.workflow_version_id.in_(version_ids), Run.started_at >= cutoff)
        .order_by(Run.started_at.desc())
        .limit(USAGE_ROW_LIMIT)
    )
    return list(db.execute(stmt).all())


def _version_block(version: WorkflowVersion, rows: list[Any]) -> dict[str, Any]:
    done = [r for r in rows if r.status == "succeeded"]
    failed = [r for r in rows if r.status in _FAILED]
    tokens = [
        float((r.tokens_in or 0) + (r.tokens_out or 0))
        for r in done
        if r.tokens_in is not None or r.tokens_out is not None
    ]
    known = [float(r.cost_usd) for r in done if r.cost_known and r.cost_usd is not None]
    seconds = [s for s in (_duration_sec(r) for r in done) if s is not None]
    grounded = [float(r.grounded_ratio) for r in done if r.grounded_ratio is not None]
    tallies, traced, corrupt = _tally_traces(rows)
    titles = _version_titles(version)
    steps = [
        {
            "nodeId": node_id,
            "key": tally.key,
            "title": titles.get(node_id, ""),
            "observed": tally.observed,
            "done": tally.done,
            "skipped": tally.skipped,
            "unseen": tally.unseen,
        }
        for node_id, tally in tallies.items()
    ]
    steps.sort(key=lambda s: (len(s["key"]), s["key"]))
    return {
        "failRate": _round(len(failed) / len(rows), 3) if rows else 0.0,
        "tokens": {"mean": _round(_mean(tokens), 0), "p50": _round(_percentile(tokens, 0.5), 0), "n": len(tokens)},
        "costUsd": {"mean": _round(_mean(known), 6), "knownRuns": len(known), "n": len(done)},
        "durationSec": {
            "p50": _round(_percentile(seconds, 0.5), 0),
            "p90": _round(_percentile(seconds, 0.9), 0),
            "n": len(seconds),
        },
        "groundedRatio": {"mean": _round(_mean(grounded), 3), "n": len(grounded)},
        "sample": "low" if len(done) < LOW_SAMPLE_BELOW else "ok",
        "tracedRuns": traced,
        "corruptTraces": corrupt,
        "stepStats": steps,
    }


def _trials_block(db: Session, template_id: str, cutoff: str) -> dict[str, Any]:
    """Trials are listed apart from production metrics (never mixed in)."""
    rows = db.execute(
        select(WorkflowTrial.tokens_in, WorkflowTrial.tokens_out, WorkflowTrial.grounded_ratio, Run.status)
        .join(Run, Run.id == WorkflowTrial.run_id, isouter=True)
        .where(WorkflowTrial.template_id == template_id, WorkflowTrial.created_at >= cutoff)
        .limit(USAGE_ROW_LIMIT)
    ).all()
    succeeded = [r for r in rows if r.status == "succeeded"]
    tokens = [float((r.tokens_in or 0) + (r.tokens_out or 0)) for r in succeeded if r.tokens_in is not None]
    grounded = [float(r.grounded_ratio) for r in succeeded if r.grounded_ratio is not None]
    return {
        "count": len(rows),
        "succeeded": len(succeeded),
        "tokensMean": _round(_mean(tokens), 0),
        "groundedMean": _round(_mean(grounded), 3),
    }


def extend_usage(db: Session, template_id: str, days: int, legacy: dict[str, Any]) -> dict[str, Any]:
    """Add the iteration-2 keys to the iteration-1 `{byVersion: […]}` payload (old keys untouched)."""
    cutoff = iso(utcnow() - timedelta(days=days))
    versions = {
        v.version: v
        for v in db.execute(select(WorkflowVersion).where(WorkflowVersion.template_id == template_id)).scalars()
    }
    by_id = {v.id: v for v in versions.values()}
    rows_by_version: dict[str, list[Any]] = defaultdict(list)
    for row in _production_rows(db, list(by_id), cutoff) if by_id else []:
        rows_by_version[row.workflow_version_id].append(row)
    corrupt_total = 0
    for block in legacy["byVersion"]:
        version = versions.get(block["version"])
        extra = _version_block(version, rows_by_version.get(version.id, [])) if version else {}
        corrupt_total += int(extra.get("corruptTraces", 0))
        block.update(extra)
    return {**legacy, "trials": _trials_block(db, template_id, cutoff), "corruptTraces": corrupt_total}


# ── evidence for the assistant (D6) ──────────────────────────────────────────


def _draft_titles(doc: WorkflowDoc) -> dict[str, str]:
    return {node.id: node.title for node in doc.nodes if node.kind in ("step", "gate")}


def _trial_run_rows(db: Session, template_id: str, cutoff: str) -> list[Any]:
    return list(
        db.execute(
            select(Run.workflow_trace_json)
            .join(WorkflowTrial, WorkflowTrial.run_id == Run.id)
            .where(
                WorkflowTrial.template_id == template_id,
                WorkflowTrial.created_at >= cutoff,
                Run.workflow_trace_json.is_not(None),
            )
            .limit(USAGE_ROW_LIMIT)
        ).all()
    )


def _evidence_versions(
    db: Session, versions: list[WorkflowVersion], cutoff: str
) -> tuple[list[dict[str, Any]], list[Any]]:
    out: list[dict[str, Any]] = []
    all_rows: list[Any] = []
    for version in versions[:EVIDENCE_VERSIONS]:
        rows = _production_rows(db, [version.id], cutoff)
        all_rows.extend(rows)
        if not rows:
            continue
        block = _version_block(version, rows)
        adherence = {name: 0 for name in _ADHERENCE}
        for name, count in _adherence_counts(db, version.id, cutoff).items():
            adherence[name] = count
        out.append(
            {
                "version": version.version,
                "runs": len(rows),
                "failRate": block["failRate"],
                "groundedMean": block["groundedRatio"]["mean"],
                "tokensMean": block["tokens"]["mean"],
                "adherence": adherence,
            }
        )
    return out, all_rows


def _adherence_counts(db: Session, version_id: str, cutoff: str) -> dict[str, int]:
    rows = db.execute(
        select(Run.workflow_adherence).where(
            Run.is_production, Run.workflow_version_id == version_id, Run.started_at >= cutoff
        )
    ).all()
    counts: dict[str, int] = defaultdict(int)
    for (value,) in rows:
        if value in _ADHERENCE:
            counts[value] += 1
    return dict(counts)


def _failure_codes(db: Session, version_ids: list[str], cutoff: str) -> list[dict[str, Any]]:
    """Error **codes** only (a closed enum) — never `error_message`."""
    rows = db.execute(
        select(Run.error_code).where(
            Run.is_production,
            Run.workflow_version_id.in_(version_ids),
            Run.started_at >= cutoff,
            Run.error_code.is_not(None),
        )
    ).all()
    counts: dict[str, int] = defaultdict(int)
    for (code,) in rows:
        counts[str(code)] += 1
    ranked = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))[:EVIDENCE_FAILURE_CODES]
    return [{"code": code, "count": count} for code, count in ranked]


def _evidence_steps(tallies: dict[str, _StepTally], titles: dict[str, str]) -> list[dict[str, Any]]:
    steps = [
        {
            "nodeId": node_id,
            "title": titles[node_id],
            "observed": t.observed,
            "done": t.done,
            "skipped": t.skipped,
            "unseen": t.unseen,
        }
        for node_id, t in tallies.items()
        if node_id in titles
    ]
    steps.sort(key=lambda s: (-(s["skipped"] / s["observed"] if s["observed"] else 0), s["nodeId"]))
    return steps[:EVIDENCE_MAX_STEPS]


def evidence_payload(
    db: Session, template_id: str, doc: WorkflowDoc, based_on_version: int | None
) -> dict[str, Any] | None:
    """`evidence.json` for the assistant, or `None` when there is no run data at all (then no file is
    written and the system prompt tells the model not to invent any)."""
    cutoff = iso(utcnow() - timedelta(days=EVIDENCE_WINDOW_DAYS))
    versions = list(
        db.execute(
            select(WorkflowVersion)
            .where(WorkflowVersion.template_id == template_id)
            .order_by(WorkflowVersion.version.desc())
        ).scalars()
    )
    version_blocks, prod_rows = _evidence_versions(db, versions, cutoff)
    trial_rows = _trial_run_rows(db, template_id, cutoff)
    traced_prod = [r for r in prod_rows if r.workflow_trace_json]
    if not version_blocks and not trial_rows:
        return None
    basis_rows = traced_prod or trial_rows
    tallies, _traced, _corrupt = _tally_traces(basis_rows)
    payload: dict[str, Any] = {
        "window": f"{EVIDENCE_WINDOW_DAYS}d",
        "currentDraftBasedOnVersion": based_on_version,
        "basis": "production" if traced_prod else "trial",
        "versions": version_blocks,
        "steps": _evidence_steps(tallies, _draft_titles(doc)),
        "failureCodes": _failure_codes(db, [v.id for v in versions], cutoff),
        "sampleWarning": all(b["runs"] < LOW_SAMPLE_BELOW for b in version_blocks) if version_blocks else True,
    }
    return _fit(payload)


def _fit(payload: dict[str, Any]) -> dict[str, Any]:
    """Hold the file under `EVIDENCE_MAX_BYTES` by dropping the least-skipped steps first."""
    while len(json.dumps(payload, ensure_ascii=False).encode("utf-8")) > EVIDENCE_MAX_BYTES and payload["steps"]:
        payload["steps"] = payload["steps"][:-1]
    return payload
