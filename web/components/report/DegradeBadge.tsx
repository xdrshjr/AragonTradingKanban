'use client';

/**
 * 「降级」徽标：**只谈成因，不谈比率**（缺陷 3 / spec §3.3.3 / AC-TR-7~12）。
 *
 * 它要修的是线上那份报告的矛盾现场：徽标的 `title` 原本写「接地率 100% · …」，
 * 于是同一屏上「100%」与「降级」并列 —— 而「降级」根本不是比率，是**状态**，
 * 它有七条互不重叠的成因（接地不足只是其中之一）。把两者说成同一件事，
 * 读者只能得出"这产品自己都没搞清"的结论。
 *
 * 两种形态（评审 R-07）：
 *
 * * `interactive`（缺省 `false`）⇒ `<Badge title=…>`。**列表行专用**：行内没有浮层容器，
 *   挂浮层会让每一行都背一个浮层框架的状态与订阅。
 * * `interactive` ⇒ `<button>` + 按需加载的面板：报告头与报告库行用它，展开后才给出
 *   成因清单与「低于 90%」的阈值说明（审计抱怨的第三处正是"三处并排却无一处解释"）。
 */

import dynamic from 'next/dynamic';
import { useRef, useState } from 'react';

import { copy, fill } from '@/lib/copy';
import { degradeCodeLabel } from '@/lib/copy.trust';
import { degradeTitle, trustState } from '@/lib/grounding';
import type { GroundingQuality } from '@/lib/types';

import { Badge } from '../ui/Badge';

/**
 * ★本轮（缺陷 3 / 评审 R-1）：面板按需加载。
 *
 * `ReportPopover` + `DegradePanel` + 解释性长句会带进 `react-dom` 的 portal 与
 * `@floating-ui/dom`，而它们只在用户**真的点开**「降级」时才需要。首屏预算只剩几 kB
 * （干净基线实测 255/250 已经超了），把这层常驻等于让每份报告为"可能没人点的那一下"付钱。
 */
const DegradePopover = dynamic(
  () => import('./DegradePopover').then((module) => module.DegradePopover),
  { ssr: false, loading: () => null },
);

export interface DegradeBadgeProps {
  /** `quality.degradeReasons`；`null`/`undefined` = 没记录原因（不回填、不猜）。 */
  reasons?: readonly string[] | null;
  /** 是否渲染成可展开的面板（报告页 / 报告库行）。缺省 `false`（列表行）。 */
  interactive?: boolean;
  /** 已核验数：只在 `interactive` 且真的有 grounding 数据时渲染那一行。 */
  grounding?: GroundingQuality | null;
  testId?: string;
}

export function DegradeBadge({
  reasons, interactive = false, grounding = null, testId,
}: DegradeBadgeProps) {
  const text = copy.trust.degrade;
  const [open, setOpen] = useState(false);
  const trigger = useRef<HTMLButtonElement>(null);

  const labels = (reasons ?? []).map((code) => degradeCodeLabel(code));

  if (!interactive) {
    return (
      <Badge tone="warn" title={degradeTitle(reasons, text.unknown)}>
        {copy.report.degraded}
      </Badge>
    );
  }

  // 可访问名把成因说出来：读屏用户不该只听到"降级"三个字。
  const ariaLabel = labels.length > 0
    ? fill(text.open, { labels: labels.join('、') })
    : copy.report.degraded;

  return (
    <>
      <button
        ref={trigger}
        type="button"
        aria-expanded={open}
        aria-controls={open ? 'report-degrade-panel' : undefined}
        aria-label={ariaLabel}
        data-testid={testId}
        onClick={() => setOpen((value) => !value)}
        className="inline-flex items-center gap-1 rounded-full border border-[var(--warn)]/40 bg-[var(--warn-weak)] px-1.5 py-px text-[10.5px] font-medium leading-[16px] text-[var(--warn)] hover:brightness-110"
      >
        {copy.report.degraded}
      </button>
      {open ? (
        <DegradePopover
          reasons={reasons}
          verified={verifiedLabel(grounding)}
          trigger={trigger}
          onClose={() => setOpen(false)}
          testId={testId ? `${testId}-panel` : undefined}
        />
      ) : null}
    </>
  );
}

/** 「本报告已核验 ok/total」——只在真的有 grounding 数据时出现，不写 "0/0"。 */
function verifiedLabel(grounding: GroundingQuality | null): string | null {
  const state = trustState(grounding);
  if (state.kind === 'verified') {
    return fill(copy.trust.verified, { ok: state.ok, total: state.total });
  }
  if (state.kind === 'missing') {
    const ok = Math.max(0, state.total - state.missing);
    return fill(copy.trust.verified, { ok, total: state.total });
  }
  return null;
}
