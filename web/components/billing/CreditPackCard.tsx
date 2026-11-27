'use client';

import { Coins, Infinity as InfinityIcon, Layers } from 'lucide-react';

import { copyBilling, yuan } from '@/lib/copy.billing';
import { fill } from '@/lib/copy';
import { cn } from '@/lib/cn';
import type { BillingPlan } from '@/lib/types';

import { Badge } from '../ui/Badge';
import { Button } from '../ui/Button';

export interface CreditPackCardProps {
  pack: BillingPlan;
  /** 正在下单的额度包 id（按钮单飞：双击不该下出两张单）。 */
  pendingPlanId?: string | null;
  onSelect: (pack: BillingPlan) => void;
  disabled?: boolean;
}

/**
 * 单个额度包卡片（`/billing/recharge` 的主体）。
 *
 * **刻意不复用 `PlanCards`**（R-28-19）：订阅卡说「每日 N 次 · 30 天周期」，
 * 额度包说「一次性 N 次 · 永久有效」。两条商品线的语义相反，参数化复用只会让
 * 文案串味 —— 用户在充值页看到"每日额度"就会以为买了个按月的东西。
 *
 * 层次与套餐卡一致（名称 → 价格 → 内容 → CTA），但用 `Coins` 而不是 `Sparkles`：
 * 视觉上先分出"这是另一类商品"。
 */
export function CreditPackCard({
  pack,
  pendingPlanId = null,
  onSelect,
  disabled = false,
}: CreditPackCardProps) {
  const t = copyBilling.recharge;
  const busy = pendingPlanId === pack.id;
  const times = (n: number) => fill(t.pack.times, { n });

  return (
    <article
      data-testid="credit-pack-card"
      data-plan-id={pack.id}
      aria-labelledby={`pack-${pack.id}-name`}
      className={cn(
        'relative flex flex-col rounded-[var(--radius-lg)] border border-[var(--border-subtle)]',
        'bg-[var(--bg-surface-1)] p-4 transition-colors duration-[var(--dur-fast)]',
        'hover:border-[var(--border-strong)]',
      )}
    >
      <div className="flex items-start justify-between gap-2">
        <h3
          id={`pack-${pack.id}-name`}
          className="text-[13.5px] font-semibold tracking-tight text-[var(--text-primary)]"
        >
          {pack.name}
        </h3>
        <Badge tone="info" icon={<InfinityIcon className="size-3" aria-hidden="true" />}>
          {t.pack.forever}
        </Badge>
      </div>

      <p className="mt-3 flex items-baseline gap-1">
        <span className="num text-[22px] font-semibold leading-none tracking-tight text-[var(--text-primary)]">
          {yuan(pack.priceCents)}
        </span>
        <span className="text-[11px] text-[var(--text-tertiary)]">{t.packsTitle}</span>
      </p>

      <dl className="mt-3 flex-1 space-y-1.5 text-[11.5px] leading-relaxed">
        <div className="flex items-center justify-between gap-2">
          <dt className="text-[var(--text-tertiary)]">{t.pack.grantReport}</dt>
          <dd className="num font-medium text-[var(--text-primary)]">
            {times(pack.periodGrantReport)}
          </dd>
        </div>
        <div className="flex items-center justify-between gap-2">
          <dt className="text-[var(--text-tertiary)]">{t.pack.grantDeepAsk}</dt>
          <dd className="num font-medium text-[var(--text-primary)]">
            {times(pack.periodGrantDeepAsk)}
          </dd>
        </div>
        <div className="flex items-center gap-1.5 pt-1 text-[var(--text-secondary)]">
          <Layers className="size-3 shrink-0 text-[var(--accent)]" aria-hidden="true" />
          <span>{t.pack.stackable}</span>
        </div>
      </dl>

      {pack.features.length ? (
        <p className="mt-2 text-[11px] leading-relaxed text-[var(--text-tertiary)]">
          {pack.features.join(' · ')}
        </p>
      ) : null}

      <div className="mt-4">
        <Button
          variant="primary"
          block
          loading={busy}
          disabled={disabled || !pack.purchasable}
          leadingIcon={<Coins className="size-3.5" aria-hidden="true" />}
          onClick={() => onSelect(pack)}
        >
          {busy ? t.pack.buying : t.pack.buy}
        </Button>
      </div>
    </article>
  );
}
