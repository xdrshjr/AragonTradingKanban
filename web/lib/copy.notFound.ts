/**
 * 404 文案按路由语境分开的唯一真源。
 *
 * 缺陷形状：全站只有一套「找不到这个标的」文案，根级 404 与收银台 404 共用了它，
 * 于是 `/nonexistent-path-xyz` 和 `/billing/checkout/abc123` 都在说「标的尚未解析」。
 *
 * 分工：
 * - 标的 404（`app/[symbol]/not-found.tsx`）继续用 `copy.errors.notFound*`（标的语境）；
 * - 通用 404（`app/not-found.tsx`）用本文件的 `page`（页面级文案）；
 * - 收银台 404（`app/billing/checkout/[outTradeNo]/not-found.tsx`）用 `copyBilling.checkout.notFound*`。
 *
 * 单独成文件而不是塞进 `copy.ts`：`copy.ts` 已被 AC-SH-9 钉在 800 行上限内
 * （`web/tests/trust-percent.test.ts`），计费域也是同样的拆分先例（`copy.billing.ts`）。
 */
export const copyNotFound = {
  page: {
    title: '页面不存在',
    body: '这个地址没有对应的页面，可能是链接写错了，或者页面已经下线。回到首页重新开始即可。',
    home: '回到首页',
  },
} as const;
