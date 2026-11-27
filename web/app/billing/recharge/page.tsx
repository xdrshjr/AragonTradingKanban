import type { Metadata } from 'next';
import Link from 'next/link';

import { RequireAuth } from '@/components/auth/RequireAuth';
import { UserMenu } from '@/components/auth/UserMenu';
import { RechargeClient } from '@/components/billing/RechargeClient';
import { ThemeSelect } from '@/components/ui/ThemeSelect';
import { billingServerApi } from '@/lib/billingServer';
import { copy } from '@/lib/copy';
import { copyBilling } from '@/lib/copy.billing';
import type { BillingPlan, BillingPlanList } from '@/lib/types';

/**
 * `/billing/recharge` 额度充值页（`spec §28.10.3.1` / G-1）。
 *
 * RSC 直出**额度包目录**（`?kind=credit`），交互层交给 `RechargeClient`：
 * 余额随主体实时变化，必须由客户端取（服务端钉了 `no-store`）。
 *
 * 与定价页同判断：读失败给空数组而不是错误页 —— 空目录会显示一句
 * "暂无可购买的额度包"加一个重试按钮，比整页 500 好。
 */
export const metadata: Metadata = {
  title: `${copyBilling.recharge.title} · ${copy.brand} ${copy.brandSuffix}`,
  description: copyBilling.recharge.subtitle,
};

export default async function RechargePage() {
  const [billing, me] = await Promise.all([
    billingServerApi()
      .then((client) => client.plans('credit'))
      .catch<BillingPlanList>(() => ({ items: [] as BillingPlan[] })),
    (await import('@/lib/serverApi'))
      .serverApi()
      .then((client) => client.me(2500))
      .catch(() => null),
  ]);

  return (
    <main className="mx-auto flex min-h-dvh w-full max-w-[1080px] flex-col px-4 py-6">
      <header className="mb-5 flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 className="text-[20px] font-semibold tracking-tight text-[var(--text-primary)]">
            {copyBilling.recharge.title}
          </h1>
          <p className="mt-1 text-[12px] leading-relaxed text-[var(--text-tertiary)]">
            {copyBilling.recharge.subtitle}
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-3">
          <Link
            href="/pricing"
            className="text-[11.5px] text-[var(--text-secondary)] underline-offset-2 hover:text-[var(--text-primary)] hover:underline"
          >
            {copyBilling.nav.pricing}
          </Link>
          <Link
            href="/billing"
            className="text-[11.5px] text-[var(--text-secondary)] underline-offset-2 hover:text-[var(--text-primary)] hover:underline"
          >
            {copyBilling.nav.billing}
          </Link>
          <Link
            href="/"
            className="text-[11.5px] text-[var(--text-secondary)] underline-offset-2 hover:text-[var(--text-primary)] hover:underline"
          >
            {copyBilling.common.back}
          </Link>
          <ThemeSelect />
          <UserMenu />
        </div>
      </header>

      <RequireAuth>
        <RechargeClient initialPacks={billing.items} authenticated={Boolean(me?.authenticated)} />
      </RequireAuth>
    </main>
  );
}
