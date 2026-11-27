"""计费域写 `quota_ledger` 的唯一入口（spec §28.4.1-E，P1-14）。

**两条规则分开写，因为它们不能用同一个 `source`：**

| 场景 | `reason` | `source` | 为什么 |
| --- | --- | --- | --- |
| **充值**（买断额度，`kind='credit'`） | `credit_purchase` | **`bonus`** | 买来的额度应当跨天持久、永不过期。
`bonus` 在 `_balance()` 里是全时段累计池（无 `day_key` 过滤），正是这个语义 |
全时段累计池（无 `day_key` 过滤），正是这个语义 |
| **周期赠送**（套餐每周期送 N） | `plan_grant` | **`daily`**（`delta=+N`） | 写 `bonus` 会与上一周期余量
**累加且永不过期**：续费 12 次就攒出 12×N，等于把"按月订阅"变成永久囤积，周期定价模型直接失效 |

选 `daily` 而不新增一个 `source` 枚举值，是因为 `source='daily'` 的**正** delta 行是既有引擎
本来就支持的写法（`_balance()` 的 `used_today` 是 `daily` 负数之和取反；
`reconcile_refunds()` 也在写 `delta=+1` 的 `source=charge.source` 行）。
所以 `_balance()` / `_remaining()` / 全部既有路径**零改动**就能看到赠送额度。

`day_key` 取**发放当天**（`_today(now)`），不是 `period_end`：`daily` 行的作用域就是它自己那一天，
写 `period_end` 会让赠送额"未来某一天"才生效，而用户当天看不到。

幂等由 `ux_quota_purchase_reason`（`ref_id` + `reason` + `resource` 三元组的
部分唯一索引）保证：一次发放要写 report 与 deep_ask 两行，它们共享同一个 `ref_id`
与 `reason`，所以 `resource` 必须参与唯一性判定（实施期发现的方案缺陷 I-28-1）。

`ref_id` 一律用**订单 id**：周期赠送用它，才能让「同套餐续费」的第二个周期正常
发放（续费复用同一行订阅，用订阅 id 会被唯一索引当成重复而整组挡掉）。
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db.base import iso
from ..logging import get_logger
from ..models import QuotaLedger
from ..models.quota import PURCHASE_REASONS
from ..security import clock

logger = get_logger("billing.grants")

#: 周期赠送的 `reason`。与迁移 `0013_billing` 的索引谓词逐字一致。
REASON_PLAN_GRANT = "plan_grant"
#: 充值的 `reason`。
REASON_CREDIT_PURCHASE = "credit_purchase"


def _today(now: datetime) -> str:
    """`QUOTA_TZ` 下的当日 key（与 `quota_service._today` 同一口径）。"""
    return clock.local_day_key(now, settings_service_tz())


def settings_service_tz() -> str:
    """`quota_tz` 的唯一读取点（避免本模块 import `config` 两次走不同路径）。"""
    from ..config import get_settings

    return get_settings().quota_tz


def _already_granted(db: Session, ref_id: str, reason: str, resource: str) -> bool:
    """该 `(ref_id, reason, resource)` 是否已发放过（幂等预检）。

    **`resource` 必须参与判定**：一次发放要写 report 与 deep_ask **两行**，它们共享同一个
    `ref_id` 与 `reason`。若这里只按 `(ref_id, reason)` 判，写完第一行后第二行就会被自己
    的预检挡掉 —— 周期赠送永远只发一半，而且 `rowcount` 看起来"成功"。
    唯一索引 `ux_quota_purchase_reason` 同样是三元组（同名同谓词，见 `models/quota.py`），
    两边必须一致。

    真正兜底的是那个部分唯一索引；这个预检只是让"第二次进来"变成一次便宜的 SELECT，
    而不是靠捕获 `IntegrityError` 去猜是哪个约束炸了。
    """
    statement = (
        select(QuotaLedger.id)
        .where(
            QuotaLedger.ref_id == ref_id,
            QuotaLedger.reason == reason,
            QuotaLedger.resource == resource,
        )
        .limit(1)
    )
    return db.execute(statement).scalar_one_or_none() is not None


def _write(
    db: Session,
    *,
    user_id: str,
    resource: str,
    delta: int,
    reason: str,
    source: str,
    day_key: str,
    ref_id: str,
    note: str | None,
    now: datetime,
) -> bool:
    """写一行 ledger。返回是否真的写入（重复则 `False`）。**调用方负责提交**。"""
    if delta == 0:
        return False
    if _already_granted(db, ref_id, reason, resource):
        # 该资源的这一笔已经发过：跳过它（但**不影响**另一个 resource 那一行）。
        return False
    db.add(
        QuotaLedger(
            user_id=user_id,
            resource=resource,
            delta=int(delta),
            reason=reason,
            source=source,
            day_key=day_key,
            ref_id=ref_id,
            actor_id=None,
            note=(note or "")[:120] or None,
            created_at=iso(now),
        )
    )
    db.flush()
    return True


def grant_period_credits(
    db: Session,
    *,
    user_id: str,
    idempotency_ref: str,
    report_credits: int,
    deep_ask_credits: int,
    now: datetime | None = None,
    note: str | None = None,
) -> int:
    """周期赠送：写 `source='daily'` 的**正** delta 行（P1-14 的核心规则）。

    会随 `day_key` 天然翻页失效，所以"连付两个周期"不会累加（AC-307b）。

    Args:
        db: 请求级会话。
        user_id: 受益人。
        idempotency_ref: 幂等的 `ref_id`。周期赠送必须传**订单 id**（每个周期一张单），
            传订阅 id 会让同套餐续费的第二周期被唯一索引挡掉（评审 I-28-3）。
        report_credits: 本周期赠送的报告次数。
        deep_ask_credits: 本周期赠送的深度追问次数。
        now: 当前时刻，默认 `clock.now()`。
        note: 备注（写入 ledger 的 `note`）。

    Returns:
        实际写入的行数（`0` 表示已发过或额度为 0）。调用方负责提交。
    """
    moment = now or clock.now()
    day_key = _today(moment)
    written = 0
    for resource, amount in (("report", report_credits), ("deep_ask", deep_ask_credits)):
        if _write(
            db,
            user_id=user_id,
            resource=resource,
            delta=int(amount),
            reason=REASON_PLAN_GRANT,
            # ★关键：daily 而不是 bonus（P1-14）。
            source="daily",
            day_key=day_key,
            ref_id=idempotency_ref,
            note=note,
            now=moment,
        ):
            written += 1
    if written:
        logger.info(
            "周期赠送已发放 user_id=%s ref=%s report=%s deep=%s",
            user_id,
            idempotency_ref,
            report_credits,
            deep_ask_credits,
        )
    return written


def grant_credits(
    db: Session,
    *,
    user_id: str,
    order_id: str,
    report_credits: int,
    deep_ask_credits: int,
    now: datetime | None = None,
    note: str | None = None,
) -> int:
    """充值：写 `source='bonus'` 的行（跨天保留，AC-307c）。

    实现为 **两条** `quota_ledger` 行（report / deep_ask 各一条），而不是新增资源类型 ——
    这样 `_balance()` / `_remaining()` / 全部既有路径零改动就能看到充值额度。

    Args:
        db: 请求级会话。
        user_id: 受益人。
        order_id: 幂等键（`ref_id`）。
        report_credits: 本次充值买到的报告次数。
        deep_ask_credits: 本次充值买到的深度追问次数。
        now: 当前时刻，默认 `clock.now()`。
        note: 备注。

    Returns:
        实际写入的行数。调用方负责提交。
    """
    moment = now or clock.now()
    day_key = _today(moment)
    written = 0
    for resource, amount in (("report", report_credits), ("deep_ask", deep_ask_credits)):
        if _write(
            db,
            user_id=user_id,
            resource=resource,
            delta=int(amount),
            reason=REASON_CREDIT_PURCHASE,
            # 充值写 bonus：买来的额度不该在午夜蒸发。
            source="bonus",
            day_key=day_key,
            ref_id=order_id,
            note=note,
            now=moment,
        ):
            written += 1
    if written:
        logger.info(
            "充值额度已发放 user_id=%s order=%s report=%s deep=%s",
            user_id,
            order_id,
            report_credits,
            deep_ask_credits,
        )
    return written


def revoke_for_order(db: Session, *, order_id: str, now: datetime | None = None) -> int:
    """退款时撤销该订单发放的额度（P2-4：**只**撤销本单发放的那一笔）。

    不回溯扣减"已消费掉的周期赠送"：`_remaining()` 用 `max(0, bonus)` 兜住，
    但账本会出现负 bonus 行，那对排查毫无帮助。§28.9-1 的处置是"退款只改订阅与订单状态"，
    所以本函数只在**充值**订单退款时写一笔反向的 `admin_revoke` 行 —— 订阅退款的权益
    随订阅状态失效即可，不需要动账本。

    Args:
        db: 请求级会话。
        order_id: 订单 id（也是 `credit_purchase` 行的 `ref_id`）。
        now: 当前时刻。

    Returns:
        写入的反向行数。
    """
    moment = now or clock.now()
    granted = list(
        db.execute(
            select(QuotaLedger).where(
                QuotaLedger.ref_id == order_id,
                QuotaLedger.reason == REASON_CREDIT_PURCHASE,
            )
        ).scalars()
    )
    written = 0
    for row in granted:
        if row.delta <= 0:
            continue
        db.add(
            QuotaLedger(
                user_id=row.user_id,
                resource=row.resource,
                delta=-int(row.delta),
                reason="admin_revoke",
                source=row.source,
                day_key=_today(moment),
                ref_id=order_id,
                actor_id=None,
                note="退款撤销充值额度"[:120],
                created_at=iso(moment),
            )
        )
        written += 1
    if written:
        db.flush()
    return written


__all__ = [
    "PURCHASE_REASONS",
    "REASON_CREDIT_PURCHASE",
    "REASON_PLAN_GRANT",
    "grant_credits",
    "grant_period_credits",
    "revoke_for_order",
]
