'use client';

import { useQuery, useQueryClient } from '@tanstack/react-query';
import { Coins } from 'lucide-react';
import Link from 'next/link';
import { useRouter } from 'next/navigation';
import { useState } from 'react';

import { billingApi, stashCheckoutParams } from '@/lib/billing';
import { billingErrorText, copyBilling } from '@/lib/copy.billing';
import type {
  BillingBalance,
  BillingEntitlement,
  BillingOrder,
  BillingOrderCreated,
  BillingReceipt,
} from '@/lib/types';

import { Button } from '../ui/Button';
import { SkeletonBlock } from '../ui/Skeleton';
import { notify } from '../ui/Toast';
import { BalanceCard } from './BalanceCard';
import { CancelSubscriptionDialog } from './CancelSubscriptionDialog';
import { OrderTable } from './OrderTable';
import { SubscriptionCard } from './SubscriptionCard';
import { SubscriptionReceipt } from './SubscriptionReceipt';

const ENTITLEMENT_KEY = ['billing', 'me'] as const;
const ORDERS_KEY = ['billing', 'orders'] as const;
const BALANCE_KEY = ['billing', 'balance'] as const;

/**
 * 订阅中心的数据层（`spec §28.2.8` 第 2 条）。
 *
 * 三条与既有页面一致的纪律：
 *
 * * **两条 query 互不阻塞**：权益读不出来时订单历史照样能看，反之亦然。
 *   "一个卡片报错就把整页变成错误页"是最常见的过度耦合。
 * * **支付成功后作废两条**：`['billing','me']` 与 `['billing','orders']` 一起作废，
 *   否则用户会看到"新套餐已生效但订单还显示待支付"。
 * * **凭证按需取**：`receipt` 只在用户点开时请求（它是一条独立 GET），
 *   不给每一行都预取一份。
 */
export function BillingClient() {
  const router = useRouter();
  const queryClient = useQueryClient();
  const [cancelOpen, setCancelOpen] = useState(false);
  const [pendingOrderId, setPendingOrderId] = useState<string | null>(null);
  const [receipt, setReceipt] = useState<BillingReceipt | null>(null);
  const [receiptLoading, setReceiptLoading] = useState(false);

  const entitlement = useQuery<BillingEntitlement>({
    queryKey: ENTITLEMENT_KEY,
    queryFn: () => billingApi.me(),
    retry: false,
    staleTime: 0,
  });

  const orders = useQuery({
    queryKey: ORDERS_KEY,
    queryFn: () => billingApi.orders({ limit: 20 }),
    retry: false,
    staleTime: 0,
  });

  // 余额是**独立**的一条查询：`/billing/me` 里没有 bonus 字段（E-R27），
  // 而且它读失败不该让订阅卡与订单历史一起变成错误页。
  const balance = useQuery<BillingBalance>({
    queryKey: BALANCE_KEY,
    queryFn: () => billingApi.balance(),
    retry: false,
    staleTime: 0,
  });

  async function refreshAll() {
    await Promise.all([
      queryClient.invalidateQueries({ queryKey: ENTITLEMENT_KEY }),
      queryClient.invalidateQueries({ queryKey: ORDERS_KEY }),
      queryClient.invalidateQueries({ queryKey: BALANCE_KEY }),
    ]);
  }

  function goToCheckout(created: BillingOrderCreated) {
    // 支付参数只存在于这次响应里，而收银台是独立页面：先暂存再跳（评审 I-28-5）。
    stashCheckoutParams(created);
    router.push(`/billing/checkout/${encodeURIComponent(created.outTradeNo)}`);
  }

  async function handleRenew() {
    const current = entitlement.data;
    if (!current) return;
    try {
      const created = await billingApi.createOrder({ planId: current.planId, kind: 'renew' });
      goToCheckout(created);
    } catch (error) {
      notify.error(billingErrorText((error as { code?: string }).code ?? null));
    }
  }

  function handleChange() {
    router.push('/pricing');
  }

  async function handleSync(order: BillingOrder) {
    if (pendingOrderId) return;
    setPendingOrderId(order.id);
    try {
      const next = await billingApi.sync(order.id);
      await refreshAll();
      if (next.status === 'paid') notify.success(copyBilling.checkout.confirmed);
      else notify.info(copyBilling.checkout.notYet);
    } catch (error) {
      notify.error(billingErrorText((error as { code?: string }).code ?? null));
    } finally {
      setPendingOrderId(null);
    }
  }

  async function loadReceipt(order: BillingOrder) {
    setReceiptLoading(true);
    try {
      setReceipt(await billingApi.receipt(order.id));
    } catch (error) {
      notify.error(billingErrorText((error as { code?: string }).code ?? null));
    } finally {
      setReceiptLoading(false);
    }
  }

  if (entitlement.isLoading) {
    return (
      <div className="space-y-3">
        <SkeletonBlock className="h-[148px]" />
        <SkeletonBlock className="h-[220px]" />
      </div>
    );
  }

  if (entitlement.isError || !entitlement.data) {
    return (
      <div role="alert" className="rounded-[var(--radius-lg)] border border-[var(--danger)]/40 bg-[var(--danger-weak)] p-4">
        <p className="text-[12.5px] font-medium text-[var(--danger)]">{copyBilling.common.loadFailed}</p>
        <Button variant="secondary" size="sm" className="mt-2" onClick={() => void entitlement.refetch()}>
          {copyBilling.common.retry}
        </Button>
      </div>
    );
  }

  // 最近一张已付订单：凭证卡默认展示它。`find` 比 `[0]` 好 —— 返回类型是
  // `BillingOrder | undefined`，调用方必须显式处理"没有"的情况（tsconfig 开了
  // `noUncheckedIndexedAccess`，`[0]` 会拿到同样的 undefined 却看不出来）。
  const latestPaid: BillingOrder | undefined = (orders.data?.items ?? []).find(
    (item) => item.status === 'paid',
  );

  return (
    <div className="flex flex-col gap-3">
      <SubscriptionCard
        entitlement={entitlement.data}
        onRenew={handleRenew}
        onChange={handleChange}
        onCancel={() => setCancelOpen(true)}
        busy={entitlement.isFetching}
      />

      {/* ★G-1：「充值」的主入口。后端 `kind='credit'` 全链路一直可用，
          前端此前零入口 —— 需求原文要的是"订阅**或者充值**"（D-28-20）。 */}
      <div className="flex flex-wrap items-center gap-2">
        <Link
          href="/billing/recharge"
          className="inline-flex h-8 items-center gap-1.5 rounded-[var(--radius-sm)] border border-[var(--accent)]/30 bg-[var(--accent-weak)] px-3 text-[12.5px] font-medium text-[var(--accent)] transition-colors hover:bg-[var(--accent)]/20"
        >
          <Coins className="size-3.5" aria-hidden="true" />
          {copyBilling.nav.recharge}
        </Link>
      </div>

      <BalanceCard
        balance={balance.data}
        loading={balance.isLoading}
        onShowDetails={() => void balance.refetch()}
      />

      {/* 凭证：默认取最近一张已支付订单；也可从订单行的「查看凭证」按需取。 */}
      {receipt ? (
        <SubscriptionReceipt receipt={receipt} />
      ) : latestPaid ? (
        <div className="rounded-[var(--radius-lg)] border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-4">
          <div className="flex items-center justify-between gap-2">
            <h2 className="text-[12.5px] font-semibold tracking-tight text-[var(--text-primary)]">
              {copyBilling.receipt.title}
            </h2>
            <Button size="sm" variant="ghost" loading={receiptLoading} onClick={() => void loadReceipt(latestPaid)}>
              {copyBilling.orders.viewReceipt}
            </Button>
          </div>
          <p className="mt-1 text-[11.5px] text-[var(--text-tertiary)]">{copyBilling.receipt.subtitle}</p>
        </div>
      ) : null}

      <section aria-labelledby="orders-heading">
        <h2
          id="orders-heading"
          className="mb-2 text-[12.5px] font-semibold tracking-tight text-[var(--text-primary)]"
        >
          {copyBilling.orders.title}
        </h2>
        <OrderTable
          orders={orders.data?.items ?? []}
          loading={orders.isLoading}
          hasMore={Boolean(orders.data?.nextCursor)}
          pendingOrderId={pendingOrderId}
          onSync={handleSync}
        />
      </section>

      <CancelSubscriptionDialog
        open={cancelOpen}
        onOpenChange={setCancelOpen}
        cancel={(reason) => billingApi.cancelSubscription(reason)}
        onCancelled={refreshAll}
      />
    </div>
  );
}
