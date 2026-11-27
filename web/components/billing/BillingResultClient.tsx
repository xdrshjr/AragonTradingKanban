'use client';

import { CheckCircle2, Clock, RefreshCw, XCircle } from 'lucide-react';
import Link from 'next/link';
import { useQuery } from '@tanstack/react-query';
import { useState } from 'react';

import { billingApi } from '@/lib/billing';
import { billingErrorText, copyBilling, yuan } from '@/lib/copy.billing';
import type { BillingOrder } from '@/lib/types';

import { Badge } from '../ui/Badge';
import { Button } from '../ui/Button';
import { notify } from '../ui/Toast';

export interface BillingResultClientProps {
  outTradeNo: string;
}

/**
 * 支付结果页的客户端体（`spec §28.2.8` 第 4 条）。
 *
 * 三种结论，各有自己的视觉与出口：
 *
 * * **已支付** → 绿色、显示金额、给「去订阅中心」与「查看凭证」；
 * * **尚未确认** → amber、说明"若已付款请稍等或主动查单"、给「查单」；
 * * **已关闭/过期/失败** → 灰色、给「重新下单」。
 *
 * 「查单」是**显式用户动作**（`POST /orders/{id}/sync`），不是页面加载的副作用。
 * 这一点是 D-28-8 的核心：回跳参数可被伪造，把"访问结果页"当成"确认到账"是经典事故。
 */
export function BillingResultClient({ outTradeNo }: BillingResultClientProps) {
  const t = copyBilling.result;
  const [busy, setBusy] = useState(false);

  const order = useQuery<BillingOrder | null>({
    queryKey: ['billing', 'result', outTradeNo],
    queryFn: async () => {
      const list = await billingApi.orders({ limit: 50 });
      return list.items.find((item) => item.outTradeNo === outTradeNo) ?? null;
    },
    retry: false,
    staleTime: 0,
  });

  async function handleSync() {
    if (!order.data || busy) return;
    setBusy(true);
    try {
      const next = await billingApi.sync(order.data.id);
      await order.refetch();
      if (next.status === 'paid') notify.success(t.success);
      else notify.info(t.pendingBody);
    } catch (error) {
      notify.error(billingErrorText((error as { code?: string }).code ?? null));
    } finally {
      setBusy(false);
    }
  }

  if (order.isLoading) {
    return <p className="text-[12.5px] text-[var(--text-tertiary)]">{copyBilling.common.loading}</p>;
  }

  if (!order.data) {
    return (
      <div className="rounded-[var(--radius-lg)] border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-5 text-center">
        <p className="text-[12.5px] text-[var(--text-secondary)]">{copyBilling.checkout.notYet}</p>
        <Link
          href="/billing"
          className="mt-3 inline-flex h-8 items-center rounded-[var(--radius-sm)] bg-[var(--accent)] px-3 text-[13px] font-medium text-[var(--accent-text)]"
        >
          {t.goBilling}
        </Link>
      </div>
    );
  }

  const paid = order.data.status === 'paid';
  const dead = order.data.status === 'closed' || order.data.status === 'expired' || order.data.status === 'failed';

  return (
    <div className="rounded-[var(--radius-lg)] border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-5">
      <div className="flex items-start gap-2.5">
        {paid ? (
          <CheckCircle2 className="mt-0.5 size-5 shrink-0 text-[var(--accent)]" aria-hidden="true" />
        ) : dead ? (
          <XCircle className="mt-0.5 size-5 shrink-0 text-[var(--text-tertiary)]" aria-hidden="true" />
        ) : (
          <Clock className="mt-0.5 size-5 shrink-0 text-[var(--warn)]" aria-hidden="true" />
        )}
        <div className="min-w-0">
          <h2 className="text-[14px] font-semibold tracking-tight text-[var(--text-primary)]">
            {paid ? t.success : dead ? t.failed : t.pending}
          </h2>
          {!paid && !dead ? (
            <p className="mt-1 text-[12px] leading-relaxed text-[var(--text-secondary)]">{t.pendingBody}</p>
          ) : null}
          <dl className="mt-3 space-y-1 text-[12px]">
            <div className="flex justify-between">
              <dt className="text-[var(--text-tertiary)]">{copyBilling.checkout.plan}</dt>
              <dd className="text-[var(--text-primary)]">{order.data.planName}</dd>
            </div>
            <div className="flex justify-between">
              <dt className="text-[var(--text-tertiary)]">{copyBilling.checkout.amount}</dt>
              <dd className="num text-[var(--text-primary)]">{yuan(order.data.amountCents)}</dd>
            </div>
            <div className="flex justify-between gap-2">
              <dt className="shrink-0 text-[var(--text-tertiary)]">{copyBilling.checkout.outTradeNo}</dt>
              <dd className="num break-all text-right font-mono text-[11px] text-[var(--text-secondary)]">
                {order.data.outTradeNo}
              </dd>
            </div>
          </dl>
          <div className="mt-2">
            <Badge tone={paid ? 'accent' : dead ? 'neutral' : 'warn'}>
              {copyBilling.orders.statusLabel[order.data.status]}
            </Badge>
          </div>
        </div>
      </div>

      <div className="mt-4 flex flex-wrap items-center gap-2">
        {!paid && !dead ? (
          <Button size="sm" variant="secondary" loading={busy} leadingIcon={<RefreshCw className="size-3.5" aria-hidden="true" />} onClick={handleSync}>
            {t.sync}
          </Button>
        ) : null}
        {paid ? (
          <Link
            href={`/billing?receipt=${encodeURIComponent(order.data.id)}`}
            className="inline-flex h-7 items-center rounded-[var(--radius-sm)] border border-[var(--border-strong)] bg-[var(--bg-surface-2)] px-2.5 text-[12px] text-[var(--text-primary)]"
          >
            {t.viewReceipt}
          </Link>
        ) : null}
        {dead ? (
          <Link
            href="/pricing"
            className="inline-flex h-7 items-center rounded-[var(--radius-sm)] bg-[var(--accent)] px-2.5 text-[12px] font-medium text-[var(--accent-text)]"
          >
            {copyBilling.checkout.retryNew}
          </Link>
        ) : null}
        <Link
          href="/billing"
          className="inline-flex h-7 items-center rounded-[var(--radius-sm)] px-2.5 text-[12px] text-[var(--text-secondary)] hover:text-[var(--text-primary)]"
        >
          {t.goBilling}
        </Link>
      </div>
    </div>
  );
}
