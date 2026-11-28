'use client';

import dynamic from 'next/dynamic';
import { Workflow } from 'lucide-react';

import { cn } from '@/lib/cn';
import { copy, fill } from '@/lib/copy';
import type { QualityWorkflow } from '@/lib/types';
import { adherenceCopy, metaCopy } from '@/lib/workflow/copy.entry';
import type { OutlinedStep } from '@/lib/workflow/effective';

import { StatusDot } from '../ui/StatusDot';

const t = metaCopy;

export interface WorkflowMetaProps {
  workflow?: QualityWorkflow | null;
  /** 报告 id：提供后才拉逐步骤明细（`GET /reports/{id}/workflow-outline`）。 */
  reportId?: string;
  /** 管理员才渲染「管理此流程」深链。 */
  isAdmin?: boolean;
}

/** 悬浮提示：遵循度的一句人话（运营信息，不是用户的错）。 */
export function adherenceHint(workflow: QualityWorkflow): string {
  if (workflow.adherence === 'unreported') return copy.workflowMeta.adherenceUnreported;
  if (workflow.adherence === 'none') return copy.workflowMeta.adherenceNone;
  const steps = workflow.steps;
  const gates = workflow.gates;
  const total = (steps?.total ?? 0) + (gates?.total ?? 0);
  const done = (steps?.done ?? 0) + (steps?.skipped ?? 0) + (gates?.done ?? 0);
  return fill(copy.workflowMeta.adherence, { done, total });
}

/** `unseen` 恒译「未观测到」——不许写成"未执行"或"跳过"（C-V8 / R-W31）。 */
export const OUTCOME_LABEL: Record<OutlinedStep['outcome'], string> = {
  done: t.done,
  skipped: t.skipped,
  unseen: t.unseen,
};

/** 三态点在 `StatusDot` 上的映射：复用既有视觉语言，不造第二套点。 */
const OUTCOME_STATUS = { done: 'active', skipped: 'pending', unseen: 'disabled' } as const;

/**
 * ★v16（研究流程图 §3.10.9）＋迭代 3（§11.3.3.3）：报告元信息里的
 * 「按『标准五段式研究』v4 研究」。
 *
 * 迭代 3 把它从 10.5px 折叠文字升级为**芯片**：在报告头部的信息竞争里，纯灰字的折叠摘要
 * 必然被忽略。展开区仍保留"点开才加载"的懒行为，并**分两层**：
 *
 * 1. `counts`（步骤/检查点计数）**同步渲染**——它来自报告自身的 `quality.workflow`，
 *    永远可用、不依赖任何请求，所以它必须立刻在（§11.3.3.3）；
 * 2. 逐步骤明细才走 `next/dynamic` + `useQuery`：收起时用户看不到它，没必要进首屏包（R-V5）。
 *
 * - 旧报告没有 `quality.workflow` ⇒ 什么都不渲染（"不回填"纪律，同 v7）；
 * - `adherence === 'none'` 或回退内置时弱化，**不用警示色**。
 */
export function WorkflowMeta({ workflow, reportId, isAdmin = false }: WorkflowMetaProps) {
  if (!workflow) return null;
  const fallback = workflow.source === 'builtin-code' && Boolean(workflow.fallbackReason);
  const name = fallback ? copy.workflowMeta.builtinFallback : workflow.templateName;
  const label =
    !fallback && workflow.version
      ? fill(copy.workflowMeta.labelVersion, { name, version: workflow.version })
      : fill(copy.workflowMeta.label, { name });
  const quiet = fallback || workflow.adherence === 'none';
  const hint = fallback ? copy.workflowMeta.fallback : adherenceHint(workflow);

  return (
    <details
      data-testid="workflow-meta"
      data-adherence={workflow.adherence}
      title={hint}
      className={cn(
        'max-w-full text-[10.5px] [overflow-wrap:anywhere]',
        quiet ? 'text-[var(--text-tertiary)]' : 'text-[var(--text-secondary)]',
      )}
    >
      <summary
        className={cn(
          'inline-flex cursor-pointer list-none items-center gap-1.5 rounded-full px-2 py-0.5',
          'border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] text-[11px]',
          'transition-colors hover:border-[var(--border-strong)]',
        )}
      >
        <Workflow className="size-3 shrink-0" aria-hidden="true" />
        <span>{label}</span>
        <StatusDot
          status={OUTCOME_STATUS[adherenceOutcome(workflow.adherence)]}
          label={adherenceCopy[workflow.adherence] ?? String(workflow.adherence)}
          dotOnly
        />
      </summary>
      <WorkflowMetaBody workflow={workflow} reportId={reportId} isAdmin={isAdmin} />
    </details>
  );
}

/** 采纳度四态 → 三态点（`unreported` 用灰点：没要求汇报 ≠ 没遵循）。 */
function adherenceOutcome(adherence: QualityWorkflow['adherence']): OutlinedStep['outcome'] {
  if (adherence === 'full') return 'done';
  if (adherence === 'partial') return 'skipped';
  return 'unseen';
}

// 逐步骤明细在 `<details>` 里，收起时用户看不到它 —— 按需加载（R-V5 削减）。
const WorkflowMetaDetailLazy = dynamic(
  () => import('./WorkflowMetaDetail').then((module) => module.default),
  { ssr: false, loading: () => null },
);

function WorkflowMetaBody({
  workflow,
  reportId,
  isAdmin,
}: {
  workflow: QualityWorkflow;
  reportId?: string;
  isAdmin: boolean;
}) {
  const steps = workflow.steps;
  const gates = workflow.gates;
  return (
    <div className="mt-1 space-y-1 pl-3">
      {/* 第一层：计数来自报告自身，永远可用、同步渲染（§11.3.3.3）。 */}
      {steps ? (
        <p data-testid="wf-meta-counts" className="mono text-[10.5px] text-[var(--text-tertiary)]">
          {fill(t.stepsCount, { done: `${steps.done}/${steps.total}` })}
          {gates ? ` · ${fill(t.gatesCount, { done: `${gates.done}/${gates.total}` })}` : ''}
        </p>
      ) : null}
      {/* 第二层：逐步骤明细才按需加载。 */}
      <WorkflowMetaDetailLazy workflow={workflow} reportId={reportId} isAdmin={isAdmin} />
    </div>
  );
}
