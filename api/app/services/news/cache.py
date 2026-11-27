"""进程内 TTL 缓存（§5.9）。

只在单 worker 不变量下才是正确的；它不是持久层，重启即空，不影响可复现性
（报告文档本身已冻结）。缓存的是**抓回来的原始行**而不是 `NewsPack`：同一标的
同一天里 `as_of` 不同，聚合结果就不同。
"""

from __future__ import annotations

import time
from collections.abc import Callable
from typing import Any

_Entry = tuple[float, Any]
_store: dict[tuple[str, str], _Entry] = {}

#: 防止长期运行的进程里无界增长；资讯键是 (标的, 日期)，量级远小于这个值。
MAX_ENTRIES = 256


def get(key: tuple[str, str], ttl: float, *, clock: Callable[[], float] = time.monotonic) -> Any | None:
    entry = _store.get(key)
    if entry is None:
        return None
    stored_at, value = entry
    if clock() - stored_at > ttl:
        _store.pop(key, None)
        return None
    return value


def put(key: tuple[str, str], value: Any, *, clock: Callable[[], float] = time.monotonic) -> None:
    if len(_store) >= MAX_ENTRIES:
        oldest = min(_store, key=lambda item: _store[item][0])
        _store.pop(oldest, None)
    _store[key] = (clock(), value)


def clear() -> None:
    _store.clear()
