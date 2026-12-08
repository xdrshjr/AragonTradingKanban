import Link from 'next/link';

import { cn } from '@/lib/cn';
import { copy } from '@/lib/copy';
import { copyBilling } from '@/lib/copy.billing';

/**
 * 顶栏导航项的**唯一真源**（缺陷 3）。
 *
 * 缺陷背景：`/`、`/{symbol}`、`/reports`、`/pricing` 各手写了一份导航项，于是项集各不相同 ——
 * 报告页丢了「定价」、报告库页只剩「登录 / 注册」。三处顶栏的品牌、主题选择器位置完全一致，
 * 因为 `BrandMark` / `ThemeSelect` / `UserMenu` 都是共享组件，**唯独导航项是每个页面字面
 * 写死的 `<Link>` 列表**。看起来是同一个组件、实际不是，这就是成因。
 *
 * 边界（刻意收窄，不是漏改）：
 *
 * 1. 本组件只负责**导航项**这一个片段，不负责 `<header>`、标题、主题与账号入口。
 *    `/reports`、`/pricing` 的 header 是"页内标题栏"（`h1` + 副标题），只能把它放进
 *    `trailing` 槽里，替代整个 header 会把标题挤掉。
 * 2. `web/app` 下自写 header 的页面还有 billing 一族（`/billing`、`/billing/recharge`、
 *    `/billing/result`、`/billing/checkout/…`），它们与本次审计的 4 个公开页不同源，记为
 *    后续接入 —— 一次改 8 个页面就不再是"最小修复"。
 */
export interface SiteNavProps {
  /**
   * 报告库是否可用。**失败关闭**：只有明确 `true` 才渲染该项。
   *
   * `AppShell` 传的是 `features.reportLibrary === true`，因此能力探测没回来（`undefined`）
   * 时这一项不出现，与 U1 修过的"关掉报告库能力的部署上不留死链"一致；
   * 其余三个公开页不传，走缺省 `true`（它们本来就无条件链到 `/reports`）。
   */
  reportLibrary?: boolean;
  className?: string;
}

const LINK_CLASS = [
  'text-[11.5px] text-[var(--text-secondary)] underline-offset-2',
  'hover:text-[var(--text-primary)] hover:underline',
].join(' ');

export function SiteNav({ reportLibrary = true, className }: SiteNavProps) {
  return (
    <nav aria-label={copy.a11y.siteNav} className={cn('flex min-w-0 flex-wrap items-center gap-3', className)}>
      <Link href="/pricing" className={LINK_CLASS}>
        {copyBilling.nav.pricing}
      </Link>
      <Link href="/arena" className={cn(LINK_CLASS, 'inline-flex items-center gap-1')}>
        {copy.arena.nav}
      </Link>
      {reportLibrary ? (
        <Link href="/reports" className={LINK_CLASS}>
          {copy.library.open}
        </Link>
      ) : null}
    </nav>
  );
}
