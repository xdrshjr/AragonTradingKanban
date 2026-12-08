import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import { BalanceCard } from '@/components/billing/BalanceCard';
import { CreditPackCard } from '@/components/billing/CreditPackCard';
import { FeatureUpsellDialog } from '@/components/billing/FeatureUpsellDialog';
import { featureDeniedDetail, isFeatureDenied } from '@/lib/billing';
import { useAuthUi } from '@/lib/auth';
import { copyBilling } from '@/lib/copy.billing';
import type { BillingBalance, BillingPlan } from '@/lib/types';

import { resetAuthUi } from './authHarness';

/**
 * 套餐能力闸门的前端一侧（`spec §28.10.3.5` (c) / P2-6 / P1-8 / G-1）。
 *
 * 三条**只能靠前端保证**的事，逐条钉死：
 *
 * 1. **403 不许静默**（P2-6）：导出是浏览器下载语义 —— 403 不会触发任何下载失败提示，
 *    所以"这条错误码被判成能力拒绝"这件事本身必须是可断言的。
 * 2. **余额卡不得显示硬编码的 0**（P1-8）：它必须真读 `GET /billing/balance` 的值。
 * 3. **额度包与订阅套餐的文案不能串味**（R-28-19）：充值卡说的是"永久有效"，
 *    不是"每日 N 次 / 30 天"。
 */

const router = vi.hoisted(() => ({ push: vi.fn(), replace: vi.fn(), refresh: vi.fn() }));
vi.mock('next/navigation', () => ({ useRouter: () => router }));

// ★缺陷 2 的用例断言「游客点登录**没有**跳定价页」，所以 `router.push` 必须在用例间清零；
// `useAuthUi` 是模块级 zustand 单例，同样要复位（否则上一条用例打开的登录框会漏到这里）。
beforeEach(() => {
  router.push.mockReset();
  router.replace.mockReset();
  resetAuthUi();
});

const creditPack: BillingPlan = {
  id: 'credit-25',
  name: '标准额度包',
  kind: 'credit',
  tier: 1,
  priceCents: 20,
  periodDays: 1,
  dailyReportLimit: 0,
  dailyDeepAskLimit: 0,
  periodGrantReport: 25,
  periodGrantDeepAsk: 60,
  features: ['额度永久有效', '不锁定周期'],
  purchasable: true,
};

const balance: BillingBalance = {
  report: 25,
  deepAsk: 60,
  byReason: [
    { reason: 'credit_purchase', resource: 'report', amount: 25, lastAt: '2026-11-01T00:00:00Z' },
    { reason: 'credit_purchase', resource: 'deep_ask', amount: 60, lastAt: '2026-11-01T00:00:00Z' },
  ],
};

describe('isFeatureDenied：403 不许静默（P2-6）', () => {
  it('只认 feature_not_in_plan，其它错误码不弹升级引导', () => {
    expect(isFeatureDenied({ code: 'feature_not_in_plan' })).toBe(true);
    // `forbidden` 是**权限**拒绝：该去改角色，不是该去买套餐。两者混同会让排障方向全错。
    expect(isFeatureDenied({ code: 'forbidden' })).toBe(false);
    expect(isFeatureDenied({ code: 'order_not_payable' })).toBe(false);
    expect(isFeatureDenied(null)).toBe(false);
    expect(isFeatureDenied(new Error('boom'))).toBe(false);
  });

  it('取得出升级目标（服务端推导的 requiredPlanId）', () => {
    const detail = featureDeniedDetail({
      code: 'feature_not_in_plan',
      detail: { feature: 'export', planId: 'free', requiredPlanId: 'basic' },
    });
    expect(detail).toEqual({ feature: 'export', planId: 'free', requiredPlanId: 'basic' });
  });

  it('没有 detail 时返回 null，而不是编一个升级目标', () => {
    expect(featureDeniedDetail({ code: 'feature_not_in_plan' })).toBeNull();
    expect(featureDeniedDetail({ code: 'feature_not_in_plan', detail: null })).toBeNull();
  });
});

describe('FeatureUpsellDialog：把"为什么不行"和"怎么才行"一次说清', () => {
  it('打开时渲染被拦下的能力与升级目标，且给出两个动作', () => {
    render(
      <FeatureUpsellDialog open onOpenChange={() => {}} feature="export" planId="free" requiredPlanId="basic" />,
    );
    const dialog = screen.getByTestId('feature-upsell-dialog');
    // 对话框里有两个同名标题：可见的 `h2` 与 `DialogContent` 的 sr-only 无障碍标题。
    // 两个都是有意的（前者给人看，后者给读屏器），所以断言"至少一个可见标题是这句话"。
    const headings = within(dialog).getAllByRole('heading', { name: copyBilling.feature.deniedTitle });
    expect(headings.length).toBeGreaterThan(0);
    // 能力名与升级目标都要出现：只说「不包含该功能」等于没说清要买哪一档。
    expect(dialog).toHaveTextContent('导出报告');
    expect(dialog).toHaveTextContent('basic');
    expect(within(dialog).getByRole('button', { name: copyBilling.feature.upgrade })).toBeInTheDocument();
    expect(within(dialog).getByRole('button', { name: copyBilling.feature.later })).toBeInTheDocument();
  });

  it('没有升级目标时退化为通用文案，仍不静默', () => {
    render(<FeatureUpsellDialog open onOpenChange={() => {}} feature="export" planId="free" requiredPlanId={null} />);
    const dialog = screen.getByTestId('feature-upsell-dialog');
    // 同一句话在可见正文与 sr-only description 各出现一次，所以断言「包含」而不是按文本唯一定位。
    expect(dialog).toHaveTextContent(copyBilling.feature.deniedBodyGeneric);
    expect(within(dialog).getByRole('button', { name: copyBilling.feature.upgrade })).toBeInTheDocument();
  });

  it('点「去升级」跳定价页并关闭对话框', async () => {
    const onOpenChange = vi.fn();
    const user = userEvent.setup();
    render(
      <FeatureUpsellDialog open onOpenChange={onOpenChange} feature="export" planId="free" requiredPlanId="basic" />,
    );
    await user.click(screen.getByRole('button', { name: copyBilling.feature.upgrade }));
    expect(onOpenChange).toHaveBeenCalledWith(false);
    expect(router.push).toHaveBeenCalledWith('/pricing');
  });

  /**
   * ★审计缺陷 2（analysis §7.2 / 方案 A）：游客不是"免费版用户"。
   *
   * 服务端对 guest 回 403 `feature_not_in_plan` 且 `detail.planId == 'free'` 是 AC-351c 的
   * 明文要求（那是**能力投影**，不是身份陈述）。错的是前端把投影当身份渲染，所以修复在
   * 「翻译」这一层：`guest` 为真时改说「请先登录」，并且不给「去升级」这个死循环入口。
   */
  it('★缺陷 2：游客看到的是「请先登录」，没有「当前套餐：free」也没有「去升级」', () => {
    render(
      <FeatureUpsellDialog open onOpenChange={() => {}} feature="export" planId="free" requiredPlanId="basic" guest />,
    );
    const dialog = screen.getByTestId('feature-upsell-dialog');

    // 标题改成「请先登录」（可见 h2 与 sr-only 标题各一处，所以断言"至少一个"）。
    expect(within(dialog).getAllByRole('heading', { name: copyBilling.feature.guestTitle }).length)
      .toBeGreaterThan(0);
    // 三句错话一句都不许留：把「未登录」说成 free、说"升级"、说"无需重新登录"。
    expect(dialog).not.toHaveTextContent(`${copyBilling.common.currentPlan}：free`);
    expect(dialog).not.toHaveTextContent('无需重新登录');
    expect(dialog).not.toHaveTextContent(copyBilling.feature.deniedBody.replace('{feature}', '').replace('{plan}', ''));
    // 主按钮是「登录」而不是「去升级」，次按钮仍是「以后再说」。
    expect(within(dialog).getByRole('button', { name: copyBilling.feature.guestAction })).toBeInTheDocument();
    expect(within(dialog).queryByRole('button', { name: copyBilling.feature.upgrade })).toBeNull();
    expect(within(dialog).getByRole('button', { name: copyBilling.feature.later })).toBeInTheDocument();
  });

  it('★缺陷 2：游客点「登录」只开登录框，不再被送去定价页（打断往返循环）', async () => {
    const onOpenChange = vi.fn();
    const user = userEvent.setup();
    resetAuthUi();
    render(
      <FeatureUpsellDialog open onOpenChange={onOpenChange} feature="export" planId="free" requiredPlanId="basic" guest />,
    );

    await user.click(screen.getByRole('button', { name: copyBilling.feature.guestAction }));

    expect(onOpenChange).toHaveBeenCalledWith(false);
    expect(useAuthUi.getState()).toMatchObject({ authOpen: true, authTab: 'login' });
    expect(router.push).not.toHaveBeenCalled();
  });

  it('★缺陷 2 回归：`guest` 缺省时输出与过去逐字一致（已登录 free 用户照旧）', () => {
    render(
      <FeatureUpsellDialog open onOpenChange={() => {}} feature="export" planId="free" requiredPlanId="basic" />,
    );
    const dialog = screen.getByTestId('feature-upsell-dialog');

    expect(within(dialog).getAllByRole('heading', { name: copyBilling.feature.deniedTitle }).length)
      .toBeGreaterThan(0);
    expect(dialog).toHaveTextContent(`${copyBilling.common.currentPlan}：free`);
    expect(dialog).toHaveTextContent('无需重新登录');
    expect(within(dialog).getByRole('button', { name: copyBilling.feature.upgrade })).toBeInTheDocument();
    expect(within(dialog).queryByRole('button', { name: copyBilling.feature.guestAction })).toBeNull();
  });
});

describe('BalanceCard：余额必须来自服务端（P1-8）', () => {
  it('渲染后端返回的两个余额，而不是硬编码的 0', () => {
    render(<BalanceCard balance={balance} />);
    const card = screen.getByTestId('balance-card');
    expect(card).toHaveTextContent('25');
    expect(card).toHaveTextContent('60');
    expect(screen.getByText(copyBilling.recharge.balance.report)).toBeInTheDocument();
    expect(screen.getByText(copyBilling.recharge.balance.deepAsk)).toBeInTheDocument();
  });

  it('余额为 0 时给"还没充值"的空态与下一步动作，而不是两行 0', () => {
    render(<BalanceCard balance={{ report: 0, deepAsk: 0, byReason: [] }} />);
    expect(screen.getByText(copyBilling.recharge.balance.empty)).toBeInTheDocument();
    expect(screen.getByText(copyBilling.recharge.balance.emptyBody)).toBeInTheDocument();
  });

  it('取失败（null）也走空态：余额读不到不该盖住整页', () => {
    render(<BalanceCard balance={null} />);
    expect(screen.getByTestId('balance-card')).toBeInTheDocument();
    expect(screen.getByText(copyBilling.recharge.balance.empty)).toBeInTheDocument();
  });

  it('点「查看明细」展开按来源拆分的那几行', async () => {
    const user = userEvent.setup();
    const onShowDetails = vi.fn();
    render(<BalanceCard balance={balance} onShowDetails={onShowDetails} />);
    await user.click(screen.getByRole('button', { name: copyBilling.recharge.balance.details }));
    expect(onShowDetails).toHaveBeenCalled();
    // `credit_purchase` 要被翻成人话，而不是把机器码甩给用户。
    // 明细按 (reason, resource) 分两行（报告 + 追问），同一句话出现两次，故不做唯一定位。
    expect(screen.getAllByText(/额度包充值/).length).toBeGreaterThan(0);
    // 机器码本身不许出现在界面里。
    expect(screen.queryByText('credit_purchase')).toBeNull();
  });
});

describe('CreditPackCard：与订阅套餐的语义不能串味（R-28-19）', () => {
  it('显示价格、两项次数与「永久有效」', () => {
    render(<CreditPackCard pack={creditPack} onSelect={() => {}} />);
    const card = screen.getByTestId('credit-pack-card');
    expect(card).toHaveTextContent('¥0.20');
    expect(card).toHaveTextContent('25');
    expect(card).toHaveTextContent('60');
    expect(card).toHaveTextContent(copyBilling.recharge.pack.forever);
  });

  it('不出现"每日额度"这类订阅口径的措辞', () => {
    render(<CreditPackCard pack={creditPack} onSelect={() => {}} />);
    const card = screen.getByTestId('credit-pack-card');
    expect(card).not.toHaveTextContent(copyBilling.plan.dailyReport);
    expect(card).not.toHaveTextContent(copyBilling.plan.periodGrant);
  });

  it('点「立即购买」把这一档交给编排层', async () => {
    const onSelect = vi.fn();
    const user = userEvent.setup();
    render(<CreditPackCard pack={creditPack} onSelect={onSelect} />);
    await user.click(screen.getByRole('button', { name: copyBilling.recharge.pack.buy }));
    expect(onSelect).toHaveBeenCalledWith(creditPack);
  });

  it('下单中禁用按钮（按钮单飞：双击不该下出两张单）', () => {
    render(<CreditPackCard pack={creditPack} pendingPlanId="credit-25" onSelect={() => {}} />);
    expect(screen.getByRole('button', { name: copyBilling.recharge.pack.buying })).toBeDisabled();
  });
});
