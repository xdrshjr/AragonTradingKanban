import type { Metadata } from 'next';
import Link from 'next/link';
import { ChevronDown } from 'lucide-react';

import { UserMenu } from '@/components/auth/UserMenu';
import { PricingClient } from '@/components/billing/PricingClient';
import { SiteFooter } from '@/components/shell/SiteFooter';
import { SiteNav } from '@/components/shell/SiteNav';
import { ThemeSelect } from '@/components/ui/ThemeSelect';
import { billingServerApi } from '@/lib/billingServer';
import { copyBilling } from '@/lib/copy.billing';
import { copyPricingFaq, type PricingFaqItem } from '@/lib/copy.pricingFaq';
import type { BillingPlan, BillingPlanList } from '@/lib/types';

/**
 * `/pricing` 定价页（RSC 直出，`spec §28.2.8` 第 1 条）。
 *
 * 三条与既有页面一致的做法：
 *
 * * **RSC 直出首屏**：套餐目录由服务端一次取好，页面不闪。读失败就给空数组而不是错误页
 *   ——"起不来的服务比能看不能用的服务更糟"（与 `/reports` 同判断）。
 * * **公开页**：`billing.read` 授予 guest，所以游客能看完整四档与价格。点「订阅」才要求登录。
 * * **`revalidate = 60`**（P2-12）：这是唯一的公开页，不缓存会让每次访问都读 4 行 `plans`。
 *   60 秒的陈旧对定价页无害，而管理员改价后最多一分钟生效，可接受。
 *
 * 不 `dynamic = 'force-dynamic'`：那是 `/reports` 的选择（那里每条数据都随主体变化），
 * 定价页的套餐目录对所有人**相同**，正是可以缓存的东西。
 *
 * 「当前是什么套餐」不在这里算：权益属于**主体**，而本页对所有人相同。
 * 那个值由 `PricingClient` 自己取 `/billing/me`（服务端已钉 `no-store`），
 * 这样页面的缓存与用户的实时状态互不干扰。
 *
 * 用 `billingServerApi()` 而不是 `serverApi()`：后者是 `[symbol]` 工作台的首屏依赖，
 * 计费方法若塞进 `createApi` 会被带进首屏 chunk（P1-5 / R-9 的原始风险）。
 *
 * 迭代二：页面底部新增「常见问题」FAQ（原生 `<details>/<summary>`，文案来自
 * `lib/copy.pricingFaq.ts`）与共享 `SiteFooter`（法律链接 + AI 免责声明）。
 */
export const metadata: Metadata = {
  title: copyBilling.pricingTitle,
  description: copyBilling.pricingSubtitle,
};

export const revalidate = 60;

/** FAQ 延伸阅读链接的排版类（与法律页互链同风格）。 */
const FAQ_LINK_CLASS =
  'text-[var(--accent)] underline-offset-2 hover:underline';

interface PricingPageData {
  plans: BillingPlan[];
  authenticated: boolean;
}

/**
 * 首屏取数：套餐目录失败降级为空目录（页面仍显示重试按钮），`me` 失败按游客处理。
 * 两条都 `catch` 到可用值，公开定价页不因单个接口故障变成错误页。
 */
async function loadPricingPageData(): Promise<PricingPageData> {
  const [billing, me] = await Promise.all([
    billingServerApi()
      .then((client) => client.plans())
      .catch<BillingPlanList>(() => ({ items: [] as BillingPlan[] })),
    (await import('@/lib/serverApi'))
      .serverApi()
      .then((client) => client.me(2500))
      .catch(() => null),
  ]);
  return { plans: billing.items, authenticated: Boolean(me?.authenticated) };
}

/** 页内标题栏：页名 + 全站同源的唯一 `SiteNav` 导航片段。 */
function PricingHeader() {
  return (
    <header className="mb-6 flex flex-wrap items-start justify-between gap-3">
      <div>
        <h1 className="text-[20px] font-semibold tracking-tight text-[var(--text-primary)]">
          {copyBilling.pricingTitle}
        </h1>
        <p className="mt-1 text-[12px] leading-relaxed text-[var(--text-tertiary)]">
          {copyBilling.pricingSubtitle}
        </p>
      </div>
      <div className="flex flex-wrap items-center gap-3">
        {/*
          ★缺陷 3：本页 header 也是页内标题栏，`SiteNav` 只作为导航片段接入。
          原先这里是 `/billing` + `/` 两条自写链接（第 4 套项集），与「定价 ×
          报告库」完全不同 —— 「定价」页自己反而不出现在导航里。
        */}
        <SiteNav />
        <Link
          href="/billing"
          className="text-[11.5px] text-[var(--text-secondary)] underline-offset-2 hover:text-[var(--text-primary)] hover:underline"
        >
          {copyBilling.nav.billing}
        </Link>
        <Link
          href="/"
          className="text-[11.5px] text-[var(--text-secondary)] underline-offset-2 hover:text-[var(--text-primary)] hover:underline"
        >
          {copyBilling.common.back}
        </Link>
        <ThemeSelect />
        <UserMenu />
      </div>
    </header>
  );
}

/**
 * 单条 FAQ：原生 `<details>/<summary>`，折叠不依赖 JS、零客户端增量、无新依赖。
 *
 * `<h3>` 放进 `<summary>`：读屏用户既听到标题层级，又保留 disclosure 的可操作语义；
 * 图标 `aria-hidden`，问题文本本身就是可访问名。`id` 与文案模块同源，可深链定位。
 */
function PricingFaqItemRow({ item }: { item: PricingFaqItem }) {
  return (
    <details
      id={item.id}
      className="group scroll-mt-6 rounded-[var(--radius-md)] border border-[var(--border-subtle)] bg-[var(--bg-surface-1)]"
    >
      <summary className="flex cursor-pointer list-none items-center justify-between gap-3 px-4 py-3 [&::-webkit-details-marker]:hidden">
        <h3 className="text-[12.5px] font-medium text-[var(--text-primary)]">
          {item.question}
        </h3>
        <ChevronDown
          className="size-4 shrink-0 text-[var(--text-tertiary)] transition-transform group-open:rotate-180"
          aria-hidden="true"
        />
      </summary>
      <div className="border-t border-[var(--border-subtle)] px-4 py-3">
        <p className="text-[12px] leading-relaxed text-[var(--text-secondary)]">
          {item.answer}
        </p>
        {item.points?.length ? (
          <ul className="mt-2 list-disc space-y-1 pl-5 text-[11.5px] leading-relaxed text-[var(--text-secondary)]">
            {item.points.map((point) => (
              <li key={point}>{point}</li>
            ))}
          </ul>
        ) : null}
        {item.links?.length ? (
          <p className="mt-2 flex flex-wrap gap-x-4 gap-y-1 text-[11.5px]">
            {item.links.map((link) => (
              <Link key={link.href} href={link.href} className={FAQ_LINK_CLASS}>
                {link.label}
              </Link>
            ))}
          </p>
        ) : null}
      </div>
    </details>
  );
}

/**
 * 定价页「常见问题」区块：条目、问题与回答全部来自 `copyPricingFaq`。
 * `section` 用 `aria-labelledby` 绑定自己的 `<h2>`，标题可朗读且层级正确。
 */
function PricingFaq() {
  return (
    <section
      id="pricing-faq"
      aria-labelledby="pricing-faq-heading"
      className="mt-8"
    >
      <h2
        id="pricing-faq-heading"
        className="text-[15px] font-semibold tracking-tight text-[var(--text-primary)]"
      >
        {copyPricingFaq.title}
      </h2>
      <p className="mt-1 text-[11.5px] leading-relaxed text-[var(--text-tertiary)]">
        {copyPricingFaq.intro}
      </p>
      <div className="mt-3 flex flex-col gap-2">
        {copyPricingFaq.items.map((item) => (
          <PricingFaqItemRow key={item.id} item={item} />
        ))}
      </div>
    </section>
  );
}

export default async function PricingPage() {
  const { plans, authenticated } = await loadPricingPageData();

  return (
    <main className="mx-auto flex min-h-dvh w-full max-w-[1080px] flex-col px-4 py-6">
      <PricingHeader />
      <div className="flex-1">
        <PricingClient initialPlans={plans} authenticated={authenticated} />
        <PricingFaq />
      </div>
      {/* 页脚由 `SiteFooter` 唯一产出：法律链接 + 与注册页同一句 AI 免责声明。 */}
      <SiteFooter className="mt-12" />
    </main>
  );
}
