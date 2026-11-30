'use client';

import { Check, Sparkles } from 'lucide-react';

import { cn } from '@/lib/cn';
import { copyBilling } from '@/lib/copy.billing';
import type { BillingPlan } from '@/lib/types';

import { Badge } from '../ui/Badge';
import { Button } from '../ui/Button';

export interface PlanCardsProps {
  plans: BillingPlan[];
  /** 当前用户的套餐 id；游客传 `null`（全部显示"订阅"）。 */
  currentPlanId: string | null;
  /** 正在下单的套餐 id（按钮单飞，RV-Y17 的既有教训）。 */
  pendingPlanId?: string | null;
  onSelect: (plan: BillingPlan) => void;
  disabled?: boolean;
}

function quotaLabel(value: number): string {
  if (value === -1) return copyBilling.common.unlimited;
  if (value === 0) return copyBilling.common.none;
  return String(value);
}

/** 一张套餐卡的所有权要点（三行额度 + 后台配的展示要点）。 */
function planBullets(plan: BillingPlan): string[] {
  const bullets = [
    `${copyBilling.plan.dailyReport} ${quotaLabel(plan.dailyReportLimit)}`,
    `${copyBilling.plan.dailyDeepAsk} ${quotaLabel(plan.dailyDeepAskLimit)}`,
  ];
  if (plan.periodGrantReport > 0 || plan.periodGrantDeepAsk > 0) {
    bullets.push(
      `${copyBilling.plan.periodGrant}：报告 ${plan.periodGrantReport} / 追问 ${plan.periodGrantDeepAsk}`,
    );
  }
  return bullets;
}

/**
 * `cap:` 前缀是后端 `features_json` 里的**授权词表**（`parse_features` 的唯一判据），
 * 不是卖点文案。主修已在后端展示出口过滤（`billing_entitlements.display_features`），
 * 这里是第二道护栏：任何旧缓存、旧构建的响应都不会把机器记号画到定价页上。
 */
function isDisplayFeature(item: string): boolean {
  return !item.trim().startsWith('cap:');
}

/**
 * 四张套餐卡（`/pricing` 的主体）。
 *
 * 层次靠**排版**而不是装饰：名称 → 价格（`tabular-nums` 对齐）→ 权益要点 → CTA。
 * `pro` 用「推荐」角标 —— 它来自 `tier === 2` 而不是硬编码 id，因为套餐目录是管理员可增删的。
 *
 * 无障碍：整张卡片是一个 `<article>`，CTA 是其中唯一的按钮；价格用 `aria-label` 补全单位，
 * 读屏器不会读出"二十"这种歧义。
 */
export function PlanCards({
  plans,
  currentPlanId,
  pendingPlanId = null,
  onSelect,
  disabled = false,
}: PlanCardsProps) {
  return (
    <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
      {plans.map((plan) => {
        const isCurrent = currentPlanId === plan.id;
        const recommended = plan.tier === 2;
        const busy = pendingPlanId === plan.id;
        return (
          <article
            key={plan.id}
            data-testid="plan-card"
            data-plan-id={plan.id}
            aria-labelledby={`plan-${plan.id}-name`}
            className={cn(
              'relative flex flex-col rounded-[var(--radius-lg)] border bg-[var(--bg-surface-1)] p-4',
              'transition-colors duration-[var(--dur-fast)]',
              isCurrent
                ? 'border-[var(--accent)]/60 ring-1 ring-[var(--accent)]/25'
                : 'border-[var(--border-subtle)] hover:border-[var(--border-strong)]',
            )}
          >
            <div className="flex items-start justify-between gap-2">
              <h3
                id={`plan-${plan.id}-name`}
                className="text-[13.5px] font-semibold tracking-tight text-[var(--text-primary)]"
              >
                {plan.name}
              </h3>
              <div className="flex shrink-0 items-center gap-1">
                {recommended ? (
                  <Badge tone="accent" icon={<Sparkles className="size-3" aria-hidden="true" />}>
                    {copyBilling.common.recommended}
                  </Badge>
                ) : null}
                {isCurrent ? <Badge tone="info">{copyBilling.common.currentPlan}</Badge> : null}
              </div>
            </div>

            <p className="mt-3 flex items-baseline gap-1">
              <span
                className="num text-[22px] font-semibold leading-none tracking-tight text-[var(--text-primary)]"
                aria-label={plan.priceCents === 0 ? copyBilling.common.free : undefined}
              >
                {plan.priceCents === 0 ? copyBilling.common.free : `¥${(plan.priceCents / 100).toFixed(2)}`}
              </span>
              {plan.priceCents > 0 ? (
                <span className="text-[11px] text-[var(--text-tertiary)]">
                  {copyBilling.plan.perCycle} · {plan.periodDays} 天
                </span>
              ) : null}
            </p>

            <ul className="mt-3 flex-1 space-y-1.5 text-[11.5px] leading-relaxed text-[var(--text-secondary)]">
              {planBullets(plan).map((item) => (
                <li key={item} className="flex items-start gap-1.5">
                  <Check className="mt-[3px] size-3 shrink-0 text-[var(--accent)]" aria-hidden="true" />
                  <span>{item}</span>
                </li>
              ))}
              {plan.features.filter(isDisplayFeature).map((item) => (
                <li key={item} className="flex items-start gap-1.5">
                  <Check className="mt-[3px] size-3 shrink-0 text-[var(--accent)]" aria-hidden="true" />
                  <span>{item}</span>
                </li>
              ))}
            </ul>

            <div className="mt-4">
              {plan.purchasable ? (
                <Button
                  variant={recommended ? 'primary' : 'secondary'}
                  block
                  loading={busy}
                  disabled={disabled || (isCurrent && plan.priceCents === 0)}
                  onClick={() => onSelect(plan)}
                >
                  {isCurrent
                    ? copyBilling.plan.renew
                    : currentPlanId
                      ? copyBilling.plan.changePlan
                      : copyBilling.plan.subscribeNow}
                </Button>
              ) : (
                <Button variant="ghost" block disabled>
                  {plan.id === 'free'
                    ? copyBilling.plan.defaultPlan
                    : copyBilling.plan.notPurchasable}
                </Button>
              )}
            </div>
          </article>
        );
      })}
    </div>
  );
}
