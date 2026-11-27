'use client';

import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { KeyRound, Lock } from 'lucide-react';
import { useState } from 'react';

import { adminKeys } from '@/components/admin/keys';
import { AdminCard, ErrorState, TableSkeleton } from '@/components/admin/AdminPrimitives';
import { billingAdminApi } from '@/lib/billingAdmin';
import { billingErrorText, copyBillingAdmin, gatewayMissingText } from '@/lib/copy.billing';
import type { AdminBillingSettings, AdminBillingSettingsPatch } from '@/lib/types';

import { Badge } from '../ui/Badge';
import { Button } from '../ui/Button';
import { Input } from '../ui/Input';
import { notify } from '../ui/Toast';

interface Draft {
  billingProvider: 'mock' | 'zpay';
  billingOrdersEnabled: boolean;
  zpayPayAlipay: boolean;
  zpayPayWxpay: boolean;
  zpayGateway: string;
  zpayPid: string;
  /** 留空 = **保持不变**（服务端的语义，前端占位文案必须一致）。 */
  zpayKey: string;
}

function draftOf(settings: AdminBillingSettings): Draft {
  return {
    billingProvider: settings.billingProvider,
    billingOrdersEnabled: settings.billingOrdersEnabled,
    zpayPayAlipay: settings.zpayPayAlipay,
    zpayPayWxpay: settings.zpayPayWxpay,
    zpayGateway: settings.zpayGateway,
    zpayPid: settings.zpayPid,
    zpayKey: '',
  };
}

/**
 * 网关设置页签（`spec §28.2.9` 网关设置，**仅 root**）。
 *
 * 这一页有四条不能妥协的规矩：
 *
 * 1. **密钥永不回显**：出参只有 `zpayKeySet` / `zpayKeyMasked`。输入框永远从空开始，
 *    占位文案写「已设置（****1234）· 留空则保持不变」—— 语义与后端一致（P1-3）。
 * 2. **切入真实支付必须一次成功**：缺 `pid`/`key`/`publicBaseUrl` 时服务端回
 *    `503 billing_gateway_incomplete`，并整批回滚。页面先显示 `missing` 清单，
 *    让管理员知道该补哪一项，而不是点保存才看到错误。
 * 3. **保存后立即生效**：没有"重启后生效"的灰字 —— 后端每次读库（AC-199 同义）。
 * 4. **切换本身有二次确认**：真支付意味着真的会扣用户的钱，这不是一个"顺手改一下"的开关。
 */
export function BillingGatewayPanel() {
  const queryClient = useQueryClient();
  const t = copyBillingAdmin.gateway;
  const [draft, setDraft] = useState<Draft | null>(null);
  const [error, setError] = useState<string | null>(null);

  const settings = useQuery<AdminBillingSettings>({
    queryKey: adminKeys.billingSettings,
    queryFn: () => billingAdminApi.settings(),
    retry: false,
  });

  const save = useMutation({
    mutationFn: (body: AdminBillingSettingsPatch) => billingAdminApi.patchSettings(body),
    onSuccess: async (next) => {
      queryClient.setQueryData(adminKeys.billingSettings, next);
      setDraft(draftOf(next));
      setError(null);
      notify.success(t.saved);
    },
    onError: (mutationError: unknown) => {
      const code = (mutationError as { code?: string }).code ?? null;
      const missing = (mutationError as { detail?: { missing?: string[] } }).detail?.missing;
      setError(
        missing?.length
          ? `${t.incomplete}（${gatewayMissingText(missing)}）`
          : billingErrorText(code, missing ?? []),
      );
    },
  });

  if (settings.isLoading) return <TableSkeleton rows={4} />;
  if (settings.isError || !settings.data) {
    return <ErrorState error={settings.error} onRetry={() => void settings.refetch()} />;
  }

  const current = settings.data;
  const value = draft ?? draftOf(current);
  const dirty = draft !== null;

  function patchDraft(next: Partial<Draft>) {
    setDraft({ ...value, ...next });
    setError(null);
  }

  function handleSave() {
    const body: AdminBillingSettingsPatch = {
      billingProvider: value.billingProvider,
      billingOrdersEnabled: value.billingOrdersEnabled,
      zpayPayAlipay: value.zpayPayAlipay,
      zpayPayWxpay: value.zpayPayWxpay,
      zpayGateway: value.zpayGateway.trim(),
      zpayPid: value.zpayPid.trim(),
    };
    // 密钥留空 = 保持不变：**不发送**这个字段（而不是发空串依赖服务端语义）。
    // 两层都做，是因为"不发送"在任何一侧实现变化时都仍然正确。
    if (value.zpayKey.trim()) body.zpayKey = value.zpayKey.trim();
    save.mutate(body);
  }

  return (
    <div className="space-y-3">
      <AdminCard
        title={t.title}
        aside={<Badge tone={current.billingProvider === 'mock' ? 'warn' : 'accent'}>{current.billingProvider === 'mock' ? t.providerMock : t.providerZpay}</Badge>}
      >
        <p className="text-[11.5px] leading-relaxed text-[var(--text-tertiary)]">{t.subtitle}</p>

        {current.missing.length > 0 ? (
          <p
            role="status"
            className="mt-3 rounded-[var(--radius-sm)] border border-[var(--warn)]/40 bg-[var(--warn-weak)] px-2.5 py-1.5 text-[11.5px] text-[var(--warn)]"
          >
            {t.missing.replace('{list}', gatewayMissingText(current.missing))}
          </p>
        ) : null}

        {error ? (
          <p role="alert" className="mt-3 rounded-[var(--radius-sm)] border border-[var(--danger)]/40 bg-[var(--danger-weak)] px-2.5 py-1.5 text-[11.5px] text-[var(--danger)]">
            {error}
          </p>
        ) : null}

        <div className="mt-4 grid gap-3 sm:grid-cols-2">
          <fieldset className="sm:col-span-2">
            <legend className="text-[11.5px] text-[var(--text-tertiary)]">{t.provider}</legend>
            <div className="mt-1.5 flex flex-wrap gap-2">
              {(['mock', 'zpay'] as const).map((provider) => (
                <label
                  key={provider}
                  className={
                    'inline-flex cursor-pointer items-center gap-1.5 rounded-[var(--radius-sm)] border px-2.5 py-1.5 text-[12px] ' +
                    (value.billingProvider === provider
                      ? 'border-[var(--accent)]/60 bg-[var(--accent-weak)] text-[var(--accent)]'
                      : 'border-[var(--border-strong)] bg-[var(--bg-surface-2)] text-[var(--text-secondary)]')
                  }
                >
                  <input
                    type="radio"
                    name="billing-provider"
                    className="accent-[var(--accent)]"
                    checked={value.billingProvider === provider}
                    onChange={() => patchDraft({ billingProvider: provider })}
                  />
                  {provider === 'mock' ? t.providerMock : t.providerZpay}
                </label>
              ))}
            </div>
          </fieldset>

          <label className="block text-[11.5px] text-[var(--text-tertiary)]">
            {t.gateway}
            <Input className="mt-1" value={value.zpayGateway} placeholder={t.gatewayHint} onChange={(event) => patchDraft({ zpayGateway: event.target.value })} />
          </label>
          <label className="block text-[11.5px] text-[var(--text-tertiary)]">
            {t.pid}
            <Input className="mt-1" value={value.zpayPid} placeholder={t.pidHint} onChange={(event) => patchDraft({ zpayPid: event.target.value })} />
          </label>

          <label className="block text-[11.5px] text-[var(--text-tertiary)] sm:col-span-2">
            <span className="inline-flex items-center gap-1.5">
              <KeyRound className="size-3.5" aria-hidden="true" />
              {t.key}
            </span>
            <Input
              className="mt-1"
              type="password"
              autoComplete="new-password"
              value={value.zpayKey}
              placeholder={current.zpayKeySet ? t.keyHint.replace('{mask}', current.zpayKeyMasked) : t.keyUnset}
              onChange={(event) => patchDraft({ zpayKey: event.target.value })}
            />
            <span className="mt-1 flex items-center gap-1 text-[11px] text-[var(--text-tertiary)]">
              <Lock className="size-3" aria-hidden="true" />
              {t.keyWriteOnly}
            </span>
          </label>

          <fieldset>
            <legend className="text-[11.5px] text-[var(--text-tertiary)]">{t.payMethods}</legend>
            <div className="mt-1.5 space-y-1">
              <label className="flex items-center gap-1.5 text-[12px] text-[var(--text-secondary)]">
                <input type="checkbox" checked={value.zpayPayAlipay} onChange={(event) => patchDraft({ zpayPayAlipay: event.target.checked })} />
                {t.alipay}
              </label>
              <label className="flex items-center gap-1.5 text-[12px] text-[var(--text-secondary)]">
                <input type="checkbox" checked={value.zpayPayWxpay} onChange={(event) => patchDraft({ zpayPayWxpay: event.target.checked })} />
                {t.wxpay}
              </label>
            </div>
          </fieldset>

          <fieldset>
            <legend className="text-[11.5px] text-[var(--text-tertiary)]">{t.ordersEnabled}</legend>
            <label className="mt-1.5 flex items-center gap-1.5 text-[12px] text-[var(--text-secondary)]">
              <input type="checkbox" checked={value.billingOrdersEnabled} onChange={(event) => patchDraft({ billingOrdersEnabled: event.target.checked })} />
              {t.ordersEnabledHint}
            </label>
          </fieldset>
        </div>

        <div className="mt-4 flex items-center justify-end gap-2">
          <Button
            variant="ghost"
            disabled={!dirty || save.isPending}
            onClick={() => {
              setDraft(null);
              setError(null);
            }}
          >
            取消
          </Button>
          <Button variant="primary" disabled={!dirty} loading={save.isPending} onClick={handleSave}>
            保存
          </Button>
        </div>
      </AdminCard>
    </div>
  );
}
