import type { Metadata } from 'next';
import Link from 'next/link';

import { UserMenu } from '@/components/auth/UserMenu';
import { BillingClient } from '@/components/billing/BillingClient';
import { RequireAuth } from '@/components/auth/RequireAuth';
import { ThemeSelect } from '@/components/ui/ThemeSelect';
import { copy } from '@/lib/copy';
import { copyBilling } from '@/lib/copy.billing';

/**
 * `/billing` 订阅中心（`spec §28.2.8` 第 2 条）。
 *
 * **刻意不在这里取数据**：这一页的每个数字（当前套餐、剩余天数、凭证、订单）
 * 都随主体实时变化，而 `RequireAuth` 已经是客户端门。让 RSC 再取一遍会制造两条
 * 真相来源 —— 一条在服务端渲染时快照，一条在客户端刷新后更新，用户会看到
 * "刚付完款但页面还显示待支付"。
 *
 * 所以页面只做装配：门 + 外壳 + 客户端数据层（`BillingClient` 用 TanStack Query 取）。
 * 这是既有的分工方式（`/account` 也是这么做的）。
 */
export const metadata: Metadata = {
  title: `${copyBilling.billingTitle} · ${copy.brand} ${copy.brandSuffix}`,
  description: copyBilling.billingSubtitle,
};

export default function BillingPage() {
  return (
    <main className="mx-auto flex min-h-dvh w-full max-w-[960px] flex-col px-4 py-6">
      <header className="mb-4 flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 className="text-[20px] font-semibold tracking-tight text-[var(--text-primary)]">
            {copyBilling.billingTitle}
          </h1>
          <p className="mt-1 text-[12px] leading-relaxed text-[var(--text-tertiary)]">
            {copyBilling.billingSubtitle}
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
        <BillingClient />
      </RequireAuth>
    </main>
  );
}
