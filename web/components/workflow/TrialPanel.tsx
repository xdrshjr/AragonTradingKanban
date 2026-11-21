'use client';

import { Play } from 'lucide-react';
import { useCallback, useEffect, useMemo, useState } from 'react';

import { Button } from '@/components/ui/Button';
import { Input } from '@/components/ui/Input';
import { NativeSelect } from '@/components/ui/Select';
import { notify } from '@/components/ui/Toast';
import { api } from '@/lib/api';
import { adminApi } from '@/lib/api.admin';
import { ADHERENCE_LABELS, TRIAL_ERROR_TEXT, TRIAL_STATUS_LABELS, trialCopy } from '@/lib/workflow/copy.trial';
import { formatDuration } from '@/lib/workflow/replayModel';
import { useWorkflowStore } from '@/lib/workflow/store';
import type { TrialSource, TrialSummary } from '@/lib/workflow/types';
import { useRunProgress } from '@/lib/workflow/useRunProgress';

import { TrialReportSheet } from './TrialReportSheet';

const t = trialCopy.panel;

function errorText(cause: unknown): string {
  const code = (cause as { code?: string }).code;
  if (code && TRIAL_ERROR_TEXT[code]) return TRIAL_ERROR_TEXT[code];
  return cause instanceof Error ? cause.message : String(cause);
}

function parseSource(value: string): TrialSource {
  if (value === 'draft' || value === 'builtin') return value;
  return { version: Number(value.slice(1)) };
}

function formatGrounded(value: number | null): string {
  return value === null ? '—' : value.toFixed(2);
}

function StatusCell({ trial }: { trial: TrialSummary }) {
  const failed = trial.status === 'failed' || trial.status === 'cancelled';
  return (
    <span className={failed ? 'text-[var(--danger)]' : undefined} title={trial.errorCode ? (TRIAL_ERROR_TEXT[trial.errorCode] ?? trial.errorCode) : undefined}>
      {TRIAL_STATUS_LABELS[trial.status]}
      {trial.errorCode ? ` · ${trial.errorCode}` : ''}
    </span>
  );
}

interface RowProps {
  trial: TrialSummary;
  progressText: string | null;
  onReplay: (trial: TrialSummary) => void;
  onReport: (trial: TrialSummary) => void;
  onRetry: (trial: TrialSummary) => void;
  onCancel: (trial: TrialSummary) => void;
}

function TrialRow({ trial, progressText, onReplay, onReport, onRetry, onCancel }: RowProps) {
  const c = t.columns;
  const running = trial.status === 'running';
  return (
    <tr className="border-t border-[var(--border-subtle)]" data-testid={`wf-trial-${trial.id}`} data-status={trial.status}>
      <td className="px-3 py-1 text-[var(--text-secondary)]">{t.sourceText(trial.sourceKind, trial.version, trial.draftRevision)}</td>
      <td className="px-3 py-1 font-mono">{trial.symbol}</td>
      <td className="px-3 py-1">
        <StatusCell trial={trial} />
        {running && progressText ? <span className="ml-1 text-[11px] text-[var(--text-tertiary)]">{progressText}</span> : null}
      </td>
      <td className="px-3 py-1">{trial.adherence ? ADHERENCE_LABELS[trial.adherence] : '—'}</td>
      <td className="px-3 py-1 tabular-nums">{formatGrounded(trial.groundedRatio)}</td>
      <td className="px-3 py-1 tabular-nums">{trial.tokensIn !== null ? (trial.tokensIn + (trial.tokensOut ?? 0)).toLocaleString() : '—'}</td>
      <td className="px-3 py-1 tabular-nums">{trial.costUsd !== null ? `${trial.costKnown ? '' : '≈'}$${trial.costUsd.toFixed(3)}` : '—'}</td>
      <td className="px-3 py-1 tabular-nums">{formatDuration(trial.durationMs)}</td>
      <td className="px-3 py-1">
        <div className="flex gap-1" role="group" aria-label={`${c.symbol} ${trial.symbol}`}>
          <Button size="sm" variant="ghost" onClick={() => onReplay(trial)}>
            {t.viewReplay}
          </Button>
          {trial.status === 'succeeded' ? (
            <Button size="sm" variant="ghost" onClick={() => onReport(trial)}>
              {t.viewReport}
            </Button>
          ) : null}
          {running ? (
            <Button size="sm" variant="ghost" onClick={() => onCancel(trial)}>
              {t.cancel}
            </Button>
          ) : null}
          {trial.status === 'failed' || trial.status === 'cancelled' ? (
            <Button size="sm" variant="ghost" onClick={() => onRetry(trial)}>
              {t.retry}
            </Button>
          ) : null}
        </div>
      </td>
    </tr>
  );
}

function TrialTable(props: Omit<RowProps, 'trial' | 'progressText'> & { items: TrialSummary[]; runningRunId: string | null; progressText: string | null }) {
  const c = t.columns;
  const { items, runningRunId, progressText, ...handlers } = props;
  return (
    <table className="w-full text-[12px]" aria-label={t.listTitle}>
      <thead className="sticky top-0 bg-[var(--bg-surface-2)] text-left text-[11px] text-[var(--text-tertiary)]">
        <tr>
          {[c.source, c.symbol, c.status, c.adherence, c.grounded, c.tokens, c.cost, c.duration, ''].map((label, index) => (
            <th key={`${label}-${index}`} scope="col" className="px-3 py-1 font-medium">
              {label || <span className="sr-only">操作</span>}
            </th>
          ))}
        </tr>
      </thead>
      <tbody>
        {items.map((trial) => (
          <TrialRow key={trial.id} trial={trial} progressText={trial.runId === runningRunId ? progressText : null} {...handlers} />
        ))}
      </tbody>
    </table>
  );
}

/** 试运行页（§10.3.2）：来源 / 标的 → 运行 → 进度（画布点亮）→ 列表（回放 / 报告 / 重试）。 */
export function TrialPanel() {
  const templateId = useWorkflowStore((state) => state.templateId);
  const versions = useWorkflowStore((state) => state.versions);
  const validation = useWorkflowStore((state) => state.validation);
  const narrow = useWorkflowStore((state) => state.narrow);
  const [source, setSource] = useState('draft');
  const [symbol, setSymbol] = useState('');
  const [estimate, setEstimate] = useState<number | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [trials, setTrials] = useState<TrialSummary[] | null>(null);
  const [listFailed, setListFailed] = useState(false);
  const [sheetFor, setSheetFor] = useState<string | null>(null);

  const reload = useCallback(async (): Promise<void> => {
    if (!templateId) return;
    try {
      setTrials((await adminApi.workflows.trials(templateId, 20)).items);
      setListFailed(false);
    } catch {
      setListFailed(true);
    }
  }, [templateId]);

  useEffect(() => {
    void reload();
  }, [reload]);

  const running = useMemo(() => trials?.find((trial) => trial.status === 'running') ?? null, [trials]);
  const progress = useRunProgress(running?.runId ?? null, running !== null);
  useEffect(() => {
    if (running && (progress.phase === 'done' || progress.phase === 'error' || progress.phase === 'cancelled')) void reload();
  }, [running, progress.phase, reload]);
  const progressText = progress.workflow ? t.progress(progress.workflow.doneCount, progress.workflow.total) : null;

  const draftBlocked = source === 'draft' && validation !== null && !validation.publishable;
  const canRun = !busy && !narrow && running === null && symbol.trim() !== '' && !draftBlocked;

  const start = async (override?: { source: TrialSource; symbol: string }): Promise<void> => {
    const target = override?.source ?? parseSource(source);
    const code = (override?.symbol ?? symbol).trim();
    if (!code) return;
    setBusy(true);
    setError(null);
    try {
      await useWorkflowStore.getState().flush();
      const baseRevision = target === 'draft' ? useWorkflowStore.getState().revision : undefined;
      const started = await adminApi.workflows.startTrial(templateId, { source: target, symbol: code, baseRevision });
      notify.info(t.started);
      await reload();
      useWorkflowStore.getState().enterReplay({ runId: started.runId, live: true });
    } catch (cause) {
      setError(errorText(cause));
    } finally {
      setBusy(false);
    }
  };

  const loadEstimate = async (): Promise<void> => {
    const code = symbol.trim();
    if (!code) return setEstimate(null);
    try {
      setEstimate((await api.estimateRun({ symbol: code })).estimatedUsd ?? null);
    } catch {
      setEstimate(null);
    }
  };

  const replay = (trial: TrialSummary): void =>
    useWorkflowStore.getState().enterReplay({ runId: trial.runId, live: trial.status === 'running' });
  const cancel = async (trial: TrialSummary): Promise<void> => {
    try {
      await api.cancelRun(trial.runId);
      await reload();
    } catch (cause) {
      setError(errorText(cause));
    }
  };
  const retry = (trial: TrialSummary): void => {
    const again: TrialSource = trial.sourceKind === 'version' && trial.version !== null ? { version: trial.version } : trial.sourceKind === 'builtin' ? 'builtin' : 'draft';
    void start({ source: again, symbol: trial.symbol });
  };

  return (
    <div className="flex flex-col gap-3 px-3 py-2.5" aria-label={t.ariaLabel} role="region" data-testid="wf-trial-panel">
      <p className="text-[12px] text-[var(--text-secondary)]">{t.intro}</p>
      <form
        className="flex flex-wrap items-end gap-2"
        onSubmit={(event) => {
          event.preventDefault();
          if (canRun) void start();
        }}
      >
        <label className="flex flex-col gap-0.5 text-[11.5px] font-medium text-[var(--text-secondary)]">
          {t.sourceLabel}
          <NativeSelect selectSize="sm" value={source} onChange={(event) => setSource(event.target.value)} data-testid="wf-trial-source">
            <option value="draft">{t.sourceDraft}</option>
            <option value="builtin">{t.sourceBuiltin}</option>
            {[...versions]
              .sort((a, b) => b.version - a.version)
              .map((version) => (
                <option key={version.id} value={`v${version.version}`}>
                  {t.sourceVersion(version.version)}
                </option>
              ))}
          </NativeSelect>
        </label>
        <label className="flex flex-col gap-0.5 text-[11.5px] font-medium text-[var(--text-secondary)]">
          {t.symbolLabel}
          <Input
            inputSize="sm"
            value={symbol}
            placeholder={t.symbolPlaceholder}
            onChange={(event) => setSymbol(event.target.value)}
            onBlur={() => void loadEstimate()}
            aria-describedby="wf-trial-symbol-hint"
            data-testid="wf-trial-symbol"
          />
        </label>
        <Button type="submit" size="sm" variant="primary" loading={busy} disabled={!canRun} leadingIcon={<Play className="size-3.5" />} data-testid="wf-trial-run">
          {running ? t.running : t.run}
        </Button>
      </form>
      <p id="wf-trial-symbol-hint" className="text-[11px] text-[var(--text-tertiary)]">
        {t.symbolHint} {t.costNote}
        {estimate !== null ? ` ${t.estimate(estimate)}` : ''}
      </p>
      {draftBlocked ? <p role="status" className="text-[12px] text-[var(--warn)]">{t.draftBlocked}</p> : null}
      {narrow ? <p role="status" className="text-[12px] text-[var(--text-tertiary)]">{t.disabledReadOnly}</p> : null}
      {error ? <p role="alert" data-testid="wf-trial-error" className="text-[12px] text-[var(--danger)]">{error}</p> : null}

      <h3 className="text-[12px] font-medium text-[var(--text-secondary)]">{t.listTitle}</h3>
      {listFailed ? <p role="alert" className="text-[12px] text-[var(--danger)]">{t.listFailed}</p> : null}
      {trials && trials.length === 0 ? <p className="text-[12px] text-[var(--text-tertiary)]">{t.listEmpty}</p> : null}
      {trials && trials.length > 0 ? (
        <TrialTable
          items={trials}
          runningRunId={running?.runId ?? null}
          progressText={progressText}
          onReplay={replay}
          onReport={(trial) => setSheetFor(trial.id)}
          onRetry={retry}
          onCancel={(trial) => void cancel(trial)}
        />
      ) : null}
      {sheetFor ? <TrialReportSheet trialId={sheetFor} onClose={() => setSheetFor(null)} /> : null}
    </div>
  );
}
