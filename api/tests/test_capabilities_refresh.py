"""★A2′：能力快照的后台刷新——三条性质，缺一条就退回到"请求路径 spawn 子进程"。

这三条不是风格问题，每一条都对应一次真实的失败：
1. **必须每轮强制探测**：只按周期调用而吃缓存，会让缓存年龄在 0–2×周期 之间漂移，越过
   `CACHE_TTL_SEC`(60s) 的那一刻 `/capabilities` 依旧会自己在请求里 spawn 一次。
2. **必须跑在线程里**：API 是单 worker（架构不变量 1），`check_aragon` 最坏 30+15+30 秒的
   阻塞子进程，直接在协程里调用会卡住 SSE 心跳与 run 推进。
3. **失败要更快重试**：失败态 TTL 只有 10s，45s 一轮会让"引擎刚恢复"多瞎几十秒。
"""

from __future__ import annotations

import asyncio
import contextlib
import threading

import pytest

from app import main as main_module


@pytest.fixture()
def fast_refresh(monkeypatch):
    """把 45s / 10s 压成毫秒级，并让心跳比它更快，便于观察"事件循环有没有被堵住"。"""
    monkeypatch.setattr(main_module, "CAPABILITY_REFRESH_SECONDS", 0.01, raising=False)
    monkeypatch.setattr(main_module, "CAPABILITY_RETRY_SECONDS", 0.01, raising=False)
    return monkeypatch


def _run_loop(coro_factory, seconds: float):
    async def runner():
        task = asyncio.create_task(coro_factory(), name="probe-under-test")
        await asyncio.sleep(seconds)
        task.cancel()
        # 取消后的 `await` 必然抛 CancelledError：这是清理，不是错误。
        with contextlib.suppress(asyncio.CancelledError):
            await task

    asyncio.run(runner())


class _Probe:
    """替身：记下每次调用的 `force` 与执行线程，并在里面真阻塞一会儿。"""

    def __init__(self, block_seconds: float = 0.05) -> None:
        self.calls: list[bool] = []
        self.threads: list[str] = []
        self.block_seconds = block_seconds

    def __call__(self, force: bool = False):  # noqa: ANN001
        self.calls.append(force)
        self.threads.append(threading.current_thread().name)

        class _Capability:
            probe_ok = True

        import time

        time.sleep(self.block_seconds)  # 同步阻塞：这正是它不能在事件循环上跑的原因
        return _Capability()


def test_refresh_loop_forces_every_probe_and_runs_off_the_event_loop(fast_refresh) -> None:
    probe = _Probe()
    fast_refresh.setattr(
        "app.agent.preflight.check_aragon", probe, raising=True
    )
    _run_loop(main_module._capability_refresh_loop, 0.12)

    assert probe.calls, "刷新协程一次都没跑"
    assert all(probe.calls), f"有调用没带 force=True：{probe.calls}"
    main_thread = threading.main_thread().name
    assert all(name != main_thread for name in probe.threads), (
        f"探测跑在事件循环线程上（{probe.threads[:1]}）——这会卡住 SSE 心跳"
    )


def test_refresh_loop_keeps_the_event_loop_responsive_while_probing(fast_refresh) -> None:
    """探测阻塞 200ms 期间，心跳必须照常推进（≥2 次）。"""
    probe = _Probe(block_seconds=0.2)
    fast_refresh.setattr("app.agent.preflight.check_aragon", probe, raising=True)
    beats = {"count": 0}

    async def heartbeat() -> None:
        while True:
            await asyncio.sleep(0.01)
            beats["count"] += 1

    async def runner() -> None:
        beat_task = asyncio.create_task(heartbeat())
        probe_task = asyncio.create_task(main_module._capability_refresh_loop())
        await asyncio.sleep(0.25)  # 覆盖一整次 200ms 的阻塞探测
        beats["during"] = beats["count"]
        for task in (probe_task, beat_task):
            task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            for task in (probe_task, beat_task):
                await task

    asyncio.run(runner())
    assert probe.calls, "刷新协程一次都没跑"
    # 250ms 窗口里心跳每 10ms 一次 ≈ 20 次；若探测跑在事件循环上，这个数会掉到 1–2。
    assert beats["during"] >= 10, (
        f"探测期间心跳只跳了 {beats['during']} 次——事件循环被堵住了"
    )


def test_refresh_loop_uses_the_retry_interval_after_a_failed_probe(fast_refresh) -> None:
    """失败之后换成**重试**周期（生产 10s），而不是继续等 45s。

    构造：成功周期 10ms、重试周期 300ms、探测恒失败、总共只跑 0.55s。
      - 正确（失败走重试周期）：t≈0.01 一次、t≈0.31 一次 ⇒ 2 次；
      - 错误（失败仍走成功周期）：0.55s / 10ms ≈ 50 次。
    上下界一起断言，两个方向都堵住。
    """
    fast_refresh.setattr(main_module, "CAPABILITY_REFRESH_SECONDS", 0.01, raising=False)
    fast_refresh.setattr(main_module, "CAPABILITY_RETRY_SECONDS", 0.3, raising=False)
    calls: list[bool] = []

    def failing_probe(force: bool = False):  # noqa: ANN001
        calls.append(force)

        class _Capability:
            probe_ok = False

        return _Capability()

    fast_refresh.setattr("app.agent.preflight.check_aragon", failing_probe, raising=True)
    _run_loop(main_module._capability_refresh_loop, 0.55)

    assert 2 <= len(calls) <= 5, f"失败态的节奏不对：0.55s 内探测了 {len(calls)} 次"
