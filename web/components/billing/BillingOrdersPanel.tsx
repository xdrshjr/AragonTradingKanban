'use client';

import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { BadgeCheck, RefreshCw, Undo2 } from 'lucide-react';
import { useState } from 'react';

import { adminKeys } from '@/components/admin/keys';
import { AdminCard, ErrorState, TableSkeleton } from '@/components/admin/AdminPrimitives';
import { billingAdminApi, ORDER_STATUS_TONES } from '@/lib/billingAdmin';
import { billingErrorText, copyBilling, copyBillingAdmin, yuan } from '@/lib/copy.billing';
import { dateTime } from '@/lib/format';
import type { AdminBillingOrder, BillingOrderStatus } from '@/lib/types';

import { Badge } from '../ui/Badge';
import { Button } from '../ui/Button';
import { ConfirmDialog } from '../ui/ConfirmDialog';
import { Input } from '../ui/Input';
import { NativeSelect } from '../ui/Select';
import { notify } from '../ui/Toast';

const STATUSES: BillingOrderStatus[] = ['created', 'pending', 'paid', 'failed', 'expired', 'refunded', 'closed'];

/**
 * 订单页签（`spec §28.2.9` 订单）：状态筛选 + 游标分页 + 三个行内动作。
 *
 * 三个动作的语义差别必须在界面上说清（它们都涉及钱）：
 *
 * * **标记已支付** = 对账兜底。它走与 `notify` 完全相同的 `apply_payment`，
 *   所以会**立刻发放权益**。这是唯一一个"点一下就让用户拿到东西"的按钮，必须二次确认。
 * * **标记已退款** = 只改状态 + 撤销权益，**不打款**（钱要在 Zpay 商户后台手工退）。
 *   用户最容易误解的就是这一点，所以确认文案里直接写了。
 * * **查单** 不在后台：它对用户侧才是必要动作（`POST /billing/orders/{id}/sync`），
 *   后台的清扫（`sweep_once`）每小时已经自动做过。
 */
export function BillingOrdersPanel() {
  const queryClient = useQueryClient();
  const t = copyBillingAdmin.orders;
  const [status, setStatus] = useState('');
  const [query, setQuery] = useState('');
  const [marking, setMarking] = useState<AdminBillingOrder | null>(null);
  const [refunding, setRefunding] = useState<AdminBillingOrder | null>(null);

  const filters = { status: status || null, q: query.trim() || null };
  const list = useQuery({
    queryKey: adminKeys.billingOrders(filters),
    queryFn: () => billingAdminApi.orders({ ...filters, limit: 50 }),
    retry: false,
  });

  const markPaid = useMutation({
    mutationFn: (orderId: string) => billingAdminApi.markPaid(orderId),
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: ['admin', 'billing'] });
      setMarking(null);
      notify.success(t.markedPaid);
    },
    onError: (error: unknown) => notify.error(billingErrorText((error as { code?: string }).code ?? null)),
  });

  const refund = useMutation({
    mutationFn: (orderId: string) => billingAdminApi.refund(orderId),
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: ['admin', 'billing'] });
      setRefunding(null);
      notify.success(t.refunded);
    },
    onError: (error: unknown) => notify.error(billingErrorText((error as { code?: string }).code ?? null)),
  });

  if (list.isLoading) return <TableSkeleton rows={6} />;
  if (list.isError || !list.data) {
    return <ErrorState error={list.error} onRetry={() => void list.refetch()} />;
  }

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 className="text-[12.5px] font-semibold text-[var(--text-primary)]">{t.title}</h2>
        <div className="flex flex-wrap items-center gap-2">
          <Input
            className="h-7 w-[180px] text-[12px]"
            placeholder={t.search}
            value={query}
            onChange={(event) => setQuery(event.target.value)}
          />
          <NativeSelect
            className="h-7 text-[12px]"
            value={status}
            aria-label={t.filterStatus}
            onChange={(event) => setStatus(event.target.value)}
          >
            <option value="">{t.filterStatus}</option>
            {STATUSES.map((item) => (
              <option key={item} value={item}>
                {copyBilling.orders.statusLabel[item]}
              </option>
            ))}
          </NativeSelect>
          <Button size="sm" variant="ghost" leadingIcon={<RefreshCw className="size-3.5" aria-hidden="true" />} onClick={() => void list.refetch()}>
            {copyBilling.common.retry}
          </Button>
        </div>
      </div>

      <AdminCard>
        <div className="overflow-x-auto">
          <table className="w-full min-w-[1020px] border-collapse text-[12px]">
            <thead>
              <tr className="border-b border-[var(--border-subtle)] text-left">
                {[t.outTradeNo, t.user, t.plan, t.kind, t.amount, t.paidAmount, t.status, t.applied, t.createdAt, ''].map(
                  (label, index) => (
                    <th key={`${label}-${index}`} scope="col" className="whitespace-nowrap px-2 py-1.5 font-medium text-[var(--text-secondary)]">
                      {label}
                    </th>
                  ),
                )}
              </tr>
            </thead>
            <tbody>
              {list.data.items.length === 0 ? (
                <tr>
                  <td colSpan={10} className="px-2 py-8 text-center text-[12px] text-[var(--text-tertiary)]">
                    {copyBilling.orders.empty}
                  </td>
                </tr>
              ) : (
                list.data.items.map((order) => (
                  <tr key={order.id} className="border-b border-[var(--border-subtle)]/60 last:border-b-0">
                    <td className="num px-2 py-1.5 font-mono text-[11px] text-[var(--text-tertiary)]">{order.outTradeNo}</td>
                    <td className="px-2 py-1.5 text-[var(--text-primary)]">{order.username}</td>
                    <td className="px-2 py-1.5 text-[var(--text-secondary)]">{order.planName}</td>
                    <td className="px-2 py-1.5 text-[var(--text-tertiary)]">{copyBilling.orders.kindLabel[order.kind]}</td>
                    <td className="num px-2 py-1.5 text-[var(--text-primary)]">{yuan(order.amountCents)}</td>
                    <td className="num px-2 py-1.5 text-[var(--text-secondary)]">
                      {order.paidCents === null ? '—' : yuan(order.paidCents)}
                    </td>
                    <td className="px-2 py-1.5">
                      <Badge tone={ORDER_STATUS_TONES[order.status]}>{copyBilling.orders.statusLabel[order.status]}</Badge>
                    </td>
                    <td className="px-2 py-1.5">
                      <Badge tone={order.applied ? 'accent' : 'neutral'}>{order.applied ? t.appliedYes : t.appliedNo}</Badge>
                    </td>
                    <td className="whitespace-nowrap px-2 py-1.5 text-[var(--text-tertiary)]">{dateTime(order.createdAt)}</td>
                    <td className="whitespace-nowrap px-2 py-1.5">
                      <div className="flex items-center gap-1">
                        {order.status !== 'paid' && order.status !== 'refunded' ? (
                          <Button
                            size="sm"
                            variant="ghost"
                            leadingIcon={<BadgeCheck className="size-3" aria-hidden="true" />}
                            onClick={() => setMarking(order)}
                          >
                            {t.markPaid}
                          </Button>
                        ) : null}
                        {order.status === 'paid' ? (
                          <Button
                            size="sm"
                            variant="ghost"
                            leadingIcon={<Undo2 className="size-3" aria-hidden="true" />}
                            onClick={() => setRefunding(order)}
                          >
                            {t.refund}
                          </Button>
                        ) : null}
                      </div>
                    </td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
      </AdminCard>

      <ConfirmDialog
        open={marking !== null}
        onOpenChange={(open) => (open ? undefined : setMarking(null))}
        title={t.markPaidTitle}
        description={t.markPaidConfirm}
        confirmLabel={t.markPaid}
        tone="primary"
        loading={markPaid.isPending}
        onConfirm={() => {
          if (marking) markPaid.mutate(marking.id);
        }}
      />

      <ConfirmDialog
        open={refunding !== null}
        onOpenChange={(open) => (open ? undefined : setRefunding(null))}
        title={t.refundTitle}
        description={t.refundConfirm}
        confirmLabel={t.refund}
        tone="danger"
        loading={refund.isPending}
        onConfirm={() => {
          if (refunding) refund.mutate(refunding.id);
        }}
      />
    </div>
  );
}
