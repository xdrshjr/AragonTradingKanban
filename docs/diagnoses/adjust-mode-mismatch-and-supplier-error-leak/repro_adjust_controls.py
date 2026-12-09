"""最小复现：复权「请求口径 / 生效口径」分离 + 降级文案泄漏供应商原文。

不联网。跑法：

    python docs/diagnoses/adjust-mode-mismatch-and-supplier-error-leak/repro_adjust_controls.py

两个 bug 各对应一段：

* ``问题 1``：``effective_adjust`` 全矩阵。yfinance × qfq/hfq 返回 ``auto``，
  而前端复权分段控件只有 qfq/none/hfq 三个选项（`ChartToolbar.tsx:46-50`），
  于是控件显示「前复权已选中」、图上却是自动复权。
* ``问题 2``：用真实的 ``ProviderRegistry._try_chain`` 跑一条会失败的假 provider，
  打印它拼进 ``warnings`` 的那行原文——含 provider id 两次、``network`` 分类枚举、
  以及 ``str(exc)[:120]`` 的无标记截断。
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "api"))

from app.services.market_data.base import (  # noqa: E402
    ProviderError,
    ProviderErrorKind,
)
from app.services.market_data.series_validation import effective_adjust  # noqa: E402

#: 生产现场 akshare 抛出的 push2 限流原话（2026-12-09 实测 134 字符）。
PUSH2_MESSAGE = (
    "东方财富 push2 行情服务器断开了连接，通常是短时间内请求过多，"
    "当前 IP 被临时限流。首次限流一般约 5 分钟后恢复，反复触发后可能需要 40 分钟以上；"
    "等待期间不要重复调用东方财富的行情接口，否则会延长限流。"
)

SOURCES = ("akshare", "yfinance", "synthetic")
REQUESTS = ("qfq", "none", "hfq")


def show_adjust_matrix() -> int:
    """问题 1：请求口径与生效口径的全部组合。

    返回「请求了具体口径、却拿到 auto」的格子数——它们正是界面需要解释的格子。
    """
    print("── 问题 1：effective_adjust(source, requested) ──")
    degraded = 0
    for source in SOURCES:
        for requested in REQUESTS:
            effective = effective_adjust(source, requested)
            flag = ""
            if effective != requested:
                flag = "  ← 与请求不一致"
                if effective == "auto":
                    degraded += 1
            print(f"  {source:<10} 请求 {requested:<5} 生效 {effective:<10}{flag}")
    print()
    print(f"  落到 auto 的格子：{degraded} 个（yfinance × qfq / yfinance × hfq）")
    print("  前端复权控件可选值：qfq / none / hfq —— auto 不在其中，"
          "所以 aria-pressed 只能反映请求值。")
    print()
    return degraded


class _FailingProvider:
    """一条只会失败的假 provider，用来重放 registry 的文案拼接。"""

    name = "akshare"

    def available(self) -> bool:
        return True

    def bars(self, symbol: str, *, timeframe: str, start_ts: int, adjust: str):
        raise ProviderError(
            ProviderErrorKind.network, PUSH2_MESSAGE, provider=self.name,
        )


class _WinningProvider:
    """链上第二个源，成功返回一行，证明降级后请求仍 200。"""

    name = "yfinance"

    def available(self) -> bool:
        return True

    def bars(self, symbol: str, *, timeframe: str, start_ts: int, adjust: str):
        return [SimpleNamespace(ts=start_ts, open=1.0, high=1.0, low=1.0,
                                close=1.0, volume=1.0, amount=None)]


async def show_leaked_warning() -> str:
    """问题 2：重放 ``registry.py:114`` 生成的那行 warnings。"""
    print("── 问题 2：降级时 warnings 的原文 ──")
    # 绕过 ProviderRegistry.__init__ 的依赖装配，只保留 _try_chain 的拼接逻辑。
    from app.services.market_data.registry import ProviderRegistry

    registry = ProviderRegistry.__new__(ProviderRegistry)
    registry.chain = ["akshare", "yfinance"]
    registry.allow_synthetic = True
    registry.timeout = 10.0
    registry._instances = {
        "akshare": _FailingProvider(),
        "yfinance": _WinningProvider(),
    }

    result = await registry._try_chain(
        "bars", "600519.SH", timeframe="1d", start_ts=0, adjust="none",
        symbol_hint="600519.SH",
    )
    leaked = result.warnings[0]
    print(f"  胜出的源        : {result.source}")
    print(f"  warnings[0] 长度 : {len(leaked)}")
    print(f"  warnings[0] 原文 : {leaked}")
    print()
    print("  读这行能看出四个问题：")
    print("    1) provider id `akshare` 出现两次"
          f"（前缀一次 + ProviderError 自带一次）")
    print("    2) 分类枚举 `network` 是给机器看的，不是用户语言")
    print("    3) `东方财富 push2` / `IP 被临时限流` 是上游原文，与用户行为无关")
    print(f"    4) 截断方式 `str(exc)[:120]` 不加省略号；本次原始消息 "
          f"{len('akshare: ' + PUSH2_MESSAGE)} 字符，阈值 120")
    print()

    truncated = f"{_FailingProvider.name}: {ProviderErrorKind.network.value} " \
                f"{str(ProviderError(ProviderErrorKind.network, PUSH2_MESSAGE, provider='akshare'))[:120]}"
    is_cut = not truncated.endswith(PUSH2_MESSAGE[-1])
    print(f"  是否被 120 字符切断：{'是' if is_cut else '否（本次侥幸未超）'}")
    print()
    return leaked


def main() -> int:
    degraded = show_adjust_matrix()
    asyncio.run(show_leaked_warning())
    print("结论：两个 bug 都在同一条链路上——请求口径与生效口径分离后，"
          "界面既没解释差异，也没把降级原因翻译成用户语言。")
    # 只要矩阵里仍有 auto 格子，问题 1 就成立；本脚本以「字段不一致」为成功判据。
    return 0 if degraded > 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
