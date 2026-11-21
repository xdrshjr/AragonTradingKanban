'use client';

import { cn } from '@/lib/cn';
import { TRACE_STATE_LABELS } from '@/lib/workflow/copy.trial';

import type { FlowNodeData } from './nodeData';

/** 回放四态的描边：颜色只是附加，图标 + 文字始终在（a11y，§10.3.3.3）。 */
export function replayClass(data: Pick<FlowNodeData, 'replay'>): string {
  const state = data.replay?.state;
  return cn(
    state === 'done' && '!border-[var(--accent)]',
    state === 'skip' && 'border-dashed !border-[var(--warn)]',
    state === 'start' && '!border-[var(--warn)]',
    state === 'unseen' && 'opacity-60',
  );
}

const TONE = {
  done: 'text-[var(--accent)]',
  skip: 'text-[var(--warn)]',
  start: 'text-[var(--warn)]',
  unseen: 'text-[var(--text-tertiary)]',
} as const;

/**
 * 节点上的回放徽标。`note` 是运行产出的自由文本：只以**纯文本**（React 文本节点 / `title` 属性）渲染，
 * 从不进 `innerHTML`，也不当指令。
 */
export function ReplayBadge({ data }: { data: Pick<FlowNodeData, 'replay'> }) {
  const replay = data.replay;
  if (!replay) return null;
  const label = TRACE_STATE_LABELS[replay.state];
  return (
    <div className="mt-1 flex min-w-0 flex-col gap-0.5 text-[10.5px]" data-testid="wf-replay-badge" data-state={replay.state}>
      <span className={cn('inline-flex items-center gap-1 font-medium', TONE[replay.state])} title={replay.note ?? undefined}>
        <span aria-hidden="true">{label.icon}</span>
        <span>{label.text}</span>
        {replay.seq !== null ? <span className="font-mono text-[var(--text-tertiary)]">#{replay.seq}</span> : null}
      </span>
      {replay.note ? (
        <span className="truncate text-[var(--text-tertiary)]" data-testid="wf-replay-note">
          {replay.note}
        </span>
      ) : null}
    </div>
  );
}
