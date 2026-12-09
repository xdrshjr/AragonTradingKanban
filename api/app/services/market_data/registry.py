"""Provider registry — ordered fallback with per-provider timeout (spec §9).

``DATA_PROVIDERS=akshare,yfinance,synthetic`` is tried left to right. Every
attempt is time-boxed, every failure is classified, and the winning source is
reported back on the result so the UI can say where the numbers came from.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, Generic, TypeVar

from ...config import get_settings
from ...logging import get_logger
from .base import (
    BarRow,
    BarsResult,
    FundamentalPeriod,
    NewsRow,
    ProviderError,
    ProviderErrorKind,
    ProviderIssue,
    QuoteRow,
    SymbolHit,
)

logger = get_logger("market_data")

T = TypeVar("T")


@dataclass(slots=True)
class ChainResult(Generic[T]):
    value: T
    source: str
    #: 只放**用户语言**，界面可以逐条直出（analysis.md §8.5-D′）。
    warnings: list[str] = field(default_factory=list)
    #: 链上被跳过者的结构化诊断：provider id / 分类 / 未截断原文。
    #: 它只允许在「技术详情」里展开，绝不进入页脚正文。
    issues: list[ProviderIssue] = field(default_factory=list)


#: 一个失败 kind 对应的**用户语言**。键是 ``ProviderIssue.kind``；值刻意不提
#: provider id、分类枚举与上游原文——那些都在 ``issues[].detail`` 里。
_ISSUE_NOTICES: dict[str, str] = {
    "network": "备用数据源网络不可用，已改用其他来源。",
    "ratelimit": "数据源请求过于频繁，已改用其他来源。",
    "notfound": "该数据源没有这只标的的行情。",
    "unavailable": "备用数据源暂不可用，已改用其他来源。",
    "timeout": "备用数据源响应超时，已改用其他来源。",
    "disabled": "演示数据源已按配置禁用。",
    "empty": "该数据源未返回数据。",
    "error": "备用数据源出错，已改用其他来源。",
}


def _provider_classes() -> dict[str, Callable[[], Any]]:
    from .akshare_provider import AkshareProvider
    from .synthetic_provider import SyntheticProvider
    from .yfinance_provider import YFinanceProvider

    return {
        "akshare": AkshareProvider,
        "yfinance": YFinanceProvider,
        "synthetic": SyntheticProvider,
    }


class ProviderRegistry:
    def __init__(self, timeout: float | None = None) -> None:
        settings = get_settings()
        self.chain = settings.provider_chain or ["synthetic"]
        self.allow_synthetic = settings.allow_synthetic
        self.timeout = timeout or settings.provider_timeout_sec
        classes = _provider_classes()
        self._instances: dict[str, Any] = {}
        for name in self.chain:
            factory = classes.get(name)
            if factory is None:
                logger.warning("unknown provider in DATA_PROVIDERS: %s", name)
                continue
            self._instances[name] = factory(timeout=self.timeout) if name != "synthetic" else factory()

    # ── introspection ────────────────────────────────────────────────────
    def available_providers(self) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for name, instance in self._instances.items():
            try:
                ok = bool(instance.available())
            except Exception:  # pragma: no cover - defensive
                ok = False
            out.append({"id": name, "available": ok})
        return out

    # ── core fallback loop ───────────────────────────────────────────────
    async def _try_chain(
        self,
        method: str,
        *args: Any,
        symbol_hint: str = "",
        require: str | None = None,
        timeout: float | None = None,
        **kwargs: Any,
    ) -> ChainResult[Any]:
        """`require` skips providers lacking that optional capability *silently* — not
        implementing `news` is not a fault, so it must not litter the warnings.
        `timeout` overrides the per-attempt budget for one call family.

        Two channels, two readers (§8.5-D′): every skip appends a structured
        ``ProviderIssue`` (provider id, kind, untruncated raw text) for operations
        and an ``<details>`` panel, and at most ONE sentence of user language to
        ``warnings``. Mixing them is what put `akshare: network … 当前 IP 被临时
        限流` on the chart footer.
        """
        warnings: list[str] = []
        issues: list[ProviderIssue] = []
        budget = timeout or self.timeout

        def failed(name: str, kind: str, detail: str, *, retryable: bool) -> None:
            issues.append(ProviderIssue(
                provider=name, kind=kind, detail=detail, retryable=retryable,
            ))
            # 只留第一句人话：三个源都挂时，重复三遍同一句是噪音而不是信息。
            notice = _ISSUE_NOTICES.get(kind, _ISSUE_NOTICES["error"])
            if notice not in warnings:
                warnings.append(notice)

        for name, provider in self._instances.items():
            if require is not None and not callable(getattr(provider, require, None)):
                continue
            if name == "synthetic" and not self.allow_synthetic:
                failed(name, "disabled", "ALLOW_SYNTHETIC=0", retryable=False)
                continue
            try:
                ok = await asyncio.wait_for(asyncio.to_thread(provider.available), timeout=2.0)
            except (TimeoutError, Exception):
                ok = False
            if not ok:
                # `warnings` 取自 `kind` 那一列，所以这里不拼 provider 名——
                # 同一个名字在 `issues` 里已经有了。
                failed(name, "unavailable", "依赖不可用", retryable=False)
                continue
            try:
                call = getattr(provider, method)
                value = await asyncio.wait_for(asyncio.to_thread(call, *args, **kwargs), timeout=budget)
            except TimeoutError:
                failed(name, "timeout", f"超时（>{budget:.0f}s）", retryable=True)
                logger.warning("provider %s %s timed out for %s", name, method, symbol_hint)
                continue
            except ProviderError as exc:
                failed(name, exc.kind.value, exc.detail, retryable=exc.retryable)
                if exc.kind is ProviderErrorKind.notfound and name != "synthetic":
                    # A definitive "this symbol is not here" is not worth retrying
                    # with the same question elsewhere, but another provider may
                    # still cover the market — keep walking the chain.
                    logger.info("provider %s has no data for %s", name, symbol_hint)
                continue
            except Exception as exc:  # pragma: no cover - defensive
                failed(name, "error", str(exc), retryable=False)
                logger.warning("provider %s %s failed: %s", name, method, exc)
                continue
            if value is None or (isinstance(value, list) and len(value) == 0):
                failed(name, "empty", "空结果", retryable=False)
                continue
            return ChainResult(
                value=value, source=name, warnings=warnings, issues=issues,
            )
        # 全链失败的这句只进 503 的 message 与日志：用 provider + 各自的中文原因，
        # 不用 `issue.kind` 枚举名（`timeout` / `network` 是给代码判断的，
        # 不是给人读的——同一类「协议字面量直出」的错误）。
        raise ProviderError(
            ProviderErrorKind.unavailable,
            "所有数据源都失败了: " + "; ".join(
                f"{issue.provider}: {issue.detail}" for issue in issues
            ) if issues else "数据源链为空",
            detail="; ".join(
                f"{issue.provider}: {issue.kind} {issue.detail}" for issue in issues
            ) or "数据源链为空",
        )

    # ── public API ───────────────────────────────────────────────────────
    async def search(self, query: str, limit: int = 8) -> ChainResult[list[SymbolHit]]:
        return await self._try_chain("search", query, limit, symbol_hint=query)

    async def bars(self, symbol: str, *, timeframe: str, start_ts: int, adjust: str) -> ChainResult[BarsResult]:
        result = await self._try_chain(
            "bars", symbol, timeframe=timeframe, start_ts=start_ts, adjust=adjust, symbol_hint=symbol
        )
        rows: list[BarRow] = result.value
        rows.sort(key=lambda row: row.ts)
        return ChainResult(
            value=BarsResult(
                bars=rows, source=result.source,
                warnings=result.warnings, issues=result.issues,
            ),
            source=result.source,
            warnings=result.warnings,
            issues=result.issues,
        )

    async def quote(self, symbol: str) -> ChainResult[QuoteRow]:
        return await self._try_chain("quote", symbol, symbol_hint=symbol)

    async def fundamentals(self, symbol: str, periods: int = 8) -> ChainResult[list[FundamentalPeriod]]:
        return await self._try_chain("fundamentals", symbol, periods, symbol_hint=symbol)

    async def news(self, symbol: str, limit: int = 60, since_ts: int = 0) -> ChainResult[list[NewsRow]]:
        """Headlines from the first provider that both implements `news` and has data.

        Time-boxed by `NEWS_TIMEOUT_SEC`. Not capped by `provider_timeout_sec` (spec §5.1 said
        "take the smaller"): E-RD-1..3 measured 巨潮 announcements at ≈10 s, so a 10 s cap would
        make announcements unreachable. The cap that matters is the provider's own deadline.
        """
        budget = float(getattr(get_settings(), "news_timeout_sec", 8.0))
        return await self._try_chain(
            "news", symbol, limit, since_ts, symbol_hint=symbol, require="news", timeout=budget,
        )


_registry: ProviderRegistry | None = None


def get_registry() -> ProviderRegistry:
    global _registry
    if _registry is None:
        _registry = ProviderRegistry()
    return _registry


def reset_registry() -> None:
    """Test hook: forces the next call to rebuild the chain from settings."""
    global _registry
    _registry = None
