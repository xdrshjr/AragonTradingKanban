"""冷 / 热 `/capabilities` 计时探针（只读，不改任何数据）。

用法（在 API 主机上，以运行用户执行）::

    cd /opt/aragon-trading/api
    sudo -u aragon env HOME=/home/aragon \
      PATH=/opt/node22/bin:/usr/local/bin:/usr/bin:/bin \
      .venv/bin/python /tmp/probe_capabilities_latency.py

为什么这样测：`web/app/[symbol]/page.tsx` 在 SSR 阶段用 `api.capabilities()` 拉
`/capabilities`，客户端的硬上限是 `web/lib/api.ts:107` 的 `TIMEOUT_MS = 8000`。
只要一次**冷**请求超过 8s，SSR 的 `catch` 就走兜底字面量（`degradedReason=
'aragon_unavailable'`），顶部横幅于是显示「示例模式 · 未安装 aragon CLI」。

本脚本在**新进程**里直接调用 `/capabilities` 背后的 `_capabilities()`，
所以三处进程内缓存（`info` 60s、`doctor`/`models` 600s）都是冷的 ——
这正是「进程刚重启」或「距上次访问 > 10 分钟」时首个访客看到的路径。
"""

from __future__ import annotations

import time

from app.db.session import SessionLocal
from app.routers import capabilities as caps


def timed(label: str) -> float:
    start = time.monotonic()
    with SessionLocal() as session:
        payload = caps._capabilities(session)
    elapsed_ms = (time.monotonic() - start) * 1000.0
    aragon = payload.aragon
    print(
        f"{label:<22} {elapsed_ms:9.1f} ms   agentMode={payload.agentMode:<5} "
        f"available={aragon.available} degradedReason={aragon.degradedReason!r} "
        f"keySource={aragon.keySource} doctor={str(aragon.doctor)[:40]!r}"
    )
    return elapsed_ms


def main() -> None:
    cold = timed("cold (fresh process)")
    warm = timed("warm (caches hit)")
    print(f"\nSSR ceiling (web/lib/api.ts TIMEOUT_MS) = 8000 ms")
    print(f"cold exceeds ceiling: {cold > 8000}  (cold={cold:.0f} ms, warm={warm:.0f} ms)")


if __name__ == "__main__":
    main()
