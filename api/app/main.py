"""FastAPI application factory (spec §6.2).

Lifespan does four things, in this order, and refuses to start if any of the
first three is violated:

1. **Single-worker assertion** (★P1-5 / AC-23). Run orchestration is in-process;
   a second worker would put the task in process A and the SSE connection in
   process B, and the progress stream would simply spin forever.
2. **Migrations** (★P1-2). Alembic is the only schema source — the ORM's
   create-all helper lives exclusively in `tests/conftest.py` (R-14).
3. **Recovery** (★P1-5). Anything left `queued`/`running`/`cancelling` is dead
   the moment this process starts, so it becomes `failed(interrupted)`.
4. Housekeeping: expired run workspaces are removed.
"""

from __future__ import annotations

import asyncio
import contextlib
import os
import sys
import time
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from . import __version__
from .config import get_settings
from .db.session import SessionLocal, engine, fts_available
from .errors import AppError, register_exception_handlers
from .logging import (
    REQUEST_ID_PATTERN,
    configure_logging,
    get_logger,
    keep_root_logging,
    request_id_var,
)
from .routers import (
    admin,
    admin_billing,
    agent,
    arena,
    arena_admin,
    arena_admin_ops,
    arena_insights,
    asks,
    auth,
    billing,
    billing_zpay,
    capabilities,
    cost,
    health,
    instruments,
    me,
    reports,
    reports_workflow,
    runs,
    schedules,
    search,
    site,
    symbols,
    watchlist,
    workflows,
    workflows_assist,
    workflows_health,
    workflows_public,
    workflows_routing,
    workflows_trials,
)
from .security import csrf, deps, policy
from .services import (
    ask_service,
    audit_service,
    bootstrap,
    captcha,
    quota_service,
    report_service,
    search_index,
    session_service,
    sse_token,
    workflow_service,
)
from .services.arena import get_engine as get_arena_engine
from .services.arena import watchdog as arena_watchdog
from .services.run_manager import get_manager
from .services.scheduler_ticker import get_ticker

logger = get_logger("main")

#: ★v12（§22.3.3 第 2 层）：独立于 `SCHEDULER_ENABLED` 的活性清扫周期。
#: 用 60 秒而不是 ticker 的 30 秒：这是**对账**，不是调度，没有必要跟调度同频
#: （V11-P2-9 把两处的数字统一成"30 秒 tick，截止 = max_duration + grace"；
#: 清扫周期单列，因为它与 tick 是两件事）。
STALE_SWEEP_SECONDS = 60

#: ★v15（§24.3.10）：审计保留期清理每天一次（挂在同一个清扫循环里，理由同 V11-P1-4：
#: 不依赖 `SCHEDULER_ENABLED`；失败只记日志）。
AUDIT_PURGE_SECONDS = 24 * 3600
_last_audit_purge = 0.0

#: ★v16（§25.3.1b）：死会话清理每 6 小时一轮（模块级时间戳节流，与审计清理同构）。
SESSION_PURGE_SECONDS = 6 * 3600
_last_session_purge = 0.0

#: ★A2′：能力快照的后台刷新周期。**必须小于** `preflight.CACHE_TTL_SEC`（60s）——
#: 间隔大于等于 TTL 就等于没刷新，`/capabilities` 会自己在请求里 spawn 一次 `aragon info`。
CAPABILITY_REFRESH_SECONDS = 45.0

#: ★A2′：探测失败时的重试周期，与 `preflight.FAILURE_CACHE_TTL_SEC`（10s）对齐——
#: 引擎刚恢复的那几秒不该等到下一轮 45 秒才被发现。
CAPABILITY_RETRY_SECONDS = 10.0

#: ★v15（RV-12）：入站 `X-Request-Id` 只有匹配它才被沿用，否则丢弃重生成。它会进日志与
#: `audit_log.request_id`——超长（PG 报错）、含换行（日志注入）都是真实的坏输入。
#: ★复核：形状定义已上移到 `logging.py`（它与 `request_id_var` 的消费方在一起），
#: 这里仍然叫同一个名字，`main.REQUEST_ID_PATTERN` 依旧可读。

#: 带身份的响应族：`Cache-Control: private, no-store`（§24.3.2(a)）。
_PRIVATE_PREFIXES = (
    "/api/v1/auth",
    "/api/v1/admin",
    "/api/v1/watchlist",
    "/api/v1/me",
)


def assert_single_worker() -> None:
    """Refuse to boot with more than one worker (R-13)."""
    workers_raw = os.environ.get("WEB_CONCURRENCY") or os.environ.get("UVICORN_WORKERS") or "1"
    try:
        workers = int(workers_raw)
    except ValueError:
        workers = 1
    if workers > 1:
        raise RuntimeError(
            "Aragon Research Terminal 必须以单 worker 运行（生成编排是进程内任务，"
            "多 worker 会导致 SSE 连到没有任务的进程）。请使用 --workers 1。"
        )
    if "uvicorn" in sys.modules:
        argv = " ".join(sys.argv)
        if "--workers" in argv:
            try:
                value = int(argv.split("--workers", 1)[1].split()[0])
            except (IndexError, ValueError):
                value = 1
            if value > 1:
                raise RuntimeError("检测到 --workers > 1，请改为 --workers 1（见 spec R-13）。")


def run_migrations() -> None:
    """`alembic upgrade head` at startup — the only schema writer (★P1-2)."""
    from alembic import command
    from alembic.config import Config

    settings = get_settings()
    api_dir = settings.data_dir.parent
    config = Config(str(api_dir / "alembic.ini"))
    config.set_main_option("script_location", str(api_dir / "app" / "db" / "migrations"))
    config.set_main_option("sqlalchemy.url", settings.database_url)
    command.upgrade(config, "head")


async def _sweep_loop() -> None:
    """★v12（S2 第 2 层）：每 `STALE_SWEEP_SECONDS` 秒对账一次"还在 running 但没人管"的 run。

    为什么是常驻任务而不是挂在 ticker 上（V11-P1-4）：`SCHEDULER_ENABLED=0` 时 ticker
    根本不启动（`lifespan` 里那两行就是全部真相），而"关掉定时刷新"恰恰是最需要自愈的
    配置。这也是为什么这里**不**用 `asyncio.create_task` 再包一层：`sweep_stale_runs()`
    是同步函数（只碰 DB），直接调、异常直接落日志，而不是丢进一个没人 await 的 Task。

    ★v14（U5 / ★P1-14）：`purge_trash()` 也挂**这里**，理由与 V11-P1-4 同构——
    `SCHEDULER_ENABLED=0` 的部署不会启动 ticker，挂在 ticker 上等于"回收站永不清理、
    `.db` 只增不减"。它同样只碰 DB，异常只记日志（不变量 3：清理失败不改任何响应结论）。
    """
    while True:
        try:
            await asyncio.sleep(STALE_SWEEP_SECONDS)
            swept = get_manager().sweep_stale_runs()
            if swept:
                logger.warning("活性清扫：%s 个卡在 running 的 run 已标记 failed(agent_timeout)", swept)
            _purge_trash_once()
            _purge_audit_if_due()
            # ★v16（RV-Y14）：`purge_dead` 最多一次删 10 000 行——不能直接跑在事件循环线程上。
            await asyncio.to_thread(_purge_sessions_if_due)
            # §28 计费清扫（过期订单 / 到期订阅 / 漏单补偿 / 孤儿兜底）。
            # **必须** to_thread：它是同步 DB 代码，跑在事件循环线程上会卡住 SSE 心跳
            # 与 run 推进（§25 RV-Y14 的教训）。异常不外抛：一轮清扫失败不该杀死循环。
            await asyncio.to_thread(_sweep_billing_once)
            _reconcile_quota_refunds()
        except asyncio.CancelledError:  # pragma: no cover - shutdown
            raise
        except Exception:  # pragma: no cover - 一次对账失败不该杀死清扫
            logger.exception("活性清扫失败")


async def _capability_refresh_loop() -> None:
    """★A2′：把 `aragon info/doctor/models` 从**请求路径**上摘下来。

    为什么必须有它：`/capabilities` 过去在请求里同步跑 `aragon info` + `doctor` + `models`
    （生产实测冷路径 9.0–9.9 秒），而前端对它的上限是 8 秒（`web/lib/api.ts:107`）——
    于是"冷的那一次"首屏必然伪造「示例模式 · 未安装 aragon CLI」。冷/热的定义就是
    "距上一次 `check_aragon()` 是否超过 `doctor`/`models` 的 600 秒 TTL"。

    三件事写死在这里：
    1. **每轮都 `force=True`**：不是"有缓存就复用"，而是"刷新那份缓存"。只按周期调用而
       不复用检查，会让缓存年龄在 0–2×周期 之间漂移，越过 60s 的那一刻请求路径又会自己
       spawn 一次；每轮强制探测才能保证请求路径**永远**拿得到热快照（验收要求"该端点不再
       spawn 任何 `aragon *` 子进程"）。`doctor`/`models` 有自己的 600s 缓存，所以每轮的
       真实成本只有一次 `aragon info`（实测 2.6s，跑在 worker 线程上）。
    2. **必须 `to_thread`**：API 是单 worker（架构不变量 1），而 `check_aragon` 最坏要
       30+15+30 秒的阻塞子进程。直接在协程里同步调用会卡住 SSE 心跳、run 推进与取消路径
       ——这正是 `ask_service.py` 已经踩过并修好的坑。
    3. **先睡再探**：`lifespan` 里已经预热过一次（`check_aragon()`），这里从"下一轮"开始，
       启动路径不多花时间。
    """
    from .agent.preflight import check_aragon

    probe_ok = True
    while True:
        try:
            await asyncio.sleep(
                CAPABILITY_REFRESH_SECONDS if probe_ok else CAPABILITY_RETRY_SECONDS
            )
            capability = await asyncio.to_thread(check_aragon, True)
            if probe_ok and not capability.probe_ok:
                logger.warning("能力快照：引擎探测失败，改为每 %s 秒重试", CAPABILITY_RETRY_SECONDS)
            probe_ok = capability.probe_ok
        except asyncio.CancelledError:  # pragma: no cover - shutdown
            raise
        except Exception:  # pragma: no cover - 一轮刷新失败不该杀死刷新
            probe_ok = False
            logger.exception("能力快照刷新失败（%s 秒后重试）", CAPABILITY_RETRY_SECONDS)


def _reconcile_quota_refunds() -> None:
    """★v15（§24.3.8(d) 调用点①）：把"终态非 succeeded 却还没退款"的额度退回去。永不抛。

    与活性清扫同循环、**不看 `SCHEDULER_ENABLED`**：退款是幂等对账（账本部分唯一索引兜底），
    所以重复调用无害；它只碰 DB。
    """
    session = SessionLocal()
    try:
        quota_service.reconcile_refunds(session)
    except Exception:  # pragma: no cover - 对账失败不影响服务，下一轮再来
        logger.exception("额度退款对账失败（下一轮重试）")
        session.rollback()
    finally:
        session.close()


def _purge_audit_if_due() -> None:
    """★v15（§24.3.10）：删除超过 `AUDIT_RETENTION_DAYS` 的审计行，至多每天一次。永不抛。"""
    global _last_audit_purge
    now = time.monotonic()
    if _last_audit_purge and now - _last_audit_purge < AUDIT_PURGE_SECONDS:
        return
    _last_audit_purge = now
    session = SessionLocal()
    try:
        removed = audit_service.purge_expired(session)
        session.commit()
        if removed:
            logger.info("审计清理：%s 条过期记录已删除", removed)
    except Exception:  # pragma: no cover - 清理失败不影响服务
        logger.exception("审计清理失败（不影响任何读路径）")
        session.rollback()
    finally:
        session.close()


def _purge_sessions_if_due() -> None:
    """★v16（§25.3.1b）：删除"死了超过保留期"的会话行，至多每 6 小时一轮。永不抛。

    自己开关 `SessionLocal()`（它由 `asyncio.to_thread` 调用，不能共用任何请求/事件循环的会话）。
    """
    global _last_session_purge
    now = time.monotonic()
    if _last_session_purge and now - _last_session_purge < SESSION_PURGE_SECONDS:
        return
    _last_session_purge = now
    session = SessionLocal()
    try:
        session_service.purge_dead(session)
    except Exception:  # pragma: no cover - 清理失败不影响服务
        logger.exception("会话清理失败（不影响任何读路径）")
        session.rollback()
    finally:
        session.close()


def _sweep_billing_once() -> None:
    """§28：计费清扫，自己开关 `SessionLocal()`（由 `asyncio.to_thread` 调用）。

    四步全幂等：过期订单 → 到期订阅 → 漏单补偿 → 孤儿兜底。永不抛 ——
    清理是后台事务，失败只记日志（与 `_purge_trash_once` 同纪律）。
    """
    from .services import billing_service

    session = SessionLocal()
    try:
        billing_service.sweep_once(session)
    except Exception:  # pragma: no cover - 清扫失败不影响任何读路径
        logger.exception("计费清扫失败（不影响任何读路径）")
        session.rollback()
    finally:
        session.close()


def _purge_trash_once() -> None:
    """回收站硬清理（唯一入口调用的地方之一，另一个是 lifespan）。

    ★P1-14：**不能**挂 scheduler tick（ticker 只在 `SCHEDULER_ENABLED=1` 时启动）。
    永不抛：清理是后台事务，失败只记日志。
    """
    session = SessionLocal()
    try:
        purged = report_service.purge_trash(session)
        if purged["reports"]:
            logger.info("回收站清理：%s 份报告 / %s 条追问已永久删除", purged["reports"], purged["asks"])
    except Exception:  # pragma: no cover - 清理失败不影响服务
        logger.exception("回收站清理失败（不影响任何读路径）")
        session.rollback()
    finally:
        session.close()


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    settings = get_settings()
    configure_logging(settings.log_level)

    assert_single_worker()

    # ★v12（S1 / §22.3.2(b)）：启动即自证"这个进程能不能 spawn 子进程"。
    # **不 raise**（S-2）：一个起不来的服务比一个"能看不能生成"的服务更糟——既有报告
    # 仍然可读可检索，只是新的生成会被 `RunManager.start()` 第 0 步拒绝并说清原因。
    from .agent.preflight import check_aragon, running_loop_name, spawn_capability

    # ★评审修正（E-114）：**先把"本进程在哪个 loop 上跑"记下来**，再判能力。
    # `lifespan` 是 async 的，这里的 `get_running_loop()` 就是 serve loop 的真身；
    # 之后同步路由（`/capabilities` 在 threadpool 里跑，自己没有 running loop）问
    # `spawn_capability()` 时才有东西可查。顺序不能反：反过来那一次判定仍会落到
    # "看 asyncio 策略"的分支上，而 uvicorn 换的是工厂、不是策略（E-114）。
    loop_name = running_loop_name()
    loop_ok, loop_reason = spawn_capability()
    if not loop_ok:
        # 不是 warning 级别的问题：这个进程**不可能**完成任何一次生成。
        logger.error("startup: 子进程不可用 (%s)；生成将被拒绝，请去掉 --reload", loop_reason)

    try:
        # ★D7：进程内跑迁移时，`alembic` 的 `fileConfig()` 会换掉 root handler 并把
        # 级别降到 WARNING ⇒ 迁移之后整条日志通道静音（生产实测 460 行日志、0 条
        # `startup complete`、500 无栈、无 access 行）。快照/恢复 root 日志配置。
        with keep_root_logging():
            run_migrations()
    except Exception:  # pragma: no cover - misconfigured deploy
        logger.exception("数据库迁移失败")
        raise

    # ★v15（D-8 / §24.3.3）：`AUTH_MODE=open` 等于"无鉴权"——必须响亮，不能只在 README 里写。
    if settings.auth_mode == "open":
        logger.error(
            "AUTH_MODE=open：所有请求都被视为服务主体（全权限，等价于没有登录）。"
            "仅限本地演示与测试，切勿用于可被他人访问的部署。"
        )
    logger.info(captcha.startup_status())

    session = SessionLocal()
    try:
        # ★v15（§24.3.13）：迁移之后、run 恢复之前引导 root。`open` 模式没有人需要登录，跳过
        # （切回 `enforced` 重启时才会引导）。同名非 root 账号会让它抛错并拒绝启动——有意为之。
        if settings.auth_mode != "open":
            bootstrap.ensure_root_admin(session)
        sse_token.load_or_create_secret(session)
        session.commit()
        # 研究流程图：迁移之后保证"永远有一个可编译的默认"（内置模板，幂等；失败只记日志）。
        workflow_service.ensure_builtin(session)
        # ★R5：演示赛季播种。**顺序是方案的一部分** —— 价格护栏（撮合带外拒绝 +
        # 估值层比价 + 禁 synthetic）必须先上线，否则播下去的赛季会把 ×53 的荒谬
        # 数字直接推给观众（diagnoses/arena-prod-unusable §10.5 第 5 条）。
        if settings.arena_seed_demo:
            try:
                from .services.arena import seed as arena_seed

                seeded, created = arena_seed.seed_demo_season(session)
                session.commit()
                logger.info(
                    "arena seed: %s slug=%s id=%s",
                    "created" if created else "already-present",
                    seeded.slug,
                    seeded.id,
                )
            except Exception:  # pragma: no cover - 播种失败不拒绝启动
                logger.exception("竞技台演示赛季播种失败（不影响启动）")
                session.rollback()
        recovered = get_manager().recover_interrupted(session)
        if recovered:
            logger.warning("启动恢复：%s 个中断的 run 已标记 failed(interrupted)", recovered)
        # ★v12（S2 第 2 层 / V11-P1-4）：**先同步清扫一次**。`recover_interrupted()` 把
        # 所有 ACTIVE 行都收了，它盖得住的只有"重启前那个进程已死"这一种；真正需要
        # 清扫的是"进程还活着、但某个 run 的协程已经不在了"（`create_version()` 撞
        # SQLITE_BUSY 之后停在 running 就是这种）。两件事分开做，而不是指望一个函数。
        swept = get_manager().sweep_stale_runs()
        if swept:
            logger.warning("启动清扫：%s 个卡在 running 的 run 已标记 failed(agent_timeout)", swept)
        get_manager().cleanup_workspaces(session)
        # ★v14（U5 / §23.3.5）：启动就跑一次回收站硬清理（与 `cleanup_workspaces()` 并列）。
        # 它只碰 DB，异常只记日志——清理失败不该拒绝启动（S-2 的同一条纪律）。
        try:
            purged = report_service.purge_trash(session)
            if purged["reports"]:
                logger.info("启动清理：%s 份过期报告 / %s 条追问已永久删除", purged["reports"], purged["asks"])
        except Exception:  # pragma: no cover - 清理失败不影响启动
            logger.exception("启动清理回收站失败（不影响启动）")
            session.rollback()
        # ★V4-P1-5: an ask left `queued`/`running` by a killed process would otherwise
        # keep its SSE stream polling forever and make cancel a silent no-op.
        stale_asks = ask_service.recover_interrupted(session)
        if stale_asks:
            logger.warning("启动恢复：%s 个中断的追问已标记 failed(interrupted)", stale_asks)
        # Ask rows and ask workspaces expire with the same retention window (V4-P2-9).
        ask_service.cleanup_asks(session)
        workflow_service.cleanup_assist_workspaces()
        # ★v15（§24.3.8(d) 调用点②）：`recover_interrupted()` 把中断的 run/ask 置 failed 之后，
        # 立刻把它们的额度退回（不必等第一轮 60 s 清扫）。
        try:
            quota_service.reconcile_refunds(session)
        except Exception:  # pragma: no cover - 退款失败不拒绝启动
            logger.exception("启动额度退款对账失败（不影响启动）")
            session.rollback()
        # Agent 竞技台：把上个进程遗留的 `running` tick 判 failed(interrupted)。
        # 赛季 `next_bar_ts` **不回退**：下一轮扫描会重试同一 bar_ts，靠
        # `(season_id, bar_ts)` 唯一键 + 已完成检查跳过已完成部分（§3.2 崩溃恢复）。
        try:
            stalled_ticks = arena_watchdog.recover_interrupted(session)
            if stalled_ticks:
                logger.warning("启动恢复：%s 个中断的竞技 tick 已标记 failed(interrupted)", stalled_ticks)
        except Exception:  # pragma: no cover - 恢复失败不拒绝启动
            logger.exception("竞技台启动恢复失败（不影响启动）")
            session.rollback()
    finally:
        session.close()

    # ★A2′：预热照旧，但**不在事件循环上**跑（冷时 9 秒里 SSE 心跳会停摆）。
    capability = await asyncio.to_thread(check_aragon)
    # ★V4-P1-8: say out loud whether this build can index at all, so a missing
    # ENABLE_FTS5 shows up in the log instead of as "search finds nothing".
    with engine.connect() as probe:
        tables_ready = search_index.fts_ready(probe)
    logger.info(
        "full-text search: compile_options=%s tables=%s",
        "fts5" if fts_available() else "no-fts5",
        "ready" if tables_ready else "missing",
    )
    if settings.scheduler_enabled:
        get_ticker().start()
    else:
        logger.info("scheduler disabled (SCHEDULER_ENABLED=0)")

    # ★v12（S2 第 2 层 / V11-P1-4）：活性清扫**不看 `SCHEDULER_ENABLED`**。
    # 过去把它挂在 `scheduler_ticker` 上，而该开关为 0 时 ticker 根本不启动
    # （`main.py` 的那两行就是全部真相）⇒ 最需要自愈的部署恰恰整层消失。
    # 这里挂一个独立的 60 秒常驻任务：同一个死协程，另一种来源。
    sweeper = asyncio.create_task(_sweep_loop(), name="stale-sweeper")
    # ★A2′：能力快照的后台刷新。它让 `/capabilities` 变成"读快照"而不是"跑三个子进程"，
    # 于是首屏那次 SSR 再也不会撞上 8 秒上限（D1 的根因）。与 `SCHEDULER_ENABLED` 无关：
    # 关掉定时刷新不该让引擎探测退回请求路径。
    capability_refresher = asyncio.create_task(
        _capability_refresh_loop(), name="capability-refresh"
    )
    # Agent 竞技台的进程内引擎（INV-1：单 worker 才能这么写，§3.2）。
    # 与 run 编排并列，而不是挂在 ticker 上：`SCHEDULER_ENABLED=0` 不该让赛场停摆。
    arena_engine = get_arena_engine()
    await arena_engine.start()

    logger.info(
        "startup complete version=%s agent_mode=%s aragon=%s capable=%s loop=%s loopOk=%s",
        __version__,
        settings.agent_mode,
        capability.cli or "unavailable",
        capability.fullyCapable,
        # ★评审修正（E-114）：`loop` 打**循环类名**（诊断要看的就是这个），`loopOk` 单独一位
        # ——过去把 `loopReason or "ok"` 塞进 `loop=`，读起来像"循环没事"，而"这个进程不能
        # spawn"这条事实反而没有位置。
        loop_name or "unknown",
        capability.loopOk,
    )
    yield

    # Shutdown order matters: stop the trigger source first, then kill children, so
    # no new run is created while we are sweeping (§18.9 M10 exit criterion).
    sweeper.cancel()
    with contextlib.suppress(asyncio.CancelledError, Exception):
        await sweeper
    capability_refresher.cancel()
    with contextlib.suppress(asyncio.CancelledError, Exception):
        await capability_refresher
    # 竞技台引擎先停（它是唯一写竞技表的地方），再停 ticker 与 run 管理器。
    with contextlib.suppress(asyncio.CancelledError, Exception):
        await arena_engine.stop()
    await get_ticker().stop()
    manager = get_manager()
    for run_id in list(manager._tasks):  # noqa: SLF001 - deliberate shutdown sweep
        manager.cancel_now(run_id)
    # Same sweep for `deep` asks: they live in their own registry (V4-P1-5), so the
    # run sweep above cannot see them and their child processes would be orphaned.
    from .services.ask_registry import get_ask_registry

    for ask_id in get_ask_registry().active_ids():
        get_ask_registry().cancel(ask_id)
    engine.dispose()
    logger.info("shutdown complete")


def create_app() -> FastAPI:
    settings = get_settings()
    configure_logging(settings.log_level)

    app = FastAPI(
        title="Aragon Research Terminal API",
        version=__version__,
        description="投研报告工作台后端：标的解析、行情缓存、报告版本化与 AI 生成编排。",
        lifespan=lifespan,
        docs_url="/docs",
        openapi_url="/openapi.json",
    )

    @app.middleware("http")
    async def _observability_and_security(request: Request, call_next):  # noqa: ANN001, ANN202
        """Request id, CSRF, and the response headers of an identity-bearing API.

        ★v15（E-1）：这里**不再有整站 Bearer 闸门**。它是二元的（有钥匙 = 全权），与"游客只读 /
        用户限额 / 管理员"三层语义不兼容；闸门现在是 `security.deps.enforce`（逐路由策略表）。
        """
        supplied = request.headers.get("x-request-id", "")
        # RV-12：客户端给的 id 只有形状合规才沿用。
        request_id = supplied if REQUEST_ID_PATTERN.fullmatch(supplied) else uuid.uuid4().hex[:16]
        # ★R7′（E-4）：`request.state` 是 contextvar 之外的第二份记录。未处理异常会沿
        # 用户中间件**向外**抛出，`finally` 先把 `request_id_var` 还原成默认值 "-"，
        # 之后最外层 `ServerErrorMiddleware` 才渲染 500 —— 它读不到这个 id，日志里
        # 也搜不到（`logging.py` 的格式化器读的是同一个 contextvar）。
        # 所以必须在这里留一份不随 contextvar 出栈而消失的副本。
        request.state.request_id = request_id
        token_handle = request_id_var.set(request_id)
        started = time.perf_counter()
        try:
            deps.note_forwarded_header(request)  # RV-14：一次性配置自检
            csrf.check_origin(
                request.method,
                request.headers,
                allowed_origins=settings.cors_origins,
                trust_proxy=settings.trust_proxy,
                service_bearer_ok=deps.has_valid_service_bearer(request),
            )
            response = await call_next(request)
        except AppError as exc:
            # CORS wraps this middleware, so the refusal still carries CORS headers.
            response = JSONResponse(status_code=exc.status_code, content=exc.envelope(), headers=exc.headers or None)
        finally:
            request_id_var.reset(token_handle)
        elapsed_ms = (time.perf_counter() - started) * 1000
        response.headers["X-Request-Id"] = request_id
        response.headers["Server-Timing"] = f"app;dur={elapsed_ms:.1f}"
        # ★v16（§25.3.1c）：API 现在会返回带身份的 JSON 与 CSV——禁止浏览器嗅探类型。
        # （500 不经过这里：Exception 兜底处理器在 ServerErrorMiddleware 里，自己带这个头。）
        response.headers["X-Content-Type-Options"] = "nosniff"
        _apply_identity_headers(request, response)
        return response

    # CORS is added *after* the security middleware on purpose: Starlette prepends
    # each `add_middleware` call, so the last one is the outermost. If it were inside,
    # every 401/403 would leave the browser as an opaque CORS failure.
    if "*" in settings.cors_origins:
        # ★v15（§24.3.2(a)）：凭据 + 通配是浏览器会拒绝的组合，也是真实漏洞——启动即失败。
        raise RuntimeError(
            "ALLOW_ORIGINS 含 '*'：Cookie 会话要求显式的来源白名单（凭据与通配符不能同用）。"
            "请改为逗号分隔的具体来源，同源部署留空即可。"
        )
    if not settings.cors_origins:
        # Never fail open: an empty allow-list means "same origin only", which is
        # the right reading of an empty ALLOW_ORIGINS — not "allow everything".
        logger.warning("ALLOW_ORIGINS 为空：仅允许同源访问（不会放开为 *）")
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
        expose_headers=[
            "Content-Disposition",
            "X-Request-Id",
            "X-Export-Truncated",
        ],
    )

    register_exception_handlers(app)

    api_prefix = "/api/v1"
    # ★v15（§24.3.3）：**每个**业务路由器都挂 `enforce`——默认拒绝的唯一入口。
    gated = [Depends(deps.enforce)]
    app.include_router(health.router, prefix=api_prefix, dependencies=gated)
    app.include_router(capabilities.router, prefix=api_prefix, dependencies=gated)
    # ★§27.3.6：站点级只读守卫（`GET /site/guard`）——微信拦截页的开关读取面，
    # 无身份、只含一个布尔，故策略表里登记为 public。
    app.include_router(site.router, prefix=api_prefix, dependencies=gated)
    app.include_router(symbols.router, prefix=api_prefix, dependencies=gated)
    app.include_router(instruments.router, prefix=api_prefix, dependencies=gated)
    app.include_router(reports.router, prefix=api_prefix, dependencies=gated)
    # 迭代 3（workflow-entry-visibility）：报告级流程明细投影。字面量尾段 `/workflow-outline`
    # 与 `reports.router` 的 `/{report_id}` 家族同前缀，但完整路径唯一，顺序无约束。
    app.include_router(reports_workflow.router, prefix=api_prefix, dependencies=gated)
    app.include_router(runs.router, prefix=api_prefix, dependencies=gated)
    app.include_router(asks.router, prefix=api_prefix, dependencies=gated)
    app.include_router(search.router, prefix=api_prefix, dependencies=gated)
    app.include_router(schedules.router, prefix=api_prefix, dependencies=gated)
    # ★v6 G3：成本面板的读侧（`/cost/summary` / `/cost/entries` / `/cost/budget`）。
    app.include_router(cost.router, prefix=api_prefix, dependencies=gated)
    app.include_router(watchlist.router, prefix=api_prefix, dependencies=gated)
    # ★v9（K2）：引擎自检（`POST/GET /agent/probe`）。
    app.include_router(agent.router, prefix=api_prefix, dependencies=gated)
    # ★v15（M47）：认证面。`/me/*`（M48）与 `/admin/*`（M50）落地时在这里追加。
    app.include_router(auth.router, prefix=api_prefix, dependencies=gated)
    # ★v15（M48）：个人额度。
    app.include_router(me.router, prefix=api_prefix, dependencies=gated)
    # ★v15（M50）：管理后台。每条路由都在策略表里有 `admin.*` 权限；对象级矩阵在 `admin_user_service`。
    app.include_router(admin.router, prefix=api_prefix, dependencies=gated)
    # §28 计费域：用户侧 / 网关回调 / 后台。
    # `billing_zpay` 是两条 `public` 路由（网关自己是调用方，没有 Cookie）。
    app.include_router(billing.router, prefix=api_prefix, dependencies=gated)
    app.include_router(billing_zpay.router, prefix=api_prefix, dependencies=gated)
    app.include_router(admin_billing.router, prefix=api_prefix, dependencies=gated)
    # 研究流程图：先挂助手路由，使字面量 `/assists/…` 先于 `/{id}/…` 匹配。
    app.include_router(workflows_assist.router, prefix=api_prefix, dependencies=gated)
    # 迭代 3：用户侧只读投影（`/workflows/effective`）。与 `/admin/workflows` 不同前缀，
    # 但同样必须先于任何 `/{template_id}` 家族，故与下面三条同批挂载。
    app.include_router(workflows_public.router, prefix=api_prefix, dependencies=gated)
    # 迭代 3：后台健康卡（`/admin/workflows/health`）。字面量 `health` 必须先于 `workflows.router`
    # 的 `/admin/workflows/{template_id}`，否则会被当成模板 id（与 `/default-summary` 同一约束）。
    app.include_router(workflows_health.router, prefix=api_prefix, dependencies=gated)
    # 迭代 2：`/starters`、`/routing` 同为字面量路径，必须先于 `workflows.router` 的 `/{template_id}`。
    app.include_router(workflows_routing.router, prefix=api_prefix, dependencies=gated)
    # 迭代 2：试运行 / 运行记录 / 回放（`/trials/{id}`、`/runs/{id}/trace` 为字面量前缀路径，同样先挂）。
    app.include_router(workflows_trials.router, prefix=api_prefix, dependencies=gated)
    app.include_router(workflows.router, prefix=api_prefix, dependencies=gated)
    # Agent 竞技台（agent-arena spec §5.1/§5.2）。观众侧 `arena.read`，后台 `arena.manage`。
    # 两条 router 都只依赖策略表，挂载顺序无字面量冲突（`/arena/...` 与 `/admin/arena/...`）。
    app.include_router(arena.router, prefix=api_prefix, dependencies=gated)
    app.include_router(arena_admin.router, prefix=api_prefix, dependencies=gated)
    # 运营四能力 + `seasons:seed-demo`（spec §3.7）：`arena_admin.py` 补完 readiness 与
    # 开赛前四列后已越过 800 行阈值（`CLAUDE.md` 二）。只搬不改，前缀与策略表键
    # (method, path) 都不变；载荷形状另见 `services/arena/admin_payload.py`。
    app.include_router(arena_admin_ops.router, prefix=api_prefix, dependencies=gated)
    # 迭代 2 的复盘接口（归因/回放/结算结果/跨赛季榜，spec §15.1）。单独一个 router
    # 是因为 `arena.py` 已到 830 行：复盘是独立的一族只读语义，不该挤进 SSE 那个文件。
    app.include_router(arena_insights.router, prefix=api_prefix, dependencies=gated)
    if settings.auth_test_hooks:
        # e2e 钩子：**不进策略表**（`policy.EXEMPT_PREFIXES`），默认配置下该路由 404。
        app.include_router(auth.test_hooks_router, prefix=api_prefix)

    @app.get("/", include_in_schema=False)
    def root() -> dict[str, str]:
        return {"name": "Aragon Research Terminal API", "version": __version__, "docs": "/docs"}

    # ★v15（§24.3.3）：策略表与真实路由表必须一致，否则进程起不来。
    policy.verify_against_app(app)
    return app


def _is_private_path(path: str) -> bool:
    return any(path == prefix or path.startswith(prefix + "/") for prefix in _PRIVATE_PREFIXES)


def _merge_vary(existing: str | None, extra: tuple[str, ...]) -> str:
    seen = [token.strip() for token in (existing or "").split(",") if token.strip()]
    lowered = {token.lower() for token in seen}
    for token in extra:
        if token.lower() not in lowered:
            seen.append(token)
    return ", ".join(seen)


def _apply_identity_headers(request: Request, response) -> None:  # noqa: ANN001
    """`Vary: Origin, Cookie`; `no-store` for identity-bearing families; clear a dead cookie."""
    response.headers["Vary"] = _merge_vary(response.headers.get("vary"), ("Origin", "Cookie"))
    if _is_private_path(request.url.path):
        response.headers["Cache-Control"] = "private, no-store"
    if getattr(request.state, "clear_session_cookie", False):
        deps.clear_session_cookie(response, request)


app = create_app()
