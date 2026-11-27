'use client';

import { ShieldAlert } from 'lucide-react';

import { copyBilling } from '@/lib/copy.billing';

/**
 * 模拟支付横幅（`spec §28.2.8` 第 3 条 / D-28-2 的**可见证据**）。
 *
 * 三条硬要求，缺一条就等于把"模拟"伪装成"真实"：
 *
 * 1. **固定 amber 横幅**，不是灰提示：它必须在视觉上"吵"一点，让人一眼看见自己没在花真钱；
 * 2. 文案**一字不改**（附录 D）：改它要同步走查截图；
 * 3. 用 `role="status"`（不是 `alert`）：它不是错误，不需要打断读屏器正在读的内容。
 *
 * 组件只在 `provider === 'mock'` 时渲染 —— 判断由调用方做，这里不做任何通道推测。
 */
export function MockPayNotice({ className }: { className?: string }) {
  return (
    <div
      role="status"
      data-testid="mock-pay-notice"
      className={
        'flex items-start gap-2 rounded-[var(--radius-md)] border border-[var(--warn)]/40 ' +
        'bg-[var(--warn-weak)] px-3 py-2 text-[12px] leading-relaxed text-[var(--warn)] ' +
        (className ?? '')
      }
    >
      <ShieldAlert className="mt-0.5 size-4 shrink-0" aria-hidden="true" />
      <span>{copyBilling.mock.banner}</span>
    </div>
  );
}
