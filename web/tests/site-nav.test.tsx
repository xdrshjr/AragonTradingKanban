import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';

import type { ReactElement } from 'react';

import { render, screen, within } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import BillingPage from '@/app/billing/page';
import CheckoutPage from '@/app/billing/checkout/[outTradeNo]/page';
import RechargePage from '@/app/billing/recharge/page';
import BillingResultPage from '@/app/billing/result/page';
import { SiteNav } from '@/components/shell/SiteNav';
import { copy } from '@/lib/copy';
import { copyAuthPages } from '@/lib/copy.authPages';
import { copyBilling } from '@/lib/copy.billing';

import { renderWithMe } from './authHarness';

/**
 * 缺陷 3：顶栏导航在不同页面不一致。
 *
 * 实测症状（生产 SSR HTML）：
 * - `/`          → 定价 / 报告库 / 登录 / 注册
 * - `/{symbol}`  → 报告库 / 登录 / 注册              （缺「定价」）
 * - `/reports`   → 回到首页 / 登录 / 注册            （缺两项，字节层就没有）
 * - `/pricing`   → 订阅中心 / 返回 / 登录 / 注册      （第 4 套）
 *
 * 根因是**四份手写列表**、没有共享组件。所以断言分两层：
 *
 * 1. `SiteNav` 本身产出完整的「定价 × 报告库」，且 `reportLibrary`
 *    能力门是**失败关闭**的（否则会在关掉报告库的部署上重造死链，U1 修过的缺陷）；
 * 2. **四个公开页与四个计费页确实都用它** —— 这一层必须查源码，因为其中多页的
 *    header 是 RSC，在 jsdom 里整体渲染它们的成本远高于这一条断言的收益，而原
 *    bug 恰好是"字节层没有这些链接"（或项集各不相同），源码断言正中靶心。
 *
 * 计费四页是同一缺陷的后续接入面：它们此前各自手写第 5–8 套导航，其中
 * `/billing/checkout/[outTradeNo]` 与 `/billing/result` 的字节层连 `/pricing`
 * 都没有，跨模块跳转断掉。接入时只替换导航片段，页内标题栏（`h1` + 副标题）与
 * 上下文返回入口必须原样保留 —— 那两条是页面的职责，不是导航的。
 */

const ROOT = process.cwd();
const source = (relative: string) => readFileSync(resolve(ROOT, relative), 'utf8');

describe('SiteNav：导航项的唯一真源（缺陷 3）', () => {
  it('两项齐全，且顺序就是 定价 → 报告库', () => {
    render(<SiteNav />);
    const links = screen.getAllByRole('link');
    expect(links.map((link) => link.textContent?.trim())).toEqual([
      copyBilling.nav.pricing,
      copy.library.open,
    ]);
    expect(links.map((link) => link.getAttribute('href'))).toEqual(['/pricing', '/reports']);
  });

  it('reportLibrary=false 时不渲染报告库（失败关闭：不留死链）', () => {
    render(<SiteNav reportLibrary={false} />);
    expect(screen.queryByRole('link', { name: copy.library.open })).toBeNull();
    // 关掉报告库不能顺手把「定价」一起关掉 —— 那正是本缺陷的一半。
    expect(screen.getByRole('link', { name: copyBilling.nav.pricing })).toBeInTheDocument();
  });

  it('有可朗读的导航名（顶栏是唯一跨模块导航，不能是匿名 nav）', () => {
    render(<SiteNav />);
    expect(screen.getByRole('navigation', { name: copy.a11y.siteNav })).toBeInTheDocument();
  });
});

describe('公开页与计费页都接入同一个 SiteNav（缺陷 3 的入口面）', () => {
  const PAGES: { file: string; label: string }[] = [
    { file: 'app/page.tsx', label: '落地页 /' },
    { file: 'app/reports/page.tsx', label: '报告库 /reports' },
    { file: 'app/pricing/page.tsx', label: '定价页 /pricing' },
    { file: 'components/shell/AppShell.tsx', label: '工作台 /{symbol}' },
    { file: 'app/billing/page.tsx', label: '订阅中心 /billing' },
    { file: 'app/billing/recharge/page.tsx', label: '额度充值 /billing/recharge' },
    {
      file: 'app/billing/checkout/[outTradeNo]/page.tsx',
      label: '收银台 /billing/checkout/[outTradeNo]',
    },
    { file: 'app/billing/result/page.tsx', label: '支付结果 /billing/result' },
  ];

  it.each(PAGES)('$label 使用 <SiteNav>，不再手写导航项', ({ file }) => {
    const text = source(file);
    expect(text, `${file} 没有接入 SiteNav`).toContain('<SiteNav');
    // 手写的这三条导航链接不该再出现在页面里（`SiteNav` 是唯一产出点）。
    expect(text).not.toMatch(/href="\/pricing"[\s\S]{0,200}?copyBilling\.nav\.pricing/);
    expect(text).not.toMatch(/href="\/reports"[\s\S]{0,200}?copy\.library\.open/);
    // 更强的判据：`/pricing` 链接只由 `SiteNav` 产出，页面源码里连裸链接都不该再有
    // —— 旧版 `/billing` 与 `/billing/recharge` 正是手写了这一条。
    expect(text, `${file} 仍手写 /pricing 链接`).not.toContain('href="/pricing"');
    // 每页只挂一个导航片段：多挂一个等于又出现第二套项集。
    expect(text.match(/<SiteNav/g)).toHaveLength(1);
  });

  it('工作台的报告库入口保持能力门（`features.reportLibrary === true` 才渲染）', () => {
    const text = source('components/shell/AppShell.tsx');
    // 丢失这个判据会在关掉报告库能力的部署上重新制造死链。
    expect(text).toMatch(/<SiteNav reportLibrary=\{features\?\.reportLibrary === true\} \/>/);
  });
});

interface BillingPage {
  file: string;
  label: string;
  titleKey: string;
  subtitleKey: string | null;
  backHref: string;
}

/**
 * 计费四页接入 `SiteNav` 时**只**替换导航片段：页内标题栏（`<header>` + `<h1>` +
 * 副标题）与上下文返回入口必须全数保留，否则就是把「导航不一致」修成「标题没了」。
 */
const BILLING_PAGES: BillingPage[] = [
  {
    file: 'app/billing/page.tsx',
    label: '/billing',
    titleKey: 'copyBilling.billingTitle',
    subtitleKey: 'copyBilling.billingSubtitle',
    backHref: '/',
  },
  {
    file: 'app/billing/recharge/page.tsx',
    label: '/billing/recharge',
    titleKey: 'copyBilling.recharge.title',
    subtitleKey: 'copyBilling.recharge.subtitle',
    backHref: '/',
  },
  {
    file: 'app/billing/checkout/[outTradeNo]/page.tsx',
    label: '/billing/checkout/[outTradeNo]',
    titleKey: 'copyBilling.checkout.title',
    subtitleKey: 'copyBilling.checkout.subtitle',
    backHref: '/billing',
  },
  {
    file: 'app/billing/result/page.tsx',
    label: '/billing/result',
    titleKey: 'copyBilling.result.title',
    subtitleKey: null,
    backHref: '/billing',
  },
];

describe('计费四页接入 SiteNav 后仍保留页内标题栏与返回入口', () => {
  it.each(BILLING_PAGES)('$label 保留 <header> 与 <h1> 标题', ({ file, titleKey }) => {
    const text = source(file);
    // header 仍是页内标题栏，`SiteNav` 不能把它整体替换掉（那会把 h1 挤没）。
    expect(text).toContain('<header');
    expect(text).toMatch(/<h1[\s\S]{0,200}?\{[\s\S]{0,60}?\}\s*<\/h1>/);
    expect(text, `${file} 丢了标题文案 ${titleKey}`).toContain(`{${titleKey}}`);
  });

  it.each(BILLING_PAGES)('$label 副标题按原样保留', ({ file, subtitleKey }) => {
    const text = source(file);
    if (subtitleKey === null) {
      // 支付结果页本来就没有副标题，接入时也不该凭空造一条。
      expect(text).not.toContain('copyBilling.result.subtitle');
      return;
    }
    expect(text, `${file} 丢了副标题 ${subtitleKey}`).toContain(`{${subtitleKey}}`);
    expect(text).toMatch(/<p[\s\S]{0,200}?\{[\s\S]{0,60}?\}\s*<\/p>/);
  });

  it.each(BILLING_PAGES)('$label 的返回入口仍指向 $backHref', ({ file, backHref }) => {
    expect(source(file)).toContain(`href="${backHref}"`);
  });
});

/**
 * 边界测试：把计费四页**整页渲染**出来（页面 RSC × SiteNav × 鉴权门 × 计费数据层）。
 *
 * 上面的源码断言只能证明「文件里写着 `<SiteNav`」；它挡不住下面三件事：
 * 1. SiteNav 被写进一个恒假分支 / 渲染直接抛错（字节层有、用户看不到）；
 * 2. 页面上仍留着手写的 `/pricing` 链接，与 SiteNav 的产出一起出现两份；
 * 3. 游客态（RequireAuth 拦住内容）时连标题栏与导航一起消失。
 *
 * 因此这里只替换 IO 边界（RSC 取数 `billingServerApi` / `serverApi` 与路由），
 * 鉴权门、SiteNav、客户端数据层全部用真实实现。
 */

const serverStub = vi.hoisted(() => ({
  plans: vi.fn(),
  orders: vi.fn(),
  me: vi.fn(),
}));

const routerStub = vi.hoisted(() => ({
  push: vi.fn(),
  replace: vi.fn(),
  refresh: vi.fn(),
}));

vi.mock('@/lib/billingServer', () => ({
  billingServerApi: async () => ({ plans: serverStub.plans, orders: serverStub.orders }),
}));

vi.mock('@/lib/serverApi', () => ({
  serverApi: async () => ({ me: serverStub.me }),
}));

vi.mock('next/navigation', () => ({
  useRouter: () => routerStub,
  notFound: () => {
    const error = new Error('NEXT_NOT_FOUND');
    (error as Error & { digest?: string }).digest = 'NEXT_HTTP_ERROR_FALLBACK;404';
    throw error;
  },
}));

const NAV_ITEMS = [
  { label: copyBilling.nav.pricing, href: '/pricing' },
  { label: copy.library.open, href: '/reports' },
];

function linkPairs(scope: HTMLElement): { label: string; href: string }[] {
  return within(scope)
    .getAllByRole('link')
    .map((link) => ({
      label: (link.textContent ?? '').trim(),
      href: link.getAttribute('href') ?? '',
    }));
}

function singleSiteNav(container: HTMLElement): HTMLElement {
  const navs = within(container).getAllByRole('navigation', { name: copy.a11y.siteNav });
  expect(navs, '每页只应挂一个 SiteNav（多挂一个就是第二套导航项集）').toHaveLength(1);
  const nav = navs[0]!;
  expect(linkPairs(nav)).toEqual(NAV_ITEMS);
  // 迭代二：`/billing` 与 `/billing/recharge` 接入了共享 `SiteFooter`，页脚里也有
  // 一条 `/pricing`（与顶栏同源，不是手写的第二套导航）。所以这里把页脚排除后再
  // 断言「页脚之外的 `/pricing` 只由 SiteNav 产出一处」：手写的那条若复活会是 2。
  const footer = container.querySelector('footer');
  const outsideFooter = Array.from(container.querySelectorAll('a[href="/pricing"]')).filter(
    (link) => !footer?.contains(link),
  );
  expect(outsideFooter, '页脚之外的 /pricing 只应由 SiteNav 产出一次').toHaveLength(1);
  expect(nav.contains(outsideFooter[0]!)).toBe(true);
  return nav;
}

function headerOf(container: HTMLElement): HTMLElement {
  const header = container.querySelector('header');
  if (!header) throw new Error('计费页丢了页内标题栏 <header>');
  return header;
}

function guestGateOf(): HTMLElement {
  return screen.getByRole('region', { name: copyAuthPages.errors.unauthorized.message });
}

describe('计费四页整页渲染边界：SiteNav 真的在 header 里，且全页只有一个导航真源', () => {
  beforeEach(() => {
    routerStub.push.mockReset();
    routerStub.replace.mockReset();
    routerStub.refresh.mockReset();
    serverStub.plans.mockReset();
    serverStub.orders.mockReset();
    serverStub.me.mockReset();
    serverStub.plans.mockResolvedValue({ items: [] });
    serverStub.orders.mockResolvedValue({ items: [] });
    serverStub.me.mockResolvedValue(null);
  });

  it('/billing：header 保留 h1 与副标题，SiteNav 在 header 内，游客也看得到导航', () => {
    const { container } = renderWithMe(<BillingPage />);
    const header = headerOf(container);
    expect(within(header).getByRole('heading', { level: 1 })).toHaveTextContent(
      copyBilling.billingTitle,
    );
    expect(within(header).getByText(copyBilling.billingSubtitle)).toBeInTheDocument();
    expect(header.contains(singleSiteNav(container))).toBe(true);
    expect(within(header).getByRole('link', { name: copyBilling.common.back })).toHaveAttribute(
      'href',
      '/',
    );
    // 游客被 RequireAuth 拦住内容，但标题栏与导航必须还在。
    expect(guestGateOf()).toBeInTheDocument();
  });

  it('/billing/recharge：header 保留 h1 与副标题，空目录降级也不丢导航与返回入口', async () => {
    const { container } = renderWithMe(await RechargePage());
    const header = headerOf(container);
    expect(within(header).getByRole('heading', { level: 1 })).toHaveTextContent(
      copyBilling.recharge.title,
    );
    expect(within(header).getByText(copyBilling.recharge.subtitle)).toBeInTheDocument();
    expect(header.contains(singleSiteNav(container))).toBe(true);
    expect(within(header).getByRole('link', { name: copyBilling.nav.billing })).toHaveAttribute(
      'href',
      '/billing',
    );
    expect(within(header).getByRole('link', { name: copyBilling.common.back })).toHaveAttribute(
      'href',
      '/',
    );
    expect(screen.getByText(copyBilling.recharge.empty)).toBeInTheDocument();
  });

  it('/billing/recharge：目录接口失败时降级为空目录，页面不炸且导航仍在', async () => {
    serverStub.plans.mockRejectedValue(new Error('plans down'));
    serverStub.me.mockRejectedValue(new Error('me down'));
    const { container } = renderWithMe(await RechargePage());
    singleSiteNav(container);
    expect(within(headerOf(container)).getByRole('heading', { level: 1 })).toHaveTextContent(
      copyBilling.recharge.title,
    );
    expect(screen.getByText(copyBilling.recharge.empty)).toBeInTheDocument();
  });

  it('/billing/checkout/[outTradeNo]：订单命中时保留标题栏、副标题与 /billing 返回入口', async () => {
    serverStub.orders.mockResolvedValue({ items: [{ id: 'po_1', outTradeNo: 'po_1' }] });
    const { container } = renderWithMe(
      await CheckoutPage({ params: Promise.resolve({ outTradeNo: 'po_1' }) }),
    );
    const header = headerOf(container);
    expect(within(header).getByRole('heading', { level: 1 })).toHaveTextContent(
      copyBilling.checkout.title,
    );
    expect(within(header).getByText(copyBilling.checkout.subtitle)).toBeInTheDocument();
    expect(header.contains(singleSiteNav(container))).toBe(true);
    expect(within(header).getByRole('link', { name: copyBilling.nav.billing })).toHaveAttribute(
      'href',
      '/billing',
    );
  });

  it('/billing/checkout/[outTradeNo]：订单查不到仍走 404（notFound 先于任何渲染）', async () => {
    serverStub.orders.mockResolvedValue({ items: [] });
    await expect(
      CheckoutPage({ params: Promise.resolve({ outTradeNo: 'missing' }) }),
    ).rejects.toThrow('NEXT_NOT_FOUND');
  });

  it('/billing/result：缺订单号时显示提示与「去订阅中心」，SiteNav 仍在', async () => {
    const { container } = renderWithMe(
      await BillingResultPage({ searchParams: Promise.resolve({}) }),
    );
    const header = headerOf(container);
    expect(within(header).getByRole('heading', { level: 1 })).toHaveTextContent(
      copyBilling.result.title,
    );
    expect(header.contains(singleSiteNav(container))).toBe(true);
    expect(screen.getByText(copyBilling.result.missing)).toBeInTheDocument();
    expect(
      screen.getByRole('link', { name: copyBilling.result.goBilling }),
    ).toHaveAttribute('href', '/billing');
  });

  it('/billing/result：只有空白订单号也按缺订单号处理（不渲染登录门）', async () => {
    const { container } = renderWithMe(
      await BillingResultPage({ searchParams: Promise.resolve({ outTradeNo: '   ' }) }),
    );
    singleSiteNav(container);
    expect(screen.getByText(copyBilling.result.missing)).toBeInTheDocument();
    expect(
      screen.queryByRole('region', { name: copyAuthPages.errors.unauthorized.message }),
    ).toBeNull();
  });

  it('/billing/result：带订单号时游客被登录门拦住，但导航与标题仍可见', async () => {
    const { container } = renderWithMe(
      await BillingResultPage({ searchParams: Promise.resolve({ outTradeNo: 'po_9' }) }),
    );
    singleSiteNav(container);
    expect(guestGateOf()).toBeInTheDocument();
    expect(within(headerOf(container)).getByRole('heading', { level: 1 })).toHaveTextContent(
      copyBilling.result.title,
    );
  });

  it('四页渲染出的导航项与独立 <SiteNav /> 完全一致（同一真源，无页面私有变体）', async () => {
    serverStub.orders.mockResolvedValue({ items: [{ id: 'po_1', outTradeNo: 'po_1' }] });
    const reference = render(<SiteNav />);
    const expected = linkPairs(screen.getByRole('navigation', { name: copy.a11y.siteNav }));
    reference.unmount();

    const pages: [string, () => ReactElement | Promise<ReactElement>][] = [
      ['/billing', () => <BillingPage />],
      ['/billing/recharge', () => RechargePage()],
      [
        '/billing/checkout/[outTradeNo]',
        () => CheckoutPage({ params: Promise.resolve({ outTradeNo: 'po_1' }) }),
      ],
      ['/billing/result', () => BillingResultPage({ searchParams: Promise.resolve({}) })],
    ];
    for (const [label, renderPage] of pages) {
      const view = renderWithMe(await renderPage());
      const nav = within(view.container).getByRole('navigation', { name: copy.a11y.siteNav });
      expect(linkPairs(nav), `${label} 的导航项与 SiteNav 不一致`).toEqual(expected);
      view.unmount();
    }
  });
});
