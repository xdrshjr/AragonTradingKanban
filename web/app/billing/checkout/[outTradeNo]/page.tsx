import type { Metadata } from 'next';
import Link from 'next/link';
import { notFound } from 'next/navigation';

import { UserMenu } from '@/components/auth/UserMenu';
import { CheckoutClient } from '@/components/billing/CheckoutClient';
import { RequireAuth } from '@/components/auth/RequireAuth';
import { SiteNav } from '@/components/shell/SiteNav';
import { ThemeSelect } from '@/components/ui/ThemeSelect';
import { copyBilling } from '@/lib/copy.billing';
import { billingServerApi } from '@/lib/billingServer';
import type { BillingOrder } from '@/lib/types';

/**
 * `/billing/checkout/[outTradeNo]` 收银台（`spec §28.2.8` 第 3 条）。
 *
 * 这一页**必须**同时支持进入方式（§28.2.4-E 的 ★v2 说明）：
 *
 * * **从下单跳进来**（`router.push`）—— 有完整的支付参数，收银台直接显示二维码/链接；
 * * **从网关回跳进来**（`submit.php` 的 `return_url`）—— 只有订单号，没有支付参数，
 *   客户端自己去取订单并轮询；
 * * **刷新页面** —— 同上。这就是为什么支付参数由客户端按需补取，而不是仅靠 RSC 直出。
 *
 * RSC 只取一次订单快照用于首屏（订单号 → 列表比对）。取不到就 404，
 * 因为 `GET /billing/orders` 已经按归属过滤，非本人订单一律不可见（AC-310）。
 */
export const metadata: Metadata = {
  title: copyBilling.checkout.title,
};

export const dynamic = 'force-dynamic';

interface PageProps {
  params: Promise<{ outTradeNo: string }>;
}

export default async function CheckoutPage({ params }: PageProps) {
  const { outTradeNo } = await params;
  const decoded = decodeURIComponent(outTradeNo);
  const billing = await billingServerApi();
  // 首屏只需要"这张单存不存在、是什么状态"；支付参数由客户端补取。
  const snapshot = await billing
    .orders({ limit: 50 })
    .then((list) => list.items.find((item: BillingOrder) => item.outTradeNo === decoded) ?? null)
    .catch<BillingOrder | null>(() => null);

  if (snapshot === null) notFound();

  return (
    <main className="mx-auto flex min-h-dvh w-full max-w-[960px] flex-col px-4 py-6">
      <header className="mb-4 flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 className="text-[20px] font-semibold tracking-tight text-[var(--text-primary)]">
            {copyBilling.checkout.title}
          </h1>
          <p className="mt-1 text-[12px] leading-relaxed text-[var(--text-tertiary)]">
            {copyBilling.checkout.subtitle}
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-3">
          {/*
            导航项由 `SiteNav` 统一产出（与 /、/pricing、/reports、工作台同一项集）；
            「订阅中心」是收银台唯一的上下文返回入口，保留不动。
          */}
          <SiteNav />
          <Link
            href="/billing"
            className="text-[11.5px] text-[var(--text-secondary)] underline-offset-2 hover:text-[var(--text-primary)] hover:underline"
          >
            {copyBilling.nav.billing}
          </Link>
          <ThemeSelect />
          <UserMenu />
        </div>
      </header>

      <RequireAuth>
        <CheckoutClient outTradeNo={decoded} initialOrder={snapshot} initialCreated={null} />
      </RequireAuth>
    </main>
  );
}
