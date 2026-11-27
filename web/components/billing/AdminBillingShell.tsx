'use client';

import { Coins, CreditCard, LayoutDashboard, ListOrdered, Users2 } from 'lucide-react';
import { useState } from 'react';

import { useCan } from '@/lib/auth';
import { cn } from '@/lib/cn';
import { copyBillingAdmin } from '@/lib/copy.billing';

import { AdminPageHeader } from '../admin/AdminPrimitives';
import { BillingGatewayPanel } from './BillingGatewayPanel';
import { BillingOrdersPanel } from './BillingOrdersPanel';
import { BillingOverviewPanel } from './BillingOverviewPanel';
import { BillingPlansPanel } from './BillingPlansPanel';
import { BillingSubscriptionsPanel } from './BillingSubscriptionsPanel';

type TabKey = 'overview' | 'plans' | 'subscriptions' | 'orders' | 'gateway';

const ICON = 'size-3.5 shrink-0';

/**
 * `/admin/billing` 的五个页签（`spec §28.2.9`）。
 *
 * 用 `Segmented` 而不是路由页签：这五个视图共享同一批查询（套餐目录被订阅/订单页都要用），
 * 切成五条路由会让每次切换都重新取一遍。这里留在同一页，切换只换渲染的面板。
 *
 * **权限裁剪只做体验层**：
 *
 * * `admin.billing.manage`（admin 持有）→ 前四个页签；
 * * `billing.gateway.manage`（**仅 root**）→ 第五个页签。
 *
 * 手工把 URL 改成 `?tab=gateway` 也打不开东西：真正的控制点是服务端
 * `GET/PATCH /admin/billing/settings` 的 403。
 */
export function AdminBillingShell() {
  const canManage = useCan('admin.billing.manage');
  const canGateway = useCan('billing.gateway.manage');
  const [tab, setTab] = useState<TabKey>('overview');

  const tabs: { key: TabKey; label: string; icon: React.ReactNode; visible: boolean }[] = [
    { key: 'overview', label: copyBillingAdmin.tabs.overview, icon: <LayoutDashboard className={ICON} aria-hidden="true" />, visible: true },
    { key: 'plans', label: copyBillingAdmin.tabs.plans, icon: <Coins className={ICON} aria-hidden="true" />, visible: canManage },
    { key: 'subscriptions', label: copyBillingAdmin.tabs.subscriptions, icon: <Users2 className={ICON} aria-hidden="true" />, visible: canManage },
    { key: 'orders', label: copyBillingAdmin.tabs.orders, icon: <ListOrdered className={ICON} aria-hidden="true" />, visible: canManage },
    { key: 'gateway', label: copyBillingAdmin.tabs.gateway, icon: <CreditCard className={ICON} aria-hidden="true" />, visible: canGateway },
  ];
  const visible = tabs.filter((item) => item.visible);
  // 当前页签不可见时（例如 admin 手工写了 `?tab=gateway`）回落到第一个可见页签。
  const active = visible.some((item) => item.key === tab) ? tab : (visible[0]?.key ?? 'overview');

  return (
    <div>
      <AdminPageHeader title={copyBillingAdmin.title} subtitle={copyBillingAdmin.subtitle} />

      <div
        role="tablist"
        aria-label={copyBillingAdmin.title}
        className="mb-4 flex flex-wrap items-center gap-1 border-b border-[var(--border-subtle)]"
      >
        {visible.map((item) => {
          const selected = item.key === active;
          return (
            <button
              key={item.key}
              type="button"
              role="tab"
              aria-selected={selected}
              aria-controls={`billing-panel-${item.key}`}
              id={`billing-tab-${item.key}`}
              onClick={() => setTab(item.key)}
              className={cn(
                'inline-flex items-center gap-1.5 border-b-2 px-3 py-2 text-[12.5px] font-medium transition-colors',
                selected
                  ? 'border-[var(--accent)] text-[var(--text-primary)]'
                  : 'border-transparent text-[var(--text-tertiary)] hover:text-[var(--text-secondary)]',
              )}
            >
              {item.icon}
              {item.label}
            </button>
          );
        })}
      </div>

      <div role="tabpanel" id={`billing-panel-${active}`} aria-labelledby={`billing-tab-${active}`}>
        {active === 'overview' ? <BillingOverviewPanel /> : null}
        {active === 'plans' ? <BillingPlansPanel /> : null}
        {active === 'subscriptions' ? <BillingSubscriptionsPanel /> : null}
        {active === 'orders' ? <BillingOrdersPanel /> : null}
        {active === 'gateway' ? <BillingGatewayPanel /> : null}
      </div>
    </div>
  );
}
