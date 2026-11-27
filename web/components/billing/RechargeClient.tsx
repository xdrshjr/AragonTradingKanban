'use client';

import { useQuery, useQueryClient } from '@tanstack/react-query';
import { useRouter } from 'next/navigation';
import { useState } from 'react';

import { useIsGuest } from '@/lib/auth';
import { useAuthUi } from '@/lib/auth';
import { billingApi, stashCheckoutParams } from '@/lib/billing';
import { billingErrorText, copyBilling } from '@/lib/copy.billing';
import type { BillingBalance, BillingOrderCreated, BillingPlan } from '@/lib/types';

import { Button } from '../ui/Button';
import { notify } from '../ui/Toast';
import { BalanceCard } from './BalanceCard';
import { CreditPackCard } from './CreditPackCard';

const BALANCE_KEY = ['billing', 'balance'] as const;

export interface RechargeClientProps {
  /** RSC 直出的额度包目录（`kind='credit'`）。 */
  initialPacks: BillingPlan[];
  /** 服务端已知"已登录"。 */
  authenticated: boolean;
}

/**
 * 充值页的交互编排（`/billing/recharge`，D-28-20 / G-1）。
 *
 * 需求原文是"走完支付流程即可订阅**或者充值**"。后端 `kind='credit'` 从一开始就
 * 可用（`ORDER_KINDS` / `_grant_credits()` / 用例全在），**前端从来没有入口** ——
 * 这不是"暂未实现"，是"后端做了、前端忘了接"（G-1）。这一页就是那个入口。
 *
 * 三条与定价页一致的做法：
 *
 * * **下单后不在这里支付**：收银台负责金额、倒计时与模拟支付横幅。
 * * **支付参数先暂存再跳**（`stashCheckoutParams`）：它只存在于下单响应里。
 * * **余额用独立查询**：`/billing/me` 里没有 bonus 字段，余额只能来自 `/billing/balance`。
 */
export function RechargeClient({ initialPacks, authenticated }: RechargeClientProps) {
  const router = useRouter();
  const queryClient = useQueryClient();
  const guest = useIsGuest();
  const openAuth = useAuthUi((state) => state.openAuth);
  const [pendingPlanId, setPendingPlanId] = useState<string | null>(null);

  const balance = useQuery<BillingBalance>({
    queryKey: BALANCE_KEY,
    queryFn: () => billingApi.balance(),
    enabled: authenticated && !guest,
    retry: false,
    staleTime: 0,
  });

  function goToCheckout(created: BillingOrderCreated) {
    stashCheckoutParams(created);
    router.push(`/billing/checkout/${encodeURIComponent(created.outTradeNo)}`);
  }

  async function handleSelect(pack: BillingPlan) {
    if (guest) {
      openAuth('login', { type: 'generic' });
      return;
    }
    if (pendingPlanId) return;
    setPendingPlanId(pack.id);
    try {
      // `kind` 必须是 `credit`：服务端会校验它与套餐 `kind` 一致（D-28-21 的资损口）。
      const created = await billingApi.createOrder({ planId: pack.id, kind: 'credit' });
      if (created.reused) notify.info('已复用最近一张未支付订单');
      goToCheckout(created);
    } catch (error) {
      notify.error(billingErrorText((error as { code?: string }).code ?? null));
    } finally {
      setPendingPlanId(null);
    }
  }

  const t = copyBilling.recharge;

  if (initialPacks.length === 0) {
    return (
      <div className="rounded-[var(--radius-lg)] border border-dashed border-[var(--border-strong)] px-4 py-12 text-center">
        <p className="text-[13px] font-medium text-[var(--text-secondary)]">{t.empty}</p>
        <p className="mt-1 text-[11.5px] text-[var(--text-tertiary)]">{t.emptyBody}</p>
        <Button variant="secondary" className="mt-3" onClick={() => router.refresh()}>
          {copyBilling.common.retry}
        </Button>
      </div>
    );
  }

  return (
    <div className="flex flex-col gap-5">
      <BalanceCard
        balance={balance.data}
        loading={balance.isLoading}
        onShowDetails={() =>
          void queryClient.invalidateQueries({ queryKey: BALANCE_KEY })
        }
      />

      <section aria-labelledby="recharge-packs">
        <h2
          id="recharge-packs"
          className="mb-2 text-[12.5px] font-semibold tracking-tight text-[var(--text-primary)]"
        >
          {t.packsTitle}
        </h2>
        <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
          {initialPacks.map((pack) => (
            <CreditPackCard
              key={pack.id}
              pack={pack}
              pendingPlanId={pendingPlanId}
              onSelect={(item) => void handleSelect(item)}
            />
          ))}
        </div>
      </section>
    </div>
  );
}
