'use client';

import { copyBilling, billingErrorText } from '@/lib/copy.billing';

import { ConfirmDialog } from '../ui/ConfirmDialog';
import { notify } from '../ui/Toast';

export interface CancelSubscriptionDialogProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  /** 取消成功后调用方负责刷新 `/billing/me` 与本地状态。 */
  onCancelled: () => void | Promise<void>;
  /** 实际执行取消的动作（默认走 `billingApi.cancelSubscription`）。 */
  cancel: (reason?: string) => Promise<unknown>;
}

/**
 * 取消订阅的确认框。
 *
 * 复用 `ConfirmDialog`（后台与账号页共用的原语）而不是另写一个：
 * 焦点先落在"取消"、Esc 关闭并归还焦点、`loading` 期间禁用确认键防双击 —— 这些
 * 无障碍与竞态细节已经在那里做对了，复制一份只会多一处会漂移的实现。
 *
 * 文案用附录 D 点名的那一句（"取消后立即失去当前套餐权益，且不退款"），
 * 因为这是**唯一**一个用户会被"取消"和"退款"两个词混淆的地方。
 */
export function CancelSubscriptionDialog({
  open,
  onOpenChange,
  onCancelled,
  cancel,
}: CancelSubscriptionDialogProps) {
  async function handleConfirm() {
    try {
      await cancel();
      notify.success(copyBilling.subscription.cancelled);
      onOpenChange(false);
      await onCancelled();
    } catch (error) {
      const code = (error as { code?: string }).code ?? null;
      notify.error(billingErrorText(code));
    }
  }

  return (
    <ConfirmDialog
      open={open}
      onOpenChange={onOpenChange}
      title={copyBilling.subscription.cancelTitle}
      description={copyBilling.subscription.cancelConfirm}
      confirmLabel={copyBilling.subscription.cancel}
      cancelLabel={copyBilling.common.cancel}
      tone="danger"
      onConfirm={handleConfirm}
    />
  );
}
