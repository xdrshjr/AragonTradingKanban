'use client';

import { useQuery } from '@tanstack/react-query';

import { adminKeys } from '@/components/admin/keys';
import { AdminCard, ErrorState, TableSkeleton } from '@/components/admin/AdminPrimitives';
import { billingAdminApi } from '@/lib/billingAdmin';
import { copyBillingAdmin, yuan } from '@/lib/copy.billing';
import type { AdminBillingOverview } from '@/lib/types';

/** 金额卡：一个大数字 + 一个说明。刻意不用图表——四个数字读起来比四张图快。 */
function StatCard({ label, value, hint }: { label: string; value: string; hint?: string }) {
  return (
    <div className="rounded-[var(--radius-lg)] border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-4">
      <p className="text-[11.5px] text-[var(--text-tertiary)]">{label}</p>
      <p className="num mt-1 text-[20px] font-semibold leading-none tracking-tight text-[var(--text-primary)]">
        {value}
      </p>
      {hint ? <p className="mt-1.5 text-[11px] text-[var(--text-tertiary)]">{hint}</p> : null}
    </div>
  );
}

/**
 * 概览页签（`spec §28.2.9` 概览）。
 *
 * 四张卡回答四个不同的问题：**今天赚了多少**（今日收入）、**这个月怎么样**（本月收入）、
 * **有多少人在付费**（生效订阅 + 分层）、**转化如何**（付费用户 / 总用户）。
 *
 * 14 天折线用**纯 CSS 柱高**而不是图表库：这是一条 14 个点的迷你序列，
 * 引一个图表依赖（或复用重量的 `TrendChart`）只为画 14 个矩形不划算，
 * 而 `echarts` 已经在别处按需加载了——不该在这里把它拖进后台包。
 */
export function BillingOverviewPanel() {
  const overview = useQuery<AdminBillingOverview>({
    queryKey: adminKeys.billingOverview,
    queryFn: () => billingAdminApi.overview(),
    retry: false,
  });

  if (overview.isLoading) return <TableSkeleton rows={4} />;
  if (overview.isError || !overview.data) {
    return <ErrorState error={overview.error} onRetry={() => void overview.refetch()} />;
  }

  const data = overview.data;
  const peak = Math.max(1, ...data.series.map((point) => point.cents));
  const t = copyBillingAdmin.overview;

  return (
    <div className="space-y-3">
      <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
        <StatCard label={t.todayRevenue} value={yuan(data.todayCents)} />
        <StatCard label={t.monthRevenue} value={yuan(data.monthCents)} />
        <StatCard
          label={t.activeSubscriptions}
          value={String(data.activeSubscriptions)}
          hint={
            data.byPlan.length
              ? data.byPlan.map((row) => `${row.planId} ${row.count}`).join(' · ')
              : undefined
          }
        />
        <StatCard
          label={t.conversion}
          value={`${(data.conversion * 100).toFixed(1)}%`}
          hint={`${t.payingUsers} ${data.payingUsers} / ${t.totalUsers} ${data.totalUsers}`}
        />
      </div>

      {/* ★D-28-26（G-5）：三张金额卡回答「退了多少」，而原来只有 `paid` 计数。
          口径与后端逐字一致：三者都按实收 `COALESCE(paid_cents, amount_cents)`。 */}
      <div className="grid gap-3 sm:grid-cols-3">
        <StatCard label={t.gross} value={yuan(data.grossCents)} hint={t.paidCount} />
        <StatCard label={t.refunded} value={yuan(data.refundedCents)} hint={t.refundedCount} />
        <StatCard label={t.net} value={yuan(data.netCents)} hint={`${t.gross} − ${t.refunded}`} />
      </div>

      <AdminCard title={t.revenueByPlan}>
        {data.revenueByPlan.length === 0 ? (
          <p className="py-4 text-center text-[12px] text-[var(--text-tertiary)]">{t.revenueByPlanEmpty}</p>
        ) : (
          <table className="w-full text-[12px]">
            <thead>
              <tr className="text-[11px] text-[var(--text-tertiary)]">
                <th className="pb-1.5 text-left font-medium">{copyBillingAdmin.plans.name}</th>
                <th className="pb-1.5 text-right font-medium">{t.paidCount}</th>
                <th className="pb-1.5 text-right font-medium">{t.refundedCount}</th>
                <th className="pb-1.5 text-right font-medium">{t.net}</th>
              </tr>
            </thead>
            <tbody>
              {data.revenueByPlan.map((row) => (
                <tr key={row.planId} className="border-t border-[var(--border-subtle)]">
                  <td className="py-1.5 text-[var(--text-secondary)]">{row.planName}</td>
                  <td className="num py-1.5 text-right text-[var(--text-primary)]">{row.paidCount}</td>
                  <td className="num py-1.5 text-right text-[var(--text-primary)]">{row.refundedCount}</td>
                  <td className="num py-1.5 text-right text-[var(--text-primary)]">{yuan(row.netCents)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </AdminCard>

      <AdminCard title={t.series} aside={<span className="num text-[11.5px] text-[var(--text-tertiary)]">{yuan(data.series.reduce((sum, p) => sum + p.cents, 0))}</span>}>
        {data.series.every((point) => point.cents === 0) ? (
          <p className="py-6 text-center text-[12px] text-[var(--text-tertiary)]">{t.noRevenue}</p>
        ) : (
          <div className="flex h-[112px] items-end gap-1" role="img" aria-label={t.series}>
            {data.series.map((point) => (
              <div key={point.date} className="group flex min-w-0 flex-1 flex-col items-center justify-end gap-1">
                <div
                  className="w-full rounded-t-[2px] bg-[var(--accent)]/70 transition-colors group-hover:bg-[var(--accent)]"
                  style={{ height: `${Math.max(2, Math.round((point.cents / peak) * 88))}px` }}
                  title={`${point.date} ${yuan(point.cents)}`}
                />
                <span className="num text-[9.5px] text-[var(--text-tertiary)]">{point.date.slice(5)}</span>
              </div>
            ))}
          </div>
        )}
      </AdminCard>

      <div className="grid gap-3 sm:grid-cols-2">
        <AdminCard title={t.pendingOrders}>
          <p className="num text-[18px] font-semibold text-[var(--text-primary)]">{data.pendingOrders}</p>
        </AdminCard>
        <AdminCard title={t.byPlan}>
          {data.byPlan.length === 0 ? (
            <p className="text-[12px] text-[var(--text-tertiary)]">—</p>
          ) : (
            <ul className="space-y-1 text-[12px]">
              {data.byPlan.map((row) => (
                <li key={row.planId} className="flex justify-between">
                  <span className="text-[var(--text-secondary)]">{row.planId}</span>
                  <span className="num text-[var(--text-primary)]">{row.count}</span>
                </li>
              ))}
            </ul>
          )}
        </AdminCard>
      </div>
    </div>
  );
}
