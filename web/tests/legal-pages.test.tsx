import { existsSync, readFileSync } from 'node:fs';
import { resolve } from 'node:path';

import type { ReactElement } from 'react';

import { render, screen, within } from '@testing-library/react';
import { NextRequest } from 'next/server';
import { describe, expect, it, vi } from 'vitest';

import LandingPage from '@/app/page';
import PrivacyPage, { metadata as privacyMetadata } from '@/app/legal/privacy/page';
import TermsPage, { metadata as termsMetadata } from '@/app/legal/terms/page';
import { AuthShell } from '@/components/auth/AuthShell';
import { SiteFooter } from '@/components/shell/SiteFooter';
import { SiteNav } from '@/components/shell/SiteNav';
import { copy } from '@/lib/copy';
import { copyAuthPages } from '@/lib/copy.authPages';
import { copyBilling } from '@/lib/copy.billing';
import { copyLegal } from '@/lib/copy.legal';
import { middleware } from '@/middleware';

import { renderWithMe } from './authHarness';

/**
 * 迭代一 · 法律与信任页面 + 全站页脚（商业收费的信任底线）。
 *
 * 判据分三层，缺一层就守不住：
 *
 * 1. **页面本身**：`/legal/terms` 与 `/legal/privacy` 是 RSC（无 `'use client'`、
 *    无客户端状态），`metadata.title` 只写页面身份，正文与页内目录来自同一份
 *    `copyLegal` 数据；
 * 2. **共享页脚**：`SiteFooter` 的四个链接（定价 / 报告库 / 服务条款 / 隐私政策）
 *    与 AI 免责声明都在，且 `reportLibrary` 与 `SiteNav` 一样失败关闭；
 * 3. **接入面**：落地页 `app/page.tsx` 与 `AuthShell` 都渲染 `SiteFooter`，且两处
 *    不再各自硬编码免责声明——那句话只住在 `lib/copy.legal.ts`。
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
  const footer = container.querySelector('footer');
  if (!footer) throw new Error('页面没有渲染 <footer>（SiteFooter 未接入）');
  return footer;
}

function assertFooterLinks(footer: HTMLElement): void {
  const links = within(footer).getAllByRole('link');
  expect(links.map((link) => link.textContent?.trim())).toEqual(EXPECTED_LINKS.map((l) => l.label));
  expect(links.map((link) => link.getAttribute('href'))).toEqual(EXPECTED_LINKS.map((l) => l.href));
}

function assertFooterDisclaimer(footer: HTMLElement): void {
  expect(within(footer).getByText(copyLegal.disclaimer)).toBeInTheDocument();
  expect(within(footer).getByRole('navigation', { name: copyLegal.footer.navLabel })).toBeInTheDocument();
}

/** 取 `export const metadata = { ... };` 整段，静态守卫只扫这一区域。 */
function metadataRegion(relative: string): string {
  const text = source(relative);
  const start = text.indexOf('export const metadata');
  const end = text.indexOf('};', start);
  expect(start, `${relative} 没有 export const metadata`).toBeGreaterThanOrEqual(0);
  expect(end).toBeGreaterThan(start);
  return text.slice(start, end + 2);
}

function assertLegalDocumentRendered(
  container: HTMLElement,
  doc: typeof copyLegal.terms | typeof copyLegal.privacy,
): void {
  expect(screen.getByRole('heading', { level: 1, name: doc.title })).toBeInTheDocument();
  expect(screen.getByText(doc.intro)).toBeInTheDocument();
  expect(
    screen.getByText(copyLegal.updated.replace('{date}', doc.updatedAt)),
  ).toBeInTheDocument();
  expect(
    screen.getByRole('navigation', {
      name: copyLegal.tocLabel.replace('{title}', doc.title),
    }),
  ).toBeInTheDocument();

  for (const section of doc.sections) {
    const heading = screen.getByRole('heading', { level: 2, name: section.heading });
    const sectionNode = document.getElementById(section.id);
    expect(sectionNode, `缺少章节锚点 #${section.id}`).not.toBeNull();
    expect(sectionNode?.getAttribute('aria-labelledby')).toBe(`${section.id}-heading`);
    expect(heading.getAttribute('id')).toBe(`${section.id}-heading`);
    expect(container.querySelector(`a[href="#${section.id}"]`)).not.toBeNull();
    for (const paragraph of section.paragraphs) {
      expect(within(sectionNode as HTMLElement).getByText(paragraph)).toBeInTheDocument();
    }
    for (const bullet of section.bullets ?? []) {
      expect(within(sectionNode as HTMLElement).getByText(bullet)).toBeInTheDocument();
    }
  }

  assertFooterLinks(footerOf(container));
  assertFooterDisclaimer(footerOf(container));
}

describe('法律页面是 RSC 且 metadata.title 只写页面身份', () => {
  const PAGES = [
    { file: 'app/legal/terms/page.tsx', doc: copyLegal.terms, metadataTitle: termsMetadata.title },
    { file: 'app/legal/privacy/page.tsx', doc: copyLegal.privacy, metadataTitle: privacyMetadata.title },
  ];

  it.each(PAGES)('$file 没有 use client 与客户端状态', ({ file }) => {
    const text = source(file);
    expect(text).not.toMatch(/^\s*['"]use client['"];?/m);
    expect(text).not.toMatch(/\b(useState|useEffect|useReducer|useSWR)\b/);
    expect(text).toContain('<SiteFooter');
    expect(text).toContain('<SiteNav');
  });

  it.each(PAGES)('$file 的 metadata.title 就是页面身份，不含品牌名', ({ metadataTitle, doc }) => {
    expect(metadataTitle).toBe(doc.title);
    const title = String(metadataTitle);
    expect(title).not.toMatch(/Aragon|Research Terminal/);
    expect(title).not.toContain(copy.brand);
    expect(metadataTitle).not.toBe(copy.brand);
  });

  it.each(PAGES)('$file 的 metadata 区域不出现品牌字面量或 copy.brand', ({ file }) => {
    const region = metadataRegion(file);
    for (const token of ['copy.brand', 'copy.brandSuffix', 'Aragon', 'Research Terminal']) {
      expect(region, `${file} 的 metadata 区域出现了 ${token}`).not.toContain(token);
    }
  });

  it('两份文档的描述来自文案模块，且互不相同', () => {
    expect(termsMetadata.description).toBe(copyLegal.terms.description);
    expect(privacyMetadata.description).toBe(copyLegal.privacy.description);
    expect(termsMetadata.title).not.toBe(privacyMetadata.title);
  });
});

describe('服务条款 /legal/terms', () => {
  it('渲染标题、导语、全部章节与互链', () => {
    const { container } = render(<TermsPage />);
    assertLegalDocumentRendered(container, copyLegal.terms);
    expect(
      container.querySelector('a[href="/legal/privacy"]')?.textContent,
    ).toBe(copyLegal.related.privacy);
  });

  it('含 AI 生成内容免责声明与关键条款（不构成投资建议 / 不自动续费）', () => {
    const { container } = render(<TermsPage />);
    const text = container.textContent ?? '';
    expect(copyLegal.disclaimer).toContain('仅供研究参考');
    expect(copyLegal.disclaimer).toContain('不构成投资建议');
    expect(text).toContain(copyLegal.disclaimer);
    expect(text).toContain('AI 生成内容与免责声明');
    expect(text).toContain('不自动续费');
    expect(text).toContain('不构成投资建议');
  });
});

describe('隐私政策 /legal/privacy', () => {
  it('渲染标题、导语、全部章节与互链', () => {
    const { container } = render(<PrivacyPage />);
    assertLegalDocumentRendered(container, copyLegal.privacy);
    expect(
      container.querySelector('a[href="/legal/terms"]')?.textContent,
    ).toBe(copyLegal.related.terms);
  });

  it('说明收集范围、数据安全、保留期限与用户权利', () => {
    const { container } = render(<PrivacyPage />);
    const text = container.textContent ?? '';
    expect(text).toContain('我们不收集的信息');
    expect(text).toContain('scrypt');
    expect(text).toContain('30 天后永久清除');
    expect(text).toContain('注销账号');
    expect(text).toContain('Cookie');
  });
});

describe('全站页脚 SiteFooter', () => {
  it('四个链接齐全且顺序是 定价 → 报告库 → 服务条款 → 隐私政策', () => {
    const { container } = render(<SiteFooter />);
    assertFooterLinks(footerOf(container));
  });

  it('含 AI 生成内容免责声明与可朗读的导航名', () => {
    const { container } = render(<SiteFooter />);
    assertFooterDisclaimer(footerOf(container));
    expect(copyLegal.disclaimer).toContain('仅供研究参考，不构成投资建议');
    expect(copyLegal.disclaimer).toContain('AI');
  });

  it('reportLibrary=false 时不渲染报告库（与 SiteNav 同一失败关闭语义）', () => {
    const { container } = render(<SiteFooter reportLibrary={false} />);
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
  });

  it('links=false 时仍保留免责声明但不给出任何出口链接（强制改密页的纯净模式）', () => {
    const { container } = render(<SiteFooter links={false} />);
    const footer = footerOf(container);
    expect(within(footer).queryAllByRole('link')).toEqual([]);
    expect(within(footer).queryByRole('navigation')).toBeNull();
    expect(within(footer).getByText(copyLegal.disclaimer)).toBeInTheDocument();
  });

  it('className 追加在外层 footer 上，且组件本身不是客户端组件', () => {
    const { container } = render(<SiteFooter className="mt-12" />);
    const footer = footerOf(container);
    expect(footer.className).toContain('mt-12');
    expect(footer.className).toContain('border-t');
    expect(source('components/shell/SiteFooter.tsx')).not.toMatch(/^\s*['"]use client['"];?/m);
  });
});

describe('落地页与 AuthShell 都接入 SiteFooter（不再各写一份免责声明）', () => {
  it('落地页 app/page.tsx 渲染 SiteFooter，且不再内联手写免责声明', () => {
    const text = source('app/page.tsx');
    expect(text).toContain("import { SiteFooter } from '@/components/shell/SiteFooter';");
    expect(text).toContain('<SiteFooter');
    expect(text).not.toContain('<footer');
    expect(text).not.toContain(copyLegal.disclaimer);
  });

  it('AuthShell 渲染 SiteFooter，且不再内联手写免责声明', () => {
    const text = source('components/auth/AuthShell.tsx');
    expect(text).toContain("import { SiteFooter } from '../shell/SiteFooter';");
    expect(text).toContain('<SiteFooter');
    expect(text).not.toContain(copyLegal.disclaimer);
  });

  it('AuthShell 实际渲染出页脚链接与免责声明', () => {
    const { container } = render(<AuthShell title="登录">表单</AuthShell>);
    assertFooterLinks(footerOf(container));
    assertFooterDisclaimer(footerOf(container));
  });

  it('AuthShell 的 bare 模式（强制改密页）保留免责声明但不给出口链接', () => {
    // `theme.test.tsx` 钉住裸模式不得出现任何链接：这里是「不提供出口」的纯净模式。
    const { container } = render(
      <AuthShell bare title="更改密码">
        <input aria-label="新密码" />
      </AuthShell>,
    );
    const footer = footerOf(container);
    expect(within(footer).queryAllByRole('link')).toEqual([]);
    expect(within(footer).getByText(copyLegal.disclaimer)).toBeInTheDocument();
  });

  it('免责声明与注册页勾选的同一句话一致（两处不能漂移）', () => {
    expect(copyAuthPages.register.risk).toContain(copyLegal.disclaimer);
  });
});

describe('文案集中在新模块，copy.ts 不被触碰', () => {
  it('免责声明字面量只存在于 copy.legal.ts（三处渲染方都引用同一模块）', () => {
    for (const file of [
      'lib/copy.landing.ts',
      'components/shell/SiteFooter.tsx',
      'components/auth/AuthShell.tsx',
      'app/page.tsx',
      'app/legal/terms/page.tsx',
      'app/legal/privacy/page.tsx',
    ]) {
      expect(source(file), `${file} 硬编码了免责声明`).not.toContain('本产品由 AI 生成研究报告');
    }
    expect(source('lib/copy.legal.ts')).toContain(copyLegal.disclaimer);
  });

  it('copy.ts 仍是 ≤800 行，且没有把法律文案塞回去', () => {
    expect(source('lib/copy.ts').split('\n').length).toBeLessThanOrEqual(800);
    expect(source('lib/copy.ts')).not.toContain('copyLegal');
    expect(source('lib/copy.legal.ts').split('\n').length).toBeLessThanOrEqual(800);
  });

  it('法律文案没有反向写回 copy.ts（服务条款 / 隐私政策两条键只在 copy.legal.ts）', () => {
    const legacyCopy = source('lib/copy.ts');
    expect(legacyCopy).not.toContain('服务条款');
    expect(legacyCopy).not.toContain('隐私政策');
  });
});

/**
 * 边界测试一：法律页 × 路由/中间件。
 *
 * 法律页是「商业收费的信任底线」，如果被登录墙拦住、或在微信里被统一拦截页吞掉，
 * 用户在注册前根本看不到条款 —— 渲染测试全绿也守不住这两条。所以直接调用真实
 * `middleware`（不 mock 它），用 NextRequest 走一遍公开访问路径。
 */
describe('法律页的路由边界：公开可达，且与全站微信拦截一致', () => {
  const CHROME =
    'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/141.0 Safari/537.36';
  const WECHAT_IOS =
    'Mozilla/5.0 (iPhone; CPU iPhone OS 17_1 like Mac OS X) AppleWebKit/605.1.15 MicroMessenger/8.0.44 NetType/WIFI';

  function guestRequest(path: string, userAgent = CHROME): NextRequest {
    return new NextRequest(`https://aragontrading.online${path}`, {
      headers: { 'user-agent': userAgent },
    });
  }

  it.each(['/legal/terms', '/legal/privacy'])(
    '%s 对无会话游客公开：不 307 到 /login',
    (path) => {
      const response = middleware(guestRequest(path));
      expect(response.headers.get('location')).toBeNull();
      expect(response.status).toBe(200);
      expect(response.headers.get('X-Aragon-Viewer')).toBe('guest');
    },
  );

  it.each(['/legal/terms', '/legal/privacy'])(
    '%s 在微信内置浏览器里仍走统一拦截（rewrite 保留原路径）',
    (path) => {
      const response = middleware(guestRequest(path, WECHAT_IOS));
      const raw = response.headers.get('x-middleware-rewrite');
      expect(raw, `${path} 在微信里没有被 rewrite`).not.toBeNull();
      const target = new URL(raw as string);
      expect(target.pathname).toBe('/blocked/wechat');
      expect(target.searchParams.get('from')).toBe(path);
    },
  );
});

/**
 * 边界测试二：页脚链接不是死链 —— 四个 href 都要落到真实存在的页面入口。
 */
describe('页脚链接的可达性边界：没有死链', () => {
  it('四个站内链接各自对应一个真实页面文件', () => {
    const targets: Record<string, string> = {
      '/pricing': 'app/pricing/page.tsx',
      '/reports': 'app/reports/page.tsx',
      '/legal/terms': 'app/legal/terms/page.tsx',
      '/legal/privacy': 'app/legal/privacy/page.tsx',
    };
    for (const { href } of EXPECTED_LINKS) {
      const file = targets[href];
      expect(file, `未登记的页脚链接 ${href}`).toBeDefined();
      expect(existsSync(resolve(ROOT, file as string)), `${href} 没有对应页面文件`).toBe(true);
    }
  });
});

/**
 * 边界测试三：法律页的可访问性结构（锚点唯一、导航地标可区分）。
 *
 * 法律页同时挂了三个 `<nav>`：顶栏 `SiteNav`、页内目录、页脚导航。三者都必须有
 * 互不相同的可访问名，否则读屏用户会听到三个同名「导航」；章节锚点也必须唯一，
 * 否则页内目录的链接会跳到第一个同名节点。
 */
describe('法律页的可访问性边界：锚点唯一，三个导航地标可区分', () => {
  const DOCS: {
    label: string;
    Page: () => ReactElement;
    doc: typeof copyLegal.terms | typeof copyLegal.privacy;
  }[] = [
    { label: '服务条款', Page: TermsPage, doc: copyLegal.terms },
    { label: '隐私政策', Page: PrivacyPage, doc: copyLegal.privacy },
  ];

  it('两份文档的章节 id 唯一，且不与标题锚点 id 冲突', () => {
    for (const { label, doc } of DOCS) {
      const ids = doc.sections.map((section) => section.id);
      expect(new Set(ids).size, `${label} 有重复的章节 id`).toBe(ids.length);
      const headingIds = ids.map((id) => `${id}-heading`);
      expect(new Set([...ids, ...headingIds]).size, `${label} 的章节锚点与标题锚点重名`).toBe(
        ids.length * 2,
      );
    }
  });

  it('每页的三个导航地标可访问名互不重复，且都在页面上', () => {
    for (const { label, Page, doc } of DOCS) {
      const view = render(<Page />);
      const names = screen
        .getAllByRole('navigation')
        .map((nav) => nav.getAttribute('aria-label') ?? '');
      expect(names, `${label} 缺少 SiteNav 地标`).toContain(copy.a11y.siteNav);
      expect(names, `${label} 缺少页脚导航地标`).toContain(copyLegal.footer.navLabel);
      expect(names, `${label} 缺少页内目录地标`).toContain(
        copyLegal.tocLabel.replace('{title}', doc.title),
      );
      expect(new Set(names).size, `${label} 的导航地标重名：${names.join(' / ')}`).toBe(
        names.length,
      );
      view.unmount();
    }
  });

  it('页脚的「服务条款 / 隐私政策」标签与两份文档标题同源（不会各写一份）', () => {
    expect(copyLegal.footer.terms).toBe(copyLegal.terms.title);
    expect(copyLegal.footer.privacy).toBe(copyLegal.privacy.title);
  });

  it('页脚与 SiteNav 的共有项（/pricing、/reports）文案与 href 逐字一致', () => {
    const view = render(
      <>
        <SiteNav />
        <SiteFooter />
      </>,
    );
    const topNav = screen.getByRole('navigation', { name: copy.a11y.siteNav });
    const footerNav = screen.getByRole('navigation', { name: copyLegal.footer.navLabel });
    const pairs = (scope: HTMLElement) =>
      within(scope)
        .getAllByRole('link')
        .map((link) => ({ label: (link.textContent ?? '').trim(), href: link.getAttribute('href') }));
    expect(pairs(footerNav).slice(0, 2)).toEqual(pairs(topNav));
    expect(topNav.getAttribute('aria-label')).not.toBe(footerNav.getAttribute('aria-label'));
    view.unmount();
  });
});

/**
 * 边界测试四：落地页真实渲染（RSC × SiteFooter × SiteNav）。
 *
 * 前面只读源码断言「app/page.tsx 里写着 <SiteFooter」。这里把落地页真的渲染出来，
 * 替掉两处 IO（RSC 取数与路由），确认页脚真的出现在 DOM 里、只有一个、链接齐全。
 */
const landingStub = vi.hoisted(() => ({
  reportLibrary: vi.fn(),
  watchlist: vi.fn(),
  push: vi.fn(),
}));

vi.mock('@/lib/serverApi', () => ({
  serverApi: async () => ({
    reportLibrary: landingStub.reportLibrary,
    watchlist: landingStub.watchlist,
  }),
}));

vi.mock('next/navigation', () => ({
  useRouter: () => ({
    push: landingStub.push,
    replace: vi.fn(),
    refresh: vi.fn(),
  }),
}));

describe('落地页真实渲染：SiteFooter 与 SiteNav 同时在 DOM 里', () => {
  it('只渲染一个页脚，四个链接与 AI 免责声明齐全，且顶栏导航仍在', async () => {
    landingStub.reportLibrary.mockResolvedValue({
      items: [],
      total: 0,
      counts: {},
      active: [],
      nextCursor: null,
    });
    landingStub.watchlist.mockResolvedValue({ items: [] });

    const { container } = renderWithMe(await LandingPage());
    const footers = container.querySelectorAll('footer');
    expect(footers).toHaveLength(1);
    assertFooterLinks(footers[0] as HTMLElement);
    assertFooterDisclaimer(footers[0] as HTMLElement);
    const navs = screen.getAllByRole('navigation', { name: copy.a11y.siteNav });
    expect(navs).toHaveLength(1);
    expect(container.querySelectorAll('a[href="/pricing"]')).toHaveLength(2); // 顶栏 + 页脚
  });

  it('首页取数失败时仍降级渲染并保留页脚（读路径失败不该吞掉法律链接）', async () => {
    landingStub.reportLibrary.mockRejectedValue(new Error('reports down'));
    landingStub.watchlist.mockRejectedValue(new Error('watchlist down'));

    const { container } = renderWithMe(await LandingPage());
    const footer = footerOf(container);
    assertFooterLinks(footer);
    assertFooterDisclaimer(footer);
  });
});
