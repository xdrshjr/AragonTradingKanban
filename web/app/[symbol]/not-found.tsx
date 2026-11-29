import type { Metadata } from 'next';
import Link from 'next/link';

import { copy } from '@/lib/copy';

/**
 * ★标题缺陷（analysis.md §3.2 证据 5 / §实施过程发现的方案缺陷 缺陷 2）：本组件此前没有
 * metadata 导出，于是单段 404 的 `<title>` 退化成根布局默认值「Aragon Research Terminal ·
 * 投研报告工作台」，与工作台页同标题。`generateMetadata` 一旦抛出 `notFound()`，它返回的
 * title 就被丢弃，标题改由本文件决定 —— 所以这里必须显式声明。
 *
 * 只写 `title`：`robots: index:false` 已由 `app/layout.tsx` 全站声明，是本项目唯一真源，
 * 这里重复一遍只会在日后改策略时留下第二处要同步的地方。
 */
export const metadata: Metadata = {
  title: '页面不存在',
};

export default function WorkspaceNotFound() {
  return (
    <main className="flex min-h-dvh items-center justify-center p-6">
      <div className="max-w-[420px] text-center">
        <p className="mono text-[11px] uppercase tracking-widest text-[var(--text-tertiary)]">404</p>
        <h1 className="mt-2 text-[18px] font-semibold tracking-tight text-[var(--text-primary)]">
          {copy.errors.notFoundTitle}
        </h1>
        <p className="mt-1.5 text-[12.5px] leading-relaxed text-[var(--text-secondary)]">{copy.errors.notFoundBody}</p>
        <Link
          href="/"
          className="mt-5 inline-flex h-8 items-center rounded-[var(--radius-sm)] bg-[var(--accent)] px-3 text-[12.5px] font-medium text-[var(--accent-text)] transition-[filter] hover:brightness-110"
        >
          {copy.errors.backToSearch}
        </Link>
      </div>
    </main>
  );
}
