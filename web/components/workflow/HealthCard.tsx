'use client';

import { useQuery } from '@tanstack/react-query';

import { adminApi } from '@/lib/api.admin';
import { cn } from '@/lib/cn';
import { copyWorkflow, fillText } from '@/lib/workflow/copy.workflow';

import { AdminCard, ErrorState, TableSkeleton } from '../admin/AdminPrimitives';
import { adminKeys } from '../admin/keys';

const t = copyWorkflow.health;

/**
 * 后台「当前生效情况」健康卡（spec `workflow-entry-visibility` §11.3.7, VG6）。
 *
 * 四问四答由**服务端一次聚合**返回（C-V10）：默认模板 / 按市场路由 / 最近一次试运行 /
 * 近 7 天用量。前端不并发三次请求再自己拼——那会变成第四处"什么算生效"的规则。
 *
 * 小样本纪律（R-W22 / R-V10）：`sampleSufficient === false` 时**灰显且不出比例**。
 * 两次生成里的两次失败不是"100% 失败率"，把它印出来就是在制造 SLA 结论。
 */
export function HealthCard() {
  const query = useQuery({
    queryKey: adminKeys.workflowHealth,
    queryFn: () => adminApi.workflows.health(),
    staleTime: 15_000,
    retry: false,
  });

  if (query.isError) {
    return (
      <AdminCard title={t.title} className="mb-4">
        <ErrorState error={query.error} title={t.loadFailed} onRetry={() => void query.refetch()} />
      </AdminCard>
    );
  }
  if (!query.data) {
    return (
      <AdminCard title={t.title} className="mb-4">
        <TableSkeleton rows={2} />
      </AdminCard>
    );
  }

  const data = query.data;
  const usage = data.usage7d;
  return (
    <AdminCard
      title={t.title}
      className="mb-4"
      aside={
        <span
          data-testid="wf-health-enabled"
          className={cn('text-[11px]', data.enabled ? 'text-[var(--accent)]' : 'text-[var(--text-tertiary)]')}
        >
          {data.enabled ? t.enabledOn : t.enabledOff}
        </span>
      }
    >
      <dl data-testid="wf-health" className="grid grid-cols-1 gap-3 min-[720px]:grid-cols-4">
        <Cell label={t.defaultLabel}>
          {data.default ? (
            <span className="text-[12.5px] text-[var(--text-primary)]">
              {data.default.templateName}
              {data.default.version !== null ? (
                <span className="ml-1 text-[11px] text-[var(--text-tertiary)]">v{data.default.version}</span>
              ) : null}
            </span>
          ) : (
            <span className="text-[12px] text-[var(--text-tertiary)]">{t.noDefault}</span>
          )}
        </Cell>

        <Cell label={t.routesLabel}>
          {data.routes.length === 0 ? (
            <span className="text-[12px] text-[var(--text-tertiary)]">{t.noRoutes}</span>
          ) : (
            <ul className="space-y-0.5">
              {data.routes.map((route) => (
                <li key={route.market} className="text-[12px] text-[var(--text-secondary)]">
                  <span className="mono text-[11px] text-[var(--text-tertiary)]">{route.market}</span>{' '}
                  {route.templateName}
                </li>
              ))}
            </ul>
          )}
        </Cell>

        <Cell label={t.lastTrialLabel}>
          {data.lastTrial ? (
            <span className="text-[12px] text-[var(--text-secondary)]">
              {data.lastTrial.templateName ?? '—'}
              <span className="ml-1 text-[11px] text-[var(--text-tertiary)]">{data.lastTrial.status}</span>
            </span>
          ) : (
            <span className="text-[12px] text-[var(--text-tertiary)]">{t.noTrial}</span>
          )}
        </Cell>

        <Cell label={t.usageLabel}>
          {data.sampleSufficient ? (
            <span data-testid="wf-health-usage" className="text-[12px] text-[var(--text-secondary)]">
              {fillText(t.usageLine, {
                total: usage.total,
                fallback: usage.fallback,
                full: usage.adherenceFull,
                partial: usage.adherencePartial,
              })}
            </span>
          ) : (
            // 灰显且**不出比例**：样本不足时任何百分比都是误导（R-W22）。
            <span data-testid="wf-health-usage" className="text-[12px] text-[var(--text-tertiary)]">
              {t.smallSample}
              {usage.total > 0 ? `（${usage.total}）` : ''}
            </span>
          )}
        </Cell>
      </dl>
    </AdminCard>
  );
}

function Cell({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="min-w-0">
      <dt className="mb-1 text-[11px] uppercase tracking-wide text-[var(--text-tertiary)]">{label}</dt>
      <dd className="min-w-0 [overflow-wrap:anywhere]">{children}</dd>
    </div>
  );
}
