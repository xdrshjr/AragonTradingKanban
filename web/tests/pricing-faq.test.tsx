import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';

import { screen, within } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import PricingPage, { metadata as pricingMetadata } from '@/app/pricing/page';
import { copy } from '@/lib/copy';
import { copyBilling } from '@/lib/copy.billing';
import { copyLegal } from '@/lib/copy.legal';
import { copyPricingFaq } from '@/lib/copy.pricingFaq';
import type { BillingPlan } from '@/lib/types';

import { renderWithMe } from './authHarness';

/**
 * 迭代二 · 定价页 FAQ 与页脚（商业收费的转化与信任防线）。
 *
 * 判据分三层，缺一层就守不住：
 *
 * 1. **文案真源**：FAQ 至少 6 条问答，全部来自 `lib/copy.pricingFaq.ts`；
 *    `copy.ts` 不被触碰（≤800 行且不出现 FAQ 内容）；不自动续费 / 取消不退款 /
 *    AI 免责 / 额度规则与 `copyBilling`、`copyLegal`、服务条款逐句一致；
 * 2. **页面结构**：`app/pricing/page.tsx` 是 RSC（无 `'use client'`、无客户端状态），
 *    用原生 `<details>/<summary>` 渲染 FAQ（不新增依赖），底部渲染 `<SiteFooter />`；
 * 3. **真实渲染**：把定价页整页渲染出来（只替掉 RSC 取数边界），确认 6+ 条
 *    `<details>`、可访问的区块标题与 `aria-labelledby`、唯一页脚的四个链接与
 *    AI 免责声明都在 DOM 里，且取数失败时 FAQ 与页脚仍不消失。
 */

const ROOT = process.cwd();
const source = (relative: string) => readFileSync(resolve(ROOT, relative), 'utf8');

/** 把 FAQ 文案拼成一段可做「必须包含某句话」断言的文本（问题 + 回答 + 要点）。 */
function faqText(): string {
  return copyPricingFaq.items
    .map((item) => [item.question, item.answer, ...(item.points ?? [])].join('\n'))
    .join('\n');
}

function itemById(id: string) {
  const item = copyPricingFaq.items.find((candidate) => candidate.id === id);
  if (!item) throw new Error(`缺少 FAQ 条目 ${id}`);
  return item;
}

const serverStub = vi.hoisted(() => ({
  plans: vi.fn(),
  me: vi.fn(),
}));

vi.mock('@/lib/billingServer', () => ({
  billingServerApi: async () => ({ plans: serverStub.plans }),
}));

vi.mock('@/lib/serverApi', () => ({
  serverApi: async () => ({ me: serverStub.me }),
}));

vi.mock('next/navigation', () => ({
  useRouter: () => ({ push: vi.fn(), replace: vi.fn(), refresh: vi.fn() }),
}));

const PLANS: BillingPlan[] = [
  {
    id: 'free',
    name: '免费版',
    kind: 'plan',
    tier: 0,
    priceCents: 0,
    periodDays: 30,
    dailyReportLimit: 3,
    dailyDeepAskLimit: 10,
    periodGrantReport: 0,
    periodGrantDeepAsk: 0,
    features: ['每日 3 次研究报告'],
    purchasable: false,
  },
  {
    id: 'pro',
    name: '高级版',
    kind: 'plan',
    tier: 2,
    priceCents: 20,
    periodDays: 30,
    dailyReportLimit: 100,
    dailyDeepAskLimit: 200,
    periodGrantReport: 50,
    periodGrantDeepAsk: 100,
    features: ['导出 HTML / Markdown', 'cap:export'],
    purchasable: true,
  },
];

describe('定价页 FAQ 文案：覆盖核心付费疑虑且不与既有文案冲突', () => {
  it('至少 6 条问答，id 唯一且可作锚点，问题与回答都不为空', () => {
    expect(copyPricingFaq.title.trim().length).toBeGreaterThan(0);
    expect(copyPricingFaq.intro.trim().length).toBeGreaterThan(0);
    expect(copyPricingFaq.items.length).toBeGreaterThanOrEqual(6);
    const ids = copyPricingFaq.items.map((item) => item.id);
    expect(new Set(ids).size).toBe(ids.length);
    for (const item of copyPricingFaq.items) {
      expect(item.id).toMatch(/^faq-[a-z0-9-]+$/);
      expect(item.question.trim().length).toBeGreaterThan(0);
      expect(item.answer.trim().length).toBeGreaterThan(0);
      for (const point of item.points ?? []) {
        expect(point.trim().length).toBeGreaterThan(0);
      }
    }
  });

  it('六大核心疑虑各有一条专门问答（额度 / 失败退还 / 续费 / 取消退款 / AI 免责 / 数据来源）', () => {
    expect(itemById('faq-quota').question).toContain('额度');
    expect(itemById('faq-failed-refund').question).toContain('失败');
    expect(itemById('faq-auto-renew').question).toContain('自动续费');
    expect(itemById('faq-cancel-refund').question).toContain('取消');
    expect(itemById('faq-ai-disclaimer').question).toContain('投资建议');
    expect(itemById('faq-data-sources').question).toContain('数据');
  });

  it('明确不自动续费：与 copyBilling 定价副标题同一口径', () => {
    const all = faqText();
    expect(all).toContain('不自动续费');
    expect(all).toContain('到期前');
    expect(copyBilling.pricingSubtitle).toContain('不自动续费');
    expect(copyBilling.pricingSubtitle).toContain('到期前');
  });

  it('明确取消不退款：与 copyBilling 取消确认文案同一口径', () => {
    const all = faqText();
    expect(all).toContain('立即失去当前套餐权益');
    expect(all).toContain('不退款');
    expect(copyBilling.subscription.cancelConfirm).toContain('立即失去当前套餐权益');
    expect(copyBilling.subscription.cancelConfirm).toContain('不退款');
  });

  it('明确 AI 内容不构成投资建议：直接复用页脚免责声明原文', () => {
    const ai = itemById('faq-ai-disclaimer');
    expect(ai.answer).toContain(copyLegal.disclaimer);
    expect(ai.answer).toContain('不构成投资建议');
    expect(copyLegal.disclaimer).toContain('不构成投资建议');
  });

  it('额度规则与 copyBilling 一致：每日额度、周期赠送、引用检索不耗额度、充值永久有效', () => {
    const all = faqText();
    expect(all).toContain('每日额度');
    expect(all).toContain('引用检索');
    expect(all).toContain('不消耗额度');
    expect(all).toContain('深度追问');
    expect(all).toContain(copyBilling.plan.periodGrant);
    expect(all).toContain(copyBilling.recharge.subtitle);
    expect(itemById('faq-quota').answer).toContain('1 次');
  });

  it('声明失败会自动退还次数额度，并区分「次数退还」与「现金退款」', () => {
    const item = itemById('faq-failed-refund');
    expect(item.answer).toContain('退还');
    expect(item.answer).toContain('自动');
    expect(item.points?.join('\n')).toContain('不是现金退款');
    expect(item.answer).toContain('深度追问');
  });

  it('数据来源问答声明第三方数据不保证准确完整，并提示来源编号可核对', () => {
    const item = itemById('faq-data-sources');
    expect(item.answer).toContain('第三方数据源');
    expect(item.answer).toContain('不保证');
    expect(item.answer).toContain('准确性');
    expect(item.points?.join('\n')).toContain('引用编号');
  });

  it('延伸阅读链接全部指向真实存在的站内页面', () => {
    const targets: Record<string, string> = {
      '/billing': 'app/billing/page.tsx',
      '/billing/recharge': 'app/billing/recharge/page.tsx',
      '/legal/terms': 'app/legal/terms/page.tsx',
      '/legal/privacy': 'app/legal/privacy/page.tsx',
    };
    const hrefs = copyPricingFaq.items.flatMap(
      (item) => item.links?.map((link) => link.href) ?? [],
    );
    expect(hrefs.length).toBeGreaterThan(0);
    for (const href of hrefs) {
      expect(targets[href], `未登记的 FAQ 链接 ${href}`).toBeDefined();
      expect(() => source(targets[href] as string)).not.toThrow();
    }
  });
});

describe('文案集中在新模块，copy.ts 不被触碰', () => {
  it('copy.ts 仍是 ≤800 行，且没有把 FAQ 文案塞回去', () => {
    const legacy = source('lib/copy.ts');
    expect(legacy.split('\n').length).toBeLessThanOrEqual(800);
    expect(legacy).not.toContain('copyPricingFaq');
    expect(legacy).not.toContain(copyPricingFaq.title);
    for (const item of copyPricingFaq.items) {
      expect(legacy, `copy.ts 出现了 FAQ 问题「${item.question}」`).not.toContain(item.question);
    }
  });

  it('FAQ 新模块本身 ≤800 行，且不另写品牌字面量', () => {
    const faq = source('lib/copy.pricingFaq.ts');
    expect(faq.split('\n').length).toBeLessThanOrEqual(800);
    expect(faq).not.toContain('Aragon');
    expect(faq).not.toContain('Research Terminal');
  });
});

describe('定价页源码契约：RSC + 原生 details/summary + 共享 SiteFooter', () => {
  it('app/pricing/page.tsx 是 RSC，没有客户端状态与 accordion 依赖', () => {
    const text = source('app/pricing/page.tsx');
    expect(text).not.toMatch(/^\s*['"]use client['"];?/m);
    expect(text).not.toMatch(/\b(useState|useEffect|useReducer|useSWR)\b/);
    expect(text).not.toMatch(/accordion|headlessui|@radix-ui\/react-accordion/i);
  });

  it('FAQ 用原生 <details>/<summary> 渲染，文案来自 copy.pricingFaq.ts', () => {
    const text = source('app/pricing/page.tsx');
    expect(text).toContain('<details');
    expect(text).toContain('<summary');
    expect(text).toContain("import { copyPricingFaq");
    expect(text).toContain('copyPricingFaq.items.map');
    // 不硬编码问答字面量：问题与回答只住在文案模块里。
    for (const item of copyPricingFaq.items) {
      expect(text).not.toContain(item.question);
    }
  });

  it('底部接入共享 SiteFooter，不再手写页脚或免责声明字面量', () => {
    const text = source('app/pricing/page.tsx');
    expect(text).toContain("import { SiteFooter } from '@/components/shell/SiteFooter';");
    expect(text).toContain('<SiteFooter className="mt-12" />');
    expect(text).not.toContain('<footer');
    expect(text).not.toContain(copyLegal.disclaimer);
    expect(text).not.toContain('不构成投资建议');
  });

  it('metadata 仍只写页面身份，不含品牌字面量（根模板唯一追加品牌）', () => {
    expect(pricingMetadata.title).toBe(copyBilling.pricingTitle);
    expect(pricingMetadata.description).toBe(copyBilling.pricingSubtitle);
    expect(String(pricingMetadata.title)).not.toMatch(/Aragon|Research Terminal/);
    expect(String(pricingMetadata.title)).not.toContain(copy.brand);
  });
});

/* ── 跨模块边界：FAQ ↔ 《服务条款》↔ 计费/法律文案同一口径 ──────────────────── */

describe('跨模块边界：FAQ 与《服务条款》计费章节同一口径', () => {
  function billingTermsText(): string {
    const section = copyLegal.terms.sections.find((item) => item.id === 'billing');
    expect(section, '《服务条款》缺少计费章节 billing').toBeDefined();
    return (section?.paragraphs ?? []).join('\n');
  }

  it('不自动续费与到期降级：FAQ 与服务条款两处措辞一致', () => {
    const terms = billingTermsText();
    expect(terms).toContain('不自动续费');
    expect(terms).toContain('到期');
    expect(faqText()).toContain('不自动续费');
    expect(itemById('faq-auto-renew').answer).toContain('到期');
    expect(copyBilling.pricingSubtitle).toContain('不自动续费');
  });

  it('取消不退款：取消确认、FAQ 与服务条款三处同口径（不出现「按剩余天数退还」承诺）', () => {
    const terms = billingTermsText();
    expect(terms).toContain('不支持退款');
    expect(copyBilling.subscription.cancelConfirm).toContain('不退款');
    const item = itemById('faq-cancel-refund');
    expect(item.answer).toContain('不退款');
    // 与条款同一句限制条件：法律另有规定或购买页面明确承诺的除外。
    expect(item.answer).toContain('法律另有规定');
    expect(item.answer).toContain('购买页面明确承诺');
  });

  it('失败退还只退次数不发现金：与「已消耗额度不支持退款」的条款不相冲突', () => {
    const terms = billingTermsText();
    expect(terms).toContain('不支持退款');
    const item = itemById('faq-failed-refund');
    expect(item.points?.join('\n')).toContain('不是现金退款');
    // 明确指向已支付订单资金的条款口径，避免读成「生成失败 = 现金退款」。
    expect(item.points?.join('\n')).toContain('服务条款');
  });

  it('FAQ 锚点 id 在整页唯一（深链与读屏定位不歧义）', async () => {
    serverStub.plans.mockResolvedValue({ items: PLANS });
    serverStub.me.mockResolvedValue({ authenticated: false });
    const { container } = renderWithMe(await PricingPage());
    const ids = Array.from(container.querySelectorAll('[id]')).map((node) => node.id);
    expect(new Set(ids).size).toBe(ids.length);
    for (const item of copyPricingFaq.items) {
      expect(container.querySelectorAll(`#${item.id}`)).toHaveLength(1);
    }
  });

  it('FAQ 区块标题与页面 h1 不重名：标题层级 h1 → h2 → h3 唯一', async () => {
    serverStub.plans.mockResolvedValue({ items: PLANS });
    serverStub.me.mockResolvedValue({ authenticated: false });
    const { container } = renderWithMe(await PricingPage());
    expect(screen.getAllByRole('heading', { level: 1 })).toHaveLength(1);
    const faq = container.querySelector<HTMLElement>('#pricing-faq');
    expect(faq).not.toBeNull();
    const h2s = within(faq as HTMLElement).getAllByRole('heading', { level: 2 });
    expect(h2s).toHaveLength(1);
    expect(h2s[0]).toHaveTextContent(copyPricingFaq.title);
  });
});

describe('/pricing 整页渲染：FAQ 条目与 SiteFooter 都在 DOM 里', () => {
  beforeEach(() => {
    serverStub.plans.mockReset();
    serverStub.me.mockReset();
    serverStub.plans.mockResolvedValue({ items: PLANS });
    serverStub.me.mockResolvedValue({ authenticated: false });
  });

  it('渲染 FAQ 区块：可访问标题、aria-labelledby 与 6+ 条原生 details/summary', async () => {
    const { container } = renderWithMe(await PricingPage());

    const section = container.querySelector('#pricing-faq');
    expect(section).not.toBeNull();
    expect(section?.tagName).toBe('SECTION');
    expect(section?.getAttribute('aria-labelledby')).toBe('pricing-faq-heading');

    const heading = screen.getByRole('heading', { level: 2, name: copyPricingFaq.title });
    expect(heading.id).toBe('pricing-faq-heading');
    expect(screen.getByText(copyPricingFaq.intro)).toBeInTheDocument();

    const details = Array.from(container.querySelectorAll('details'));
    expect(details).toHaveLength(copyPricingFaq.items.length);
    expect(details.length).toBeGreaterThanOrEqual(6);

    for (const item of copyPricingFaq.items) {
      const node = container.querySelector<HTMLElement>(`details#${item.id}`);
      expect(node, `缺少 FAQ 条目 #${item.id}`).not.toBeNull();
      expect(node?.closest('#pricing-faq')).not.toBeNull();
      // 默认收起：折叠靠原生 details，不需要客户端 JS。
      expect(node?.hasAttribute('open')).toBe(false);
      const summary = node?.querySelector('summary');
      expect(summary, `${item.id} 缺少 <summary>`).not.toBeNull();
      expect(summary?.textContent).toContain(item.question);
      expect(
        within(node as HTMLElement).getByRole('heading', { level: 3, name: item.question }),
      ).toBeInTheDocument();
      expect(within(node as HTMLElement).getByText(item.answer)).toBeInTheDocument();
      for (const point of item.points ?? []) {
        expect(within(node as HTMLElement).getByText(point)).toBeInTheDocument();
      }
    }
  });

  it('FAQ 的延伸阅读链接真实渲染（可访问、指向站内）', async () => {
    const { container } = renderWithMe(await PricingPage());
    const faq = container.querySelector<HTMLElement>('#pricing-faq');
    expect(faq).not.toBeNull();
    for (const item of copyPricingFaq.items) {
      for (const link of item.links ?? []) {
        const anchor = within(faq as HTMLElement).getAllByRole('link', { name: link.label })
          .find((node) => node.getAttribute('href') === link.href);
        expect(anchor, `${item.id} 缺少链接 ${link.href}`).toBeDefined();
      }
    }
  });

  it('底部渲染唯一 SiteFooter：四个链接与 AI 免责声明齐全', async () => {
    const { container } = renderWithMe(await PricingPage());
    const main = container.querySelector('main');
    const footers = container.querySelectorAll('footer');
    expect(footers).toHaveLength(1);
    const footer = footers[0] as HTMLElement;

    // 页脚必须是 <main> 的最后一个子节点（排在 FAQ 之后）。
    expect(main?.lastElementChild).toBe(footer);
    const faq = container.querySelector('#pricing-faq');
    expect(faq).not.toBeNull();
    expect(
      Boolean((faq as Node).compareDocumentPosition(footer) & Node.DOCUMENT_POSITION_FOLLOWING),
    ).toBe(true);

    const links = within(footer).getAllByRole('link');
    expect(links.map((link) => link.getAttribute('href'))).toEqual([
      '/pricing',
      '/reports',
      '/legal/terms',
      '/legal/privacy',
    ]);
    expect(links.map((link) => link.textContent?.trim())).toEqual([
      copyBilling.nav.pricing,
      copy.library.open,
      copyLegal.footer.terms,
      copyLegal.footer.privacy,
    ]);
    expect(
      within(footer).getByRole('navigation', { name: copyLegal.footer.navLabel }),
    ).toBeInTheDocument();
    expect(within(footer).getByText(copyLegal.disclaimer)).toBeInTheDocument();
  });

  it('保留页内标题栏与唯一 SiteNav；/pricing 链接只来自 SiteNav 与 SiteFooter', async () => {
    const { container } = renderWithMe(await PricingPage());
    const header = container.querySelector('header');
    expect(header).not.toBeNull();
    expect(
      within(header as HTMLElement).getByRole('heading', { level: 1 }),
    ).toHaveTextContent(copyBilling.pricingTitle);
    expect(
      within(header as HTMLElement).getByText(copyBilling.pricingSubtitle),
    ).toBeInTheDocument();

    const siteNavs = within(container).getAllByRole('navigation', { name: copy.a11y.siteNav });
    expect(siteNavs).toHaveLength(1);
    expect((header as HTMLElement).contains(siteNavs[0] as Node)).toBe(true);
    // 顶栏 SiteNav + 页脚 SiteFooter 各一条；页面里没有手写的第二套导航。
    expect(container.querySelectorAll('a[href="/pricing"]')).toHaveLength(2);
  });

  it('套餐取数失败时仍渲染 FAQ 与页脚（读失败不吞掉 FAQ 与法律链接）', async () => {
    serverStub.plans.mockRejectedValue(new Error('plans down'));
    serverStub.me.mockRejectedValue(new Error('me down'));
    const { container } = renderWithMe(await PricingPage());
    expect(screen.getByText(copyBilling.common.loadFailed)).toBeInTheDocument();
    expect(container.querySelectorAll('details')).toHaveLength(copyPricingFaq.items.length);
    const footer = container.querySelector('footer');
    expect(footer).not.toBeNull();
    expect(within(footer as HTMLElement).getByText(copyLegal.disclaimer)).toBeInTheDocument();
    expect(container.querySelector('#pricing-faq')).not.toBeNull();
  });

  it('登录态渲染时定价 CTA 仍在，FAQ 与页脚不受影响', async () => {
    serverStub.me.mockResolvedValue({ authenticated: true });
    const { container } = renderWithMe(await PricingPage());
    expect(container.querySelectorAll('[data-testid="plan-card"]').length).toBe(PLANS.length);
    expect(container.querySelectorAll('details')).toHaveLength(copyPricingFaq.items.length);
    expect(container.querySelectorAll('footer')).toHaveLength(1);
  });
});
