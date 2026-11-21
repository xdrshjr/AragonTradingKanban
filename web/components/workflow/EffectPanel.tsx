'use client';

import { Flame } from 'lucide-react';
import { useCallback, useEffect, useMemo, useState } from 'react';

import { adminApi } from '@/lib/api.admin';
import { cn } from '@/lib/cn';
import { canvasCopy } from '@/lib/workflow/copy.canvas';
import { canShowHeat, EFFECT_WINDOWS, heatByNode, isLowSample } from '@/lib/workflow/effectModel';
import { useWorkflowStore } from '@/lib/workflow/store';
import type { UsageResponse, UsageRow } from '@/lib/workflow/types';

import { CompareBar } from './EffectCompare';

const copy = canvasCopy.effect;
const DEFAULT_WINDOW = 30;

function fixed(value: number | null, digits: number, suffix = ''): string {
  return value === null ? copy.unknown : `${value.toFixed(digits)}${suffix}`;
}

function percent(numerator: number, denominator: number): string {
  return denominator > 0 ? `${Math.round((numerator / denominator) * 100)}%` : copy.unknown;
}

function Adherence({ row }: { row: UsageRow }) {
  const { full, partial, none } = row.adherence;
  return (
    <span className="text-[var(--text-secondary)]">
      {copy.full} {full} · {copy.partial} {partial} · {copy.none} {none}
    </span>
  );
}

interface RowProps {
  row: UsageRow;
  checked: boolean;
  heatOn: boolean;
  onCheck: (version: number) => void;
  onHeat: (row: UsageRow) => void;
}

/** 低样本版本的数值灰显（不着色、不参与"更好 / 更差"判断）。 */
function MetricCell({ row, children }: { row: UsageRow; children: React.ReactNode }) {
  return <td className={cn('px-3 py-1 tabular-nums', isLowSample(row) && 'text-[var(--text-tertiary)]')}>{children}</td>;
}

function HeatButton({ row, on, onHeat }: { row: UsageRow; on: boolean; onHeat: (row: UsageRow) => void }) {
  const enabled = canShowHeat(row);
  return (
    <td className="px-3 py-1">
      <button
        type="button"
        disabled={!enabled}
        aria-pressed={on}
        title={enabled ? copy.heat.toggle : copy.heat.insufficient}
        data-testid={`wf-effect-heat-${row.version}`}
        onClick={() => onHeat(row)}
        className={cn(
          'inline-flex items-center gap-1 rounded-[var(--radius-sm)] border px-1.5 py-0.5 text-[11px]',
          'disabled:cursor-not-allowed disabled:opacity-60',
          on ? 'border-[var(--accent)] bg-[var(--accent-weak)] text-[var(--accent)]' : 'border-[var(--border-strong)]',
        )}
      >
        <Flame aria-hidden="true" className="size-3" />
        {on ? copy.heat.toggleOn : copy.heat.toggle}
      </button>
      {enabled ? null : (
        <span data-testid={`wf-effect-heat-hint-${row.version}`} className="ml-1 text-[10.5px] text-[var(--text-tertiary)]">
          {copy.heat.insufficientShort}
        </span>
      )}
    </td>
  );
}

function VersionRow({ row, checked, heatOn, onCheck, onHeat }: RowProps) {
  const low = isLowSample(row);
  return (
    <tr data-testid={`wf-effect-row-${row.version}`} data-sample={low ? 'low' : 'ok'} className="border-t border-[var(--border-subtle)]">
      <td className="px-2 py-1">
        <input type="checkbox" checked={checked} aria-label={copy.pickLabel(row.version)} onChange={() => onCheck(row.version)} />
      </td>
      <th scope="row" className="px-2 py-1 text-left font-mono font-medium">
        v{row.version}
        {low ? (
          <span data-testid={`wf-effect-low-${row.version}`} className="ml-1.5 font-sans text-[10.5px] font-normal text-[var(--text-tertiary)]">
            {copy.lowSample(row.succeeded)}
          </span>
        ) : null}
      </th>
      <td className="px-3 py-1 tabular-nums">{row.runs}</td>
      <MetricCell row={row}>{percent(row.succeeded, row.runs)}</MetricCell>
      <td className="px-3 py-1 text-[11.5px]">
        <Adherence row={row} />
      </td>
      <MetricCell row={row}>{fixed(row.tokens.mean, 0)}</MetricCell>
      <MetricCell row={row}>
        <span title={copy.costKnown(row.costUsd.knownRuns, row.costUsd.n)}>{fixed(row.costUsd.mean, 4, ' $')}</span>
      </MetricCell>
      <MetricCell row={row}>
        {fixed(row.durationSec.p50, 0, 's')} / {fixed(row.durationSec.p90, 0, 's')}
      </MetricCell>
      <MetricCell row={row}>{fixed(row.groundedRatio.mean, 2)}</MetricCell>
      <HeatButton row={row} on={heatOn} onHeat={onHeat} />
    </tr>
  );
}

function HeadRow() {
  const cols = copy.cols;
  const labels = [cols.version, cols.runs, cols.successRate, cols.adherence, cols.tokens, cols.cost, cols.duration, cols.grounded];
  return (
    <tr>
      <th scope="col" className="px-2 py-1">
        <span className="sr-only">{copy.pick}</span>
      </th>
      {labels.map((label) => (
        <th key={label} scope="col" className="px-3 py-1 font-medium first:pl-2">
          {label}
        </th>
      ))}
      <th scope="col" className="px-3 py-1 font-medium">
        {copy.heat.toggle}
      </th>
    </tr>
  );
}

function WindowPicker({ days, onChange }: { days: number; onChange: (days: number) => void }) {
  return (
    <div role="group" aria-label={copy.window} className="flex items-center gap-1">
      {EFFECT_WINDOWS.map((value) => (
        <button
          key={value}
          type="button"
          aria-pressed={days === value}
          data-testid={`wf-effect-window-${value}`}
          onClick={() => onChange(value)}
          className={cn(
            'rounded-[var(--radius-sm)] px-1.5 py-0.5 text-[11px]',
            days === value
              ? 'bg-[var(--bg-active)] font-medium text-[var(--text-primary)]'
              : 'text-[var(--text-tertiary)] hover:text-[var(--text-secondary)]',
          )}
        >
          {copy.windowDays(value)}
        </button>
      ))}
    </div>
  );
}

function EmptyState() {
  return (
    <div data-testid="wf-effect-empty" className="px-3 py-3 text-[12px] text-[var(--text-tertiary)]">
      <p>{copy.empty}</p>
      <button
        type="button"
        data-testid="wf-effect-goto-trial"
        className="mt-1 text-[var(--accent)] underline decoration-dotted"
        onClick={() => useWorkflowStore.getState().setDockTab('trial')}
      >
        {copy.gotoTrial}
      </button>
    </div>
  );
}

function useEffectData(templateId: string, days: number) {
  const [data, setData] = useState<UsageResponse | null>(null);
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    if (!templateId) return;
    let alive = true;
    setData(null);
    setFailed(false);
    adminApi.workflows
      .usage(templateId, days)
      .then((response) => alive && setData(response))
      .catch(() => alive && setFailed(true));
    return () => {
      alive = false;
    };
  }, [templateId, days]);
  return { data, failed };
}

/** 「效果」页签：按版本的成本 / 时长 / 接地 / 遵循度，两两对比与步骤热力（spec §10.3.4.2）。 */
export function EffectPanel() {
  const templateId = useWorkflowStore((state) => state.templateId);
  const setHeat = useWorkflowStore((state) => state.setHeat);
  const [days, setDays] = useState(DEFAULT_WINDOW);
  const [picked, setPicked] = useState<number[]>([]);
  const [heatVersion, setHeatVersion] = useState<number | null>(null);
  const { data, failed } = useEffectData(templateId, days);

  // 换窗口 / 换模板后旧的选择与热力不再有意义。
  useEffect(() => {
    setPicked([]);
    setHeatVersion(null);
    setHeat(null);
  }, [templateId, days, setHeat]);
  useEffect(() => () => setHeat(null), [setHeat]);

  const rows = useMemo(() => [...(data?.byVersion ?? [])].sort((a, b) => b.version - a.version), [data]);
  const toggleCheck = useCallback(
    (version: number) =>
      setPicked((current) => (current.includes(version) ? current.filter((v) => v !== version) : [...current.slice(-1), version])),
    [],
  );
  const toggleHeat = useCallback(
    (row: UsageRow) => {
      const next = heatVersion === row.version ? null : row.version;
      setHeatVersion(next);
      setHeat(next === null ? null : heatByNode(row));
    },
    [heatVersion, setHeat],
  );

  if (failed) return <p role="alert" className="px-3 py-3 text-[12px] text-[var(--danger)]">{copy.failed}</p>;
  if (!data) return <p role="status" className="px-3 py-3 text-[12px] text-[var(--text-tertiary)]">{copy.loading}</p>;

  const compared = picked.map((v) => rows.find((row) => row.version === v)).filter((row): row is UsageRow => row !== undefined);
  const [first, second] = compared;
  return (
    <div data-testid="wf-effect-panel" className="flex min-h-full flex-col">
      <div className="flex items-center justify-between gap-2 border-b border-[var(--border-subtle)] px-3 py-1">
        <p className="text-[11px] text-[var(--text-tertiary)]">{copy.caption}</p>
        <WindowPicker days={days} onChange={setDays} />
      </div>
      {rows.length === 0 ? (
        <EmptyState />
      ) : (
        <div className="min-h-0 flex-1 overflow-auto">
          <table className="w-full text-[12px]">
            <thead className="sticky top-0 bg-[var(--bg-surface-2)] text-left text-[11px] text-[var(--text-tertiary)]">
              <HeadRow />
            </thead>
            <tbody>
              {rows.map((row) => (
                <VersionRow
                  key={row.version}
                  row={row}
                  checked={picked.includes(row.version)}
                  heatOn={heatVersion === row.version}
                  onCheck={toggleCheck}
                  onHeat={toggleHeat}
                />
              ))}
            </tbody>
          </table>
        </div>
      )}
      {first && second ? <CompareBar a={first} b={second} /> : null}
      <footer className="space-y-0.5 border-t border-[var(--border-subtle)] px-3 py-1 text-[11px] text-[var(--text-tertiary)]">
        {data.trials ? <p data-testid="wf-effect-trials">{copy.trials(data.trials.count, data.trials.succeeded)}</p> : null}
        {data.corruptTraces ? <p>{copy.corrupt(data.corruptTraces)}</p> : null}
      </footer>
    </div>
  );
}
