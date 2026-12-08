import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';

import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';

import { SiteNav } from '@/components/shell/SiteNav';
import { copy } from '@/lib/copy';
import { copyBilling } from '@/lib/copy.billing';

/**
 * 缺陷 3：顶栏导航在不同页面不一致。
 *
 * 实测症状（生产 SSR HTML）：
 * - `/`          → 定价 / 竞技台 / 报告库 / 登录 / 注册
 * - `/{symbol}`  → 竞技台 / 报告库 / 登录 / 注册     （缺「定价」）
 * - `/reports`   → 回到首页 / 登录 / 注册            （缺三项，字节层就没有）
 * - `/pricing`   → 订阅中心 / 返回 / 登录 / 注册      （第 4 套）
 *
 * 根因是**四份手写列表**、没有共享组件。所以断言分两层：
 *
 * 1. `SiteNav` 本身产出完整的「定价 × 竞技台 × 报告库」，且 `reportLibrary`
 *    能力门是**失败关闭**的（否则会在关掉报告库的部署上重造死链，U1 修过的缺陷）；
 * 2. **四个公开页确实都用它** —— 这一层必须查源码，因为其中两页的 header 是 RSC，
 *    在 jsdom 里整体渲染它们的成本远高于这一条断言的收益，而原 bug 恰好是
 *    "字节层没有这些链接"，源码断言正中靶心。
 */

const ROOT = process.cwd();
const source = (relative: string) => readFileSync(resolve(ROOT, relative), 'utf8');
describe('SiteNav：导航项的唯一真源（缺陷 3）', () => {
  it('三项齐全，且顺序就是 定价 → 竞技台 → 报告库', () => {
    render(<SiteNav />);
    const links = screen.getAllByRole('link');
    expect(links.map((link) => link.textContent?.trim())).toEqual([
      copyBilling.nav.pricing,
      copy.arena.nav,
      copy.library.open,
    ]);
    expect(links.map((link) => link.getAttribute('href'))).toEqual([
      '/pricing',
      '/arena',
      '/reports',
    ]);
  });

  it('reportLibrary=false 时不渲染报告库（失败关闭：不留死链）', () => {
    render(<SiteNav reportLibrary={false} />);
    expect(screen.queryByRole('link', { name: copy.library.open })).toBeNull();
    // 关掉报告库不能顺手把「定价」一起关掉 —— 那正是本缺陷的一半。
    expect(screen.getByRole('link', { name: copyBilling.nav.pricing })).toBeInTheDocument();
    expect(screen.getByRole('link', { name: copy.arena.nav })).toBeInTheDocument();
  });

  it('有可朗读的导航名（顶栏是唯一跨模块导航，不能是匿名 nav）', () => {
    render(<SiteNav />);
    expect(screen.getByRole('navigation', { name: copy.a11y.siteNav })).toBeInTheDocument();
  });
});

describe('四个公开页都接入同一个 SiteNav（缺陷 3 的入口面）', () => {
  const PAGES: { file: string; label: string }[] = [
    { file: 'app/page.tsx', label: '落地页 /' },
    { file: 'app/reports/page.tsx', label: '报告库 /reports' },
    { file: 'app/pricing/page.tsx', label: '定价页 /pricing' },
    { file: 'components/shell/AppShell.tsx', label: '工作台 /{symbol}' },
  ];

  it.each(PAGES)('$label 使用 <SiteNav>，不再手写导航项', ({ file }) => {
    const text = source(file);
    expect(text, `${file} 没有接入 SiteNav`).toContain('<SiteNav');
    // 手写的这三条导航链接不该再出现在页面里（`SiteNav` 是唯一产出点）。
    expect(text).not.toMatch(/href="\/pricing"[\s\S]{0,200}?copyBilling\.nav\.pricing/);
    expect(text).not.toMatch(/href="\/arena"[\s\S]{0,200}?copy\.arena\.nav/);
    expect(text).not.toMatch(/href="\/reports"[\s\S]{0,200}?copy\.library\.open/);
  });

  it('工作台的报告库入口保持能力门（`features.reportLibrary === true` 才渲染）', () => {
    const text = source('components/shell/AppShell.tsx');
    // 丢失这个判据会在关掉报告库能力的部署上重新制造死链。
    expect(text).toMatch(/<SiteNav reportLibrary=\{features\?\.reportLibrary === true\} \/>/);
  });
});
