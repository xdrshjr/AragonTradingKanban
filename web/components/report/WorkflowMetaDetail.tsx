'use client';

import { useQuery } from '@tanstack/react-query';
import { Settings2 } from 'lucide-react';
import Link from 'next/link';

import { api } from '@/lib/api';
import { metaCopy } from '@/lib/workflow/copy.entry';
import { effectiveKeys, type OutlinedStep, type WorkflowOutline } from '@/lib/workflow/effective';
import type { QualityWorkflow } from '@/lib/types';

import { StatusDot } from '../ui/StatusDot';

const t = metaCopy;

/** 报告头部 chip 的展开区（迭代 3 · §11.3.3.3）。按需加载：收起时用户看不到它。 */
export const OUTCOME_LABEL: Record<OutlinedStep['outcome'], string> = {
  done: t.done,
  skipped: t.skipped,
  unseen: t.unseen,
};

const OUTCOME_STATUS = { done: 'active', skipped: 'pending', unseen: 'disabled' } as const;

export interface WorkflowMetaDetailProps {
  workflow: QualityWorkflow;
  reportId?: string;
  isAdmin: boolean;
}

function WorkflowMetaDetailImpl({ workflow, reportId, isAdmin }: WorkflowMetaDetailProps) {
  const query = useQuery({
    queryKey: effectiveKeys.outline(reportId ?? ''),
    queryFn: () => api.workflowOutline(reportId ?? ''),
    enabled: Boolean(reportId),
    staleTime: 60_000,
    retry: false,
  });
  const outline: WorkflowOutline | undefined = query.data;
  const templateId = workflow.templateId ?? null;

  return (
    <div className="mt-1 space-y-1 pl-3">
      {outline && !outline.traceAvailable ? (
        <p className="text-[10.5px] text-[var(--text-tertiary)]">{t.countsOnly}</p>
      ) : null}

      {outline?.traceAvailable && outline.steps.length > 0 ? (
        <div data-testid="wf-meta-steps">
          <p className="mb-0.5 text-[10.5px] font-medium text-[var(--text-secondary)]">{t.stepsHeading}</p>
          <ul className="space-y-0.5">
            {outline.steps.map((step) => (
              <li key={step.key} className="flex items-baseline gap-1.5">
                <StatusDot status={OUTCOME_STATUS[step.outcome]} label={OUTCOME_LABEL[step.outcome]} dotOnly />
                <span className="min-w-0 flex-1 text-[10.5px] text-[var(--text-tertiary)]">{step.title}</span>
                <span className="shrink-0 text-[10px] text-[var(--text-tertiary)]">{OUTCOME_LABEL[step.outcome]}</span>
              </li>
            ))}
          </ul>
        </div>
      ) : null}

      {outline?.traceAvailable && outline.gates.length > 0 ? (
        <div>
          <p className="mb-0.5 text-[10.5px] font-medium text-[var(--text-secondary)]">{t.gatesHeading}</p>
          <ul className="space-y-0.5">
            {outline.gates.map((gate) => (
              <li key={gate.key} className="flex items-baseline gap-1.5">
                <StatusDot status={OUTCOME_STATUS[gate.outcome]} label={OUTCOME_LABEL[gate.outcome]} dotOnly />
                <span className="min-w-0 flex-1 text-[10.5px] text-[var(--text-tertiary)]">{gate.title}</span>
              </li>
            ))}
          </ul>
        </div>
      ) : null}

      {query.isError ? <p className="text-[10.5px] text-[var(--text-tertiary)]">{t.outlineFailed}</p> : null}

      {isAdmin && templateId ? (
        <Link
          href={`/admin/workflows/${encodeURIComponent(templateId)}`}
          data-testid="wf-meta-manage"
          className="inline-flex items-center gap-1 text-[10.5px] text-[var(--accent)] hover:underline"
        >
          <Settings2 className="size-3" aria-hidden="true" />
          {t.manage}
        </Link>
      ) : null}
    </div>
  );
}

export default WorkflowMetaDetailImpl;
