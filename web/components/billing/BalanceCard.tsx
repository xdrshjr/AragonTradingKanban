'use client';

import { Wallet } from 'lucide-react';
import { useState } from 'react';

import { copyBilling } from '@/lib/copy.billing';
import { cn } from '@/lib/cn';
import type { BillingBalance } from '@/lib/types';

import { Button } from '../ui/Button';
import { SkeletonBlock } from '../ui/Skeleton';

export interface BalanceCardProps {
  /** 余额数据；`undefined` = 加载中，`null` = 取失败（都渲染成安静的降级态）。 */
  balance: BillingBalance | null | undefined;
  loading?: boolean;
  /** 「查看明细」的展开器由宿主控制（它可能要拉一次额外的数据）。 */
  onShowDetails?: () => void;
  className?: string;
}

/**
 * 余额卡（`/billing` 与 `/billing/recharge` 共用，★v4 / P1-8）。
 *
 * **它是"充值完能看见东西"的唯一反馈。** `EntitlementOut` 里没有任何 bonus 字段，
 * 所以这张卡的数据只能来自 `GET /billing/balance` —— 没有那条接口时，
 * 这张卡只能显示硬编码的 0，等于充值之后什么都没有发生。
 *
 * 两个数字的语义必须写清（否则用户会把它当"今天还能用几次"）：
 * 它是 `source='bonus'` 池（**一次性买来的、跨天保留的**额度），
 * 不含当日套餐额度。所以标题是「当前余额」而不是「剩余额度」。
 */
export function BalanceCard({ balance, loading = false, onShowDetails, className }: BalanceCardProps) {
  const t = copyBilling.recharge.balance;
  const [open, setOpen] = useState(false);

  if (loading) {
    return (
      <section aria-label={t.title} className={cn('space-y-2', className)}>
        <SkeletonBlock className="h-[96px]" />
      </section>
    );
  }

  // 取失败与空余额都走进同一个"安静"的降级态：这不值得一条错误横幅，
  // 余额读不到不该盖住整页（订阅卡与订单历史仍然可用）。
  const report = balance?.report ?? 0;
  const deepAsk = balance?.deepAsk ?? 0;
  const empty = report <= 0 && deepAsk <= 0;

  return (
    <section
      data-testid="balance-card"
      aria-labelledby="balance-card-title"
      className={cn(
        'rounded-[var(--radius-lg)] border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-4',
        className,
      )}
    >
      <div className="flex items-center justify-between gap-2">
        <h2
          id="balance-card-title"
          className="flex items-center gap-1.5 text-[12.5px] font-semibold tracking-tight text-[var(--text-primary)]"
        >
          <Wallet className="size-3.5 text-[var(--accent)]" aria-hidden="true" />
          {t.title}
        </h2>
        {onShowDetails && !empty ? (
          <Button
            size="sm"
            variant="ghost"
            onClick={() => {
              setOpen(!open);
              onShowDetails();
            }}
            aria-expanded={open}
          >
            {t.details}
          </Button>
        ) : null}
      </div>

      {empty ? (
        <div className="mt-2">
          <p className="text-[12px] text-[var(--text-secondary)]">{t.empty}</p>
          <p className="mt-0.5 text-[11px] text-[var(--text-tertiary)]">{t.emptyBody}</p>
        </div>
      ) : (
        <dl className="mt-3 grid grid-cols-2 gap-x-4">
          <div>
            <dt className="text-[11px] text-[var(--text-tertiary)]">{t.report}</dt>
            <dd className="num mt-0.5 text-[18px] font-semibold leading-none text-[var(--text-primary)]">
              {report}
            </dd>
          </div>
          <div>
            <dt className="text-[11px] text-[var(--text-tertiary)]">{t.deepAsk}</dt>
            <dd className="num mt-0.5 text-[18px] font-semibold leading-none text-[var(--text-primary)]">
              {deepAsk}
            </dd>
          </div>
        </dl>
      )}

      {open && balance?.byReason.length ? (
        <table className="mt-3 w-full text-[11.5px]">
          <caption className="sr-only">{t.detailsTitle}</caption>
          <thead>
            <tr className="text-[10.5px] text-[var(--text-tertiary)]">
              <th scope="col" className="pb-1 text-left font-medium">
                {t.reason}
              </th>
              <th scope="col" className="pb-1 text-right font-medium">
                {t.amount}
              </th>
            </tr>
          </thead>
          <tbody>
            {balance.byReason.map((row) => (
              <tr key={`${row.reason}:${row.resource}`} className="border-t border-[var(--border-subtle)]/60">
                <td className="py-1 text-[var(--text-secondary)]">
                  {t.reasonLabel[row.reason as keyof typeof t.reasonLabel] ?? row.reason}
                  <span className="ml-1 text-[10.5px] text-[var(--text-tertiary)]">
                    {row.resource === 'deep_ask' ? copyBilling.plan.dailyDeepAsk : copyBilling.plan.dailyReport}
                  </span>
                </td>
                <td className="num py-1 text-right text-[var(--text-primary)]">{row.amount}</td>
              </tr>
            ))}
          </tbody>
        </table>
      ) : null}
    </section>
  );
}
