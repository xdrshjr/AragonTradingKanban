'use client';

import { Button } from '../ui/Button';
import { assistCopy } from '@/lib/workflow/copy.assist';
import type { AssistMode } from '@/lib/workflow/types';

type QuickId = keyof typeof assistCopy.quickPrompts;

const ACTIONS: { id: QuickId; mode: AssistMode }[] = [
  { id: 'review', mode: 'review' },
  { id: 'optimize', mode: 'review' },
  { id: 'coverage', mode: 'edit' },
  { id: 'simplify', mode: 'edit' },
];

export interface AssistQuickActionsProps {
  disabled: boolean;
  /** `false` = 暂无运行数据：【根据近期运行优化】禁用并解释（助手工作区里没有 evidence.json）。 */
  hasEvidence: boolean;
  onRun: (prompt: string, mode: AssistMode) => void;
}

/** 助手输入框上方的快捷操作条：纯前端文案，零后端逻辑；评审类走 `mode=review`，其余走 `edit`。 */
export function AssistQuickActions({ disabled, hasEvidence, onRun }: AssistQuickActionsProps) {
  const copy = assistCopy.quickActions;
  return (
    <div
      role="group"
      aria-label={copy.ariaLabel}
      data-testid="assist-quick-actions"
      className="flex shrink-0 flex-wrap gap-1 border-t border-[var(--border-subtle)] px-2 py-1.5"
    >
      {ACTIONS.map(({ id, mode }) => {
        const blocked = id === 'optimize' && !hasEvidence;
        return (
          <Button
            key={id}
            size="sm"
            variant={mode === 'review' ? 'secondary' : 'ghost'}
            disabled={disabled || blocked}
            title={blocked ? copy.optimizeDisabled : undefined}
            data-testid={`assist-quick-${id}`}
            className="!h-6 !px-1.5 !text-[11px]"
            onClick={() => onRun(assistCopy.quickPrompts[id], mode)}
          >
            {copy[id]}
          </Button>
        );
      })}
      {hasEvidence ? null : (
        <p data-testid="assist-no-evidence" className="w-full text-[10.5px] text-[var(--text-tertiary)]">
          {copy.optimizeDisabled}
        </p>
      )}
    </div>
  );
}
