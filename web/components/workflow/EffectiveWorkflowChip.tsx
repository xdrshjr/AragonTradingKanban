'use client';

import { useQuery } from '@tanstack/react-query';
import { Workflow } from 'lucide-react';
import dynamic from 'next/dynamic';
import { useState } from 'react';

import { api } from '@/lib/api';
import { cn } from '@/lib/cn';
import { entryCopy, fillText } from '@/lib/workflow/copy.entry';
import { effectiveKeys, type EffectiveWorkflow } from '@/lib/workflow/effective';
import { useHasQueryClient } from '@/lib/workflow/useHasQueryClient';

// 概览抽屉只在用户点芯片时出现（R-V5 的削减手段：首屏不必为它下载 Radix Dialog）。
const WorkflowOutlineSheet = dynamic(
  () => import('./WorkflowOutlineSheet').then((module) => module.WorkflowOutlineSheet),
  { ssr: false, loading: () => null },
);

const t = entryCopy;

export interface EffectiveWorkflowChipProps {
  /** 当前标的；变化时重新解析（市场路由可能指向不同模板）。 */
  symbol?: string | null;
  /** 管理员才渲染「管理此流程」深链（非管理员不制造死链）。 */
  isAdmin?: boolean;
  className?: string;
}

/**
 * 生成按钮旁常驻的「按『X vN』研究」芯片（spec `workflow-entry-visibility` §11.3.2.2, VG1）。
 *
 * 三个设计要点：
 *
 * 1. **数据只来自服务端投影**（`GET /workflows/effective`），它经 `resolve_for_run()` 解析，
 *    与真正发起生成走同一条路径——前端绝不自己拼"哪个模板生效"（C-V2）。
 * 2. **失败静默降级**：读不到流程信息的人不该被红字打断，但 `data-state="error"` 让验收
 *    脚本仍能看见它失败了（§11.3.2.2）。
 * 3. **骨架定宽**（`min-w-[9rem]`）：避免加载完成时布局跳动。
 *
 * 外层/内层的拆分不是风格：`GenerateButton` 是全站复用组件，被大量旧测试用裸 `render()`
 * 渲染（无 `QueryClientProvider`）。直接调 `useQuery` 会让那些测试崩在 `No QueryClient set`，
 * 而那是测试环境的事实，不是产品的错。外层负责"有没有 client"，内层才有权调用 `useQuery`。
 */
export function EffectiveWorkflowChip(props: EffectiveWorkflowChipProps) {
  const hasClient = useHasQueryClient();
  return hasClient ? <ChipWithQuery {...props} /> : <ChipShell {...props} data={undefined} state="idle" />;
}

function ChipWithQuery({ symbol = null, isAdmin = false, className }: EffectiveWorkflowChipProps) {
  const query = useQuery({
    queryKey: effectiveKeys.one(symbol),
    queryFn: () => api.effectiveWorkflow(symbol),
    staleTime: 30_000, // C-V6：最多滞后 30 秒，正确性由服务端生成时解析保证
    retry: false,
  });
  const state = query.isError ? 'error' : query.isPending ? 'loading' : 'ready';
  return <ChipShell isAdmin={isAdmin} className={className} data={query.data} state={state} />;
}

function ChipShell({
  isAdmin = false,
  className,
  data,
  state,
}: Omit<EffectiveWorkflowChipProps, 'symbol'> & { data: EffectiveWorkflow | undefined; state: string }) {
  const [open, setOpen] = useState(false);
  const label = chipLabel(data);
  return (
    <>
      <button
        type="button"
        data-testid="wf-effective-chip"
        data-state={state}
        aria-haspopup="dialog"
        aria-label={fillText(t.chipAria, { label })}
        title={fillText(t.chipAria, { label })}
        onClick={() => setOpen(true)}
        className={cn(
          // ★A′-3：交互型统一 6px 方块（与 IconButton / VersionSwitcher / DiffBadge 同形）。
          'inline-flex h-7 min-w-[9rem] max-w-[18rem] items-center gap-1.5 rounded-[var(--radius-sm)]',
          'border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] px-2.5',
          'text-[11.5px] text-[var(--text-secondary)] transition-colors',
          'hover:border-[var(--border-strong)] hover:text-[var(--text-primary)]',
          state === 'loading' && 'animate-pulse',
          className,
        )}
      >
        <Workflow className="size-3 shrink-0 text-[var(--text-tertiary)]" aria-hidden="true" />
        <span className="min-w-0 truncate">{label}</span>
      </button>
      <WorkflowOutlineSheet open={open} onOpenChange={setOpen} workflow={data ?? null} isAdmin={isAdmin} />
    </>
  );
}

/**
 * 三态文案（§11.3.2.2）。`label` 已经是服务端拼好的完整句子（含 `· 港股` 后缀，C-V7）；
 * 这里只在两种"没有模板"的情况下换成本地固定文案——那两种情况服务端也给了固定句子。
 */
export function chipLabel(data: EffectiveWorkflow | undefined): string {
  if (!data) return t.builtin;
  if (!data.enabled) return data.label || t.closed;
  if (!data.templateName) return t.builtin;
  return data.label;
}
