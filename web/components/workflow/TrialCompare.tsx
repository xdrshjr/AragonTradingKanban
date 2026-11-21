'use client';

import { useEffect, useState } from 'react';

import { Button } from '@/components/ui/Button';
import { adminApi } from '@/lib/api.admin';
import { ADHERENCE_LABELS, trialCopy } from '@/lib/workflow/copy.trial';
import { formatDuration } from '@/lib/workflow/replayModel';
import type { TrialDetail, TrialSummary } from '@/lib/workflow/types';

const c = trialCopy.compare;

/** 章节字数：把每个章节所有块里的文本粗略加总（仅用于并排对比的"体量"参考）。 */
function countChars(detail: TrialDetail | null): number | null {
  const doc = detail?.resultDoc;
  if (!doc) return null;
  return doc.sections.reduce((total, section) => total + JSON.stringify(section.blocks).length, 0);
}

function column(trial: TrialSummary, detail: TrialDetail | null): string[] {
  return [
    trialCopy.panel.sourceText(trial.sourceKind, trial.version, trial.draftRevision),
    trial.symbol,
    trial.tokensIn !== null ? (trial.tokensIn + (trial.tokensOut ?? 0)).toLocaleString() : '—',
    trial.costUsd !== null ? `$${trial.costUsd.toFixed(3)}` : '—',
    formatDuration(trial.durationMs),
    trial.groundedRatio !== null ? trial.groundedRatio.toFixed(2) : '—',
    trial.adherence ? ADHERENCE_LABELS[trial.adherence] : '—',
    countChars(detail)?.toLocaleString() ?? '—',
  ];
}

export interface TrialCompareProps {
  left: TrialSummary;
  right: TrialSummary;
  onClose: () => void;
}

/** 两次试运行并排（§10.3.5）：不做自动对跑；标的不同时给出"不可直接比较"警示。 */
export function TrialCompare({ left, right, onClose }: TrialCompareProps) {
  const [details, setDetails] = useState<[TrialDetail | null, TrialDetail | null] | 'loading' | 'failed'>('loading');

  useEffect(() => {
    let alive = true;
    Promise.all([adminApi.workflows.trial(left.id), adminApi.workflows.trial(right.id)])
      .then((pair) => alive && setDetails([pair[0], pair[1]]))
      .catch(() => alive && setDetails('failed'));
    return () => {
      alive = false;
    };
  }, [left.id, right.id]);

  const pair = Array.isArray(details) ? details : [null, null];
  const labels = [c.rows.source, c.rows.symbol, c.rows.tokens, c.rows.cost, c.rows.duration, c.rows.grounded, c.rows.adherence, c.rows.chars];
  const a = column(left, pair[0] ?? null);
  const b = column(right, pair[1] ?? null);
  return (
    <section aria-label={c.title} data-testid="wf-compare" className="border-t border-[var(--border-strong)] bg-[var(--bg-surface-2)] px-3 py-2">
      <header className="flex items-center gap-2">
        <h3 className="text-[12.5px] font-semibold">{c.title}</h3>
        {left.symbol !== right.symbol ? (
          <p role="alert" data-testid="wf-compare-warning" className="text-[11.5px] text-[var(--warn)]">
            ⚠ {c.differentSymbol}
          </p>
        ) : null}
        <Button size="sm" variant="ghost" className="ml-auto" onClick={onClose}>
          {c.close}
        </Button>
      </header>
      {details === 'loading' ? <p role="status" className="text-[11.5px] text-[var(--text-tertiary)]">{c.loading}</p> : null}
      {details === 'failed' ? <p role="alert" className="text-[11.5px] text-[var(--danger)]">{c.failed}</p> : null}
      <table className="mt-1 w-full text-[12px]">
        <tbody>
          {labels.map((label, index) => (
            <tr key={label} className="border-t border-[var(--border-subtle)]">
              <th scope="row" className="w-24 px-2 py-0.5 text-left font-medium text-[var(--text-tertiary)]">
                {label}
              </th>
              <td className="px-2 py-0.5 tabular-nums">{a[index]}</td>
              <td className="px-2 py-0.5 tabular-nums">{b[index]}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </section>
  );
}
