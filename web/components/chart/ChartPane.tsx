'use client';

import { forwardRef, type ReactNode } from 'react';

import { cn } from '@/lib/cn';

export interface ChartPaneProps {
  name: 'main' | 'volume' | 'oscillator' | 'oscillator2' | 'oscillator3';
  /**
   * 图例内容。允许 `ReactNode`：统计线的图例要带读数、分位条与方向箭头，
   * 纯字符串无法表达（spec §18）。`aria-label` 仍需人可读，由 `label` 提供。
   */
  label: ReactNode;
  children?: ReactNode;
  /** 槽位下标（0–2），供测试与 e2e 稳定定位；`main`/`volume` 不传。 */
  slot?: 0 | 1 | 2;
  className?: string;
}

/** Provides a stable canvas host and an independently readable pane legend. */
export const ChartPane = forwardRef<HTMLDivElement, ChartPaneProps>(
  function ChartPane({ name, label, children, slot, className }, ref) {
    // `label` 可以是节点，但无障碍名称必须是字符串：非字符串一律退回控件名。
    const accessible = typeof label === 'string' ? label : name;
    return (
      <section
        className={cn('chart-pane', `chart-pane-${name}`, className)}
        aria-label={accessible}
        data-chart-pane={name}
        data-pane-slot={slot}
      >
        <div className="chart-pane-legend" aria-label={`${accessible}图例`}>
          {children ?? label}
        </div>
        <div ref={ref} className="chart-pane-canvas" />
      </section>
    );
  },
);
