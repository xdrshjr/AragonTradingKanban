'use client';

import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Pencil, Plus, Trash2 } from 'lucide-react';
import { useState } from 'react';

import { adminKeys } from '@/components/admin/keys';
import { AdminCard, ErrorState, TableSkeleton } from '@/components/admin/AdminPrimitives';
import { billingAdminApi } from '@/lib/billingAdmin';
import { billingErrorText, centsToYuanText, copyBillingAdmin, yuan } from '@/lib/copy.billing';
import type { AdminBillingPlan, AdminBillingPlanBody, AdminBillingPlanPatch } from '@/lib/types';

import { Badge } from '../ui/Badge';
import { Button } from '../ui/Button';
import { ConfirmDialog } from '../ui/ConfirmDialog';
import { Dialog, DialogContent } from '../ui/Dialog';
import { Input } from '../ui/Input';
import { notify } from '../ui/Toast';

interface PlanDraft {
  name: string;
  kind: 'plan' | 'credit';
  tier: string;
  price: string;
  periodDays: string;
  dailyReport: string;
  dailyDeepAsk: string;
  grantReport: string;
  grantDeepAsk: string;
  features: string;
  sortOrder: string;
  isActive: boolean;
}

const EMPTY: PlanDraft = {
  name: '',
  kind: 'plan',
  tier: '1',
  price: '0.10',
  periodDays: '30',
  dailyReport: '20',
  dailyDeepAsk: '50',
  grantReport: '0',
  grantDeepAsk: '0',
  features: '',
  sortOrder: '0',
  isActive: true,
};

function draftOf(plan: AdminBillingPlan): PlanDraft {
  return {
    name: plan.name,
    kind: plan.kind,
    tier: String(plan.tier),
    price: centsToYuanText(plan.priceCents),
    periodDays: String(plan.periodDays),
    dailyReport: String(plan.dailyReportLimit),
    dailyDeepAsk: String(plan.dailyDeepAskLimit),
    grantReport: String(plan.periodGrantReport),
    grantDeepAsk: String(plan.periodGrantDeepAsk),
    features: plan.features.join('\n'),
    sortOrder: String(plan.sortOrder),
    isActive: plan.isActive,
  };
}

/** `"0.10"` → `10`。非法输入返回 `null`，由调用方提示 —— 绝不静默当 0（那会变成免费）。 */
function toCents(text: string): number | null {
  const trimmed = text.trim();
  if (!/^\d{1,9}(\.\d{0,2})?$/.test(trimmed)) return null;
  const [whole, fraction = ''] = trimmed.split('.');
  return Number(whole) * 100 + Number((fraction + '00').slice(0, 2));
}

function toInt(text: string, fallback: number): number {
  const value = Number(text.trim());
  return Number.isFinite(value) ? Math.trunc(value) : fallback;
}

/**
 * 套餐页签（`spec §28.2.9` 套餐）。
 *
 * 三条容易做错的地方：
 *
 * * **价格用元输入、分存储**：管理员想的是"0.1 元"，库里是 `10` 分。转换只在这个组件里做一次，
 *   且非法输入**返回 `null` 而不是 0** —— 静默当 0 会把一个付费套餐变成免费（D-28-1）。
 * * **`free` 的三个字段禁用**：它不可改名/改价/下架（`422 free_plan_locked`）。
 *   前端先把控件禁掉，比让用户点完才看到错误好；但服务端仍然拦（那才是控制点）。
 * * **删除恒软下架**：确认框里说清"历史订单与凭证的快照一字不变"，
 *   否则管理员会以为删掉套餐会让老用户的凭证变成空白。
 */
export function BillingPlansPanel() {
  const queryClient = useQueryClient();
  const [editorOpen, setEditorOpen] = useState(false);
  const [editing, setEditing] = useState<AdminBillingPlan | null>(null);
  const [draft, setDraft] = useState<PlanDraft>(EMPTY);
  const [deleting, setDeleting] = useState<AdminBillingPlan | null>(null);
  const [error, setError] = useState<string | null>(null);

  const t = copyBillingAdmin.plans;

  const plans = useQuery({
    queryKey: adminKeys.billingPlans,
    queryFn: () => billingAdminApi.plans(),
    retry: false,
  });

  const save = useMutation({
    mutationFn: async () => {
      const priceCents = toCents(draft.price);
      if (priceCents === null) throw Object.assign(new Error('bad price'), { code: 'invalid_setting' });
      if (!draft.name.trim()) throw Object.assign(new Error('bad name'), { code: 'invalid_setting' });
      const features = draft.features
        .split('\n')
        .map((line) => line.trim())
        .filter(Boolean);
      const body: AdminBillingPlanBody = {
        name: draft.name.trim(),
        // `kind` 只在**新建**时决定；PATCH 不改它（改类型等于换一种商品，
        // 而历史订单的快照与已发放的额度都指着旧语义）。
        kind: draft.kind,
        tier: toInt(draft.tier, 0),
        priceCents,
        periodDays: toInt(draft.periodDays, 30),
        dailyReportLimit: toInt(draft.dailyReport, 0),
        dailyDeepAskLimit: toInt(draft.dailyDeepAsk, 0),
        periodGrantReport: toInt(draft.grantReport, 0),
        periodGrantDeepAsk: toInt(draft.grantDeepAsk, 0),
        features,
        isActive: draft.isActive,
        sortOrder: toInt(draft.sortOrder, 0),
      };
      if (editing) {
        // `kind` 只在**新建**时决定：改类型等于换一种商品，而历史订单的快照与
        // 已发放的额度都指着旧语义。所以 PATCH 的 body 从 `AdminBillingPlanBody`
        // 里显式剔掉它，而不是发过去再让服务端忽略。
        const { kind: _ignoredKind, ...patchFields } = body;
        const patch: AdminBillingPlanPatch = patchFields;
        // `free` 的三个锁定字段不提交（服务端也会拒，但少发一条错请求）。
        if (editing.id === 'free') {
          delete patch.name;
          delete patch.priceCents;
          delete patch.isActive;
        }
        return billingAdminApi.patchPlan(editing.id, patch);
      }
      return billingAdminApi.createPlan(body);
    },
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: adminKeys.billingPlans });
      setEditorOpen(false);
      notify.success(editing ? t.editTitle + '已保存' : t.createTitle + '已保存');
    },
    onError: (mutationError: unknown) => {
      const code = (mutationError as { code?: string }).code ?? null;
      setError(billingErrorText(code));
    },
  });

  const remove = useMutation({
    mutationFn: (planId: string) => billingAdminApi.deletePlan(planId),
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: adminKeys.billingPlans });
      setDeleting(null);
      notify.success('已下架');
    },
    onError: (mutationError: unknown) => {
      notify.error(billingErrorText((mutationError as { code?: string }).code ?? null));
    },
  });

  function openCreate() {
    setEditing(null);
    setDraft(EMPTY);
    setError(null);
    setEditorOpen(true);
  }

  function openEdit(plan: AdminBillingPlan) {
    setEditing(plan);
    setDraft(draftOf(plan));
    setError(null);
    setEditorOpen(true);
  }

  if (plans.isLoading) return <TableSkeleton rows={5} />;
  if (plans.isError || !plans.data) {
    return <ErrorState error={plans.error} onRetry={() => void plans.refetch()} />;
  }

  const locked = editing?.id === 'free';

  return (
    <div className="space-y-3">
      <div className="flex items-center justify-between gap-2">
        <h2 className="text-[12.5px] font-semibold text-[var(--text-primary)]">{t.title}</h2>
        <Button size="sm" variant="primary" leadingIcon={<Plus className="size-3.5" aria-hidden="true" />} onClick={openCreate}>
          {t.create}
        </Button>
      </div>

      <AdminCard>
        <div className="overflow-x-auto">
          <table className="w-full min-w-[820px] border-collapse text-[12px]">
            <thead>
              <tr className="border-b border-[var(--border-subtle)] text-left">
                {[t.name, t.id, t.kind, t.tier, t.price, t.dailyReport, t.dailyDeepAsk, t.grantReport, t.isActive, ''].map(
                  (label, index) => (
                    <th key={`${label}-${index}`} scope="col" className="whitespace-nowrap px-2 py-1.5 font-medium text-[var(--text-secondary)]">
                      {label}
                    </th>
                  ),
                )}
              </tr>
            </thead>
            <tbody>
              {plans.data.items.map((plan) => (
                <tr key={plan.id} className="border-b border-[var(--border-subtle)]/60 last:border-b-0">
                  <td className="px-2 py-1.5 text-[var(--text-primary)]">{plan.name}</td>
                  <td className="num px-2 py-1.5 font-mono text-[11px] text-[var(--text-tertiary)]">{plan.id}</td>
                  <td className="px-2 py-1.5">
                    <Badge tone={plan.kind === 'credit' ? 'info' : 'neutral'}>
                      {t.kindLabel[plan.kind]}
                    </Badge>
                  </td>
                  <td className="num px-2 py-1.5 text-[var(--text-secondary)]">{plan.tier}</td>
                  <td className="num px-2 py-1.5 text-[var(--text-primary)]">{yuan(plan.priceCents)}</td>
                  <td className="num px-2 py-1.5 text-[var(--text-secondary)]">
                    {plan.dailyReportLimit === -1 ? '∞' : plan.dailyReportLimit}
                  </td>
                  <td className="num px-2 py-1.5 text-[var(--text-secondary)]">
                    {plan.dailyDeepAskLimit === -1 ? '∞' : plan.dailyDeepAskLimit}
                  </td>
                  <td className="num px-2 py-1.5 text-[var(--text-secondary)]">
                    {plan.periodGrantReport} / {plan.periodGrantDeepAsk}
                  </td>
                  <td className="px-2 py-1.5">
                    <Badge tone={plan.isActive ? 'accent' : 'neutral'}>{plan.isActive ? '上架' : '下架'}</Badge>
                  </td>
                  <td className="whitespace-nowrap px-2 py-1.5">
                    <div className="flex items-center gap-1">
                      <Button size="sm" variant="ghost" aria-label={t.edit} leadingIcon={<Pencil className="size-3" aria-hidden="true" />} onClick={() => openEdit(plan)}>
                        {t.edit}
                      </Button>
                      {plan.id !== 'free' ? (
                        <Button
                          size="sm"
                          variant="ghost"
                          leadingIcon={<Trash2 className="size-3" aria-hidden="true" />}
                          onClick={() => setDeleting(plan)}
                        >
                          {t.delete}
                        </Button>
                      ) : null}
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </AdminCard>

      <Dialog open={editorOpen} onOpenChange={setEditorOpen}>
        <DialogContent
          title={editing ? t.editTitle : t.createTitle}
          description={editing ? editing.id : t.idHint}
          className="w-[min(94vw,520px)] p-5"
        >
          <h2 className="text-[14px] font-semibold text-[var(--text-primary)]">
            {editing ? t.editTitle : t.createTitle}
          </h2>
          {locked ? (
            <p className="mt-2 rounded-[var(--radius-sm)] border border-[var(--warn)]/40 bg-[var(--warn-weak)] px-2.5 py-1.5 text-[11.5px] text-[var(--warn)]">
              {t.freeLocked}
            </p>
          ) : null}
          {error ? (
            <p role="alert" className="mt-2 text-[11.5px] text-[var(--danger)]">
              {error}
            </p>
          ) : null}

          <div className="mt-3 grid gap-2 sm:grid-cols-2">
            <label className="text-[11.5px] text-[var(--text-tertiary)]">
              {t.name}
              <Input className="mt-1" value={draft.name} disabled={locked} onChange={(event) => setDraft({ ...draft, name: event.target.value })} />
            </label>
            <label className="text-[11.5px] text-[var(--text-tertiary)]">
              {t.price}
              <Input className="mt-1" value={draft.price} disabled={locked} inputMode="decimal" onChange={(event) => setDraft({ ...draft, price: event.target.value })} />
            </label>
            <label className="text-[11.5px] text-[var(--text-tertiary)]">
              {t.kind}
              <select
                className="mt-1 h-8 w-full rounded-[var(--radius-sm)] border border-[var(--border-strong)] bg-[var(--bg-surface-2)] px-2 text-[12px] text-[var(--text-primary)]"
                value={draft.kind}
                disabled={Boolean(editing)}
                onChange={(event) =>
                  setDraft({ ...draft, kind: event.target.value as PlanDraft['kind'] })
                }
              >
                <option value="plan">{t.kindLabel.plan}</option>
                <option value="credit">{t.kindLabel.credit}</option>
              </select>
            </label>
            <label className="text-[11.5px] text-[var(--text-tertiary)]">
              {t.tier}
              <Input className="mt-1" value={draft.tier} inputMode="numeric" onChange={(event) => setDraft({ ...draft, tier: event.target.value })} />
            </label>
            <label className="text-[11.5px] text-[var(--text-tertiary)]">
              {t.periodDays}
              <Input className="mt-1" value={draft.periodDays} inputMode="numeric" onChange={(event) => setDraft({ ...draft, periodDays: event.target.value })} />
            </label>
            {/* 额度包隐藏 daily 字段：服务端会强制为 0（§28.10.3.1 第 1 条），
                让管理员填一个注定被丢弃的数字是最坏的交互。 */}
            {draft.kind === 'plan' ? (
              <>
                <label className="text-[11.5px] text-[var(--text-tertiary)]">
                  {t.dailyReport}
                  <Input className="mt-1" value={draft.dailyReport} inputMode="numeric" onChange={(event) => setDraft({ ...draft, dailyReport: event.target.value })} />
                </label>
                <label className="text-[11.5px] text-[var(--text-tertiary)]">
                  {t.dailyDeepAsk}
                  <Input className="mt-1" value={draft.dailyDeepAsk} inputMode="numeric" onChange={(event) => setDraft({ ...draft, dailyDeepAsk: event.target.value })} />
                </label>
              </>
            ) : (
              <p className="rounded-[var(--radius-sm)] border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] px-2.5 py-1.5 text-[11px] leading-relaxed text-[var(--text-tertiary)] sm:col-span-2">
                {t.kindHint}
              </p>
            )}
            <label className="text-[11.5px] text-[var(--text-tertiary)]">
              {t.grantReport}
              <Input className="mt-1" value={draft.grantReport} inputMode="numeric" onChange={(event) => setDraft({ ...draft, grantReport: event.target.value })} />
            </label>
            <label className="text-[11.5px] text-[var(--text-tertiary)]">
              {t.grantDeepAsk}
              <Input className="mt-1" value={draft.grantDeepAsk} inputMode="numeric" onChange={(event) => setDraft({ ...draft, grantDeepAsk: event.target.value })} />
            </label>
            <label className="text-[11.5px] text-[var(--text-tertiary)] sm:col-span-2">
              {t.features}
              <textarea
                className="mt-1 w-full rounded-[var(--radius-sm)] border border-[var(--border-strong)] bg-[var(--bg-surface-2)] px-2 py-1.5 font-mono text-[11.5px] text-[var(--text-primary)]"
                rows={4}
                value={draft.features}
                onChange={(event) => setDraft({ ...draft, features: event.target.value })}
              />
            </label>
            <label className="flex items-center gap-1.5 text-[11.5px] text-[var(--text-secondary)]">
              <input
                type="checkbox"
                checked={draft.isActive}
                disabled={locked}
                onChange={(event) => setDraft({ ...draft, isActive: event.target.checked })}
              />
              {t.isActive}
            </label>
            <label className="text-[11.5px] text-[var(--text-tertiary)]">
              {t.sortOrder}
              <Input className="mt-1" value={draft.sortOrder} inputMode="numeric" onChange={(event) => setDraft({ ...draft, sortOrder: event.target.value })} />
            </label>
          </div>

          <p className="mt-2 text-[11px] text-[var(--text-tertiary)]">{t.unlimitedHint}</p>
          {draft.kind === 'plan' ? (
            <p className="mt-1 text-[11px] text-[var(--text-tertiary)]">{t.featuresHint}</p>
          ) : null}

          <div className="mt-4 flex justify-end gap-2">
            <Button variant="ghost" onClick={() => setEditorOpen(false)} disabled={save.isPending}>
              取消
            </Button>
            <Button variant="primary" loading={save.isPending} onClick={() => save.mutate()}>
              保存
            </Button>
          </div>
        </DialogContent>
      </Dialog>

      <ConfirmDialog
        open={deleting !== null}
        onOpenChange={(open) => (open ? undefined : setDeleting(null))}
        title={t.deleteTitle}
        description={`${t.deleteConfirm} ${t.deleteHint}`}
        confirmLabel={t.delete}
        tone="danger"
        loading={remove.isPending}
        onConfirm={() => {
          if (deleting) remove.mutate(deleting.id);
        }}
      />
    </div>
  );
}
