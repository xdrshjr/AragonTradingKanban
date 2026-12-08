import type { Metadata } from 'next';
import Link from 'next/link';

import { UserMenu } from '@/components/auth/UserMenu';
import { PricingClient } from '@/components/billing/PricingClient';
import { SiteNav } from '@/components/shell/SiteNav';
import { ThemeSelect } from '@/components/ui/ThemeSelect';
import { billingServerApi } from '@/lib/billingServer';
import { copyBilling } from '@/lib/copy.billing';
import type { BillingPlan, BillingPlanList } from '@/lib/types';

/**
 * `/pricing` 定价页（RSC 直出，`spec §28.2.8` 第 1 条）。
 *
 * 三条与既有页面一致的做法：
 *
 * * **RSC 直出首屏**：套餐目录由服务端一次取好，页面不闪。读失败就给空数组而不是错误页
 *   ——"起不来的服务比能看不能用的服务更糟"（与 `/reports` 同判断）。
 * * **公开页**：`billing.read` 授予 guest，所以游客能看完整四档与价格。点「订阅」才要求登录。
 * * **`revalidate = 60`**（P2-12）：这是唯一的公开页，不缓存会让每次访问都读 4 行 `plans`。
 *   60 秒的陈旧对定价页无害，而管理员改价后最多一分钟生效，可接受。
 *
 * 不 `dynamic = 'force-dynamic'`：那是 `/reports` 的选择（那里每条数据都随主体变化），
 * 定价页的套餐目录对所有人**相同**，正是可以缓存的东西。
 *
 * 「当前是什么套餐」不在这里算：权益属于**主体**，而本页对所有人相同。
 * 那个值由 `PricingClient` 自己取 `/billing/me`（服务端已钉 `no-store`），
 * 这样页面的缓存与用户的实时状态互不干扰。
 *
 * 用 `billingServerApi()` 而不是 `serverApi()`：后者是 `[symbol]` 工作台的首屏依赖，
 * 计费方法若塞进 `createApi` 会被带进首屏 chunk（P1-5 / R-9 的原始风险）。
 */
export const metadata: Metadata = {
  title: copyBilling.pricingTitle,
  description: copyBilling.pricingSubtitle,
};

export const revalidate = 60;

export default async function PricingPage() {
  const [billing, me] = await Promise.all([
    billingServerApi()
      .then((client) => client.plans())
      .catch<BillingPlanList>(() => ({ items: [] as BillingPlan[] })),
    (await import('@/lib/serverApi'))
      .serverApi()
      .then((client) => client.me(2500))
      .catch(() => null),
  ]);
  const authenticated = Boolean(me?.authenticated);

  return (
    <main className="mx-auto flex min-h-dvh w-full max-w-[1080px] flex-col px-4 py-6">
      <header className="mb-6 flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 className="text-[20px] font-semibold tracking-tight text-[var(--text-primary)]">
            {copyBilling.pricingTitle}
          </h1>
          <p className="mt-1 text-[12px] leading-relaxed text-[var(--text-tertiary)]">
            {copyBilling.pricingSubtitle}
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-3">
          {/*
            ★缺陷 3：本页 header 也是页内标题栏，`SiteNav` 只作为导航片段接入。
            原先这里是 `/billing` + `/` 两条自写链接（第 4 套项集），与「定价 × 竞技台 ×
            报告库」完全不同 —— 「定价」页自己反而不出现在导航里。
          */}
          <SiteNav />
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

      <PricingClient initialPlans={billing.items} authenticated={authenticated} />
    </main>
  );
}
