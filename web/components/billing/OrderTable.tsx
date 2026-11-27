'use client';

import { ExternalLink, Receipt, RefreshCw } from 'lucide-react';
import Link from 'next/link';

import { copyBilling, yuan } from '@/lib/copy.billing';
import { cn } from '@/lib/cn';
import { dateTime } from '@/lib/format';
import type { BillingOrder } from '@/lib/types';

import { Badge } from '../ui/Badge';
import { Button } from '../ui/Button';
import { SkeletonText } from '../ui/Skeleton';

export interface OrderTableProps {
  orders: BillingOrder[];
  loading?: boolean;
  hasMore?: boolean;
  loadingMore?: boolean;
  onLoadMore?: () => void;
  /** 单笔正在处理的订单（按钮单飞，避免双击）。 */
  pendingOrderId?: string | null;
  onSync: (order: BillingOrder) => void;
  className?: string;
}

const TONES = {
  created: 'warn',
  pending: 'warn',
  paid: 'accent',
  failed: 'danger',
  expired: 'neutral',
  refunded: 'info',
  closed: 'neutral',
} as const;

/** 未付订单可以继续支付；已付的看凭证。这两个动作互斥。 */
function isPayable(order: BillingOrder): boolean {
  return order.status === 'created' || order.status === 'pending';
}

/**
 * 订单历史表（`/billing` 下半部分）。
 *
 * 用真 `<table>`（与 `PlanCompare` 同理由）：屏幕阅读器能报"第 3 行第 5 列"。
 * 移动端横向滚动是既有模式，而不是把表格摊成卡片 —— 订单表的价值在于同列可比。
 *
 * 每行的操作只给"现在真能做的"：未付 → 继续支付；已付 → 查看凭证。
 * 摆一个点了没用的按钮比不摆更糟。
 */
export function OrderTable({
  orders,
  loading = false,
  hasMore = false,
  loadingMore = false,
  onLoadMore,
  pendingOrderId = null,
  onSync,
  className,
}: OrderTableProps) {
  const t = copyBilling.orders;

  if (loading) {
    return (
      <div className={cn('rounded-[var(--radius-lg)] border border-[var(--border-subtle)] p-4', className)}>
        <SkeletonText lines={4} />
      </div>
    );
  }

  if (orders.length === 0) {
    return (
      <div
        className={cn(
          'rounded-[var(--radius-lg)] border border-dashed border-[var(--border-strong)] px-4 py-10 text-center',
          className,
        )}
      >
        <p className="text-[12.5px] font-medium text-[var(--text-secondary)]">{t.empty}</p>
        <p className="mt-1 text-[11.5px] text-[var(--text-tertiary)]">{t.emptyBody}</p>
      </div>
    );
  }

  return (
    <div className={cn('overflow-hidden rounded-[var(--radius-lg)] border border-[var(--border-subtle)]', className)}>
      <div className="overflow-x-auto">
        <table className="w-full min-w-[720px] border-collapse text-[12px]">
          <thead>
            <tr className="border-b border-[var(--border-subtle)] bg-[var(--bg-surface-2)] text-left">
              {[t.createdAt, t.kind, t.plan, t.amount, t.status, t.actions].map((label) => (
                <th key={label} scope="col" className="whitespace-nowrap px-3 py-2 font-medium text-[var(--text-secondary)]">
                  {label}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {orders.map((order) => (
              <tr
                key={order.id}
                data-testid="order-row"
                data-order-status={order.status}
                className="border-b border-[var(--border-subtle)]/60 last:border-b-0"
              >
                <td className="whitespace-nowrap px-3 py-2 text-[var(--text-secondary)]">{dateTime(order.createdAt)}</td>
                <td className="whitespace-nowrap px-3 py-2 text-[var(--text-secondary)]">
                  {t.kindLabel[order.kind]}
                </td>
                <td className="whitespace-nowrap px-3 py-2 text-[var(--text-primary)]">{order.planName}</td>
                <td className="num whitespace-nowrap px-3 py-2 text-[var(--text-primary)]">{yuan(order.amountCents)}</td>
                <td className="whitespace-nowrap px-3 py-2">
                  <Badge tone={TONES[order.status]}>{t.statusLabel[order.status]}</Badge>
                </td>
                <td className="whitespace-nowrap px-3 py-2">
                  <div className="flex items-center gap-1.5">
                    {isPayable(order) ? (
                      <>
                        <Link
                          href={`/billing/checkout/${encodeURIComponent(order.outTradeNo)}`}
                          className="inline-flex h-7 items-center gap-1 rounded-[var(--radius-sm)] border border-[var(--border-strong)] bg-[var(--bg-surface-2)] px-2 text-[11.5px] text-[var(--text-primary)] transition-colors hover:bg-[var(--bg-surface-3)]"
                        >
                          <ExternalLink className="size-3" aria-hidden="true" />
                          {t.continuePay}
                        </Link>
                        <Button
                          size="sm"
                          variant="ghost"
                          loading={pendingOrderId === order.id}
                          leadingIcon={<RefreshCw className="size-3" aria-hidden="true" />}
                          onClick={() => onSync(order)}
                        >
                          {t.sync}
                        </Button>
                      </>
                    ) : order.status === 'paid' ? (
                      <Link
                        href={`/billing?receipt=${encodeURIComponent(order.id)}`}
                        className="inline-flex h-7 items-center gap-1 rounded-[var(--radius-sm)] px-2 text-[11.5px] text-[var(--accent)] transition-colors hover:bg-[var(--accent-weak)]"
                      >
                        <Receipt className="size-3" aria-hidden="true" />
                        {t.viewReceipt}
                      </Link>
                    ) : (
                      <span className="text-[11.5px] text-[var(--text-tertiary)]">{copyBilling.common.none}</span>
                    )}
                  </div>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      {hasMore ? (
        <div className="border-t border-[var(--border-subtle)] bg-[var(--bg-surface-1)] px-3 py-2 text-center">
          <Button size="sm" variant="ghost" loading={loadingMore} onClick={onLoadMore}>
            {t.loadMore}
          </Button>
        </div>
      ) : null}
    </div>
  );
}
