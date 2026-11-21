'use client';

import { Flame } from 'lucide-react';

import { canvasCopy } from '@/lib/workflow/copy.canvas';

/** 步骤热力图例：四档文字 + 火焰图标，右下角固定（不只靠颜色）。 */
export function HeatLegend() {
  const heat = canvasCopy.effect.heat;
  return (
    <div
      role="group"
      aria-label={heat.legend}
      data-testid="wf-heat-legend"
      className="absolute bottom-3 left-3 z-10 rounded-[var(--radius-sm)] border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] px-2 py-1 text-[10.5px] text-[var(--text-secondary)]"
    >
      <p className="mb-0.5 font-medium">
        <Flame aria-hidden="true" className="mr-0.5 inline size-3" />
        {heat.legend}
      </p>
      <ul className="flex gap-2">
        {heat.levels.map((label, level) => (
          <li key={label} data-level={level}>
            {label}
          </li>
        ))}
      </ul>
      <p className="mt-0.5 text-[var(--text-tertiary)]">{heat.note}</p>
    </div>
  );
}
