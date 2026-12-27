"""snapshot 阶段的资讯与量化接线（research-report-depth §2.1 / §5.9 / §9.1）。

业务全部在 `services/news` 与 `services/quant`；这里只做三件事：并发抓资讯、
线程里算量化、把产物拆成「内存全量」与「落盘文件」。`QUANT_ENABLED=0` 是八章总闸
（评审 RV-3）：关闭时不抓资讯、不算量化、不写任何新键，快照与未启用前逐字节相同。
"""

from __future__ import annotations

import asyncio
import json
import time
from collections.abc import Callable, Mapping
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FuturesTimeoutError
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
#: ★本轮：`professional` 与 `news` / `quant` 同属大体量派生数据，落盘会撑爆
#: 「`snapshot.json` ≤ 8 KB」的读取预算，且它是从 quant / 行情派生的，重放时可重建。
DEPTH_KEYS = ("news", "quant", "professional")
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


def professional_enabled() -> bool:
    """机构级四章（`level 2`）的闸门：`report_depth_level >= 2`。"""
    return int(getattr(get_settings(), "report_depth_level", 1)) >= 2


#: 三个机构级数据域（并发执行，互不阻塞）。
PRO_DOMAINS: tuple[str, ...] = ("flows", "peers", "macro")
#: 载荷里始终存在的键：缺位域给 `None`，消费端据此出 callout（不靠「键缺席」判缺）。
PRO_DOMAIN_KEYS: tuple[str, ...] = ("flows", "sentiment", "rotation", "peers", "macro")
#: 外层兜底比单域超时多等的秒数：三域并行后整块墙钟 ≈ 单域超时，外层只防线程池卡死。
PRO_OUTER_GRACE_SEC = 3.0


def _network_data_allowed() -> bool:
    """配置的数据源链里是否有**非 synthetic** 的提供者（`DATA_PROVIDERS` 闸门）。

    机构级三域（资金面 / 同业 / 宏观）读的是与行情同一批外部接口，因此必须服从同一个
    闸门。过去三域直接 `import akshare`，绕过了 `DATA_PROVIDERS`：在离线演示与测试
    （`DATA_PROVIDERS=synthetic`）里它们照样发起外网调用，每个流水线用例实打实等满一次
    `report_pro_timeout_sec`（默认 25s），整套测试因此被拖到十几分钟以上，离线环境还会
    拿到本不该出现的「部分可得」噪声。链里只剩 `synthetic` 时三域直接 `None`：
    载荷结构不变、档位仍为 2，各章按既有 callout 语义说明不可得。

    Returns:
        `True` 表示链中存在真实数据源（线上默认 `akshare,yfinance,synthetic`）；
        配置读不到时保守返回 `True`，保持线上行为不变。
    """
    try:
        chain = get_settings().provider_chain
    except Exception:  # noqa: BLE001 - 配置读不到时按线上行为放行
        return True
    return any(name != "synthetic" for name in chain)


def _with_own_session(name: str, symbol: str, loader: Callable[[Session | None], Any]) -> Any:
    """在**当前线程**里自建 `SessionLocal`、调用 `loader(session)`、用完即关。

    SQLAlchemy 的 `Session` 与绑定它的 ORM 实例不能跨线程（实测报
    `Instance is not bound to a Session`），所以每个数据域都必须自己开关会话，
    不能共用调用方的那个。会话拿不到时传 `None`：子模块已按「无缓存可用」降级。
    """
    own: Session | None = None
    try:
        from ..db import SessionLocal

        own = SessionLocal()
    except Exception as exc:  # noqa: BLE001 - 拿不到会话时降级为「无缓存可用」，不是失败
        logger.warning("professional %s session unavailable symbol=%s: %s", name, symbol, exc)
    try:
        return loader(own)
    finally:
        if own is not None:
            own.close()


def _domain_loaders(
    *, symbol: str, market: str, sector: str, snapshot: Mapping[str, Any],
    bars: list[BarRow],
) -> dict[str, Callable[[Session | None], dict[str, Any]]]:
    """三个域的调用闭包：入参只有 `session`，其余都是进线程前的纯数据。"""

    def flows(session: Session | None) -> dict[str, Any]:
        from . import flow

        payload = flow.build_flows(
            symbol, bars, market=market, industry=sector, session=session,
        )
        if not isinstance(payload, dict):
            return {"flows": None, "sentiment": None, "rotation": None}
        # `build_flows` 把三项并进同一返回体；这里拆开是因为 `professional`
        # 与 `flows_blocks` 各自按不同粒度读取（章级 vs 指标级）。
        return {
            "flows": payload,
            "sentiment": payload.get("sentiment"),
            "rotation": payload.get("rotation"),
        }

    def peers(session: Session | None) -> dict[str, Any]:
        from . import fundamentals

        packed = fundamentals.build_fundamentals(symbol, market=market, session=session)
        return {"peers": packed.get("peers") if isinstance(packed, dict) else None}

    def macro(session: Session | None) -> dict[str, Any]:
        del session  # 宏观只读快照与日线；会话仍按「每域独立」开好再关，口径一致
        from . import macro as macro_mod

        return {"macro": macro_mod.build_macro_context(snapshot, bars, industry=sector)}

    return {"flows": flows, "peers": peers, "macro": macro}


def _run_domains(
    loaders: Mapping[str, Callable[[Session | None], Any]], *, symbol: str, budget: float,
) -> dict[str, Any]:
    """三域**并行**执行，每域独立 `SessionLocal`、独立超时；失败/超时只让该域 `None`。

    并行是必要的：`report_pro_timeout_sec` 是**每域**预算，串行时整块墙钟是它的三倍，
    6s 时代实测必超时 ⇒ 档位永远停在 1（12 章不可达）。并发后墙钟 ≈ 单域超时。

    Args:
        loaders: 域 → 只接受 `session` 的调用闭包。
        symbol: 标的代码（日志定位用）。
        budget: 每域超时（秒）。

    Returns:
        域 → 结果（`None` 表示该域不可得）。从不抛。
    """
    results: dict[str, Any] = {name: None for name in PRO_DOMAINS}
    deadline = time.perf_counter() + budget
    executor = ThreadPoolExecutor(max_workers=len(PRO_DOMAINS), thread_name_prefix="pro")
    try:
        futures = {
            name: executor.submit(_with_own_session, name, symbol, loader)
            for name, loader in loaders.items()
        }
        for name, future in futures.items():
            try:
                results[name] = future.result(timeout=max(0.0, deadline - time.perf_counter()))
            except FuturesTimeoutError:
                future.cancel()
                logger.warning("professional %s timed out after %.1fs symbol=%s", name, budget, symbol)
            except Exception as exc:  # noqa: BLE001 - 单域失败只让该章降级
                logger.warning("professional %s failed symbol=%s: %s", name, symbol, exc)
    finally:
        # 不等待仍在网络里阻塞的线程：它们只影响自己的域，不能拖住整条 run。
        executor.shutdown(wait=False, cancel_futures=True)
    return results


def build_professional_payload(
    instrument: Instrument,
    snapshot: dict[str, Any],
    bars: list[BarRow],
    session: Session | None = None,
) -> dict[str, Any] | None:
    """装配 `snapshot["professional"]`（spec §4.1 / §8 / §9 / §10 的四个数据域）。

    **为什么必须在这里写**：`report_evidence.common.snapshot_depth_level()` 以
    「`snapshot["professional"]` 是否存在」作为 level 2 的判据，而
    `professional.assemble_professional()` 在缺位时直接 `active=False` 什么都不做。
    本轮评审实测：全仓只有读取、没有写入 ⇒ 整个机构级特性在生产里不可达
    （`depthLevel` 恒为 1，12 章永不生成）。这个函数就是那个缺失的写入点。

    **线程边界**：三个数据域是阻塞 IO（akshare / 数据库）。本函数只读取标量
    （symbol / market / sector）后就把纯数据交出去；每个域在自己的线程里用
    `SessionLocal()` 自建会话、用完即关——Session 与 ORM 实例不跨线程。

    **并发与超时**：三域并行，各自有独立超时（`report_pro_timeout_sec`，默认 25s）。
    任一域失败或超时只让该域为 `None`，由对应章出 callout 并计入
    `professionalCoverage.missing`；整块载荷仍然返回，于是 `depthLevel=2` 可达。

    Args:
        instrument: 标的 ORM 实例；**只在本线程内读取标量字段**后即不再触碰。
        snapshot: 行情快照（纯 dict）。
        bars: 日线列表（纯数据）。
        session: 兼容保留位（旧调用方会传）；**从不跨线程使用**，可为 `None`。

    Returns:
        `{"flows", "sentiment", "rotation", "peers", "macro", "enable_flows",
        "enable_peers", "enable_macro"}`（缺位域的值为 `None`）；总闸关闭时返回
        `None`（此时档位停在 1，仍是完整的 8 章报告）。
    """
    del session  # 每域各自开关会话；调用方会话不入线程
    if not professional_enabled():
        return None
    settings = get_settings()
    if not _network_data_allowed():
        logger.info(
            "professional domains skipped: DATA_PROVIDERS 无真实数据源 symbol=%s",
            getattr(instrument, "symbol", "-"),
        )
        payload: dict[str, Any] = {key: None for key in PRO_DOMAIN_KEYS}
        for key in ("enable_flows", "enable_peers", "enable_macro"):
            payload[key] = bool(getattr(settings, f"report_pro_{key}", True))
        return payload
    # 只取标量，避免 ORM 实例逃逸到别的线程。
    symbol = str(instrument.symbol)
    market = str(instrument.market or "")
    sector = str(instrument.sector or "")
    budget = float(getattr(settings, "report_pro_timeout_sec", 25))
    loaders = _domain_loaders(
        symbol=symbol, market=market, sector=sector, snapshot=snapshot, bars=bars,
    )
    results = _run_domains(loaders, symbol=symbol, budget=budget)
    payload: dict[str, Any] = {key: None for key in PRO_DOMAIN_KEYS}
    for name in PRO_DOMAINS:
        chunk = results.get(name)
        if isinstance(chunk, dict):
            payload.update(chunk)
    # 键名必须与消费端 `professional._is_enabled()` 的读取键一致（snake_case）：
    # 写成驼峰会让 `_professional(snapshot).get(key)` 取不到，开关静默失效。
    payload["enable_flows"] = bool(getattr(settings, "report_pro_enable_flows", True))
    payload["enable_peers"] = bool(getattr(settings, "report_pro_enable_peers", True))
    payload["enable_macro"] = bool(getattr(settings, "report_pro_enable_macro", True))
    if not any(payload.get(key) for key in PRO_DOMAINS):
        # 三个域全不可得：仍返回载荷（章要出 callout 并计缺），但档位由
        # `snapshot_depth_level` 的判据决定——这里保留 `dict` 以暴露真实缺口。
        logger.info("professional domains all unavailable symbol=%s", symbol)
    return payload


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
    # ★本轮（spec §4.1）：资讯影响路径个体化。放在这里而不是 `quant/runtime`，
    # 因为 `quant` 与 `news` 是并列数据域，互不 import（`test_depth_contracts`
    # 守着这条）；本层本来就同时依赖两者，是唯一合法的接线位置。
    #
    # **同步调用，不走 `to_thread`**：实测该计算 ~0.08s（事件数受归档窗口限制，
    # 上限为 `MAX_EVENTS`），阻塞量级远低于一次 `render_quant_md`。而实测把它放进
    # 后台线程后，全量测试会在不同位置随机死锁（线程池与 pytest-asyncio 的每用例
    # 事件循环并存）——把一份报告拖成「run 一直 running」是本项目最忌惮的失败模式，
    # 因此这里选择确定性。若将来事件样本量级上升，请改用与本文件其它重活相同的
    # `asyncio.wait_for(asyncio.to_thread(...), timeout=budget)` 形态，而不是裸 `to_thread`。
    _attach_impact_history(snapshot, bars)
    refs = [_quant_source(date.fromisoformat(snapshot["asOf"][:10])), *_news_sources(pack.snapshot)]
    snapshot["sources"] = [*snapshot["sources"], *(ref.as_payload() for ref in refs)]
    # ★本轮：机构级四章的数据域。**必须是 `attach_depth` 的最后一个动作**——
    # `snapshot_depth_level()` 以它的存在作为 level 2 判据，写在量化之前会让
    # 校验侧先看到 level 2、后看到空 quant，于是 12 章里有一半拿不到 facts。
    # ★本轮评审（P0 回归）：机构级数据域是**阻塞网络 IO**，实测单次
    # `fundamentals` 就 28s、`flows` 19s、`macro` 16s。这些调用挂在
    # `build_snapshot` 上，会把整条 run 拖到测试/请求超时之外，让原本
    # 十几秒完成的生成变成「trial 一直 running」。所以给它一个**硬上限**：
    # 超时即放弃整块载荷（档位停在 1，仍是完整的 8 章报告），绝不拖累主链路。
    #
    # ★本轮修复（WP-quality ③）：三个域已经在 `_run_domains` 里**并行**、每域独立
    # `SessionLocal` 与独立超时（`report_pro_timeout_sec`，默认 25s 由 6s 上调）。
    # 外层 `wait_for` 的语义因此从「整块预算」变成「整块兜底」：它只防线程池卡死，
    # 比单域预算多等 `PRO_OUTER_GRACE_SEC`。默认 6s 时实测三域串行必超时 ⇒ 档位永远
    # 停在 1、12 章永不可达；慢域现在只让自己那一章降级，其余章照常成立。
    budget = float(getattr(get_settings(), "report_pro_timeout_sec", 25))
    outer = budget + PRO_OUTER_GRACE_SEC if professional_enabled() else budget
    try:
        professional = await asyncio.wait_for(
            asyncio.to_thread(build_professional_payload, instrument, snapshot, bars, session),
            timeout=outer,
        )
    except TimeoutError:
        logger.warning("professional payload timed out after %.1fs; 降级为 8 章", outer)
        professional = None
    except Exception as exc:  # noqa: BLE001 - 机构级数据域失败永远不使 run 失败
        logger.warning("professional payload failed: %s", exc)
        professional = None
    if professional is not None:
        snapshot["professional"] = professional
        artifacts.logs.append(("info", "机构级数据域：资金面 / 同业 / 宏观已装配（12 章）"))
    return artifacts


def _attach_impact_history(snapshot: dict[str, Any], bars: list[BarRow]) -> None:
    """把「历史同类事件响应」算进 `snapshot["quant"]["facts"]["impactHistory"]`。

    事件研究实现由本层注入：`news` 包不认识 `quant`，`quant` 包也不认识 `news`，
    而这条事实天生横跨两者。任何失败都只让该项不可得，绝不影响报告其它部分。
    """
    quant = snapshot.get("quant")
    facts = quant.get("facts") if isinstance(quant, dict) else None
    if not isinstance(facts, dict):
        return
    try:
        from .news import impact_history
        from .quant.event_study import run_event_study

        snapshot["bars"] = bars
        try:
            min_n = int(getattr(get_settings(), "report_pro_event_study_min_n", 5))
        except Exception:  # noqa: BLE001 - 配置读不到时用模块默认
            min_n = impact_history.MIN_SAMPLES
        facts["impactHistory"] = impact_history.build_impact_history(
            snapshot, event_study_fn=run_event_study, min_samples=min_n,
        )
    except Exception as exc:  # noqa: BLE001 - 增强项失败不得影响报告
        logger.warning("impact history failed: %s: %s", type(exc).__name__, str(exc)[:200])
        facts["impactHistory"] = {
            "available": False, "reason": "影响路径个体化未执行", "byEvent": {},
            "minSamples": impact_history_min(), "coverage": {"matched": 0, "total": 0},
            "benchmark": "none", "benchmarkText": "绝对收益",
        }
    finally:
        snapshot.pop("bars", None)


def impact_history_min() -> int:
    """事件样本门槛（配置优先，缺失用模块默认），供降级文案复用。"""
    try:
        return int(getattr(get_settings(), "report_pro_event_study_min_n", 5))
    except Exception:  # noqa: BLE001
        return 5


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
