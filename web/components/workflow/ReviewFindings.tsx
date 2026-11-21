'use client';

import { AlertTriangle, Check, CircleAlert, Eye, RotateCcw, Undo2, X } from 'lucide-react';

import { cn } from '@/lib/cn';
import type { AssistUiMessage, ReviewFinding } from '@/lib/workflow/assistState';
import { assistCopy } from '@/lib/workflow/copy.assist';
import { useWorkflowStore } from '@/lib/workflow/store';
import type { FindingSeverity, FindingState } from '@/lib/workflow/types';

import { Button } from '../ui/Button';

const copy = assistCopy.finding;
const SEVERITY_TONE: Record<FindingSeverity, string> = {
  high: 'text-[var(--danger)]',
  medium: 'text-[var(--warn)]',
  low: 'text-[var(--text-tertiary)]',
};
const STATE_ICON: Record<FindingState, typeof Check> = {
  pending: CircleAlert,
  applied: Check,
  dismissed: X,
  stale: AlertTriangle,
};

export interface ReviewFindingsProps {
  message: AssistUiMessage;
  disabled?: boolean;
  onPreview: (finding: ReviewFinding) => void;
  onApply: (message: AssistUiMessage, finding: ReviewFinding) => void;
  onDismiss: (message: AssistUiMessage, finding: ReviewFinding) => void;
  onUndo: (message: AssistUiMessage, finding: ReviewFinding) => void;
  /** stale 之后的【重新评审】。 */
  onReviewAgain: () => void;
}

interface CardProps extends ReviewFindingsProps {
  finding: ReviewFinding;
}

/** 状态徽标：图标 + 文字（不只靠颜色）。 */
function StateBadge({ state }: { state: FindingState }) {
  const Icon = STATE_ICON[state];
  return (
    <span data-testid="finding-state" data-state={state} className="inline-flex items-center gap-0.5 text-[10.5px] text-[var(--text-secondary)]">
      <Icon aria-hidden="true" className="size-3" />
      {copy.state[state]}
    </span>
  );
}

function ProposalNote({ finding }: { finding: ReviewFinding }) {
  const proposal = finding.proposal;
  if (!proposal) return <p className="text-[11px] text-[var(--text-tertiary)]">{copy.noProposal}</p>;
  return (
    <p className="text-[11px] text-[var(--text-tertiary)]">
      {copy.ops(proposal.ops.length)}
      {proposal.applicable ? null : (
        <span data-testid="finding-not-applicable" className="ml-1.5 text-[var(--warn)]">
          {copy.notApplicable}
          {proposal.reason ? `（${proposal.reason}）` : ''}
        </span>
      )}
    </p>
  );
}

function PendingActions({ message, finding, disabled, onPreview, onApply, onDismiss }: CardProps) {
  const previewOps = useWorkflowStore((state) => state.previewOps);
  const previewing = finding.proposal !== undefined && previewOps === finding.proposal.ops;
  const applicable = finding.proposal?.applicable === true;
  return (
    <div className="mt-1 flex flex-wrap items-center gap-1.5">
      {finding.proposal ? (
        <Button
          size="sm"
          variant="ghost"
          aria-pressed={previewing}
          data-testid="finding-preview"
          onClick={() => onPreview(finding)}
          leadingIcon={<Eye className="size-3" />}
        >
          {previewing ? copy.previewing : copy.preview}
        </Button>
      ) : null}
      <Button
        size="sm"
        variant="secondary"
        disabled={disabled || !applicable}
        data-testid="finding-apply"
        onClick={() => onApply(message, finding)}
      >
        {copy.apply}
      </Button>
      <Button size="sm" variant="ghost" disabled={disabled} data-testid="finding-dismiss" onClick={() => onDismiss(message, finding)}>
        {copy.dismiss}
      </Button>
    </div>
  );
}

function AppliedActions({ message, finding, disabled, onUndo }: CardProps) {
  if (finding.undone) return <p className="mt-1 text-[10.5px] text-[var(--text-tertiary)]">{copy.undone}</p>;
  if (!finding.undoHandle) return null;
  return (
    <div className="mt-1">
      <Button
        size="sm"
        variant="ghost"
        disabled={disabled}
        data-testid="finding-undo"
        onClick={() => onUndo(message, finding)}
        leadingIcon={<Undo2 className="size-3" />}
      >
        {copy.undo}
      </Button>
    </div>
  );
}

function FindingCard(props: CardProps) {
  const { finding, disabled, onReviewAgain } = props;
  const severityLabel = copy.severity[finding.severity];
  return (
    <li
      data-testid={`finding-${finding.id}`}
      data-state={finding.state}
      className={cn(
        'rounded-[var(--radius-sm)] border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] px-2 py-1.5',
        (finding.state === 'dismissed' || finding.state === 'stale') && 'opacity-80',
      )}
    >
      <div className="flex items-center gap-1.5">
        <span
          data-testid="finding-severity"
          title={copy.severityLabel(severityLabel)}
          className={cn('inline-flex shrink-0 items-center gap-0.5 text-[10.5px] font-medium', SEVERITY_TONE[finding.severity])}
        >
          <AlertTriangle aria-hidden="true" className="size-3" />
          {severityLabel}
        </span>
        <span className="min-w-0 flex-1 text-[12px] font-medium text-[var(--text-primary)]">{finding.title}</span>
        <StateBadge state={finding.state} />
      </div>
      <p className="mt-0.5 whitespace-pre-wrap break-words text-[11.5px] leading-[1.5] text-[var(--text-secondary)]">{finding.rationale}</p>
      {finding.evidenceRefs && finding.evidenceRefs.length > 0 ? (
        <p className="mono mt-0.5 text-[10.5px] text-[var(--text-tertiary)]">
          {copy.evidence}：{finding.evidenceRefs.join('、')}
        </p>
      ) : null}
      <ProposalNote finding={finding} />
      {finding.state === 'pending' ? <PendingActions {...props} /> : null}
      {finding.state === 'applied' ? <AppliedActions {...props} /> : null}
      {finding.state === 'stale' ? (
        <div role="alert" data-testid="finding-stale" className="mt-1 flex items-center gap-2 text-[11px] text-[var(--warn)]">
          <span className="flex-1">{copy.stale}</span>
          <Button size="sm" variant="ghost" disabled={disabled} onClick={onReviewAgain} leadingIcon={<RotateCcw className="size-3" />}>
            {copy.reviewAgain}
          </Button>
        </div>
      ) : null}
    </li>
  );
}

/** 评审模式的建议卡片列表：逐条预览 / 应用 / 忽略；采纳是人的动作，助手从不自动改草稿。 */
export function ReviewFindings(props: ReviewFindingsProps) {
  const review = props.message.review;
  if (!review) return null;
  if (review.findings.length === 0) return <p className="mt-1 text-[11.5px] text-[var(--text-tertiary)]">{copy.none}</p>;
  return (
    <div className="mt-1.5" data-testid="assist-review">
      <p className="mb-1 text-[10.5px] text-[var(--text-tertiary)]">{copy.summary(review.findings.length)}</p>
      <ul aria-label={copy.listLabel} className="flex flex-col gap-1.5">
        {review.findings.map((finding) => (
          <FindingCard key={finding.id} {...props} finding={finding} />
        ))}
      </ul>
    </div>
  );
}
