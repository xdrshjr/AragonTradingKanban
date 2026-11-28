"""`market_extra` 的过期清理（spec §13.1；与 `billing_sweep` 同款 ticker 模式）。

两条纪律：

1. **不得**在事件循环线程上同步执行——沿用 `billing_sweep` 的教训（RV-Y14）：
   一次同步清扫会直接卡住 SSE。调用方（`main._sweep_loop`）负责 `asyncio.to_thread`。
2. 每轮独立提交、批量上限 `SWEEP_BATCH`：清理是卫生，不是事务性工作，
   一轮清不完就下一轮继续，绝不为"一次清干净"把库锁住。
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy.orm import Session

from ..logging import get_logger
from . import market_extra

logger = get_logger("market_extra")


def sweep_once(db: Session, *, now: datetime | None = None) -> dict[str, int]:
    """删掉过期行，返回 `{"expired": n}`（幂等：没有过期行就是 0）。"""
    removed = market_extra.sweep_expired(db, now=now)
    if removed:
        logger.info("market_extra 清理 %d 行", removed)
    return {"expired": removed}


__all__ = ["sweep_once"]
