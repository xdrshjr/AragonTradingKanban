'use client';

import { Crown, Sparkles } from 'lucide-react';
import Link from 'next/link';

import { useMe } from '@/lib/auth';
import { cn } from '@/lib/cn';
import { copyBilling } from '@/lib/copy.billing';

export interface PlanBadgeProps {
  /** 套餐 id；`free` / `null` 时不渲染（免费版是默认状态，头部保持安静）。 */
  planId: string | null | undefined;
  /** 套餐显示名。 */
  planName?: string | null;
  /** 点击是否跳订阅中心；`false` 时只展示。 */
  linkable?: boolean;
  className?: string;
}

/**
 * 套餐徽标（工作台头部、账号页、订阅中心共用）。
 *
 * **免费版不渲染**：它是默认状态，画出来只是在每个页面加一个"你没买"的提醒。
 * 这与 `QuotaChip` 对"不限量不渲染"的处理是同一个产品判断。
 *
 * 徽标只做展示：额度口径由 `QuotaChip` / `/billing/me` 负责，这里不推算任何额度。
 */
export function PlanBadge({ planId, planName, linkable = true, className }: PlanBadgeProps) {
  const me = useMe();
  // 游客（未登录）也走同一个判断：没有会话就没有订阅，头部不该出现徽标。
  if (!me.authenticated) return null;
  if (!planId || planId === 'free') return null;
  // ★P2-5：`credit` 单**不建订阅**（AC-341），而本组件的数据源是订阅，所以这个分支
  // 当前不可达。保留它纯粹是防御"将来有人给充值加一条订阅"时不要在头部画出一个
  // 名叫「轻量额度包」的套餐徽标 —— 那会让用户以为额度包自动续费。
  if (planId.startsWith('credit')) return null;

  const label = planName || planId;
  const Icon = planId === 'enterprise' ? Crown : Sparkles;
  const body = (
    <>
      <Icon className="size-3 shrink-0" aria-hidden="true" />
      <span className="truncate">{label}</span>
    </>
  );
  const classes = cn(
    'inline-flex h-7 max-w-[140px] items-center gap-1.5 rounded-full border px-2.5 text-[11.5px] font-medium leading-none',
    'border-[var(--accent)]/35 bg-[var(--accent-weak)] text-[var(--accent)]',
    linkable && 'transition-colors duration-[var(--dur-fast)] hover:bg-[var(--accent)]/20',
    className,
  );

  if (!linkable) {
    return (
      <span className={classes} data-testid="plan-badge" title={copyBilling.subscription.viewPlans}>
        {body}
      </span>
    );
  }
  return (
    <Link
      href="/billing"
      className={classes}
      data-testid="plan-badge"
      title={`${copyBilling.common.currentPlan}：${label}`}
      aria-label={`${copyBilling.common.currentPlan}：${label}`}
    >
      {body}
    </Link>
  );
}
