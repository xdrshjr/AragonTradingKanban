'use client';

import { useCallback, useEffect, useMemo, useState } from 'react';

import { Button } from '@/components/ui/Button';
import { adminApi } from '@/lib/api.admin';
import { ADHERENCE_LABELS, trialCopy } from '@/lib/workflow/copy.trial';
import { formatDuration } from '@/lib/workflow/replayModel';
import { useWorkflowStore } from '@/lib/workflow/store';
import type { RunBrief, RunKindFilter, TrialSummary } from '@/lib/workflow/types';

import { TrialCompare } from './TrialCompare';

const h = trialCopy.history;
const FILTERS: { id: RunKindFilter; label: string }[] = [
  { id: 'all', label: h.filterAll },
  { id: 'trial', label: h.filterTrial },
  { id: 'production', label: h.filterProduction },
];
const MAX_COMPARE = 2;

function formatTime(iso: string): string {
  const date = new Date(iso);
  return Number.isNaN(date.getTime()) ? iso : date.toLocaleString('zh-CN', { hour12: false });
}

interface RowProps {
  run: RunBrief;
  checked: boolean;
  selectable: boolean;
  onToggle: (run: RunBrief) => void;
  onOpen: (run: RunBrief) => void;
}

function RunRow({ run, checked, selectable, onToggle, onOpen }: RowProps) {
  const trial = run.kind === 'trial';
  return (
    <tr
      className="border-t border-[var(--border-subtle)] hover:bg-[var(--bg-hover)]"
      data-testid={`wf-run-${run.runId}`}
      data-kind={run.kind}
      onClick={() => onOpen(run)}
    >
      <td className="w-7 px-2 py-1" onClick={(event) => event.stopPropagation()}>
        {trial ? (
          <input
            type="checkbox"
            className="size-3.5 accent-[var(--accent)]"
            checked={checked}
            disabled={!selectable}
            aria-label={trialCopy.panel.pickForCompare(run.symbol)}
            onChange={() => onToggle(run)}
          />
        ) : null}
      </td>
      <td className="px-2 py-1">
        <span className={trial ? 'rounded-sm bg-[var(--accent-weak)] px-1 text-[10.5px] text-[var(--accent)]' : 'rounded-sm bg-[var(--bg-surface-3)] px-1 text-[10.5px] text-[var(--text-secondary)]'}>
          {trial ? h.kindTrial : h.kindProduction}
        </span>
      </td>
      <td className="px-2 py-1 font-mono">
        <button
          type="button"
          className="rounded-sm outline-none focus-visible:ring-1 focus-visible:ring-[var(--accent-ring)]"
          aria-label={h.open(run.symbol)}
          onClick={(event) => {
            event.stopPropagation();
            onOpen(run);
          }}
        >
          {run.symbol}
        </button>
      </td>
      <td className="max-w-[200px] truncate px-2 py-1 text-[var(--text-secondary)]" title={run.label}>
        {run.label}
      </td>
      <td className="px-2 py-1">{run.status}</td>
      <td className="px-2 py-1">{run.adherence ? ADHERENCE_LABELS[run.adherence] : '—'}</td>
      <td className="px-2 py-1 tabular-nums">{formatDuration(run.durationMs)}</td>
      <td className="px-2 py-1 tabular-nums">{run.tokens !== null ? run.tokens.toLocaleString() : '—'}</td>
      <td className="px-2 py-1 tabular-nums">{run.costUsd !== null ? `$${run.costUsd.toFixed(3)}` : '—'}</td>
      <td className="px-2 py-1 tabular-nums">{run.groundedRatio !== null ? run.groundedRatio.toFixed(2) : h.noGrounded}</td>
      <td className="px-2 py-1 text-[11px] text-[var(--text-tertiary)]">{formatTime(run.startedAt)}</td>
    </tr>
  );
}

/** 运行记录页（§10.3.3.4）：该模板的试运行 + 生产 run，点一行进入回放；勾两条试运行并排对比。 */
export function RunHistoryPanel() {
  const templateId = useWorkflowStore((state) => state.templateId);
  const [kind, setKind] = useState<RunKindFilter>('all');
  const [runs, setRuns] = useState<RunBrief[] | null>(null);
  const [trials, setTrials] = useState<TrialSummary[]>([]);
  const [failed, setFailed] = useState(false);
  const [picked, setPicked] = useState<string[]>([]);
  const [comparing, setComparing] = useState(false);

  const load = useCallback(async (): Promise<void> => {
    if (!templateId) return;
    try {
      const [list, trialList] = await Promise.all([
        adminApi.workflows.runs(templateId, { kind, limit: 30 }),
        adminApi.workflows.trials(templateId, 50).catch(() => ({ items: [] as TrialSummary[] })),
      ]);
      setRuns(list.items);
      setTrials(trialList.items);
      setFailed(false);
    } catch {
      setFailed(true);
    }
  }, [templateId, kind]);

  useEffect(() => {
    void load();
  }, [load]);

  const toggle = (run: RunBrief): void =>
    setPicked((current) => {
      if (current.includes(run.runId)) return current.filter((id) => id !== run.runId);
      return current.length >= MAX_COMPARE ? current : [...current, run.runId];
    });
  const open = (run: RunBrief): void =>
    useWorkflowStore.getState().enterReplay({ runId: run.runId, live: run.status === 'running' || run.status === 'queued' });

  const pair = useMemo(
    () => picked.map((runId) => trials.find((trial) => trial.runId === runId)).filter((trial): trial is TrialSummary => trial !== undefined),
    [picked, trials],
  );

  if (failed) return <p role="alert" className="px-3 py-3 text-[12px] text-[var(--danger)]">{h.failed}</p>;
  return (
    <div className="flex flex-col" role="region" aria-label={h.ariaLabel} data-testid="wf-history-panel">
      <div className="flex items-center gap-2 border-b border-[var(--border-subtle)] px-3 py-1.5">
        <div role="group" aria-label={h.heading} className="flex gap-1">
          {FILTERS.map((filter) => (
            <Button key={filter.id} size="sm" variant={kind === filter.id ? 'primary' : 'ghost'} aria-pressed={kind === filter.id} onClick={() => setKind(filter.id)}>
              {filter.label}
            </Button>
          ))}
        </div>
        <span className="text-[11px] text-[var(--text-tertiary)]">{h.selectTwo}</span>
        {pair.length === MAX_COMPARE ? (
          <Button size="sm" variant="primary" onClick={() => setComparing(true)} data-testid="wf-history-compare">
            {h.compare}
          </Button>
        ) : null}
      </div>
      {runs === null ? (
        <p role="status" className="px-3 py-3 text-[12px] text-[var(--text-tertiary)]">{trialCopy.compare.loading}</p>
      ) : runs.length === 0 ? (
        <p className="px-3 py-3 text-[12px] text-[var(--text-tertiary)]">{h.empty}</p>
      ) : (
        <table className="w-full text-[12px]" aria-label={h.heading}>
          <thead className="sticky top-0 bg-[var(--bg-surface-2)] text-left text-[11px] text-[var(--text-tertiary)]">
            <tr>
              <th scope="col" className="w-7 px-2 py-1"><span className="sr-only">对比</span></th>
              {[h.columns.kind, h.columns.symbol, h.columns.label, h.columns.status, h.columns.adherence, h.columns.duration, h.columns.tokens, h.columns.cost, h.columns.grounded, '时间'].map((label) => (
                <th key={label} scope="col" className="px-2 py-1 font-medium">
                  {label}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {runs.map((run) => (
              <RunRow
                key={run.runId}
                run={run}
                checked={picked.includes(run.runId)}
                selectable={run.status === 'succeeded' && (picked.includes(run.runId) || picked.length < MAX_COMPARE)}
                onToggle={toggle}
                onOpen={open}
              />
            ))}
          </tbody>
        </table>
      )}
      {comparing && pair[0] && pair[1] ? (
        <TrialCompare left={pair[0]} right={pair[1]} onClose={() => setComparing(false)} />
      ) : null}
    </div>
  );
}
