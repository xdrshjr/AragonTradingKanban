'use client';

import dynamic from 'next/dynamic';
import { useEffect, useMemo, useRef, useState } from 'react';

import { Button } from '@/components/ui/Button';
import { adminApi } from '@/lib/api.admin';
import { ADHERENCE_LABELS, TRACE_STATE_LABELS, trialCopy } from '@/lib/workflow/copy.trial';
import {
  decorationsFromLive,
  decorationsFromTrace,
  EMPTY_DECORATIONS,
  formatDuration,
  type ReplayDecorations,
} from '@/lib/workflow/replayModel';
import { useWorkflowStore } from '@/lib/workflow/store';
import type { RunTraceResponse, TraceState, TrialSummary } from '@/lib/workflow/types';
import { useRunProgress } from '@/lib/workflow/useRunProgress';

import { TrialReportSheet } from './TrialReportSheet';

const VersionCanvas = dynamic(() => import('./VersionCanvas'), { ssr: false });

type Loaded =
  | { state: 'loading' }
  | { state: 'failed' }
  | { state: 'ready'; data: RunTraceResponse; trial: TrialSummary | null };

const LEGEND_ORDER: TraceState[] = ['done', 'skip', 'start', 'unseen'];

function useReplayData(runId: string, templateId: string, reloadKey: number): Loaded {
  const [loaded, setLoaded] = useState<Loaded>({ state: 'loading' });
  useEffect(() => {
    let alive = true;
    (async () => {
      try {
        const data = await adminApi.workflows.runTrace(runId);
        let trial: TrialSummary | null = null;
        if (data.run.kind === 'trial') {
          // `RunBrief` 不带 trialId：用 runId 在最近的试运行里对一下。
          const list = await adminApi.workflows
            .trials(templateId, 50)
            .catch(() => ({ items: [] as TrialSummary[] }));
          trial = list.items.find((item) => item.runId === runId) ?? null;
        }
        if (alive) setLoaded({ state: 'ready', data, trial });
      } catch {
        if (alive) setLoaded({ state: 'failed' });
      }
    })();
    return () => {
      alive = false;
    };
  }, [runId, templateId, reloadKey]);
  return loaded;
}

/** Esc 退出回放；若有对话框 / 抽屉在上面（Radix 自己处理 Esc），不抢。 */
function useEscapeToExit(exit: () => void): void {
  useEffect(() => {
    const onKey = (event: KeyboardEvent): void => {
      if (event.key !== 'Escape' || event.defaultPrevented) return;
      if (document.querySelector('[role="dialog"]')) return;
      exit();
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [exit]);
}

function bannerParts(data: RunTraceResponse, trial: TrialSummary | null): string[] {
  const { run } = data;
  const kind = run.kind === 'trial' ? trialCopy.history.kindTrial : trialCopy.history.kindProduction;
  const parts = [trial ? `${kind} ${trial.id}` : kind, run.symbol, run.label];
  if (run.adherence) parts.push(`遵循度 ${ADHERENCE_LABELS[run.adherence]}`);
  if (run.groundedRatio !== null) parts.push(`接地 ${run.groundedRatio.toFixed(2)}`);
  parts.push(`耗时 ${formatDuration(run.durationMs)}`);
  return parts;
}

function Legend() {
  const r = trialCopy.replay;
  return (
    <aside
      aria-label={r.legendTitle}
      data-testid="wf-replay-legend"
      className="absolute bottom-2 right-2 z-10 w-[220px] rounded-[var(--radius-sm)] border border-[var(--border-subtle)] bg-[var(--bg-surface-1)]/95 px-2.5 py-1.5 text-[11px]"
    >
      <ul className="flex flex-col gap-0.5">
        {LEGEND_ORDER.map((state) => (
          <li key={state} className="flex items-center gap-1.5">
            <span aria-hidden="true" className="w-3 text-center">
              {TRACE_STATE_LABELS[state].icon}
            </span>
            <span>{TRACE_STATE_LABELS[state].text}</span>
          </li>
        ))}
      </ul>
      <p className="mt-1 text-[10.5px] leading-snug text-[var(--text-tertiary)]">{r.legendNote}</p>
    </aside>
  );
}

function useReplayDecorations(loaded: Loaded, live: boolean, items: Parameters<typeof decorationsFromLive>[1]): ReplayDecorations {
  return useMemo(() => {
    if (loaded.state !== 'ready') return EMPTY_DECORATIONS;
    if (live) return decorationsFromLive(loaded.data.doc, items);
    return decorationsFromTrace(loaded.data.doc, loaded.data.trace);
  }, [loaded, live, items]);
}

const NO_ITEMS: Parameters<typeof decorationsFromLive>[1] = [];

/**
 * 回放叠加层（§10.3.3.3）：盖在编辑画布上的只读视图，渲染**冻结**文档 + 轨迹。
 * 编辑画布始终挂载（只是 `inert`），所以退出回放自然还原视口与选中；试运行进行中订阅
 * `run.workflow` 事件实时点亮节点，结束后切到静态轨迹。
 */
export function ReplayOverlay() {
  const replay = useWorkflowStore((state) => state.replay);
  const templateId = useWorkflowStore((state) => state.templateId);
  const exitReplay = useWorkflowStore((state) => state.exitReplay);
  const endReplayLive = useWorkflowStore((state) => state.endReplayLive);
  const [reloadKey, setReloadKey] = useState(0);
  const [sheetFor, setSheetFor] = useState<string | null>(null);
  const exitRef = useRef<HTMLButtonElement>(null);
  const runId = replay?.runId ?? '';
  const live = replay?.live ?? false;
  const loaded = useReplayData(runId, templateId, reloadKey);
  const progress = useRunProgress(runId || null, live);
  const decorations = useReplayDecorations(loaded, live, progress.workflow?.items ?? NO_ITEMS);
  const r = trialCopy.replay;

  useEscapeToExit(exitReplay);
  useEffect(() => exitRef.current?.focus(), [runId]);
  // 试运行结束：从实时切到静态轨迹（重新取一次最终轨迹与指标）。
  useEffect(() => {
    if (!live) return;
    if (progress.phase === 'done' || progress.phase === 'error' || progress.phase === 'cancelled') {
      endReplayLive();
      setReloadKey((key) => key + 1);
    }
  }, [live, progress.phase, endReplayLive]);

  if (!replay) return null;
  const ready = loaded.state === 'ready' ? loaded : null;
  const doc = ready?.data.doc ?? null;
  const trialId = ready?.trial?.id ?? null;
  const banner = ready ? r.banner(bannerParts(ready.data, ready.trial)) : r.loading;
  return (
    <div
      role="region"
      aria-label={r.ariaLabel}
      data-testid="wf-replay"
      className="absolute inset-0 z-30 flex flex-col bg-[var(--bg-surface-1)]"
    >
      <header className="flex shrink-0 flex-wrap items-center gap-2 border-b border-[var(--border-subtle)] bg-[var(--bg-surface-2)] px-3 py-1.5 text-[12px]">
        <p data-testid="wf-replay-banner" className="min-w-0 flex-1 truncate font-medium" title={banner}>
          {banner}
        </p>
        {live ? (
          <span role="status" className="text-[11px] text-[var(--accent)]">
            {r.live}
          </span>
        ) : null}
        {trialId && ready?.data.run.status === 'succeeded' ? (
          <Button size="sm" variant="ghost" onClick={() => setSheetFor(trialId)} data-testid="wf-replay-report">
            {r.viewReport}
          </Button>
        ) : null}
        <Button ref={exitRef} size="sm" onClick={exitReplay} title={r.exitHint} data-testid="wf-replay-exit">
          {r.exit}
        </Button>
      </header>
      {decorations.unknownCount > 0 ? (
        <p
          role="status"
          data-testid="wf-replay-unknown"
          className="border-b border-[var(--warn)]/40 bg-[var(--warn-weak)] px-3 py-0.5 text-[11.5px] text-[var(--warn)]"
        >
          {r.unknownNodes(decorations.unknownCount)}
        </p>
      ) : null}
      {ready?.data.trace?.notesDropped ? (
        <p className="px-3 py-0.5 text-[11px] text-[var(--text-tertiary)]">{r.notesDropped}</p>
      ) : null}
      <div className="relative min-h-0 flex-1">
        {loaded.state === 'failed' ? (
          <p role="alert" className="p-4 text-[12px] text-[var(--danger)]">
            {r.failed}
          </p>
        ) : null}
        {doc ? <VersionCanvas doc={doc} replay={decorations.byNodeId} /> : null}
        {ready && !live && !ready.data.trace ? (
          <p role="status" className="absolute left-3 top-3 z-10 text-[12px] text-[var(--text-tertiary)]">
            {r.noTrace}
          </p>
        ) : null}
        {doc ? <Legend /> : null}
      </div>
      {sheetFor ? <TrialReportSheet trialId={sheetFor} onClose={() => setSheetFor(null)} /> : null}
    </div>
  );
}
