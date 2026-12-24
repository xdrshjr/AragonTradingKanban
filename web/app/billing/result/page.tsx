import type { Metadata } from 'next';
import Link from 'next/link';

import { UserMenu } from '@/components/auth/UserMenu';
import { BillingResultClient } from '@/components/billing/BillingResultClient';
import { RequireAuth } from '@/components/auth/RequireAuth';
import { SiteNav } from '@/components/shell/SiteNav';
import { ThemeSelect } from '@/components/ui/ThemeSelect';
import { copyBilling } from '@/lib/copy.billing';

/**
 * `/billing/result?outTradeNo=` 支付结果页（`spec §28.2.8` 第 4 条）。
 *
 * **只看结果，不写状态**（D-28-8）：这一页的参数来自浏览器地址栏，可被随意伪造。
 * 它做的唯一一件事是读订单当前状态并显示，外加一个「查单」按钮让用户主动确认
 * （`POST /orders/{id}/sync` 是显式动作，不是回跳的副作用）。
 *
 * `searchParams` 在 Next 15 里是 Promise，必须 await —— 这是既有的写法约定。
 */
export const metadata: Metadata = {
  title: copyBilling.result.title,
};

export const dynamic = 'force-dynamic';

interface PageProps {
  searchParams: Promise<{ outTradeNo?: string }>;
}

export default async function BillingResultPage({ searchParams }: PageProps) {
  const params = await searchParams;
  const outTradeNo = (params.outTradeNo ?? '').trim();

  return (
    <main className="mx-auto flex min-h-dvh w-full max-w-[560px] flex-col px-4 py-10">
      <header className="mb-6 flex flex-wrap items-center justify-between gap-3">
        <h1 className="text-[20px] font-semibold tracking-tight text-[var(--text-primary)]">
          {copyBilling.result.title}
        </h1>
        <div className="flex flex-wrap items-center gap-3">
          {/*
            导航项由 `SiteNav` 统一产出（与 /、/pricing、/reports、工作台同一项集）；
            缺订单号时下方仍有「去订阅中心」出口。
          */}
          <SiteNav />
          <ThemeSelect />
          <UserMenu />
        </div>
      </header>

      {outTradeNo ? (
        <RequireAuth>
          <BillingResultClient outTradeNo={outTradeNo} />
        </RequireAuth>
      ) : (
        <div className="rounded-[var(--radius-lg)] border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-5 text-center">
          <p className="text-[12.5px] text-[var(--text-secondary)]">{copyBilling.result.missing}</p>
          <Link
            href="/billing"
            className="mt-3 inline-flex h-8 items-center rounded-[var(--radius-sm)] bg-[var(--accent)] px-3 text-[13px] font-medium text-[var(--accent-text)]"
          >
            {copyBilling.result.goBilling}
          </Link>
        </div>
      )}
    </main>
  );
}
