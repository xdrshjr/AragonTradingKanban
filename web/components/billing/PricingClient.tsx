'use client';

import { useQuery } from '@tanstack/react-query';
import { useRouter } from 'next/navigation';
import { useState } from 'react';

import { billingApi, stashCheckoutParams } from '@/lib/billing';
import { useAuthUi, useIsGuest } from '@/lib/auth';
import { cn } from '@/lib/cn';
import { billingErrorText, copyBilling } from '@/lib/copy.billing';
import type { BillingEntitlement, BillingOrderCreated, BillingPlan } from '@/lib/types';

import { Button } from '../ui/Button';
import { notify } from '../ui/Toast';
import { PlanCards } from './PlanCards';
import { PlanCompare } from './PlanCompare';

export interface PricingClientProps {
  /** RSC 直出的套餐目录（首屏不闪）。 */
  initialPlans: BillingPlan[];
  /** 服务端已知"已登录"：只用于决定"点订阅后要不要先弹登录框"。 */
  authenticated: boolean;
}

/**
 * 定价页的交互层（`spec §28.2.8` 第 1 条）。
 *
 * CTA 的两条分支写死在这里，因为它们是产品判断而不是实现细节：
 *
 * * **未登录** → 打开 `AuthDialog`，`next=/billing`。登录成功后落在订阅中心，
 *   而不是原地重新点一次 —— 用户在定价页的意图是"我要订阅"，不是"我要逛逛"。
 * * **已登录** → 直接下单并跳收银台。**不在定价页做支付**：支付要显示金额、
 *   支付方式、倒计时与模拟支付横幅，那些属于收银台。
 *
 * 「当前套餐」用独立的 `/billing/me` 查询（不放进 RSC）：权益随主体而异，
 * 而定价页本身是缓存 60 s 的公开页。两者混在一起会出现"管理员改了我的订阅，
 * 但定价页还显示旧套餐"。
 */
export function PricingClient({ initialPlans, authenticated }: PricingClientProps) {
  const router = useRouter();
  const guest = useIsGuest();
  const openAuth = useAuthUi((state) => state.openAuth);
  const [pendingPlanId, setPendingPlanId] = useState<string | null>(null);

  const entitlement = useQuery<BillingEntitlement>({
    queryKey: ['billing', 'me'],
    queryFn: () => billingApi.me(),
    enabled: authenticated && !guest,
    retry: false,
    staleTime: 0,
  });

  function goToCheckout(created: BillingOrderCreated) {
    // 支付参数只存在于这次响应里，而收银台是独立页面：先暂存再跳（评审 I-28-5）。
    stashCheckoutParams(created);
    router.push(`/billing/checkout/${encodeURIComponent(created.outTradeNo)}`);
  }

  async function handleSelect(plan: BillingPlan) {
    if (guest) {
      openAuth('login', { type: 'generic' });
      return;
    }
    if (pendingPlanId) return;
    setPendingPlanId(plan.id);
    try {
      // 同套餐 → 续费单（P1-8 ①：避免 supersede 丢掉整个剩余周期）。
      const kind = entitlement.data?.planId === plan.id ? 'renew' : 'subscribe';
      const created = await billingApi.createOrder({ planId: plan.id, kind });
      if (created.reused) notify.info('已复用最近一张未支付订单');
      goToCheckout(created);
    } catch (error) {
      const code = (error as { code?: string }).code ?? null;
      notify.error(billingErrorText(code));
    } finally {
      setPendingPlanId(null);
    }
  }

  if (initialPlans.length === 0) {
    return (
      <div className="rounded-[var(--radius-lg)] border border-dashed border-[var(--border-strong)] px-4 py-12 text-center">
        <p className="text-[13px] font-medium text-[var(--text-secondary)]">{copyBilling.common.loadFailed}</p>
        <Button variant="secondary" className="mt-3" onClick={() => router.refresh()}>
          {copyBilling.common.retry}
        </Button>
      </div>
    );
  }

  return (
    <div className={cn('flex flex-col gap-6')}>
      <PlanCards
        plans={initialPlans}
        currentPlanId={entitlement.data?.planId ?? null}
        pendingPlanId={pendingPlanId}
        onSelect={handleSelect}
      />
      <section aria-labelledby="pricing-compare">
        <h2
          id="pricing-compare"
          className="mb-2 text-[12.5px] font-semibold tracking-tight text-[var(--text-primary)]"
        >
          {copyBilling.plan.compareTitle}
        </h2>
        <PlanCompare plans={initialPlans} />
      </section>
    </div>
  );
}
