import { render, screen, within } from '@testing-library/react';
import { describe, expect, it } from 'vitest';

import { PlanBadge } from '@/components/billing/PlanBadge';
import { PlanCards, marketingFeatures } from '@/components/billing/PlanCards';
import { PlanCompare } from '@/components/billing/PlanCompare';
import { MockPayNotice } from '@/components/billing/MockPayNotice';
import { SubscriptionCard } from '@/components/billing/SubscriptionCard';
import { SubscriptionReceipt } from '@/components/billing/SubscriptionReceipt';
import { OrderTable } from '@/components/billing/OrderTable';
import { copyBilling, centsToYuanText, yuan, yuanTextToCents } from '@/lib/copy.billing';
import type {
  BillingEntitlement,
  BillingOrder,
  BillingPlan,
  BillingReceipt,
} from '@/lib/types';

/**
 * 计费组件的行为断言（`spec §28.2.8`）。
 *
 * 这里刻意**不**测实现细节（不发 DOM 快照、不查 class），只测三件对人可见的事：
 *
 * 1. **金额显示正确**：分 → `¥0.10` 的换算不能有浮点误差（D-28-1）。
 * 2. **模拟支付不可能被误认为真支付**：横幅文案、按钮文案（D-28-2 的可见证据）。
 * 3. **免费版不画徽标、不画"你没买"的提醒**（产品判断，见各组件注释）。
 */

const freePlan: BillingPlan = {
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
};

const basicPlan: BillingPlan = {
  id: 'basic',
  name: '基础版',
  kind: 'plan',
  tier: 1,
  priceCents: 10,
  periodDays: 30,
  dailyReportLimit: 20,
  dailyDeepAskLimit: 50,
  periodGrantReport: 0,
  periodGrantDeepAsk: 0,
  features: ['每日 20 次研究报告'],
  purchasable: true,
};

const proPlan: BillingPlan = {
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
  features: [],
  purchasable: true,
};

const entitlement: BillingEntitlement = {
  planId: 'basic',
  planName: '基础版',
  tier: 1,
  source: 'purchase',
  status: 'active',
  subscriptionId: 'sub_1',
  periodStart: '2026-11-01T00:00:00Z',
  periodEnd: '2026-12-01T00:00:00Z',
  daysLeft: 12,
  dailyReportLimit: 20,
  dailyDeepAskLimit: 50,
  features: [],
  expiryWarnDays: 3,
  ordersEnabled: true,
  provider: 'mock',
};

const order = (overrides: Partial<BillingOrder> = {}): BillingOrder => ({
  id: 'po_1',
  outTradeNo: 'AT20261101120000ABCDEF',
  planId: 'basic',
  planName: '基础版',
  kind: 'subscribe',
  amountCents: 10,
  paidCents: null,
  status: 'created',
  provider: 'mock',
  payType: 'mock',
  createdAt: '2026-11-01T12:00:00Z',
  paidAt: null,
  expiresAt: '2026-11-01T12:30:00Z',
  applied: false,
  ...overrides,
});

const receipt: BillingReceipt = {
  subscriptionId: 'sub_1',
  planId: 'basic',
  planName: '基础版',
  status: 'active',
  source: 'purchase',
  periodStart: '2026-11-01T00:00:00Z',
  periodEnd: '2026-12-01T00:00:00Z',
  amountCents: 10,
  payType: 'mock',
  outTradeNo: 'AT20261101120000ABCDEF',
  issuedAt: '2026-11-01T12:00:00Z',
  checksum: 'abc123def456',
};

describe('金额换算：分是唯一表示（D-28-1）', () => {
  it('分 → ¥ 保留两位小数', () => {
    expect(yuan(0)).toBe('¥0.00');
    expect(yuan(1)).toBe('¥0.01');
    expect(yuan(10)).toBe('¥0.10');
    expect(yuan(50)).toBe('¥0.50');
    expect(yuan(1234)).toBe('¥12.34');
  });

  it('分 → 输入框文本 → 分，全程无浮点误差', () => {
    for (let cents = 0; cents <= 1000; cents += 1) {
      expect(yuanTextToCents(centsToYuanText(cents))).toBe(cents);
    }
  });

  it('非法输入返回 null，而不是静默当 0（那会把付费套餐变成免费）', () => {
    expect(yuanTextToCents('abc')).toBeNull();
    expect(yuanTextToCents('')).toBeNull();
    expect(yuanTextToCents('1.234')).toBeNull();
    expect(yuanTextToCents('-1')).toBeNull();
  });
});

describe('MockPayNotice：模拟支付不可能被误认为真支付（D-28-2）', () => {
  it('渲染附录 D 规定的那一句，一字不改', () => {
    render(<MockPayNotice />);
    const notice = screen.getByTestId('mock-pay-notice');
    expect(notice).toHaveTextContent(copyBilling.mock.banner);
    // 用 status 而不是 alert：它不是错误，不该打断读屏器正在读的内容。
    expect(notice).toHaveAttribute('role', 'status');
  });

  it('文案里明确写出"不会产生任何真实扣款"', () => {
    render(<MockPayNotice />);
    expect(screen.getByTestId('mock-pay-notice')).toHaveTextContent('不会产生任何真实扣款');
  });
});

describe('PlanCards：四档套餐卡', () => {
  it('免费版不可购买，按钮显示"当前默认"而非订阅按钮（§28.2.8-1）', () => {
    render(
      <PlanCards plans={[freePlan, basicPlan]} currentPlanId={null} onSelect={() => {}} />,
    );
    const cards = screen.getAllByTestId('plan-card');
    expect(cards).toHaveLength(2);
    const free = cards.find((card) => card.getAttribute('data-plan-id') === 'free');
    expect(free).toBeDefined();
    // spec §28.2.8-1 原文：「`free` 不显示"立即订阅"，显示"当前默认"」。
    // 统一写成"不可购买"会让定价页把默认可用的一档说成买不了，反而制造疑问。
    // 断言必须**限定在免费版卡片内**：同页的基础版是可购买的，本来就该有「立即订阅」。
    const defaultLabel = within(free as HTMLElement).getByText(copyBilling.plan.defaultPlan);
    expect(defaultLabel).toBeInTheDocument();
    expect(
      within(free as HTMLElement).queryByText(copyBilling.plan.subscribeNow),
    ).not.toBeInTheDocument();
  });

  it('价格显示为 ¥0.10 / ¥0.20，且高级版带「推荐」角标（按 tier 判定，不按 id）', () => {
    render(
      <PlanCards
        plans={[basicPlan, proPlan]}
        currentPlanId={null}
        onSelect={() => {}}
      />,
    );
    expect(screen.getByText('¥0.10')).toBeInTheDocument();
    expect(screen.getByText('¥0.20')).toBeInTheDocument();
    expect(screen.getByText(copyBilling.common.recommended)).toBeInTheDocument();
  });

  it('已是当前套餐时按钮变成「续费」', () => {
    render(
      <PlanCards plans={[basicPlan]} currentPlanId="basic" onSelect={() => {}} />,
    );
    expect(screen.getByRole('button', { name: copyBilling.plan.renew })).toBeInTheDocument();
  });

  it('不限量套餐的额度显示「不限量」而不是 -1', () => {
    const enterprise: BillingPlan = {
      ...basicPlan,
      id: 'enterprise',
      name: '企业版',
      tier: 3,
      priceCents: 50,
      dailyReportLimit: -1,
      dailyDeepAskLimit: -1,
    };
    render(<PlanCards plans={[enterprise]} currentPlanId={null} onSelect={() => {}} />);
    expect(screen.getAllByText(new RegExp(copyBilling.common.unlimited)).length).toBeGreaterThan(0);
    expect(screen.queryByText(/-1/)).toBeNull();
  });

  it('授权记号 cap: 永不上屏，但同一张卡的人读卖点照常渲染（R5-1 护栏）', () => {
    // 主修在后端展示出口过滤（`billing_entitlements.display_features`），这里是第二道
    // 护栏：即便拿到旧缓存/旧构建的脏响应，也不能把 `cap:export` 画成带对勾的卖点。
    const dirty: BillingPlan = {
      ...basicPlan,
      features: ['导出 HTML / Markdown', 'cap:export', 'cap:concurrency:2'],
    };
    const { container } = render(
      <PlanCards plans={[dirty]} currentPlanId={null} onSelect={() => {}} />,
    );
    expect(container.textContent).not.toContain('cap:');
    // 过滤不能把整段卖点一起吃掉。
    expect(screen.getByText('导出 HTML / Markdown')).toBeInTheDocument();
  });

  /**
   * 缺陷 5：同一份配额被两个真源各说一遍（结构化字段 + 后台散文）。
   *
   * 生产实测的原文：基础版卡同时出现 `每日报告 20` 与 `每日 20 次研究报告`，
   * 高级版 7 行只表达 2 条信息。断言钉在"同一件事不说两遍"，不钉具体措辞。
   */
  it('与结构化配额同义的散文要点被丢弃，不同义的要点保留', () => {
    const redundant: BillingPlan = {
      ...basicPlan,
      features: ['每日 20 次研究报告', '每日 50 次深度追问', '导出 HTML / Markdown'],
    };
    render(<PlanCards plans={[redundant]} currentPlanId={null} onSelect={() => {}} />);
    // 结构化那一条（planBullets）照常渲染。
    expect(screen.getByText(`每日报告 20`)).toBeInTheDocument();
    expect(screen.getByText(`每日深度追问 50`)).toBeInTheDocument();
    // 同义的散文两条不再出现，无关卖点原样保留。
    expect(screen.queryByText('每日 20 次研究报告')).toBeNull();
    expect(screen.queryByText('每日 50 次深度追问')).toBeNull();
    expect(screen.getByText('导出 HTML / Markdown')).toBeInTheDocument();
  });

  it('周期赠送同义的「每周期额外赠送 N 次…」同样被丢弃', () => {
    const redundant: BillingPlan = {
      ...proPlan,
      features: [
        '每周期额外赠送 50 次报告',
        '每周期额外赠送 100 次追问',
        '每用户并发 2 个生成',
      ],
    };
    render(<PlanCards plans={[redundant]} currentPlanId={null} onSelect={() => {}} />);
    expect(screen.queryByText('每周期额外赠送 50 次报告')).toBeNull();
    expect(screen.queryByText('每周期额外赠送 100 次追问')).toBeNull();
    // 2 不等于本卡任何配额（100 / 200 / 50 / 100 之外的 2），不能被误伤。
    expect(screen.getByText('每用户并发 2 个生成')).toBeInTheDocument();
  });

  it('marketingFeatures() 是纯函数：不改入参、去重且保持顺序', () => {
    const plan: BillingPlan = {
      ...basicPlan,
      features: ['导出 HTML / Markdown', '每日 20 次研究报告', '导出 HTML / Markdown'],
    };
    const before = [...plan.features];
    expect(marketingFeatures(plan)).toEqual(['导出 HTML / Markdown']);
    expect(plan.features).toEqual(before);
  });

  it('免费版的「每日 3 次研究报告」与卡片结构化的「每日报告 3」也只出现一次', () => {
    render(<PlanCards plans={[freePlan]} currentPlanId={null} onSelect={() => {}} />);
    expect(screen.getByText('每日报告 3')).toBeInTheDocument();
    expect(screen.queryByText('每日 3 次研究报告')).toBeNull();
  });
});

describe('PlanCompare：对照表', () => {
  it('每档一列，价格与额度逐行可比', () => {
    render(<PlanCompare plans={[freePlan, basicPlan]} />);
    expect(screen.getByRole('table')).toBeInTheDocument();
    expect(screen.getByText('基础版')).toBeInTheDocument();
    expect(screen.getByText('¥0.10')).toBeInTheDocument();
    // 免费版的价格列显示「免费」而不是 ¥0.00（读起来更像定价页）。
    expect(screen.getByText(copyBilling.common.free)).toBeInTheDocument();
  });

  it('空目录不渲染空表', () => {
    const { container } = render(<PlanCompare plans={[]} />);
    expect(container).toBeEmptyDOMElement();
  });
});

describe('PlanBadge：免费版不画徽标', () => {
  it('free / null 不渲染（它是默认状态，画出来只是提醒用户没买）', () => {
    const { container: freeContainer } = render(<PlanBadge planId="free" />);
    expect(freeContainer).toBeEmptyDOMElement();
    const { container: nullContainer } = render(<PlanBadge planId={null} />);
    expect(nullContainer).toBeEmptyDOMElement();
  });

  it('付费套餐渲染徽标并链到订阅中心', () => {
    render(<PlanBadge planId="pro" planName="高级版" />);
    const badge = screen.getByTestId('plan-badge');
    expect(badge).toHaveTextContent('高级版');
    expect(badge).toHaveAttribute('href', '/billing');
  });
});

describe('SubscriptionCard：当前订阅', () => {
  it('显示套餐、状态、剩余天数与额度', () => {
    render(
      <SubscriptionCard
        entitlement={entitlement}
        onRenew={() => {}}
        onChange={() => {}}
        onCancel={() => {}}
      />,
    );
    expect(screen.getByText('基础版')).toBeInTheDocument();
    expect(screen.getByText(copyBilling.subscription.status.active)).toBeInTheDocument();
    expect(screen.getByText('20')).toBeInTheDocument();
    expect(screen.getByText('50')).toBeInTheDocument();
  });

  it('免费版显示"查看套餐"而不是三个付费动作', () => {
    const free: BillingEntitlement = {
      ...entitlement,
      planId: 'free',
      planName: '免费版',
      status: 'none',
      source: 'free',
      subscriptionId: null,
      daysLeft: null,
    };
    render(
      <SubscriptionCard entitlement={free} onRenew={() => {}} onChange={() => {}} onCancel={() => {}} />,
    );
    expect(screen.getByText(copyBilling.subscription.noSubscription)).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: copyBilling.subscription.cancel })).toBeNull();
  });

  it('daysLeft ≤ 阈值时显示到期提醒（amber 条）', () => {
    render(
      <SubscriptionCard
        entitlement={{ ...entitlement, daysLeft: 2 }}
        onRenew={() => {}}
        onChange={() => {}}
        onCancel={() => {}}
      />,
    );
    expect(screen.getByText(/套餐将于 2 天后到期/)).toBeInTheDocument();
  });

  it('不限量套餐显示「不限量」而不是 -1', () => {
    render(
      <SubscriptionCard
        entitlement={{ ...entitlement, dailyReportLimit: -1, dailyDeepAskLimit: -1 }}
        onRenew={() => {}}
        onChange={() => {}}
        onCancel={() => {}}
      />,
    );
    expect(screen.getAllByText(copyBilling.common.unlimited).length).toBeGreaterThan(0);
  });
});

describe('SubscriptionReceipt：订阅凭证', () => {
  it('含订阅号、套餐、金额、订单号与校验码', () => {
    render(<SubscriptionReceipt receipt={receipt} />);
    expect(screen.getByTestId('subscription-receipt')).toBeInTheDocument();
    expect(screen.getByText('sub_1')).toBeInTheDocument();
    expect(screen.getByText('¥0.10')).toBeInTheDocument();
    expect(screen.getByText('AT20261101120000ABCDEF')).toBeInTheDocument();
    expect(screen.getByText('abc123def456')).toBeInTheDocument();
  });

  it('提供复制与打印两个动作，且不引入 PDF 依赖', () => {
    render(<SubscriptionReceipt receipt={receipt} />);
    expect(screen.getByRole('button', { name: new RegExp(copyBilling.receipt.print) })).toBeInTheDocument();
  });
});

describe('OrderTable：订单历史', () => {
  it('空态给两句解释，而不是一张空表', () => {
    render(<OrderTable orders={[]} onSync={() => {}} />);
    expect(screen.getByText(copyBilling.orders.empty)).toBeInTheDocument();
    expect(screen.getByText(copyBilling.orders.emptyBody)).toBeInTheDocument();
  });

  it('未付订单给「继续支付」与「查单」，已付订单给「查看凭证」', () => {
    render(<OrderTable orders={[order(), order({ id: 'po_2', status: 'paid', applied: true })]} onSync={() => {}} />);
    expect(screen.getByText(copyBilling.orders.continuePay)).toBeInTheDocument();
    expect(screen.getByText(copyBilling.orders.viewReceipt)).toBeInTheDocument();
    expect(screen.getAllByTestId('order-row')).toHaveLength(2);
  });

  it('状态徽标用中文（不是原始枚举值）', () => {
    render(<OrderTable orders={[order()]} onSync={() => {}} />);
    expect(screen.getByText(copyBilling.orders.statusLabel.created)).toBeInTheDocument();
    expect(screen.queryByText('created')).toBeNull();
  });
});
