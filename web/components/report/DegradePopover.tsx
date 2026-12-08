'use client';

/**
 * 「降级」浮层（缺陷 3 / spec §3.3.3 / 评审 R-1）。
 *
 * 为什么单独一个模块并**按需加载**：`ReportPopover` 会拉进 `react-dom` 的 portal
 * 与 `@floating-ui/dom` 的定位逻辑；而面板只在用户**真的点开**「降级」时才需要。
 * 首屏预算只剩几 KB（干净基线实测 255/250 已经超了），把这层留在首屏等于
 * 让每一份报告为"可能没人点的那一下"付钱。
 *
 * 与 `TrustBadge` 的加载方式同源：徽标本身常驻，面板按需。
 */

import { degradePanelTitle } from '@/lib/copy.trust.panel';

import { DegradePanel } from './DegradePanel';
import { ReportPopover } from './ReportPopover';

export interface DegradePopoverProps {
  reasons?: readonly string[] | null;
  verified: string | null;
  trigger: React.RefObject<HTMLButtonElement | null>;
  onClose: () => void;
  testId?: string;
}

export function DegradePopover({
  reasons, verified, trigger, onClose, testId,
}: DegradePopoverProps) {
  return (
    <ReportPopover
      id="report-degrade-panel"
      label={degradePanelTitle}
      align="end"
      trigger={trigger}
      onClose={onClose}
      testId={testId}
    >
      <DegradePanel reasons={reasons} verified={verified} />
    </ReportPopover>
  );
}
