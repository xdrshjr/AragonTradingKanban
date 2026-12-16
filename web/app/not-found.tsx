import type { Metadata } from 'next';
import Link from 'next/link';

import { copyNotFound } from '@/lib/copy.notFound';

/**
 * ★根级 404（软 404 诊断 §评审结论 通过前提 4）。
 *
 * 此前仓库只有 `app/[symbol]/not-found.tsx`，根级缺失 —— 于是 `/a/b/c`、`/reports/does-not-exist`
 * 这类「路由未匹配」的多段未知路径虽然状态码是正确的 404（实测），**正文却是 Next 内置英文页**
 * （`This page could not be found`），与全站中文文案割裂。实测证据见
 * `docs/diagnoses/soft-404-dynamic-segment/analysis.md` §9.3 反例 1。
 *
 * ★缺陷（404 文案不分语境）：补上根级 404 时曾复用 `[symbol]/not-found.tsx` 的标的文案，
 * 于是 `/nonexistent-path-xyz` 也在说「找不到这个标的 / 该标的尚未解析」，与路由语境无关。
 * 现在根级 404 用 `copy.errors.pageNotFound*` 的页面级文案，标的文案只归 `[symbol]/not-found.tsx`，
 * 收银台的订单 404 归 `app/billing/checkout/[outTradeNo]/not-found.tsx`。
 *
 * 只写 `title`：`robots: index:false` 已由 `app/layout.tsx` 全站声明，不在叶子节点重复。
 */
export const metadata: Metadata = {
  title: copyNotFound.page.title,
};

export default function RootNotFound() {
  return (
    <main className="flex min-h-dvh items-center justify-center p-6">
      <div className="max-w-[420px] text-center">
        <p className="mono text-[11px] uppercase tracking-widest text-[var(--text-tertiary)]">404</p>
        <h1 className="mt-2 text-[18px] font-semibold tracking-tight text-[var(--text-primary)]">
          {copyNotFound.page.title}
        </h1>
        <p className="mt-1.5 text-[12.5px] leading-relaxed text-[var(--text-secondary)]">
          {copyNotFound.page.body}
        </p>
        <Link
          href="/"
          className="mt-5 inline-flex h-8 items-center rounded-[var(--radius-sm)] bg-[var(--accent)] px-3 text-[12.5px] font-medium text-[var(--accent-text)] transition-[filter] hover:brightness-110"
        >
          {copyNotFound.page.home}
        </Link>
      </div>
    </main>
  );
}
