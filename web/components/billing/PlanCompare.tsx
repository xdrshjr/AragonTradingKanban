'use client';

import { cn } from '@/lib/cn';
import { copyBilling } from '@/lib/copy.billing';
import type { BillingPlan } from '@/lib/types';

export interface PlanCompareProps {
  plans: BillingPlan[];
  className?: string;
}

function quota(value: number): string {
  if (value === -1) return copyBilling.common.unlimited;
  if (value === 0) return copyBilling.common.none;
  return String(value);
}

function grant(plan: BillingPlan): string {
  if (plan.periodGrantReport === 0 && plan.periodGrantDeepAsk === 0) return copyBilling.common.none;
  return `${plan.periodGrantReport} / ${plan.periodGrantDeepAsk}`;
}

/**
 * 套餐对照表（`/pricing` 下半部分）。
 *
 * 移动端横向滚动是既有模式（报告表格也是这么做的）：`overflow-x-auto` + `min-w`，
 * 而不是把表格拆成卡片——对照表的价值就在于**同列可比**。
 *
 * 用真 `<table>`：屏幕阅读器能报"第 2 行第 3 列"，`div` 网格做不到。
 */
export function PlanCompare({ plans, className }: PlanCompareProps) {
  if (plans.length === 0) return null;
  const header = copyBilling.plan.column;
  return (
    <div className={cn('overflow-x-auto rounded-[var(--radius-lg)] border border-[var(--border-subtle)]', className)}>
      <table className="w-full min-w-[560px] border-collapse text-[12px]">
        <caption className="sr-only">{copyBilling.plan.compareTitle}</caption>
        <thead>
          <tr className="border-b border-[var(--border-subtle)] bg-[var(--bg-surface-2)] text-left">
            <th scope="col" className="px-3 py-2 font-medium text-[var(--text-secondary)]">
              {header.price}
            </th>
            {plans.map((plan) => (
              <th key={plan.id} scope="col" className="px-3 py-2 font-semibold text-[var(--text-primary)]">
                {plan.name}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          <tr className="border-b border-[var(--border-subtle)]/60">
            <th scope="row" className="px-3 py-2 text-left font-normal text-[var(--text-tertiary)]">
              {header.price}
            </th>
            {plans.map((plan) => (
              <td key={plan.id} className="num px-3 py-2 text-[var(--text-primary)]">
                {plan.priceCents === 0 ? copyBilling.common.free : `¥${(plan.priceCents / 100).toFixed(2)}`}
              </td>
            ))}
          </tr>
          <tr className="border-b border-[var(--border-subtle)]/60">
            <th scope="row" className="px-3 py-2 text-left font-normal text-[var(--text-tertiary)]">
              {header.dailyReport}
            </th>
            {plans.map((plan) => (
              <td key={plan.id} className="num px-3 py-2 text-[var(--text-secondary)]">
                {quota(plan.dailyReportLimit)}
              </td>
            ))}
          </tr>
          <tr className="border-b border-[var(--border-subtle)]/60">
            <th scope="row" className="px-3 py-2 text-left font-normal text-[var(--text-tertiary)]">
              {header.dailyDeepAsk}
            </th>
            {plans.map((plan) => (
              <td key={plan.id} className="num px-3 py-2 text-[var(--text-secondary)]">
                {quota(plan.dailyDeepAskLimit)}
              </td>
            ))}
          </tr>
          <tr className="border-b border-[var(--border-subtle)]/60">
            <th scope="row" className="px-3 py-2 text-left font-normal text-[var(--text-tertiary)]">
              {header.periodGrant}
            </th>
            {plans.map((plan) => (
              <td key={plan.id} className="num px-3 py-2 text-[var(--text-secondary)]">
                {grant(plan)}
              </td>
            ))}
          </tr>
          <tr>
            <th scope="row" className="px-3 py-2 text-left font-normal text-[var(--text-tertiary)]">
              {header.period}
            </th>
            {plans.map((plan) => (
              <td key={plan.id} className="num px-3 py-2 text-[var(--text-secondary)]">
                {plan.periodDays} 天
              </td>
            ))}
          </tr>
        </tbody>
      </table>
    </div>
  );
}
