'use client';

import { forwardRef, useState } from 'react';

import { cn } from '@/lib/cn';
import { Button, type ButtonProps } from './Button';
import { notify } from './Toast';

/**
 * 「禁用必须有原因、点了必须有回应」的唯一实现（spec `workflow-entry-visibility` §11.3.5, VG4）。
 *
 * 为什么不是原生 `disabled`：原生禁用的按钮**焦点不可达、读屏跳过**，于是"为什么点不动"
 * 永远说不出来——那正是本需求的字面病灶（"点了像没点"）。这里改用 `aria-disabled`，
 * 按钮仍然可聚焦、可被读屏读到，点击时把原因播报出来。
 *
 * 成功/失败的 toast 由**调用方**发（本组件不 catch），避免吞异常（CLAUDE.md 五）。
 */
export interface ReasonedButtonProps extends Omit<ButtonProps, 'disabled'> {
  /** 非空即视为不可用；同时作为 `title` 与读屏补充说明的文案来源。 */
  disabledReason?: string | null;
  /** 不可用时被点击是否解释原因。默认解释；装饰性按钮可传 `false`。 */
  explainOnClick?: boolean;
  /** pending 时的按钮文字（默认「处理中…」）。 */
  loadingLabel?: string;
  /** 稳定测试挂点。 */
  testId?: string;
}

export const DEFAULT_LOADING_LABEL = '处理中…';

export const ReasonedButton = forwardRef<HTMLButtonElement, ReasonedButtonProps>(function ReasonedButton(
  {
    disabledReason = null,
    explainOnClick = true,
    loadingLabel = DEFAULT_LOADING_LABEL,
    loading = false,
    onClick,
    title,
    children,
    className,
    testId,
    ...props
  },
  ref,
) {
  const blocked = Boolean(disabledReason);
  const [announced, setAnnounced] = useState<string | null>(null);

  const handleClick: React.MouseEventHandler<HTMLButtonElement> = (event) => {
    if (blocked) {
      event.preventDefault();
      // 可观测的反馈：既有通道（`notify`）而不是第二套 inline banner（C-V3）。
      if (explainOnClick && disabledReason) notify.info(disabledReason);
      // 读屏器的兜底播报位（aria-live）：toast 可能被滚动出视口。
      setAnnounced(disabledReason);
      return;
    }
    onClick?.(event);
  };

  return (
    <>
      <Button
        ref={ref}
        {...props}
        loading={loading}
        onClick={handleClick}
        aria-disabled={blocked || undefined}
        aria-busy={loading || undefined}
        title={disabledReason ?? title}
        data-testid={testId}
        className={cn(blocked && 'cursor-not-allowed opacity-45', className)}
      >
        {loading ? (loadingLabel || DEFAULT_LOADING_LABEL) : children}
      </Button>
      <span aria-live="polite" className="sr-only">
        {announced}
      </span>
    </>
  );
});
