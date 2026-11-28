'use client';

import { ChevronDown, ChevronLeft, Copy, FileSearch, Lock, Send } from 'lucide-react';
import Link from 'next/link';

import { copyWorkflow, fillText } from '@/lib/workflow/copy.workflow';
import { useWorkflowStore } from '@/lib/workflow/store';

import { Badge } from '../ui/Badge';
import { Button } from '../ui/Button';
import { ReasonedButton } from '../ui/ReasonedButton';

const t = copyWorkflow.editor;
const f = copyWorkflow.feedback;

export interface EditorTitleBarProps {
  onPublish: () => void;
  /** 内置 / 归档模板：提供后显示【复制为可编辑副本】。 */
  onClone?: () => void;
}

/**
 * 编辑器标题栏：‹ 研究流程 / 名称 [v3 已发布 · 草稿有未发布修改]   [版本▾] [预览提示词] [发布…]。
 *
 * 迭代 3（§11.3.5 / VG4 / AC-V9、V10）：发布按钮改用 `ReasonedButton`。
 *
 * 原实现是 `disabled={readOnly}` + 原因只写在 `title` 里 —— 点它连 toast 都没有，用户只看到
 * "按不动"。现在：不可用时 `aria-disabled`（**仍可聚焦**、读屏可读），点击时把原因播报出来；
 * 有校验错误时还会**跳到问题页签**，把"去修什么"从一句话变成一次动作。
 */
export function EditorTitleBar({ onPublish, onClone }: EditorTitleBarProps) {
  const meta = useWorkflowStore((state) => state.meta);
  const dirty = useWorkflowStore((state) => state.dirty);
  const readOnly = useWorkflowStore((state) => state.lockedByTemplate);
  const setDockTab = useWorkflowStore((state) => state.setDockTab);
  const errorCount = useWorkflowStore((state) => state.validation?.errorCount ?? 0);

  const latest = meta?.latestVersion ?? null;
  // 只读优先于校验错误：内置模板本来就不能发布，先告诉用户"你没有这条路径"。
  const disabledReason = readOnly
    ? f.publishReadonly
    : errorCount > 0
      ? fillText(f.publishBlocked, { n: errorCount })
      : null;

  return (
    <div className="flex h-9 shrink-0 items-center gap-2 border-b border-[var(--border-subtle)] bg-[var(--bg-surface-1)] px-3">
      <Link
        href="/admin/workflows"
        className="flex items-center gap-0.5 text-[12px] text-[var(--text-tertiary)] transition-colors hover:text-[var(--text-primary)]"
      >
        <ChevronLeft className="size-3.5" aria-hidden="true" />
        {t.back}
      </Link>
      <span aria-hidden="true" className="text-[var(--text-tertiary)]">
        /
      </span>
      <h1 className="min-w-0 truncate text-[13px] font-semibold tracking-tight" data-testid="workflow-title">
        {meta?.name ?? ''}
      </h1>
      {readOnly ? <Lock className="size-3 shrink-0 text-[var(--text-tertiary)]" aria-label={t.builtinReadonly} /> : null}
      <div className="flex min-w-0 items-center gap-1.5">
        {latest !== null ? <Badge tone="accent">{fillText(copyWorkflow.list.versionLabel, { n: latest })}</Badge> : <Badge tone="warn">{t.neverPublished}</Badge>}
        {latest !== null && dirty ? <Badge tone="info">{t.draftDirty}</Badge> : null}
        {meta?.isDefault ? <Badge tone="neutral">{copyWorkflow.list.badges.default}</Badge> : null}
      </div>
      <div className="ml-auto flex items-center gap-1.5">
        {onClone ? (
          <Button size="sm" variant="accent-ghost" leadingIcon={<Copy className="size-3" aria-hidden="true" />} onClick={onClone}>
            {t.cloneToEdit}
          </Button>
        ) : null}
        <Button
          size="sm"
          variant="ghost"
          trailingIcon={<ChevronDown className="size-3" aria-hidden="true" />}
          onClick={() => setDockTab('versions')}
        >
          {t.versions}
        </Button>
        <Button
          size="sm"
          variant="ghost"
          leadingIcon={<FileSearch className="size-3" aria-hidden="true" />}
          onClick={() => setDockTab('plan')}
        >
          {t.previewPrompt}
        </Button>
        <ReasonedButton
          size="sm"
          variant="primary"
          testId="wf-publish"
          disabledReason={disabledReason}
          leadingIcon={<Send className="size-3" aria-hidden="true" />}
          // 有校验错误时顺手把问题面板打开并切到 problems：说明 + 动作，而不只是一句话。
          onClick={() => {
            if (errorCount > 0) setDockTab('problems');
            onPublish();
          }}
        >
          {t.publish}
        </ReasonedButton>
      </div>
    </div>
  );
}
