'use client';

import { ArrowRight, Lock } from 'lucide-react';
import { useRouter } from 'next/navigation';

import { copyBilling } from '@/lib/copy.billing';
import { fill } from '@/lib/copy';
import { useAuthUi } from '@/lib/auth';

import { Button } from '../ui/Button';
import { Dialog, DialogContent } from '../ui/Dialog';

export interface FeatureUpsellDialogProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  /** 被拦下的能力名（`export` / `concurrency`），用于文案。 */
  feature?: string;
  /** 当前套餐 id（`free` / `basic` …）。 */
  planId?: string;
  /** 服务端推导的升级目标（`billing_plans.first_plan_with_feature`，可能为 `null`）。 */
  requiredPlanId?: string | null;
  /**
   * ★审计缺陷 2：调用方是否知道"当前主体是游客"。
   *
   * 缺省 `undefined` = 今天的行为，逐字不变。为真时对话框改说「请先登录」：
   * 游客没有登录也就没有套餐，`当前套餐：free` / `无需重新登录` / `去升级` 三句全都不成立
   * （`detail.planId` 是**能力投影**，不是身份陈述）。判据由调用方给（`isGuest(me)`），
   * **不在**本组件里推导 —— 这里没有 `MeContext` 的义务。
   */
  guest?: boolean;
}

/**
 * 能力被拦下时的升级引导（`spec §28.10.3.5` (c) / P2-6）。
 *
 * **它存在的理由是"不许静默"**：导出是浏览器下载语义 —— 403 不会触发任何下载失败
 * 提示，用户点了导出却什么都不发生。所以每个收到 `feature_not_in_plan` 的导出入口
 * 都必须开这个对话框（统一经 `web/lib/billing.ts` 的 `isFeatureDenied` 判定）。
 *
 * 升级目标由**服务端**推导（`requiredPlanId`），不在这里硬编码"基础版"：
 * 管理员新建一档含该能力的套餐后，引导会自动跟着变。
 */
export function FeatureUpsellDialog({
  open,
  onOpenChange,
  feature = '',
  planId = 'free',
  requiredPlanId = null,
  guest = false,
}: FeatureUpsellDialogProps) {
  const router = useRouter();
  const openAuth = useAuthUi((state) => state.openAuth);
  const t = copyBilling.feature;
  const featureLabel = t.nameLabel[feature as keyof typeof t.nameLabel] ?? feature;
  // ★审计缺陷 2：游客走「请先登录」分支。标题与正文**都要**换 —— `DialogContent` 把
  // `description` 渲染成 `sr-only`，只改可见正文会让读屏器仍读到"升级 / 无需重新登录"。
  const title = guest ? t.guestTitle : t.deniedTitle;
  const body = guest
    ? fill(t.guestBody, { feature: featureLabel || t.deniedTitle })
    : requiredPlanId
      ? fill(t.deniedBody, { feature: featureLabel || t.deniedTitle, plan: requiredPlanId })
      : t.deniedBodyGeneric;

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent
        title={title}
        description={body}
        className="w-[min(94vw,420px)] p-5"
        data-testid="feature-upsell-dialog"
      >
        <h2 className="flex items-center gap-1.5 text-[14px] font-semibold text-[var(--text-primary)]">
          <Lock className="size-4 text-[var(--warn)]" aria-hidden="true" />
          {title}
        </h2>
        <p className="mt-2 text-[12px] leading-relaxed text-[var(--text-secondary)]">{body}</p>
        {/* 游客没有套餐，"当前套餐：free" 是把「未登录」错判成「免费版用户」，不渲染。 */}
        {guest ? null : (
          <p className="mt-1 text-[11px] text-[var(--text-tertiary)]">
            {copyBilling.common.currentPlan}：{planId}
          </p>
        )}
        <div className="mt-4 flex justify-end gap-2">
          <Button variant="ghost" onClick={() => onOpenChange(false)}>
            {t.later}
          </Button>
          <Button
            variant="primary"
            leadingIcon={<ArrowRight className="size-3.5" aria-hidden="true" />}
            onClick={() => {
              onOpenChange(false);
              // 游客的正确下一步是登录（而不是送去定价页再撞一次登录墙）。
              if (guest) openAuth('login', { type: 'generic' });
              else router.push('/pricing');
            }}
          >
            {guest ? t.guestAction : t.upgrade}
          </Button>
        </div>
      </DialogContent>
    </Dialog>
  );
}
