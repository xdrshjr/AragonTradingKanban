"""某份报告为什么不允许 `deep` 追问 —— 只读证据采集脚本。

用法（在 API 主机上执行）::

    cd /opt/aragon-trading/api
    sudo -u aragon env HOME=/home/aragon \
      PATH=/opt/node22/bin:/usr/local/bin:/usr/bin:/bin \
      .venv/bin/python /tmp/probe_report_state.py b1328264222647368cd9959be772360c

它打印 `reports` 行里所有与「能不能深度追问」相关的字段：
`status`（`ready|degraded|provisional|superseded`）、`quality.source`
（`aragon|mock`）、`quality.grounding`、`price_as_of` 以及对应的 `runs` 行。
`api/app/routers/asks.py:38` 的 `DEEP_BLOCKED_STATUSES = ("provisional",
"degraded")` 与 `:89-90` 的 `ReportNotReady` 就是拒绝的现场。
"""

from __future__ import annotations

import json
import sys

from sqlalchemy import select

from app.db.session import SessionLocal
from app.models import Report, Run

KEEP = (
    "id",
    "instrument_id",
    "version",
    "status",
    "model",
    "provider",
    "generated_at",
    "as_of",
    "is_latest",
    "archived",
    "run_id",
    "grounded_ratio",
)


def main(report_id: str) -> None:
    with SessionLocal() as session:
        report = session.get(Report, report_id)
        if report is None:
            print(f"report {report_id}: NOT FOUND")
            return
        row = {key: getattr(report, key, None) for key in KEEP}
        print("reports row:")
        print(json.dumps(row, ensure_ascii=False, indent=2, default=str))

        quality = report.quality
        if quality:
            # 降级理由就写在这里：`validators` / `repairs` / `salvage` / `source`。
            print("\nquality (报的降级理由就写在这里):")
            print(json.dumps(quality, ensure_ascii=False, indent=2, default=str)[:3000])

        runs = session.execute(
            select(Run).where(Run.report_id == report_id).order_by(Run.started_at.desc())
        ).scalars().all()
        print(f"\nruns pointing at this report: {len(runs)}")
        for run in runs:
            print(
                f"  run={run.id} status={run.status} stage={run.stage} "
                f"model={run.agent_model} error={run.error_code!r} "
                f"msg={str(run.error_message)[:120]!r}"
            )

        print("\ndecision inputs for DEEP_BLOCKED_STATUSES:")
        print(f"  report.status = {report.status!r}")
        print(f"  deep blocked = {report.status in ('provisional', 'degraded')}")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "b1328264222647368cd9959be772360c")
