import Link from 'next/link';

import { cn } from '@/lib/cn';
import { copy } from '@/lib/copy';
import { copyBilling } from '@/lib/copy.billing';
import { copyLegal } from '@/lib/copy.legal';

/**
 * 全站统一页脚：法律链接 + AI 生成内容免责声明（迭代一 · 商业信任底线）。
 *
 * 与 `SiteNav` 同一条纪律——**唯一真源**：`/`、认证外壳与两份法律文档都渲染这一个
 * 组件，不再各自手写一份页脚。组件本身是 RSC（没有 `'use client'`），因此接入
 * 落地页不会给首屏 JS 预算增加任何客户端代码（AC-35 / `scripts/check-bundle.mjs`）。
 *
 * 边界（刻意收窄）：
 *
 * 1. `reportLibrary` 与 `SiteNav` 同语义、**失败关闭**：只有明确 `true` 才渲染
 *    `/reports`，避免在关掉报告库能力的部署上留下死链；定价与两份法律文档始终渲染。
 * 2. 内容只接受「文案来自 `copyLegal` + 复用 `copy` / `copyBilling` 的导航标签」，
 *    页脚不复制任何文案字面量，测试据此断言同一句话只存在于 `lib/copy.legal.ts`。
 * 3. 外层间距（`margin`）由调用方通过 `className` 传入：`cn` 只是字符串拼接、不做
 *    Tailwind 冲突合并，组件自带 `mt-*` 会与调用方的间距类打架。
 */
export interface SiteFooterProps {
  /** 报告库入口开关，语义与 `SiteNav` 完全一致（缺省 `true`，失败关闭）。 */
  reportLibrary?: boolean;
  /**
   * 是否渲染导航链接（缺省 `true`）。只用于 `AuthShell` 的 `bare` 强制改密页：
   * 那是「不提供任何出口」的纯净模式（`theme.test.tsx` 钉住此时不得出现任何链接），
   * 但 AI 免责声明仍必须留在页面上。
   */
  links?: boolean;
  /** 追加在外层 `<footer>` 上的排版类（如与周围内容的间距）。 */
  className?: string;
}

const LINK_CLASS = [
  'text-[11.5px] text-[var(--text-secondary)] underline-offset-2',
  'hover:text-[var(--text-primary)] hover:underline',
].join(' ');

export function SiteFooter({
  reportLibrary = true,
  links = true,
  className,
}: SiteFooterProps) {
  return (
    <footer
      className={cn(
        'border-t border-[var(--border-subtle)] pt-4',
        'text-[10.5px] leading-relaxed text-[var(--text-tertiary)]',
        className,
      )}
    >
      {links ? (
        <nav
          aria-label={copyLegal.footer.navLabel}
          className="flex min-w-0 flex-wrap items-center gap-x-4 gap-y-1"
        >
          <Link href="/pricing" className={LINK_CLASS}>
            {copyBilling.nav.pricing}
          </Link>
          {reportLibrary ? (
            <Link href="/reports" className={LINK_CLASS}>
              {copy.library.open}
            </Link>
          ) : null}
          <Link href="/legal/terms" className={LINK_CLASS}>
            {copyLegal.footer.terms}
          </Link>
          <Link href="/legal/privacy" className={LINK_CLASS}>
            {copyLegal.footer.privacy}
          </Link>
        </nav>
      ) : null}
      <p className={links ? 'mt-2' : undefined}>{copyLegal.disclaimer}</p>
    </footer>
  );
}
