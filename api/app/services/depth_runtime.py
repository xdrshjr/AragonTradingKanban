"""snapshot 阶段的资讯与量化接线（research-report-depth §2.1 / §5.9 / §9.1）。

业务全部在 `services/news` 与 `services/quant`；这里只做三件事：并发抓资讯、
线程里算量化、把产物拆成「内存全量」与「落盘文件」。`QUANT_ENABLED=0` 是八章总闸
（评审 RV-3）：关闭时不抓资讯、不算量化、不写任何新键，快照与未启用前逐字节相同。
"""

from __future__ import annotations

import asyncio
import json
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import get_settings
from ..logging import get_logger
from ..models import Instrument, Report
from .market_data.base import BarRow, SourceRef

logger = get_logger("depth")

#: 落盘的 `snapshot.json` 不含的键（体量大，分文件写；§9.1）。
DEPTH_KEYS = ("news", "quant")
QUANT_SOURCE_ID = "S4"
PRIOR_VERSIONS = 3
_NEWS_GRACE_SEC = 3.0


@dataclass(slots=True)
class DepthArtifacts:
    """`snapshot` 阶段的产物：四个工作区文件与要写进 `run.log` 的行。"""

    news_md: str = ""
    news_json: str = ""
    quant_md: str = ""
    quant_json: str = ""
    logs: list[tuple[str, str]] = field(default_factory=list)


def depth_enabled() -> bool:
    return bool(getattr(get_settings(), "quant_enabled", True))


def start_news(instrument: Instrument, as_of: datetime, force: bool) -> asyncio.Task[Any] | None:
    """与行情 / 财务并发的资讯抓取任务；总闸关闭时返回 `None`（不发任何外部请求）。"""
    if not depth_enabled():
        return None
    from .news import build_news_pack

    return asyncio.create_task(
        build_news_pack(instrument.symbol, market=instrument.market, as_of=as_of, force=force),
    )


async def _await_news(task: asyncio.Task[Any]) -> Any:
    from .news import NewsPack

    settings = get_settings()
    budget = float(getattr(settings, "news_timeout_sec", 8)) + _NEWS_GRACE_SEC
    try:
        return await asyncio.wait_for(task, timeout=budget)
    except TimeoutError:
        return NewsPack.unavailable("timeout")
    except Exception as exc:  # noqa: BLE001 - 资讯失败永远不使 run 失败（§5.9）
        logger.warning("news pack failed: %s", exc)
        return NewsPack.unavailable("error")


def load_prior_ledgers(session: Session, instrument_id: str) -> list[dict[str, Any]]:
    """最近 3 个非临时版本冻结的预测承诺（§8.7）；读取失败当作无复盘。"""
    try:
        rows = session.execute(
            select(Report.id, Report.version, Report.quality_json)
            .where(
                Report.instrument_id == instrument_id,
                Report.deleted_at.is_(None),
                Report.status.in_(("ready", "degraded")),
            )
            .order_by(Report.version.desc())
            .limit(PRIOR_VERSIONS)
        ).all()
    except Exception as exc:  # noqa: BLE001
        logger.warning("prior ledger read failed instrument=%s: %s", instrument_id, exc)
        return []
    return [entry for entry in (_ledger_entry(row) for row in rows) if entry]


def _ledger_entry(row: Any) -> dict[str, Any] | None:
    try:
        quant = (json.loads(row.quality_json or "{}")).get("quant") or {}
    except (TypeError, ValueError):
        return None
    ledger = quant.get("ledger")
    ledger_rows = ledger.get("rows") if isinstance(ledger, dict) else ledger
    if not isinstance(ledger_rows, list) or not ledger_rows:
        return None
    return {"version": row.version, "reportId": row.id, "rows": ledger_rows}


def _quant_source(as_of: date) -> SourceRef:
    return SourceRef(
        QUANT_SOURCE_ID,
        "技术指标 / 回测 / 概率预测（方法 quant/v1，基于 S2 日线）",
        "Aragon 本地计算",
        as_of,
    )


def _news_sources(news: dict[str, Any]) -> list[SourceRef]:
    refs: list[SourceRef] = []
    for item in news.get("items") or []:
        try:
            published = date.fromisoformat(str(item.get("date")))
        except ValueError:
            published = None
        refs.append(SourceRef(
            str(item["id"]), str(item.get("title") or "")[:120],
            str(item.get("publisher") or "")[:40], published, item.get("url"),
        ))
    return refs


def _news_log(pack: Any) -> tuple[str, str]:
    news = pack.snapshot
    if news.get("status") == "unavailable":
        return "warn", f"资讯获取失败：{news.get('reason') or 'unknown'}"
    stats = news.get("stats") or {}
    return "info", (
        f"资讯：抓取 {stats.get('fetched', 0)} 条，保留 {stats.get('kept', 0)}，"
        f"过滤疑似指令 {stats.get('flagged', 0)}（来源 {news.get('source')}）"
    )


async def attach_depth(
    session: Session,
    instrument: Instrument,
    snapshot: dict[str, Any],
    bars: list[BarRow],
    news_task: asyncio.Task[Any] | None,
) -> DepthArtifacts | None:
    """把 `news` / `quant` 挂进内存快照，并追加 S4 / 资讯来源；总闸关闭返回 `None`。"""
    if news_task is None:
        return None
    from . import quant

    artifacts = DepthArtifacts()
    pack = await _await_news(news_task)
    snapshot["news"] = pack.snapshot
    artifacts.news_md, artifacts.news_json = pack.markdown, json.dumps(pack.audit, ensure_ascii=False)
    artifacts.logs.append(_news_log(pack))
    started = datetime.now(UTC)
    pack_input = snapshot["news"] if pack.snapshot.get("status") != "unavailable" else None
    priors = load_prior_ledgers(session, instrument.id)
    paths = int(getattr(get_settings(), "quant_paths", 3000))
    await asyncio.to_thread(quant.attach_to_snapshot, snapshot, bars, pack_input, priors, paths=paths)
    block = snapshot["quant"]
    elapsed = (datetime.now(UTC) - started).total_seconds()
    if block.get("status") == "unavailable":
        artifacts.logs.append(("warn", f"量化计算失败：{block.get('reason') or 'unknown'}"))
    else:
        artifacts.quant_md, artifacts.quant_json = quant.render_quant_md(block), quant.quant_json(block)
        artifacts.logs.append(("info", f"量化：评分卡、回测与预测完成（{block.get('status')}），用时 {elapsed:.1f}s"))
    refs = [_quant_source(date.fromisoformat(snapshot["asOf"][:10])), *_news_sources(pack.snapshot)]
    snapshot["sources"] = [*snapshot["sources"], *(ref.as_payload() for ref in refs)]
    return artifacts


def disk_snapshot(snapshot: dict[str, Any]) -> dict[str, Any]:
    """`snapshot.json` 的落盘视图：剔除 news / quant 与 S4+ 来源，保持原键与 8 KB 读取预算。"""
    if not any(key in snapshot for key in DEPTH_KEYS):
        return snapshot
    kept = {key: value for key, value in snapshot.items() if key not in DEPTH_KEYS}
    kept["sources"] = [s for s in snapshot.get("sources") or [] if s.get("id") in ("S1", "S2", "S3")]
    return kept


def write_depth_files(workspace: Path, artifacts: DepthArtifacts | None) -> None:
    """写 `news.md/json` 与 `quant.md/json`；空内容（不可用）不写文件，Agent 也就读不到。"""
    if artifacts is None:
        return
    for name, text in (
        ("news.md", artifacts.news_md), ("news.json", artifacts.news_json),
        ("quant.md", artifacts.quant_md), ("quant.json", artifacts.quant_json),
    ):
        if text:
            (workspace / name).write_text(text, encoding="utf-8")
