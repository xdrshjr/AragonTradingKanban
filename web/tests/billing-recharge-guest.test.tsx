import { screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import { RechargeClient } from '@/components/billing/RechargeClient';
import { useAuthUi } from '@/lib/auth';
import { copyBilling } from '@/lib/copy.billing';
import type { BillingPlan } from '@/lib/types';

import { GUEST, makeClient, renderWithMe, resetAuthUi, userMe } from './authHarness';

/**
 * ★审计缺陷 1（`docs/diagnoses/guest-paywall-failed-report-recovery/analysis.md` §7.1）：
 * 游客在 `/billing/recharge` 必须看到**价目表**，登录门只包住「购买」。
 *
 * 三条断言逐条对着审计的三句抱怨：
 *
 * 1. 入口文案承诺「额度包 + 永久有效」，落地页必须真有档位与价格 —— 过去整页只有
 *    `请先登录。`，因为 `RequireAuth` 把 `RechargeClient` 一起包住了。
 * 2. 游客点「立即购买」要**只**弹登录，不能发出 `POST /billing/orders`
 *    （`handleSelect` 的 guest 短路早就写好了，只是从来没被执行过）。
 * 3. 余额位不能退化成「还没有充值额度」—— 游客没有账户，谈不上"还没有额度"。
 */

const router = vi.hoisted(() => ({ push: vi.fn(), replace: vi.fn(), refresh: vi.fn() }));
vi.mock('next/navigation', () => ({ useRouter: () => router }));

/** 与生产实测同形的三个额度包（`GET /billing/plans?kind=credit`）。 */
const packs: BillingPlan[] = [
  {
    id: 'credit-10',
    name: '轻量额度包',
    kind: 'credit',
    tier: 0,
    priceCents: 10,
    periodDays: 1,
    dailyReportLimit: 0,
    dailyDeepAskLimit: 0,
    periodGrantReport: 10,
    periodGrantDeepAsk: 20,
    features: [],
    purchasable: true,
  },
  {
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
    features: [],
    purchasable: true,
  },
  {
    id: 'credit-70',
    name: '专业额度包',
    kind: 'credit',
    tier: 2,
    priceCents: 50,
    periodDays: 1,
    dailyReportLimit: 0,
    dailyDeepAskLimit: 0,
    periodGrantReport: 70,
    periodGrantDeepAsk: 200,
    features: [],
    purchasable: true,
  },
];

const fetchMock = vi.fn<typeof fetch>();

beforeEach(() => {
  router.push.mockReset();
  fetchMock.mockReset();
  fetchMock.mockImplementation(async () => ({
    ok: true,
    status: 200,
    json: async () => ({ report: 0, deepAsk: 0, byReason: [] }),
    text: async () => '{}',
  }) as unknown as Response);
  vi.stubGlobal('fetch', fetchMock);
  resetAuthUi();
});

describe('RechargeClient · 游客看得到价目表（缺陷 1 / 方案 A）', () => {
  it('游客渲染出三个额度包，名称与价格都在', () => {
    renderWithMe(<RechargeClient initialPacks={packs} authenticated={false} />, { me: GUEST });

    const cards = screen.getAllByTestId('credit-pack-card');
    expect(cards).toHaveLength(3);
    expect(cards[0]).toHaveTextContent('轻量额度包');
    expect(cards[0]).toHaveTextContent('¥0.10');
    expect(cards[1]).toHaveTextContent('标准额度包');
    expect(cards[1]).toHaveTextContent('¥0.20');
    expect(cards[2]).toHaveTextContent('专业额度包');
    expect(cards[2]).toHaveTextContent('¥0.50');
  });

  it('游客的余额位说「登录后即可购买额度包」，而不是「还没有充值额度」', () => {
    renderWithMe(<RechargeClient initialPacks={packs} authenticated={false} />, { me: GUEST });

    const notice = screen.getByTestId('recharge-guest-notice');
    expect(notice).toHaveTextContent(copyBilling.recharge.loginFirst);
    // 第二句错话不能出现（游客没有账户，谈不上"还没有额度"）。
    expect(screen.queryByText(copyBilling.recharge.balance.empty)).toBeNull();
    expect(screen.queryByTestId('balance-card')).toBeNull();
  });

  it('游客点「立即购买」只弹登录，不发下单请求', async () => {
    const user = userEvent.setup();
    renderWithMe(<RechargeClient initialPacks={packs} authenticated={false} />, { me: GUEST });

    const card = screen.getAllByTestId('credit-pack-card')[0]!;
    await user.click(within(card).getByRole('button', { name: copyBilling.recharge.pack.buy }));

    expect(useAuthUi.getState().authOpen).toBe(true);
    expect(useAuthUi.getState().authTab).toBe('login');
    // 关键：没有 `POST /billing/orders`（也没发余额查询 —— 那两件事都要登录）。
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it('已登录用户仍走原来的路径：显示余额卡，点购买会下单', async () => {
    const user = userEvent.setup();
    renderWithMe(<RechargeClient initialPacks={packs} authenticated />, {
      me: userMe('user'),
      client: makeClient(),
    });

    expect(await screen.findByTestId('balance-card')).toBeInTheDocument();
    expect(screen.queryByTestId('recharge-guest-notice')).toBeNull();

    const card = screen.getAllByTestId('credit-pack-card')[0]!;
    await user.click(within(card).getByRole('button', { name: copyBilling.recharge.pack.buy }));

    const urls = fetchMock.mock.calls.map(([input]) => String(input));
    expect(urls.some((url) => url.includes('/billing/orders'))).toBe(true);
    expect(useAuthUi.getState().authOpen).toBe(false);
  });
});
