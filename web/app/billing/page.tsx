import type { Metadata } from 'next';
import Link from 'next/link';

import { UserMenu } from '@/components/auth/UserMenu';
import { BillingClient } from '@/components/billing/BillingClient';
import { RequireAuth } from '@/components/auth/RequireAuth';
import { SiteFooter } from '@/components/shell/SiteFooter';
import { SiteNav } from '@/components/shell/SiteNav';
import { ThemeSelect } from '@/components/ui/ThemeSelect';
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
  title: copyBilling.billingTitle,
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
          {/*
            导航项由 `SiteNav` 统一产出（与 /、/pricing、/reports、工作台同一项集）。
            本页 header 是页内标题栏（h1 + 副标题），所以只替换导航片段，不替换整个 header。
          */}
          <SiteNav />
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

      {/*
        付费页面的信任底线：法律链接与 AI 免责声明由 `SiteFooter` 唯一产出
        （与落地页、认证壳、法律页同一份文案，不在这里手写第二句）。
        本页主容器是 `min-h-dvh flex-col`（随内容长高、整页滚动），所以页脚只要
        `mt-auto` 贴底即可：内容不足一屏时它落在视口底部，内容变长时它随文档流
        排在订阅/订单卡片之后，不覆盖任何内容，也不需要额外的滚动容器。
      */}
      <div className="mt-auto pt-8">
        <SiteFooter />
      </div>
    </main>
  );
}
