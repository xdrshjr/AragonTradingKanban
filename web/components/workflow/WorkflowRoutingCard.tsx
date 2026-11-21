'use client';

import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useId, useState } from 'react';

import { adminApi } from '@/lib/api.admin';
import { copyRouting, MARKET_LABELS } from '@/lib/workflow/copy.routing';
import { fillText } from '@/lib/workflow/copy.workflow';
import type { TemplateSummary } from '@/lib/workflow/types';
import type {
  EffectiveRoute,
  RoutingChanges,
  RoutingMarket,
  RoutingView,
} from '@/lib/workflow/types.routing';

import { AdminCard } from '../admin/AdminPrimitives';
import { adminKeys } from '../admin/keys';
import { notifyFailure } from '../admin/UserActionDialogs';
import { Button } from '../ui/Button';
import { NativeSelect } from '../ui/Select';
import { notify } from '../ui/Toast';

const t = copyRouting.card;
const MARKETS: RoutingMarket[] = ['CN', 'HK', 'US'];
/** 下拉里"跟随默认"的取值（路由为 `null`）。 */
const FOLLOW = '';

type Draft = Record<RoutingMarket, string>;

function draftOf(view: RoutingView): Draft {
  return {
    CN: view.routes.CN?.templateId ?? FOLLOW,
    HK: view.routes.HK?.templateId ?? FOLLOW,
    US: view.routes.US?.templateId ?? FOLLOW,
  };
}

/** 只提交与已保存值不同的键（`null` = 清除路由）。 */
export function changesOf(view: RoutingView, draft: Draft): RoutingChanges {
  const saved = draftOf(view);
  const changes: RoutingChanges = {};
  for (const market of MARKETS) {
    if (draft[market] !== saved[market]) changes[market] = draft[market] === FOLLOW ? null : draft[market];
  }
  return changes;
}

function versionText(version: number | null): string {
  return version === null ? t.noVersion : fillText(t.versionLabel, { n: version });
}

function effectiveText(effective: EffectiveRoute): string {
  return fillText(t.effective, {
    name: effective.name,
    version: versionText(effective.version),
    source: t.sources[effective.source],
  });
}

/** 可作为路由目标的模板：已发布、活动、非内置（内置流程请用"跟随默认"）。 */
function routable(items: TemplateSummary[]): TemplateSummary[] {
  return items.filter((item) => item.status === 'active' && item.latestVersion !== null && !item.isBuiltin);
}

interface RowProps {
  market: RoutingMarket;
  view: RoutingView;
  value: string;
  options: TemplateSummary[];
  onChange: (value: string) => void;
}

function MarketRow({ market, view, value, options, onChange }: RowProps) {
  const id = useId();
  const label = fillText(t.marketLabel, { market: MARKET_LABELS[market] });
  const savedId = view.routes[market]?.templateId ?? null;
  // 已保存的目标即便暂时不在候选里（如刚被归档），也要在下拉里显示出来，避免静默丢选项。
  const missing = savedId !== null && !options.some((item) => item.id === savedId);
  return (
    <div className="grid grid-cols-[4.5rem_minmax(0,1fr)] items-center gap-x-3 gap-y-0.5 sm:grid-cols-[4.5rem_16rem_minmax(0,1fr)]">
      <label htmlFor={id} className="text-[12px] font-medium text-[var(--text-secondary)]">
        {MARKET_LABELS[market]}
        <span className="sr-only">{label.slice(MARKET_LABELS[market].length)}</span>
      </label>
      <NativeSelect id={id} value={value} onChange={(event) => onChange(event.target.value)} className="w-full">
        <option value={FOLLOW}>{t.followDefault}</option>
        {missing && view.routes[market] ? (
          <option value={view.routes[market]!.templateId}>{view.routes[market]!.name}</option>
        ) : null}
        {options.map((item) => (
          <option key={item.id} value={item.id}>
            {`${item.name} ${fillText(t.versionLabel, { n: item.latestVersion ?? 0 })}`}
          </option>
        ))}
      </NativeSelect>
      <p
        className="col-span-2 text-[11.5px] text-[var(--text-tertiary)] sm:col-span-1"
        data-testid={`effective-${market}`}
      >
        {effectiveText(view.effective[market])}
      </p>
    </div>
  );
}

/** 列表页顶部的「默认与路由」卡：一行全站默认 + 三个市场的覆盖下拉，暂存后一次保存并回读 `effective`。 */
export function WorkflowRoutingCard({ templates }: { templates: TemplateSummary[] }) {
  const queryClient = useQueryClient();
  const query = useQuery({
    queryKey: adminKeys.workflowRouting,
    queryFn: () => adminApi.workflows.routing(),
    retry: false,
  });
  const [draft, setDraft] = useState<Draft | null>(null);
  const view = query.data;

  const save = useMutation({
    mutationFn: (changes: RoutingChanges) => adminApi.workflows.setRouting(changes),
    onSuccess: (next) => {
      queryClient.setQueryData(adminKeys.workflowRouting, next);
      setDraft(null);
      notify.success(t.saved);
      void queryClient.invalidateQueries({ queryKey: adminKeys.workflows });
    },
    onError: notifyFailure,
  });

  let body: React.ReactNode;
  if (query.isError) body = <p className="text-[12.5px] text-[var(--text-tertiary)]">{t.unavailable}</p>;
  else if (!view) body = <p className="text-[12.5px] text-[var(--text-tertiary)]">{t.loading}</p>;
  else {
    const current = draft ?? draftOf(view);
    const changes = changesOf(view, current);
    const dirty = Object.keys(changes).length > 0;
    const options = routable(templates);
    const defaultLine = view.default
      ? fillText(t.defaultLine, { name: view.default.name, version: versionText(view.default.version) })
      : t.noDefault;
    body = (
      <div className="space-y-2.5">
        <p className="text-[12.5px] text-[var(--text-secondary)]" data-testid="routing-default">
          {defaultLine}
        </p>
        {!view.enabled ? <p className="text-[11.5px] text-[var(--warn)]">{t.disabledNote}</p> : null}
        {options.length === 0 ? <p className="text-[11.5px] text-[var(--text-tertiary)]">{t.nothingToPick}</p> : null}
        {MARKETS.map((market) => (
          <MarketRow
            key={market}
            market={market}
            view={view}
            value={current[market]}
            options={options}
            onChange={(value) => setDraft({ ...current, [market]: value })}
          />
        ))}
        <div className="flex items-center justify-end gap-2 pt-0.5">
          {dirty ? (
            <span className="mr-auto text-[11.5px] text-[var(--text-tertiary)]" role="status">
              {t.dirty}
            </span>
          ) : null}
          <Button variant="ghost" size="sm" disabled={!dirty || save.isPending} onClick={() => setDraft(null)}>
            {t.revert}
          </Button>
          <Button
            variant="primary"
            size="sm"
            disabled={!dirty}
            loading={save.isPending}
            onClick={() => save.mutate(changes)}
          >
            {t.save}
          </Button>
        </div>
      </div>
    );
  }

  return (
    <AdminCard title={t.title} headingId="workflow-routing" className="mb-4">
      <p className="-mt-1.5 mb-2.5 text-[11.5px] leading-relaxed text-[var(--text-tertiary)]">{t.subtitle}</p>
      {body}
    </AdminCard>
  );
}
