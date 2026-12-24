import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';

import type { ReactElement } from 'react';

import { render, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import BillingPage from '@/app/billing/page';
import RechargePage from '@/app/billing/recharge/page';
import ReportsPage from '@/app/reports/page';
import { SiteFooter } from '@/components/shell/SiteFooter';
import { copy } from '@/lib/copy';
import { copyBilling } from '@/lib/copy.billing';
import { copyLegal } from '@/lib/copy.legal';
import type { LibraryResponse } from '@/lib/types';

import { renderWithMe } from './authHarness';

/**
 * 迭代二 · 页脚接入面（报告库与计费页统一页脚）。
 *
 * 迭代一把 `SiteFooter`（法律链接 + AI 免责声明）接进了落地页、AuthShell 与两份
 * 法律文档，但 `/reports`、`/billing`、`/billing/recharge` 三页仍然没有统一页脚——
 * 用户在最需要信任信号的付费路径上看不到服务条款与隐私政策入口。
 *
 * 这组用例守住三件事，缺一层就会出现"看起来接上了、其实没有"：
 *
 * 1. **渲染面**：三个页面整页渲染后，DOM 里恰好一个 `<footer>`，四个链接与 AI
 *    免责声明齐全（与独立渲染的 `<SiteFooter />` 同一真源，不是页面手写的副本）；
 * 2. **布局面**：`/reports` 主容器是 `h-dvh overflow-hidden`（滚动由列表自己的
 *    `overflow-y-auto` 持有），页脚必须落在滚动区之外、是主容器的直接 flex 子项
 *    且 `shrink-0`——否则要么被裁掉，要么变成第二个滚动容器与列表抢滚动条；
 * 3. **降级面**：读接口失败或能力关闭时，页脚（法律链接）仍在；且 `reportLibrary`
 *    失败关闭语义与 `SiteNav` 一致（关掉报告库能力时页脚不留 `/reports` 死链）。
 */

const ROOT = process.cwd();
const source = (relative: string) => readFileSync(resolve(ROOT, relative), 'utf8');

const EXPECTED_LINKS = [
  { href: '/pricing', label: copyBilling.nav.pricing },
  { href: '/reports', label: copy.library.open },
  { href: '/legal/terms', label: copyLegal.footer.terms },
  { href: '/legal/privacy', label: copyLegal.footer.privacy },
];

function footerOf(container: HTMLElement): HTMLElement {
  const footers = container.querySelectorAll('footer');
  expect(footers, '页面上应恰好渲染一个 <footer>（多一个就是手写了第二份页脚）').toHaveLength(1);
  return footers[0] as HTMLElement;
}

function assertFooterContract(footer: HTMLElement): void {
  const links = within(footer).getAllByRole('link');
  expect(links.map((link) => (link.textContent ?? '').trim())).toEqual(
    EXPECTED_LINKS.map((item) => item.label),
  );
  expect(links.map((link) => link.getAttribute('href'))).toEqual(
    EXPECTED_LINKS.map((item) => item.href),
  );
  expect(
    within(footer).getByRole('navigation', { name: copyLegal.footer.navLabel }),
  ).toBeInTheDocument();
  expect(within(footer).getByText(copyLegal.disclaimer)).toBeInTheDocument();
  // AI 免责声明是"信任底线"：两句话必须在同一段里（不构成投资建议 + 仅供研究参考）。
  expect(copyLegal.disclaimer).toContain('仅供研究参考');
  expect(copyLegal.disclaimer).toContain('不构成投资建议');
  expect(copyLegal.disclaimer).toContain('AI');
}

/**
 * `/reports` 的滚动条只属于列表容器（`role="listbox"`，`overflow-y-auto`），
 * 主容器 `overflow-hidden` 不滚。页脚必须是主容器的直接子项，从页脚向上走到
 * `<main>` 的路径上不能再出现任何滚动容器。
 */
function assertFooterOutsideScrollArea(container: HTMLElement): void {
  const footer = footerOf(container);
  const main = footer.parentElement;
  expect(main?.tagName).toBe('MAIN');
  expect(main?.className).toContain('h-dvh');
  expect(main?.className).toContain('overflow-hidden');
  expect(main?.className).toContain('flex-col');
  expect(footer.className, '空间紧张时必须先压缩列表，不能压扁页脚').toContain('shrink-0');

  const listbox = container.querySelector('[role="listbox"]');
  if (listbox) {
    expect(listbox.contains(footer), '页脚不能落在列表滚动容器里').toBe(false);
    expect(
      listbox.compareDocumentPosition(footer) & Node.DOCUMENT_POSITION_FOLLOWING,
      '页脚必须排在列表之后（容器底部固定区）',
    ).toBeTruthy();
  }

  let node: HTMLElement | null = footer;
  while (node && node !== main) {
    expect(node.className, '页脚与主容器之间不得出现第二个滚动容器').not.toMatch(
      /overflow-y-auto|overflow-auto/,
    );
    node = node.parentElement;
  }
}

/* ── IO 边界：三页的 RSC 取数与路由 ────────────────────────────────────────── */

const serverStub = vi.hoisted(() => ({
  reportLibrary: vi.fn(),
  capabilities: vi.fn(),
  me: vi.fn(),
  plans: vi.fn(),
}));

const routerStub = vi.hoisted(() => ({
  push: vi.fn(),
  replace: vi.fn(),
  refresh: vi.fn(),
}));

vi.mock('@/lib/serverApi', () => ({
  serverApi: async () => ({
    reportLibrary: serverStub.reportLibrary,
    capabilities: serverStub.capabilities,
    me: serverStub.me,
  }),
}));

vi.mock('@/lib/billingServer', () => ({
  billingServerApi: async () => ({ plans: serverStub.plans }),
}));

vi.mock('next/navigation', () => ({
  useRouter: () => routerStub,
  useSearchParams: () => new URLSearchParams(''),
  notFound: () => {
    throw new Error('NEXT_NOT_FOUND');
  },
}));

const EMPTY_LIBRARY: LibraryResponse = {
  items: [],
  total: 0,
  counts: {},
  active: [],
  nextCursor: null,
};

const CAPABILITIES_ON = { features: { reportLibrary: true } };
const CAPABILITIES_OFF = { features: { reportLibrary: false } };

const fetchMock = vi.fn<typeof fetch>();

beforeEach(() => {
  serverStub.reportLibrary.mockReset();
  serverStub.capabilities.mockReset();
  serverStub.me.mockReset();
  serverStub.plans.mockReset();
  serverStub.reportLibrary.mockResolvedValue(EMPTY_LIBRARY);
  serverStub.capabilities.mockResolvedValue(CAPABILITIES_ON);
  serverStub.me.mockResolvedValue(null);
  serverStub.plans.mockResolvedValue({ items: [] });

  // 页面整页渲染时客户端数据层仍会挂载（TanStack Query）。任何意外请求都给一个
  // 合法的空库而不是打到真实网络：失败原因只应是断言，不应是未处理的拒约。
  fetchMock.mockReset();
  fetchMock.mockImplementation(async () => ({
    ok: true,
    status: 200,
    json: async () => EMPTY_LIBRARY,
    text: async () => JSON.stringify(EMPTY_LIBRARY),
  }) as unknown as Response);
  vi.stubGlobal('fetch', fetchMock);
});

afterEach(() => {
  vi.unstubAllGlobals();
});

/* ── 源码接入面：三页都引用共享 SiteFooter，且不手写第二份免责声明 ─────────── */

describe('三页接入共享 SiteFooter（不再各写一份页脚）', () => {
  const PAGES = [
    'app/reports/page.tsx',
    'app/billing/page.tsx',
    'app/billing/recharge/page.tsx',
  ];

  it.each(PAGES)('%s 引用并渲染 <SiteFooter>，且只有一处', (file) => {
    const text = source(file);
    expect(text, `${file} 没有接入 SiteFooter`).toContain(
      "import { SiteFooter } from '@/components/shell/SiteFooter';",
    );
    expect(text).toContain('<SiteFooter');
    expect(text.match(/<SiteFooter/g)).toHaveLength(1);
  });

  it.each(PAGES)('%s 不硬编码免责声明字面量，也不手写 <footer>', (file) => {
    const text = source(file);
    expect(text).not.toContain('本产品由 AI 生成研究报告');
    expect(text).not.toContain(copyLegal.disclaimer);
    expect(text).not.toContain('<footer');
  });

  it.each(PAGES)('%s 的 metadata 区域不出现品牌字面量或 copy.brand', (file) => {
    const text = source(file);
    const start = text.indexOf('export const metadata');
    const end = text.indexOf('};', start);
    expect(start).toBeGreaterThanOrEqual(0);
    const region = text.slice(start, end + 2);
    for (const token of ['copy.brand', 'copy.brandSuffix', 'Aragon', 'Research Terminal']) {
      expect(region, `${file} 的 metadata 区域出现了 ${token}`).not.toContain(token);
    }
  });
});

/* ── /reports：渲染 + overflow-hidden 布局不破坏 ──────────────────────────── */

describe('/reports 页脚：渲染齐全且不破坏 h-dvh overflow-hidden 布局', () => {
  it('整页渲染出唯一页脚，四链接与 AI 免责声明齐全', async () => {
    const { container } = renderWithMe(
      await ReportsPage({ searchParams: Promise.resolve({}) }),
    );
    assertFooterContract(footerOf(container));
  });

  it('页脚在滚动区之外：主容器仍 overflow-hidden，页脚是直接子项且 shrink-0', async () => {
    const { container } = renderWithMe(
      await ReportsPage({ searchParams: Promise.resolve({}) }),
    );
    assertFooterOutsideScrollArea(container);
  });

  it('有报告行时列表仍在自己的滚动容器里，页脚不进入该容器', async () => {
    const item = {
      report: {
        id: '0123456789abcdef0123456789abcdef',
        instrumentId: 'CN:600519.SH',
        version: 3,
        status: 'ready',
        title: '贵州茅台 · 投研报告',
        headline: '毛利率承压，维持中性',
        stance: 'hold',
        asOf: '2026-02-01',
        generatedAt: '2026-02-09T12:00:00.000Z',
        isLatest: true,
        pinned: false,
        archived: false,
        provisional: false,
        groundedRatio: 0.87,
        quality: { groundedRatio: 0.87, missingSections: [], prunedBlocks: 0, source: 'aragon' },
        costKnown: false,
        docBytes: 2048,
      },
      instrument: {
        id: 'CN:600519.SH',
        symbol: '600519.SH',
        name: '贵州茅台',
        market: 'CN',
        currency: 'CNY',
      },
      docSha1: null,
      integrity: 'ok',
      deletedAt: null,
    };
    serverStub.reportLibrary.mockResolvedValue({
      ...EMPTY_LIBRARY,
      items: [item],
      total: 1,
      counts: { all: 1, latest: 1 },
    });
    const { container } = renderWithMe(
      await ReportsPage({ searchParams: Promise.resolve({}) }),
    );
    const listbox = container.querySelector('[role="listbox"]');
    expect(listbox, '列表没有渲染出 role=listbox（既有报告库行为被破坏）').not.toBeNull();
    expect(listbox?.className).toContain('overflow-y-auto');
    assertFooterOutsideScrollArea(container);
  });

  it('报告库能力关闭（reportLibrary=false）时页脚仍在，但不留 /reports 死链', async () => {
    serverStub.capabilities.mockResolvedValue(CAPABILITIES_OFF);
    const { container } = renderWithMe(
      await ReportsPage({ searchParams: Promise.resolve({}) }),
    );
    const footer = footerOf(container);
    expect(within(footer).queryByRole('link', { name: copy.library.open })).toBeNull();
    expect(within(footer).getByRole('link', { name: copyBilling.nav.pricing })).toHaveAttribute(
      'href',
      '/pricing',
    );
    expect(within(footer).getByRole('link', { name: copyLegal.footer.terms })).toHaveAttribute(
      'href',
      '/legal/terms',
    );
    expect(within(footer).getByRole('link', { name: copyLegal.footer.privacy })).toHaveAttribute(
      'href',
      '/legal/privacy',
    );
    expect(within(footer).getByText(copyLegal.disclaimer)).toBeInTheDocument();
  });

  it('取数失败（库与能力都 reject）时仍降级渲染并保留页脚', async () => {
    serverStub.reportLibrary.mockRejectedValue(new Error('reports down'));
    serverStub.capabilities.mockRejectedValue(new Error('caps down'));
    const { container } = renderWithMe(
      await ReportsPage({ searchParams: Promise.resolve({}) }),
    );
    assertFooterContract(footerOf(container));
    assertFooterOutsideScrollArea(container);
  });

  it('header 里的 SiteNav 与页脚同时存在：导航仍只有一处 SiteNav 地标', async () => {
    const { container } = renderWithMe(
      await ReportsPage({ searchParams: Promise.resolve({}) }),
    );
    const topNavs = within(container).getAllByRole('navigation', { name: copy.a11y.siteNav });
    expect(topNavs).toHaveLength(1);
    const footerNav = within(container).getByRole('navigation', {
      name: copyLegal.footer.navLabel,
    });
    expect(footerNav).not.toBe(topNavs[0]);
  });
});

/* ── /billing 与 /billing/recharge：渲染齐全 ──────────────────────────────── */

describe('/billing 页脚：渲染齐全（游客被登录门拦住也不丢法律链接）', () => {
  it('整页渲染出唯一页脚，四链接与 AI 免责声明齐全', () => {
    const { container } = renderWithMe(<BillingPage />);
    assertFooterContract(footerOf(container));
  });

  it('页脚贴底：主容器是 min-h-dvh flex-col，页脚容器带 mt-auto 且不在头部 header 里', () => {
    const { container } = renderWithMe(<BillingPage />);
    const footer = footerOf(container);
    const main = container.querySelector('main');
    expect(main?.className).toContain('min-h-dvh');
    expect(main?.className).toContain('flex-col');
    // 间距走外层容器（SiteFooter 的 cn 不做 Tailwind 冲突合并，`pt-*` 会与
    // 组件自带的 `pt-4` 打架），所以页脚包在一层只负责间距的节点里。
    expect(footer.parentElement?.className).toContain('mt-auto');
    expect(main?.contains(footer)).toBe(true);
    expect(container.querySelector('header')?.contains(footer)).toBe(false);
  });

  it('header 的 SiteNav 地标与页脚导航地标互不重名，且 SiteNav 只有一处', () => {
    const { container } = renderWithMe(<BillingPage />);
    const topNavs = within(container).getAllByRole('navigation', { name: copy.a11y.siteNav });
    expect(topNavs).toHaveLength(1);
    const footerNav = within(footerOf(container)).getByRole('navigation', {
      name: copyLegal.footer.navLabel,
    });
    expect(footerNav).not.toBe(topNavs[0]);
  });
});

describe('/billing/recharge 页脚：渲染齐全（空目录降级也保留）', () => {
  it('整页渲染出唯一页脚，四链接与 AI 免责声明齐全', async () => {
    const { container } = renderWithMe(await RechargePage());
    assertFooterContract(footerOf(container));
  });

  it('额度包目录接口失败降级为空目录时，页脚仍完整渲染', async () => {
    serverStub.plans.mockRejectedValue(new Error('plans down'));
    serverStub.me.mockRejectedValue(new Error('me down'));
    const { container } = renderWithMe(await RechargePage());
    assertFooterContract(footerOf(container));
  });

  it('有额度包时页脚仍在页面底部，且排在目录卡片之后', async () => {
    serverStub.plans.mockResolvedValue({
      items: [
        {
          id: 'pack_10',
          name: '10 次额度包',
          kind: 'credit',
          tier: 1,
          priceCents: 990,
          periodDays: 0,
          dailyReportLimit: 0,
          dailyDeepAskLimit: 0,
          periodGrantReport: 10,
          periodGrantDeepAsk: 0,
          features: [],
          purchasable: true,
        },
      ],
    });
    const { container } = renderWithMe(await RechargePage());
    const footer = footerOf(container);
    expect(container.querySelectorAll('[data-testid="credit-pack-card"]')).toHaveLength(1);
    const main = container.querySelector('main');
    expect(main?.className).toContain('min-h-dvh');
    // 间距容器贴底（`mt-auto`），页脚本身只保留 `SiteFooter` 自带的样式。
    expect(footer.parentElement?.className).toContain('mt-auto');
    expect(main?.contains(footer)).toBe(true);
    const pack = container.querySelector('[data-testid="credit-pack-card"]') as HTMLElement;
    expect(
      pack.compareDocumentPosition(footer) & Node.DOCUMENT_POSITION_FOLLOWING,
      '页脚应排在额度包目录之后',
    ).toBeTruthy();
  });

  it('返回入口与 SiteNav 保留：页脚只是追加，不替换 header', async () => {
    const { container } = renderWithMe(await RechargePage());
    const header = container.querySelector('header') as HTMLElement;
    expect(header).not.toBeNull();
    expect(within(header).getByRole('heading', { level: 1 })).toBeInTheDocument();
    expect(within(header).getByRole('link', { name: copyBilling.common.back })).toHaveAttribute(
      'href',
      '/',
    );
    expect(within(header).getByRole('link', { name: copyBilling.nav.billing })).toHaveAttribute(
      'href',
      '/billing',
    );
    expect(header.contains(footerOf(container))).toBe(false);
  });
});

/* ── 三页页脚与独立 <SiteFooter /> 逐字一致（同一真源，无页面私有变体） ───── */

describe('三页渲染出的页脚与独立 <SiteFooter /> 完全一致', () => {
  it('链接文本、href 与免责声明逐字相同', async () => {
    const reference = render(<SiteFooter />);
    const refFooter = reference.container.querySelector('footer') as HTMLElement;
    const refLinks = within(refFooter)
      .getAllByRole('link')
      .map((link) => ({
        label: (link.textContent ?? '').trim(),
        href: link.getAttribute('href'),
      }));
    const refText = (refFooter.textContent ?? '').trim();
    reference.unmount();

    const pages: [string, () => Promise<ReactElement>][] = [
      ['/reports', async () => await ReportsPage({ searchParams: Promise.resolve({}) })],
      ['/billing', async () => <BillingPage />],
      ['/billing/recharge', () => RechargePage()],
    ];

    for (const [label, renderPage] of pages) {
      const view = renderWithMe(await renderPage());
      const footer = footerOf(view.container);
      const links = within(footer)
        .getAllByRole('link')
        .map((link) => ({
          label: (link.textContent ?? '').trim(),
          href: link.getAttribute('href'),
        }));
      expect(links, `${label} 的页脚链接与 SiteFooter 不一致`).toEqual(refLinks);
      expect((footer.textContent ?? '').trim(), `${label} 的页脚文案与 SiteFooter 不一致`).toBe(
        refText,
      );
      view.unmount();
    }
  });

  it('三页的 /pricing 链接来自页脚 + 顶栏 SiteNav（各一处，共两处）', async () => {
    const cases: [string, () => Promise<ReactElement>][] = [
      ['/reports', async () => await ReportsPage({ searchParams: Promise.resolve({}) })],
      ['/billing', async () => <BillingPage />],
      ['/billing/recharge', () => RechargePage()],
    ];
    for (const [label, renderPage] of cases) {
      const view = renderWithMe(await renderPage());
      expect(
        view.container.querySelectorAll('a[href="/pricing"]'),
        `${label} 的 /pricing 应恰好出现两处：SiteNav + SiteFooter`,
      ).toHaveLength(2);
      view.unmount();
    }
  });
});

/* ── 跨模块边界：页脚 ↔ 法律页 ↔ 顶栏 SiteNav 的链接真源一致 ──────────────── */

describe('跨模块边界：三页页脚与本仓库其它入口页的页脚同一合同', () => {
  it('落地页 / 与两份法律页也渲染同一个 SiteFooter（同一份链接与免责声明）', () => {
    const files = ['app/page.tsx', 'app/legal/terms/page.tsx', 'app/legal/privacy/page.tsx'];
    for (const file of files) {
      const text = source(file);
      expect(text, `${file} 没有接入 SiteFooter`).toContain(
        "import { SiteFooter } from '@/components/shell/SiteFooter';",
      );
      expect(text.match(/<SiteFooter/g), `${file} 手写了第二份页脚`).toHaveLength(1);
    }
  });

  it('页脚的 /legal/terms 与 /legal/privacy 指向真实存在的页面（不留死链）', () => {
    for (const [href, page] of [
      ['/legal/terms', 'app/legal/terms/page.tsx'],
      ['/legal/privacy', 'app/legal/privacy/page.tsx'],
      ['/pricing', 'app/pricing/page.tsx'],
      ['/reports', 'app/reports/page.tsx'],
    ] as const) {
      expect(href.length).toBeGreaterThan(0);
      expect(() => source(page), `页脚链接 ${href} 的目标页面缺失`).not.toThrow();
    }
  });

  it('顶栏 SiteNav 与页脚不再出现手写 /pricing 链接（唯一真源：SiteNav + SiteFooter）', () => {
    for (const file of [
      'app/reports/page.tsx',
      'app/billing/page.tsx',
      'app/billing/recharge/page.tsx',
    ]) {
      expect(source(file)).not.toContain('href="/pricing"');
    }
  });

  it('页脚文案的唯一真源在 copy.legal.ts：三页与独立 SiteFooter 共用同一字符串', () => {
    const legal = source('lib/copy.legal.ts');
    expect(legal).toContain(copyLegal.disclaimer);
    expect(legal).toContain(copyLegal.footer.navLabel);
    expect(legal).toContain(copyLegal.footer.terms);
    expect(legal).toContain(copyLegal.footer.privacy);
    // 页脚来源: SiteFooter 组件 → copyLegal / copyBilling / copy.library，页面不复制。
    const footer = source('components/shell/SiteFooter.tsx');
    expect(footer).toContain("import { copyLegal } from '@/lib/copy.legal';");
    expect(footer).toContain('copyLegal.disclaimer');
  });

  it('/reports 页脚开关与 SiteNav 同一失败关闭语义（enabled 真值同源）', () => {
    const text = source('app/reports/page.tsx');
    expect(text).toContain('<SiteFooter reportLibrary={enabled}');
    // enabled 来自 capabilities.features.reportLibrary，缺省 true —— 与 SiteNav 同判断。
    expect(text).toContain('capabilities?.features?.reportLibrary ?? true');
  });
});

/* ── 文案归位：法律文案仍只在 copy.legal.ts，copy.ts 不被触碰 ─────────────── */

describe('页脚文案仍集中在 copy.legal.ts', () => {
  it('copy.legal.ts 持有免责声明，三页不复制字面量', () => {
    expect(source('lib/copy.legal.ts')).toContain(copyLegal.disclaimer);
    for (const file of [
      'app/reports/page.tsx',
      'app/billing/page.tsx',
      'app/billing/recharge/page.tsx',
    ]) {
      expect(source(file), `${file} 硬编码了免责声明`).not.toContain('本产品由 AI 生成研究报告');
    }
  });

  it('copy.ts 仍 ≤800 行且未引入 copyLegal（AC-SH-9 守卫）', () => {
    const legacy = source('lib/copy.ts');
    expect(legacy.split('\n').length).toBeLessThanOrEqual(800);
    expect(legacy).not.toContain('copyLegal');
  });
});
