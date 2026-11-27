'use client';

import { useState } from 'react';

import { billingApi } from '@/lib/billing';
import { copyBilling, billingErrorText, yuan } from '@/lib/copy.billing';
import { cn } from '@/lib/cn';
import type { BillingOrderCreated, BillingPlan } from '@/lib/types';

import { Button } from '../ui/Button';
import { Dialog, DialogContent } from '../ui/Dialog';
import { notify } from '../ui/Toast';

export interface UpgradeDialogProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  /** 目标套餐；`null` 时对话框不渲染内容（关闭态）。 */
  plan: BillingPlan | null;
  /** 当前套餐 id：与目标相同时按钮文案是「续费」而不是「升级」。 */
  currentPlanId: string | null;
  /** 下单成功：交给调用方跳收银台。 */
  onCreated: (created: BillingOrderCreated) => void;
}

/**
 * 换套餐 / 续费的确认框。
 *
 * 为什么需要它（而不是直接下单）：换套餐会**立刻让旧套餐失效且不退款**（§28.2.6 ③）。
 * 这是一个不可逆的、涉及钱的承诺，必须有一次明确的确认，且把后果写在按钮上方。
 *
 * 同套餐时服务端会把订单改判为 `renew`（P1-8 ①），所以这里的文案也跟着变：
 * 「续费」会从旧到期日叠加，不会丢剩余天数 —— 这一点值得在界面上说清楚，
 * 否则用户会担心点一下就把剩下的 20 天清零。
 */
export function UpgradeDialog({
  open,
  onOpenChange,
  plan,
  currentPlanId,
  onCreated,
}: UpgradeDialogProps) {
  const [busy, setBusy] = useState(false);
  const isRenew = plan !== null && currentPlanId === plan.id;

  async function handleConfirm() {
    if (!plan || busy) return;
    setBusy(true);
    try {
      const created = isRenew
        ? await billingApi.createOrder({ planId: plan.id, kind: 'renew' })
        : await billingApi.changePlan(plan.id);
      onCreated(created);
      onOpenChange(false);
    } catch (error) {
      const code = (error as { code?: string }).code ?? null;
      notify.error(billingErrorText(code));
    } finally {
      setBusy(false);
    }
  }

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent
        title={isRenew ? copyBilling.plan.renew : copyBilling.plan.changePlan}
        description={plan ? `${plan.name}` : undefined}
        className="w-[min(92vw,420px)] p-5"
      >
        {plan ? (
          <>
            <h2 className="text-[14px] font-semibold tracking-tight text-[var(--text-primary)]">
              {isRenew ? copyBilling.plan.renew : copyBilling.plan.changePlan} · {plan.name}
            </h2>
            <dl className="mt-3 space-y-1.5 text-[12px]">
              <div className="flex justify-between">
                <dt className="text-[var(--text-tertiary)]">{copyBilling.checkout.amount}</dt>
                <dd className="num text-[var(--text-primary)]">{yuan(plan.priceCents)}</dd>
              </div>
              <div className="flex justify-between">
                <dt className="text-[var(--text-tertiary)]">{copyBilling.plan.column.period}</dt>
                <dd className="num text-[var(--text-primary)]">{plan.periodDays} 天</dd>
              </div>
            </dl>
            <p
              className={cn(
                'mt-3 rounded-[var(--radius-sm)] border px-2.5 py-1.5 text-[11.5px] leading-relaxed',
                isRenew
                  ? 'border-[var(--border-subtle)] bg-[var(--bg-surface-2)] text-[var(--text-secondary)]'
                  : 'border-[var(--warn)]/40 bg-[var(--warn-weak)] text-[var(--warn)]',
              )}
            >
              {isRenew
                ? '续费会在当前到期日上顺延一个周期，剩余天数不会丢失。'
                : '更换套餐会立即让当前套餐失效并重新开始一个完整周期，且不退款。'}
            </p>
            <div className="mt-4 flex justify-end gap-2">
              <Button variant="ghost" onClick={() => onOpenChange(false)} disabled={busy}>
                {copyBilling.common.cancel}
              </Button>
              <Button variant="primary" loading={busy} onClick={handleConfirm}>
                {copyBilling.plan.continueToPay}
              </Button>
            </div>
          </>
        ) : null}
      </DialogContent>
    </Dialog>
  );
}
