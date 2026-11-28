'use client';

import { Settings2 } from 'lucide-react';
import Link from 'next/link';

import { entryCopy, fillText } from '@/lib/workflow/copy.entry';
import type { EffectiveWorkflow } from '@/lib/workflow/effective';

import { Sheet, SheetContent } from '../ui/Sheet';

const t = entryCopy;

export interface WorkflowOutlineSheetProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  workflow: EffectiveWorkflow | null;
  isAdmin?: boolean;
}

/**
 * 只读的流程概览抽屉（spec §11.3.2.3）：一句话 + 阶段步骤 + 检查点 + 脚注。
 *
 * 刻意**不给用户画布**（C-V5）：用户关心"研究了什么"，不关心"节点怎么连的"。
 * 用时长方括号规则：`estimatedMinutes == null` 时**整句不渲染**，绝不显示 0（RV3-3）。
 *
 * 三个列表都按"缺省即空"处理：概览是可选信息，一个字段缺失不该让整个抽屉（乃至整个
 * 工作台）崩掉——那正是它最初写出来时的真实缺陷，被 `workspace-url` 的回归当场抓到。
 */
export function WorkflowOutlineSheet({ open, onOpenChange, workflow, isAdmin = false }: WorkflowOutlineSheetProps) {
  const steps = workflow?.steps ?? [];
  const gates = workflow?.gates ?? [];
  const minutes = workflow?.estimatedMinutes ?? null;
  return (
    <Sheet open={open} onOpenChange={onOpenChange}>
      <SheetContent title={t.open} data-testid="wf-outline-sheet">
        <div className="flex-1 overflow-y-auto px-4 py-4">
          {!workflow ? (
            <p className="text-[12.5px] text-[var(--text-tertiary)]">{t.loading}</p>
          ) : (
            <>
              <p data-testid="wf-outline-summary" className="mb-3 text-[13px] font-medium text-[var(--text-primary)]">
                {summaryLine(workflow)}
              </p>

              {steps.length === 0 && gates.length === 0 ? (
                <p className="text-[12.5px] text-[var(--text-tertiary)]">{t.empty}</p>
              ) : null}

              {steps.length > 0 ? (
                <section className="mb-4">
                  <h3 className="mb-1.5 text-[11.5px] font-semibold uppercase tracking-wide text-[var(--text-tertiary)]">
                    {t.stepsHeading}
                  </h3>
                  <ol className="space-y-1">
                    {steps.map((step, index) => (
                      <li
                        key={step.key ?? index}
                        data-testid="wf-outline-step"
                        className="flex items-baseline gap-2 text-[12.5px] text-[var(--text-secondary)]"
                      >
                        <span className="mono shrink-0 text-[10.5px] text-[var(--text-tertiary)]">{index + 1}</span>
                        <span className="min-w-0 [overflow-wrap:anywhere]">{step.title}</span>
                      </li>
                    ))}
                  </ol>
                </section>
              ) : null}

              {gates.length > 0 ? (
                <section className="mb-4">
                  <h3 className="mb-1.5 text-[11.5px] font-semibold uppercase tracking-wide text-[var(--text-tertiary)]">
                    {t.gatesHeading}
                  </h3>
                  <ul className="space-y-1">
                    {gates.map((gate, index) => (
                      <li
                        key={gate.key ?? index}
                        data-testid="wf-outline-gate"
                        className="text-[12.5px] text-[var(--text-secondary)]"
                      >
                        <span className="min-w-0 [overflow-wrap:anywhere]">{gate.title}</span>
                        <span className="ml-1 text-[11px] text-[var(--text-tertiary)]">· {t.gateNote}</span>
                      </li>
                    ))}
                  </ul>
                </section>
              ) : null}

              <footer className="mt-4 border-t border-[var(--border-subtle)] pt-2.5 text-[11px] text-[var(--text-tertiary)]">
                <p data-testid="wf-outline-footnote">
                  {minutes !== null ? `${fillText(t.minutes, { n: minutes })} · ` : ''}
                  {t.footnote}
                </p>
                {isAdmin && workflow.templateId ? (
                  <Link
                    href={`/admin/workflows/${encodeURIComponent(workflow.templateId)}`}
                    data-testid="wf-outline-manage"
                    className="mt-2 inline-flex items-center gap-1 text-[11.5px] text-[var(--accent)] hover:underline"
                  >
                    <Settings2 className="size-3" aria-hidden="true" />
                    {t.manage}
                  </Link>
                ) : null}
              </footer>
            </>
          )}
        </div>
      </SheetContent>
    </Sheet>
  );
}

/** 一句话：模板名 + 版本；缺任一则退回内置句子。 */
export function summaryLine(workflow: EffectiveWorkflow): string {
  if (!workflow.enabled) return t.closed;
  if (!workflow.templateName) return t.outlineTitleBuiltin;
  return fillText(t.outlineTitle, {
    name: workflow.templateName,
    version: workflow.version ?? '—',
  });
}
