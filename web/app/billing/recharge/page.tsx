import type { Metadata } from 'next';
import Link from 'next/link';

import { UserMenu } from '@/components/auth/UserMenu';
import { RechargeClient } from '@/components/billing/RechargeClient';
import { SiteFooter } from '@/components/shell/SiteFooter';
import { SiteNav } from '@/components/shell/SiteNav';
import { ThemeSelect } from '@/components/ui/ThemeSelect';
import { billingServerApi } from '@/lib/billingServer';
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
  title: copyBilling.recharge.title,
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
          {/*
            导航项由 `SiteNav` 统一产出（与 /、/pricing、/reports、工作台同一项集）；
            「订阅中心」与「返回」是本页的上下文返回入口，保留不动。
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

      {/*
        ★审计缺陷 1（方案 A）：`RequireAuth` **不再**包住整页。
        额度包目录对游客本来就是 200（`billing.read` 在 guest 权限里），`initialPacks`
        也已在上面的 RSC 取好；过去的门把价目表一起藏了，游客只看到「请先登录」。
        「登录」这道门下沉到 `RechargeClient` 的余额位与购买动作里 —— 见它内部的 guest 分支。
      */}
      <RechargeClient initialPacks={billing.items} authenticated={Boolean(me?.authenticated)} />

      {/*
        充值页同样落在商业信任面上：用户在这里付款，法律链接（服务条款 / 隐私政策）
        与 AI 生成内容免责声明必须随手可查，且与 /billing、/pricing 是同一份文案
        （由 `SiteFooter` 唯一产出，页面不再手写第二份）。
        主容器是 `min-h-dvh flex-col`（整页滚动），所以页脚只需 `mt-auto` 贴底：
        额度包目录为空（降级空态）时页脚仍在，不会因为数据读不到就丢掉法律链接。
      */}
      <div className="mt-auto pt-8">
        <SiteFooter />
      </div>
    </main>
  );
}
