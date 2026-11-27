'use client';

import { CalendarClock, RefreshCw, Sparkles, XCircle } from 'lucide-react';
import Link from 'next/link';

import { copyBilling } from '@/lib/copy.billing';
import { fill } from '@/lib/copy';
import { cn } from '@/lib/cn';
import type { BillingEntitlement } from '@/lib/types';

import { Badge } from '../ui/Badge';
import { Button } from '../ui/Button';

export interface SubscriptionCardProps {
  entitlement: BillingEntitlement;
  onRenew: () => void;
  onChange: () => void;
  onCancel: () => void;
  busy?: boolean;
  className?: string;
}

/** 周期进度（百分比，0–100）。无周期信息时返回 `null`——不画一个假的 0%。 */
function periodProgress(entitlement: BillingEntitlement): number | null {
  if (!entitlement.periodStart || !entitlement.periodEnd) return null;
  const start = Date.parse(entitlement.periodStart);
  const end = Date.parse(entitlement.periodEnd);
  if (!Number.isFinite(start) || !Number.isFinite(end) || end <= start) return null;
  const used = Date.now() - start;
  return Math.min(100, Math.max(0, Math.round((used / (end - start)) * 100)));
}

function statusTone(status: string): 'accent' | 'warn' | 'danger' | 'neutral' {
  if (status === 'active') return 'accent';
  if (status === 'expired') return 'warn';
  if (status === 'cancelled') return 'danger';
  return 'neutral';
}

/**
 * 当前订阅卡（`/billing` 顶部）。
 *
 * 三类信息按"用户最先想知道什么"排序：**还剩多少天** → **能用多少额度** → **能做什么**。
 * 进度条用 `period_start → period_end` 的真实比例，而不是"剩余天数 / 30"：
 * 管理员开卡可能给 90 天，硬除 30 会让进度条一开始就满格。
 *
 * 到期提醒（`daysLeft <= expiryWarnDays`）用 amber 条而不是红色：它还没出问题，
 * 只是该提醒了。红色留给"已到期/已取消"。
 */
export function SubscriptionCard({
  entitlement,
  onRenew,
  onChange,
  onCancel,
  busy = false,
  className,
}: SubscriptionCardProps) {
  const s = copyBilling.subscription;
  const progress = periodProgress(entitlement);
  const isActive = entitlement.status === 'active';
  const isFree = entitlement.planId === 'free' || entitlement.status === 'none';
  const warnDays = entitlement.expiryWarnDays ?? 3;
  const showExpiryWarn = isActive && entitlement.daysLeft !== null && entitlement.daysLeft <= warnDays;

  return (
    <section
      aria-labelledby="subscription-card-title"
      className={cn(
        'rounded-[var(--radius-lg)] border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-4',
        className,
      )}
    >
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0">
          <h2 id="subscription-card-title" className="text-[12.5px] font-medium text-[var(--text-tertiary)]">
            {copyBilling.common.currentPlan}
          </h2>
          <div className="mt-1 flex flex-wrap items-center gap-2">
            <span className="text-[18px] font-semibold tracking-tight text-[var(--text-primary)]">
              {entitlement.planName}
            </span>
            <Badge tone={statusTone(entitlement.status)}>{s.status[entitlement.status as keyof typeof s.status] ?? entitlement.status}</Badge>
            <span className="text-[11.5px] text-[var(--text-tertiary)]">
              {s.source[entitlement.source as keyof typeof s.source] ?? entitlement.source}
            </span>
          </div>
        </div>

        {!isFree ? (
          <div className="flex shrink-0 flex-wrap items-center gap-2">
            <Button size="sm" variant="secondary" leadingIcon={<RefreshCw className="size-3.5" aria-hidden="true" />} onClick={onRenew} disabled={busy}>
              {s.renew}
            </Button>
            <Button size="sm" variant="accent-ghost" leadingIcon={<Sparkles className="size-3.5" aria-hidden="true" />} onClick={onChange} disabled={busy}>
              {s.change}
            </Button>
            <Button size="sm" variant="ghost" leadingIcon={<XCircle className="size-3.5" aria-hidden="true" />} onClick={onCancel} disabled={busy}>
              {s.cancel}
            </Button>
          </div>
        ) : (
          <Link
            href="/pricing"
            className="inline-flex h-8 shrink-0 items-center gap-2 rounded-[var(--radius-sm)] border border-[var(--accent)]/30 bg-[var(--accent-weak)] px-3 text-[13px] font-medium text-[var(--accent)] transition-colors hover:bg-[var(--accent)]/20"
          >
            <Sparkles className="size-3.5" aria-hidden="true" />
            {s.viewPlans}
          </Link>
        )}
      </div>

      {isFree ? (
        <p className="mt-3 text-[12px] leading-relaxed text-[var(--text-secondary)]">{s.noSubscription}</p>
      ) : (
        <>
          <dl className="mt-3 grid grid-cols-2 gap-x-4 gap-y-2 text-[12px] sm:grid-cols-4">
            <div>
              <dt className="text-[11px] text-[var(--text-tertiary)]">{copyBilling.plan.dailyReport}</dt>
              <dd className="num mt-0.5 text-[var(--text-primary)]">
                {entitlement.dailyReportLimit === -1 ? copyBilling.common.unlimited : entitlement.dailyReportLimit}
              </dd>
            </div>
            <div>
              <dt className="text-[11px] text-[var(--text-tertiary)]">{copyBilling.plan.dailyDeepAsk}</dt>
              <dd className="num mt-0.5 text-[var(--text-primary)]">
                {entitlement.dailyDeepAskLimit === -1 ? copyBilling.common.unlimited : entitlement.dailyDeepAskLimit}
              </dd>
            </div>
            <div>
              <dt className="text-[11px] text-[var(--text-tertiary)]">{s.period}</dt>
              <dd className="mt-0.5 text-[var(--text-primary)]">
                {entitlement.periodStart?.slice(0, 10) ?? copyBilling.common.none} →{' '}
                {entitlement.periodEnd?.slice(0, 10) ?? copyBilling.common.none}
              </dd>
            </div>
            <div>
              <dt className="text-[11px] text-[var(--text-tertiary)]">{copyBilling.subscription.daysLeftLabel}</dt>
              <dd className="num mt-0.5 text-[var(--text-primary)]">
                {entitlement.daysLeft === null ? copyBilling.common.none : fill(s.daysLeft, { n: entitlement.daysLeft })}
              </dd>
            </div>
          </dl>

          {progress !== null ? (
            <div
              className="mt-3 h-1.5 overflow-hidden rounded-full bg-[var(--bg-surface-3)]"
              role="progressbar"
              aria-valuenow={progress}
              aria-valuemin={0}
              aria-valuemax={100}
              aria-label={fill(s.daysLeft, { n: entitlement.daysLeft ?? 0 })}
            >
              <div className="h-full rounded-full bg-[var(--accent)]" style={{ width: `${progress}%` }} />
            </div>
          ) : null}

          {showExpiryWarn ? (
            <p
              role="status"
              className="mt-3 flex items-center gap-1.5 rounded-[var(--radius-sm)] border border-[var(--warn)]/40 bg-[var(--warn-weak)] px-2.5 py-1.5 text-[11.5px] text-[var(--warn)]"
            >
              <CalendarClock className="size-3.5 shrink-0" aria-hidden="true" />
              {entitlement.daysLeft === 0 ? s.expiresToday : fill(s.expiresWarn, { n: entitlement.daysLeft ?? 0 })}
            </p>
          ) : null}
        </>
      )}
    </section>
  );
}
