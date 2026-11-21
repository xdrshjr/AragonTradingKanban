'use client';

import { ArrowDown, ArrowUp, Minus } from 'lucide-react';

import { cn } from '@/lib/cn';
import { canvasCopy } from '@/lib/workflow/copy.canvas';
import { compareVersions, type Arrow, type MetricDelta, type MetricId } from '@/lib/workflow/effectModel';
import type { UsageRow } from '@/lib/workflow/types';

const ARROW_ICON = { up: ArrowUp, down: ArrowDown, flat: Minus } as const;
const VERDICT_TONE = {
  better: 'text-[var(--success)]',
  worse: 'text-[var(--danger)]',
  same: 'text-[var(--text-secondary)]',
  unknown: 'text-[var(--text-tertiary)]',
} as const;

function signed(value: number, digits: number): string {
  const text = Math.abs(value).toFixed(digits);
  return value > 0 ? `+${text}` : value < 0 ? `−${text}` : text;
}

/** 数值部分：token / 成本 / 时长 = 相对百分比；接地 = 绝对差（0.07）；失败率 = 百分点。 */
export function formatDelta(delta: MetricDelta): string {
  if (delta.pct !== null) return `${signed(delta.pct * 100, 0)}%`;
  if (delta.diff === null) return canvasCopy.effect.unknown;
  return delta.metric === 'failRate' ? `${signed(delta.diff * 100, 1)}pp` : signed(delta.diff, 2);
}

function ArrowText({ arrow }: { arrow: Arrow }) {
  const Icon = ARROW_ICON[arrow];
  return (
    <>
      <Icon aria-hidden="true" className="size-3" />
      <span>{canvasCopy.effect.arrow[arrow]}</span>
    </>
  );
}

function DeltaItem({ delta }: { delta: MetricDelta }) {
  const tone = delta.colored ? VERDICT_TONE[delta.verdict] : VERDICT_TONE.unknown;
  const label = canvasCopy.effect.metric[delta.metric as MetricId];
  return (
    <li
      data-testid={`wf-compare-${delta.metric}`}
      data-colored={delta.colored}
      data-verdict={delta.verdict}
      className="flex items-center gap-1"
    >
      <span className="text-[var(--text-secondary)]">{label}</span>
      <span className="tabular-nums">{formatDelta(delta)}</span>
      <span className={cn('inline-flex items-center gap-0.5', tone)}>
        <ArrowText arrow={delta.arrow} />
        {delta.colored && delta.verdict !== 'unknown' ? <span>（{canvasCopy.effect.verdict[delta.verdict]}）</span> : null}
      </span>
    </li>
  );
}

/** 勾选两个版本后出现的对比条：`v3 vs v2：token +21%  接地 +0.07  时长 −14%`。 */
export function CompareBar({ a, b }: { a: UsageRow; b: UsageRow }) {
  const { later, earlier, deltas } = compareVersions(a, b);
  const anyUncolored = deltas.some((delta) => !delta.colored && delta.verdict !== 'unknown');
  return (
    <section
      aria-label={canvasCopy.effect.compareTitle(later.version, earlier.version)}
      data-testid="wf-compare-bar"
      className="border-t border-[var(--border-subtle)] bg-[var(--bg-surface-2)] px-3 py-1.5 text-[12px]"
    >
      <div className="flex flex-wrap items-center gap-x-4 gap-y-0.5">
        <strong className="font-mono">{canvasCopy.effect.compareTitle(later.version, earlier.version)}</strong>
        <ul className="flex flex-wrap gap-x-4 gap-y-0.5">
          {deltas.map((delta) => (
            <DeltaItem key={delta.metric} delta={delta} />
          ))}
        </ul>
      </div>
      {anyUncolored ? (
        <p data-testid="wf-compare-low" className="mt-0.5 text-[11px] text-[var(--text-tertiary)]">
          {canvasCopy.effect.compareLowSample}
        </p>
      ) : null}
    </section>
  );
}
