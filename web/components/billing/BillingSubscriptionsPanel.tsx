'use client';

import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Ban, Pencil, Plus } from 'lucide-react';
import { useState } from 'react';

import { adminKeys } from '@/components/admin/keys';
import { AdminCard, ErrorState, TableSkeleton } from '@/components/admin/AdminPrimitives';
import { billingAdminApi, SUBSCRIPTION_STATUS_TONES } from '@/lib/billingAdmin';
import { billingErrorText, copyBilling, copyBillingAdmin } from '@/lib/copy.billing';
import { dateOnly } from '@/lib/format';
import type {
  AdminBillingSubscription,
  AdminBillingSubscriptionBody,
  AdminBillingSubscriptionPatch,
  BillingSubscriptionStatus,
} from '@/lib/types';

import { Badge } from '../ui/Badge';
import { Button } from '../ui/Button';
import { ConfirmDialog } from '../ui/ConfirmDialog';
import { Dialog, DialogContent } from '../ui/Dialog';
import { Input } from '../ui/Input';
import { NativeSelect } from '../ui/Select';
import { notify } from '../ui/Toast';

const STATUSES: BillingSubscriptionStatus[] = ['active', 'expired', 'cancelled', 'superseded', 'pending'];

/**
 * 订阅页签（`spec §28.2.9` 订阅）：管理员可增删改查用户订阅。
 *
 * 三条硬规则在服务端，前端只负责让它们"可预期"：
 *
 * * 开卡时用户已有 `active` → `409 subscription_conflict`（AC-327：**不静默覆盖**）。
 *   所以错误提示必须说清"这个人已经有生效订阅，请先编辑那一条"。
 * * 改套餐**不重发**周期赠送（幂等索引挡着）：这正是我们要的 ——
 *   "纠正一下套餐"不该变成一次免费加额度。
 * * 删除是**软取消**（保留行供审计），不是删行。
 */
export function BillingSubscriptionsPanel() {
  const queryClient = useQueryClient();
  const t = copyBillingAdmin.subscriptions;
  const [status, setStatus] = useState<string>('');
  const [query, setQuery] = useState('');
  const [creating, setCreating] = useState(false);
  const [editing, setEditing] = useState<AdminBillingSubscription | null>(null);
  const [cancelling, setCancelling] = useState<AdminBillingSubscription | null>(null);
  const [userId, setUserId] = useState('');
  const [planId, setPlanId] = useState('basic');
  const [days, setDays] = useState('');
  const [periodEnd, setPeriodEnd] = useState('');
  const [error, setError] = useState<string | null>(null);

  const filters = { status: status || null, q: query.trim() || null };
  const list = useQuery({
    queryKey: adminKeys.billingSubscriptions(filters),
    queryFn: () => billingAdminApi.subscriptions({ ...filters, limit: 50 }),
    retry: false,
  });
  const plans = useQuery({
    queryKey: adminKeys.billingPlans,
    queryFn: () => billingAdminApi.plans(),
    retry: false,
  });

  const create = useMutation({
    mutationFn: () => {
      const body: AdminBillingSubscriptionBody = {
        userId: userId.trim(),
        planId,
        days: days.trim() ? Number(days) : undefined,
      };
      return billingAdminApi.createSubscription(body);
    },
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: ['admin', 'billing'] });
      setCreating(false);
      setUserId('');
      setDays('');
      notify.success(t.created);
    },
    onError: (mutationError: unknown) =>
      setError(billingErrorText((mutationError as { code?: string }).code ?? null)),
  });

  const patch = useMutation({
    mutationFn: () => {
      if (!editing) throw new Error('no target');
      const body: AdminBillingSubscriptionPatch = {
        planId: planId !== editing.planId ? planId : undefined,
        periodEnd: periodEnd.trim() ? periodEnd.trim() : undefined,
      };
      return billingAdminApi.patchSubscription(editing.id, body);
    },
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: ['admin', 'billing'] });
      setEditing(null);
      notify.success(t.updated);
    },
    onError: (mutationError: unknown) =>
      setError(billingErrorText((mutationError as { code?: string }).code ?? null)),
  });

  const cancel = useMutation({
    mutationFn: (id: string) => billingAdminApi.cancelSubscription(id),
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: ['admin', 'billing'] });
      setCancelling(null);
      notify.success(t.cancelled);
    },
    onError: (mutationError: unknown) =>
      notify.error(billingErrorText((mutationError as { code?: string }).code ?? null)),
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
                {copyBilling.subscription.status[item]}
              </option>
            ))}
          </NativeSelect>
          <Button
            size="sm"
            variant="primary"
            leadingIcon={<Plus className="size-3.5" aria-hidden="true" />}
            onClick={() => {
              setError(null);
              setCreating(true);
            }}
          >
            {t.create}
          </Button>
        </div>
      </div>

      <AdminCard>
        <div className="overflow-x-auto">
          <table className="w-full min-w-[860px] border-collapse text-[12px]">
            <thead>
              <tr className="border-b border-[var(--border-subtle)] text-left">
                {[t.user, t.plan, t.status, t.source, t.period, t.createdAt, ''].map((label, index) => (
                  <th key={`${label}-${index}`} scope="col" className="whitespace-nowrap px-2 py-1.5 font-medium text-[var(--text-secondary)]">
                    {label}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {list.data.items.length === 0 ? (
                <tr>
                  <td colSpan={7} className="px-2 py-8 text-center text-[12px] text-[var(--text-tertiary)]">
                    {copyBilling.orders.empty}
                  </td>
                </tr>
              ) : (
                list.data.items.map((row) => (
                  <tr key={row.id} className="border-b border-[var(--border-subtle)]/60 last:border-b-0">
                    <td className="px-2 py-1.5 text-[var(--text-primary)]">
                      {row.username}
                      <span className="ml-1 font-mono text-[10.5px] text-[var(--text-tertiary)]">{row.userId.slice(0, 8)}</span>
                    </td>
                    <td className="px-2 py-1.5 text-[var(--text-secondary)]">{row.planName}</td>
                    <td className="px-2 py-1.5">
                      <Badge tone={SUBSCRIPTION_STATUS_TONES[row.status]}>{copyBilling.subscription.status[row.status]}</Badge>
                    </td>
                    <td className="px-2 py-1.5 text-[var(--text-tertiary)]">
                      {copyBilling.subscription.source[row.source as keyof typeof copyBilling.subscription.source] ?? row.source}
                    </td>
                    <td className="num whitespace-nowrap px-2 py-1.5 text-[var(--text-secondary)]">
                      {dateOnly(row.periodStart)} → {dateOnly(row.periodEnd)}
                    </td>
                    <td className="whitespace-nowrap px-2 py-1.5 text-[var(--text-tertiary)]">{dateOnly(row.createdAt)}</td>
                    <td className="whitespace-nowrap px-2 py-1.5">
                      <div className="flex items-center gap-1">
                        <Button
                          size="sm"
                          variant="ghost"
                          leadingIcon={<Pencil className="size-3" aria-hidden="true" />}
                          onClick={() => {
                            setEditing(row);
                            setPlanId(row.planId);
                            setPeriodEnd(row.periodEnd);
                            setError(null);
                          }}
                        >
                          {t.edit}
                        </Button>
                        {row.status === 'active' ? (
                          <Button
                            size="sm"
                            variant="ghost"
                            leadingIcon={<Ban className="size-3" aria-hidden="true" />}
                            onClick={() => setCancelling(row)}
                          >
                            {t.cancel}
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

      {/* 开卡 */}
      <Dialog open={creating} onOpenChange={setCreating}>
        <DialogContent title={t.createTitle} description={t.userId} className="w-[min(94vw,420px)] p-5">
          <h2 className="text-[14px] font-semibold text-[var(--text-primary)]">{t.createTitle}</h2>
          {error ? <p role="alert" className="mt-2 text-[11.5px] text-[var(--danger)]">{error}</p> : null}
          <div className="mt-3 space-y-2">
            <label className="block text-[11.5px] text-[var(--text-tertiary)]">
              {t.userId}
              <Input className="mt-1" value={userId} onChange={(event) => setUserId(event.target.value)} placeholder="usr_..." />
            </label>
            <label className="block text-[11.5px] text-[var(--text-tertiary)]">
              {t.plan}
              <NativeSelect className="mt-1 w-full" value={planId} onChange={(event) => setPlanId(event.target.value)}>
                {(plans.data?.items ?? []).map((plan) => (
                  <option key={plan.id} value={plan.id}>
                    {plan.name}（{plan.id}）
                  </option>
                ))}
              </NativeSelect>
            </label>
            <label className="block text-[11.5px] text-[var(--text-tertiary)]">
              {t.days}
              <Input className="mt-1" value={days} inputMode="numeric" placeholder={t.daysHint} onChange={(event) => setDays(event.target.value)} />
            </label>
          </div>
          <div className="mt-4 flex justify-end gap-2">
            <Button variant="ghost" onClick={() => setCreating(false)} disabled={create.isPending}>
              取消
            </Button>
            <Button variant="primary" loading={create.isPending} onClick={() => create.mutate()}>
              保存
            </Button>
          </div>
        </DialogContent>
      </Dialog>

      {/* 编辑 */}
      <Dialog open={editing !== null} onOpenChange={(open) => (open ? undefined : setEditing(null))}>
        <DialogContent title={t.editTitle} description={editing?.username} className="w-[min(94vw,420px)] p-5">
          <h2 className="text-[14px] font-semibold text-[var(--text-primary)]">{t.editTitle}</h2>
          {error ? <p role="alert" className="mt-2 text-[11.5px] text-[var(--danger)]">{error}</p> : null}
          <div className="mt-3 space-y-2">
            <label className="block text-[11.5px] text-[var(--text-tertiary)]">
              {t.plan}
              <NativeSelect className="mt-1 w-full" value={planId} onChange={(event) => setPlanId(event.target.value)}>
                {(plans.data?.items ?? []).map((plan) => (
                  <option key={plan.id} value={plan.id}>
                    {plan.name}（{plan.id}）
                  </option>
                ))}
              </NativeSelect>
            </label>
            <label className="block text-[11.5px] text-[var(--text-tertiary)]">
              {t.periodEnd}
              <Input className="mt-1" value={periodEnd} onChange={(event) => setPeriodEnd(event.target.value)} />
            </label>
            <p className="text-[11px] text-[var(--text-tertiary)]">改套餐不会重发周期赠送额度（幂等索引会挡住重复发放）。</p>
          </div>
          <div className="mt-4 flex justify-end gap-2">
            <Button variant="ghost" onClick={() => setEditing(null)} disabled={patch.isPending}>
              取消
            </Button>
            <Button variant="primary" loading={patch.isPending} onClick={() => patch.mutate()}>
              保存
            </Button>
          </div>
        </DialogContent>
      </Dialog>

      <ConfirmDialog
        open={cancelling !== null}
        onOpenChange={(open) => (open ? undefined : setCancelling(null))}
        title={t.cancelTitle}
        description={t.cancelConfirm}
        confirmLabel={t.cancel}
        tone="danger"
        loading={cancel.isPending}
        onConfirm={() => {
          if (cancelling) cancel.mutate(cancelling.id);
        }}
      />
    </div>
  );
}
