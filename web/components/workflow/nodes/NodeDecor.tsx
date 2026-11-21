'use client';

import { Flame, Pencil, Plus, Trash2 } from 'lucide-react';

import { cn } from '@/lib/cn';
import { canvasCopy } from '@/lib/workflow/copy.canvas';

import type { FlowNodeData } from './nodeData';

const GHOST_ICON = { added: Plus, removed: Trash2, changed: Pencil } as const;
/** 档位 → 色阶；图标 + 文字始终在，颜色只是附加（a11y）。 */
const HEAT_TONE = [
  'text-[var(--text-tertiary)]',
  'text-[var(--info)]',
  'text-[var(--warn)]',
  'text-[var(--danger)]',
] as const;

/** 节点的 CSS 修饰类：幽灵态（虚线 / 划线 / 高亮）与热力档位的描边。 */
export function decorClass(data: Pick<FlowNodeData, 'ghost' | 'heat'>): string {
  return cn(
    data.ghost === 'added' && 'border-dashed !border-[var(--accent)]',
    data.ghost === 'removed' && 'border-dashed !border-[var(--danger)] opacity-70',
    data.ghost === 'changed' && 'ring-2 ring-[var(--warn)]',
    data.heat && data.heat.level >= 2 && '!border-[var(--warn)]',
    data.heat && data.heat.level === 3 && '!border-[var(--danger)]',
  );
}

/** 节点底部的小徽标行：幽灵态文字 +（若开启）热力计数。 */
export function NodeDecor({ data }: { data: Pick<FlowNodeData, 'ghost' | 'heat'> }) {
  const { ghost, heat } = data;
  if (!ghost && !heat) return null;
  const GhostIcon = ghost ? GHOST_ICON[ghost] : null;
  return (
    <div className="mt-1 flex flex-wrap items-center gap-1.5 text-[10.5px]" data-testid="wf-node-decor">
      {ghost && GhostIcon ? (
        <span data-testid={`wf-ghost-${ghost}`} className="inline-flex items-center gap-0.5 font-medium text-[var(--accent)]">
          <GhostIcon aria-hidden="true" className="size-3" />
          <span className={cn(ghost === 'removed' && 'line-through')}>{canvasCopy.ghost[ghost]}</span>
        </span>
      ) : null}
      {heat ? (
        <span
          data-testid="wf-heat-badge"
          data-level={heat.level}
          title={canvasCopy.effect.heat.tooltip(heat.done, heat.skipped, heat.unseen, heat.observed)}
          className={cn('inline-flex items-center gap-0.5', HEAT_TONE[heat.level])}
        >
          <Flame aria-hidden="true" className="size-3" />
          {canvasCopy.effect.heat.badge(heat.skipped, heat.observed)}
        </span>
      ) : null}
    </div>
  );
}
