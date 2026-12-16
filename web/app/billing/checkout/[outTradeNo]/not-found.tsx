import type { Metadata } from 'next';
import Link from 'next/link';

import { copyBilling } from '@/lib/copy.billing';

/**
 * `/billing/checkout/[outTradeNo]` 的 404。
 *
 * 这一页的 `notFound()` 只在「订单快照取不到」时抛出（`GET /billing/orders` 已按归属过滤，
 * 非本人订单一律不可见，AC-310）。此前没有本文件，请求会落到根级 `app/not-found.tsx`，
 * 于是用户看到的是「找不到这个标的 / 该标的尚未解析」——与收银台语境完全无关。
 *
 * 文案必须说订单：订单号不存在、已失效，或者不属于当前账号；出口也必须回到订阅中心，
 * 而不是「返回搜索」。`copyBilling.checkout.*` 是计费域文案的唯一真源。
 *
 * 只写 `title`：`robots: index:false` 已由 `app/layout.tsx` 全站声明，不在叶子节点重复。
 */
export const metadata: Metadata = {
  title: copyBilling.checkout.notFoundTitle,
};

export default function CheckoutNotFound() {
  return (
    <main className="mx-auto flex min-h-dvh w-full max-w-[420px] flex-col items-center justify-center p-6 text-center">
      <p className="mono text-[11px] uppercase tracking-widest text-[var(--text-tertiary)]">404</p>
      <h1 className="mt-2 text-[18px] font-semibold tracking-tight text-[var(--text-primary)]">
        {copyBilling.checkout.notFoundTitle}
      </h1>
      <p className="mt-1.5 text-[12.5px] leading-relaxed text-[var(--text-secondary)]">
        {copyBilling.checkout.notFoundBody}
      </p>
      <div className="mt-5 flex items-center justify-center gap-2">
        <Link
          href="/billing"
          className="inline-flex h-8 items-center rounded-[var(--radius-sm)] bg-[var(--accent)] px-3 text-[12.5px] font-medium text-[var(--accent-text)] transition-[filter] hover:brightness-110"
        >
          {copyBilling.checkout.goToBilling}
        </Link>
        <Link
          href="/pricing"
          className="inline-flex h-8 items-center rounded-[var(--radius-sm)] border border-[var(--border-strong)] px-3 text-[12.5px] text-[var(--text-secondary)] transition-colors hover:bg-[var(--bg-hover)]"
        >
          {copyBilling.checkout.backToPricing}
        </Link>
      </div>
    </main>
  );
}
