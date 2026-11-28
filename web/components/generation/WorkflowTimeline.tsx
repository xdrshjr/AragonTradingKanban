'use client';

import { Check, Loader2, Minus } from 'lucide-react';
import { useEffect, useRef, useState } from 'react';

import { cn } from '@/lib/cn';
import { copy, fill } from '@/lib/copy';
import { fillText, metaCopy } from '@/lib/workflow/copy.entry';

import type { WorkflowItemView, WorkflowProgressView } from './useGenerationStream';

/**
 * ★v16（研究流程图 §3.10.9）：生成遮罩里的**研究流程时间线**——小而克制。
 *
 * 进度来自 Agent 输出的进度标记，那只是"观测"：没有标记到达时每一项保持"待定"，
 * 并且**永远不显示失败**（软约束，漏标不是用户的错）。状态靠图标 + 文字区分（不只靠颜色，AC-W35）。
 *
 * 迭代 3（`workflow-entry-visibility` §11.3.3.2）只**增**不改：当前步高亮、可点击跳章节、
 * 检查点人话后缀、`aria-live` 节流播报。props 保持向后兼容，旧调用点无需修改。
 */
export interface WorkflowTimelineProps {
  workflow: WorkflowProgressView;
  /** 报告已渲染时的章节跳转；缺省 ⇒ 点击只高亮本行（`title` 说明「报告生成后可跳转」）。 */
  onJumpToStep?: (key: string) => void;
  /** 检查点被回退重跑时的最大次数（文案里的 N）；缺省不显示该后缀。 */
  maxGateReruns?: number;
}

const STATE_LABEL: Record<WorkflowItemView['state'], string> = {
  pending: copy.generation.workflow.pending,
  running: copy.generation.workflow.running,
  done: copy.generation.workflow.done,
  skip: copy.generation.workflow.skipped,
};

/** 播报节流：读屏器不需要每次进度变化都说话（§11.3.3.2 要求 2 秒）。 */
export const ANNOUNCE_THROTTLE_MS = 2000;

function StateIcon({ state }: { state: WorkflowItemView['state'] }) {
  if (state === 'done') return <Check className="size-3 text-[var(--accent)]" aria-hidden="true" />;
  if (state === 'skip') return <Minus className="size-3 text-[var(--text-tertiary)]" aria-hidden="true" />;
  if (state === 'running') {
    return <Loader2 className="size-3 animate-spin text-[var(--accent)] motion-reduce:animate-none" aria-hidden="true" />;
  }
  return <span aria-hidden="true" className="size-1.5 rounded-full border border-[var(--border-strong)]" />;
}

function TimelineRow({
  item,
  isCurrent,
  onActivate,
  canJump,
  maxGateReruns,
}: {
  item: WorkflowItemView;
  isCurrent: boolean;
  onActivate: (key: string) => void;
  canJump: boolean;
  maxGateReruns?: number;
}) {
  const isGate = item.kind === 'gate';
  const hint = isCurrent && !canJump ? metaCopy.jumpHint : undefined;
  return (
    <li
      data-testid={`wf-item-${item.key}`}
      data-state={item.state}
      data-current={isCurrent || undefined}
      aria-current={isCurrent ? 'step' : undefined}
      className={cn(
        'relative flex items-center gap-1.5 py-0.5 pl-1.5 text-[10.5px] leading-tight',
        isGate && 'mt-0.5 border-t border-dashed border-[var(--border-subtle)] pt-1',
        isCurrent ? 'text-[var(--text-primary)]' : 'text-[var(--text-tertiary)]',
      )}
    >
      {isCurrent ? (
        <span aria-hidden="true" className="absolute inset-y-0 left-0 w-0.5 rounded-full bg-[var(--accent)]" />
      ) : null}
      <button
        type="button"
        tabIndex={0}
        onClick={() => onActivate(item.key)}
        title={hint ?? item.note ?? item.title}
        aria-label={`${item.key} ${item.title}`}
        className="flex min-w-0 flex-1 items-center gap-1.5 rounded-[var(--radius-sm)] text-left"
      >
        <span className="flex size-3.5 shrink-0 items-center justify-center">
          <StateIcon state={item.state} />
        </span>
        <span className="mono shrink-0 text-[var(--text-tertiary)]">{item.key}</span>
        <span
          className={cn('min-w-0 flex-1 truncate', (isCurrent || item.state === 'running') && 'font-medium')}
        >
          {isGate ? `${copy.generation.workflow.gate}：` : ''}
          {item.title}
        </span>
        <span className="shrink-0 text-[10px] text-[var(--text-tertiary)]">{STATE_LABEL[item.state]}</span>
      </button>
      {isGate && item.state !== 'pending' ? (
        <span className="shrink-0 text-[10px] text-[var(--text-tertiary)]">
          {item.state === 'done'
            ? metaCopy.gatePassed
            : maxGateReruns !== undefined
              ? fillText(metaCopy.gateRerun, { n: maxGateReruns })
              : ''}
        </span>
      ) : null}
    </li>
  );
}

export function WorkflowTimeline({ workflow, onJumpToStep, maxGateReruns }: WorkflowTimelineProps) {
  /** 用户点过的那一步；与"正在跑的步"分开，否则点击立刻被 SSE 覆盖，看不出反馈。 */
  const [picked, setPicked] = useState<string | null>(null);
  const [announcement, setAnnouncement] = useState('');
  const lastAnnounced = useRef<{ key: string; at: number }>({ key: '', at: 0 });

  const running = workflow.items.find((item) => item.state === 'running')?.key ?? null;
  const currentKey = picked ?? running;
  const progress = fillText(metaCopy.progress, { done: workflow.doneCount, total: workflow.total });

  // 播报节流：内容变化才说，且两次至少间隔 ANNOUNCE_THROTTLE_MS（避免读屏刷屏）。
  useEffect(() => {
    if (progress === lastAnnounced.current.key) return;
    const now = Date.now();
    if (now - lastAnnounced.current.at < ANNOUNCE_THROTTLE_MS) return;
    lastAnnounced.current = { key: progress, at: now };
    setAnnouncement(progress);
  }, [progress]);

  if (workflow.items.length === 0) return null;
  const title = workflow.fallback
    ? copy.generation.workflow.fallbackTitle
    : `${workflow.templateName}${workflow.version ? ` v${workflow.version}` : ''}`;

  const activate = (key: string) => {
    setPicked(key);
    if (onJumpToStep) onJumpToStep(key);
  };

  return (
    <section
      data-testid="workflow-timeline"
      aria-label={copy.generation.workflow.listLabel}
      className="border-t border-[var(--border-subtle)] px-3 py-1.5"
    >
      <header className="mb-0.5 flex items-center justify-between gap-2 text-[10.5px]">
        <span className="min-w-0 truncate font-medium text-[var(--text-secondary)]">
          {copy.generation.workflow.title} · {title}
        </span>
        <span className="mono shrink-0 text-[var(--text-tertiary)]">
          {fill(copy.generation.workflow.progress, { done: workflow.doneCount, total: workflow.total })}
        </span>
      </header>
      <ol className="max-h-[132px] overflow-y-auto">
        {workflow.items.map((item) => (
          <TimelineRow
            key={item.key}
            item={item}
            isCurrent={item.key === currentKey}
            onActivate={activate}
            canJump={Boolean(onJumpToStep)}
            maxGateReruns={maxGateReruns}
          />
        ))}
      </ol>
      <span aria-live="polite" className="sr-only" data-testid="wf-timeline-announce">
        {announcement}
      </span>
    </section>
  );
}
