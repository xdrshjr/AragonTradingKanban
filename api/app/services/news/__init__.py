"""资讯域（research-report-depth §5）：抓取、清洗、去重、分类、聚合与 `news.md`。

唯一入口是 `build_news_pack`。它**永不抛**：任何失败都折算成 `NewsPack.unavailable(reason)`，
章节据此渲染“本次未获得资讯”——资讯失败不使 run 失败，也不消耗重试额度（§5.9）。
向外部服务发出的请求只含标的代码，不含用户、会话或报告内容。
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from ...config import get_settings
from ...logging import get_logger
from ..market_data.base import NewsRow, ProviderError
from ..market_data.registry import get_registry
from . import cache
from .models import REASONS, VERSION, NewsItem, NewsPack
from .pack import assemble_pack, iso_utc

__all__ = ["REASONS", "VERSION", "NewsItem", "NewsPack", "assemble_pack", "build_news_pack"]

logger = get_logger("news")
FETCH_LIMIT = 60


async def _fetch(
    symbol: str, as_of: datetime, window_days: int, ttl: float, force: bool,
) -> tuple[list[NewsRow], str]:
    key = (symbol, as_of.date().isoformat())
    if not force and (hit := cache.get(key, ttl)) is not None:
        return hit
    since_ts = int(as_of.timestamp()) - window_days * 86400
    result = await get_registry().news(symbol, FETCH_LIMIT, since_ts)
    cache.put(key, (result.value, result.source))
    return result.value, result.source


def _failure_reason(exc: BaseException) -> str:
    if isinstance(exc, TimeoutError) or "超时" in str(exc):
        return "timeout"
    return "no_data" if isinstance(exc, ProviderError) else "error"


async def build_news_pack(symbol: str, *, market: str, as_of: datetime, force: bool = False) -> NewsPack:
    settings: Any = get_settings()
    stamp = iso_utc(as_of)
    if not getattr(settings, "news_enabled", True):
        return NewsPack.unavailable("disabled", as_of=stamp)
    window = int(getattr(settings, "news_window_days", 30))
    ttl = float(getattr(settings, "news_cache_ttl_sec", 900))
    try:
        rows, source = await _fetch(symbol, as_of, window, ttl, force)
        return assemble_pack(
            rows, source=source, market=market, as_of=as_of, window_days=window,
            keep=int(getattr(settings, "news_keep", 10)),
        )
    except Exception as exc:  # noqa: BLE001 - 资讯失败永不使 run 失败（§5.9）
        reason = _failure_reason(exc)
        logger.warning("news unavailable symbol=%s reason=%s detail=%s", symbol, reason, str(exc)[:160])
        return NewsPack.unavailable(reason, as_of=stamp)
