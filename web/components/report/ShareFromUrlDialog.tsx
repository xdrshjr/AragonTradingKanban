'use client';

/**
 * 剪贴板不可用时的退路对话框（缺陷 1 / spec §3.1.3 / AC-SH-8，按需加载）。
 *
 * 为什么是一个**对话框**而不是行内浮层（评审 R-10）：报告库里每行都有一个分享按钮，
 * 行内浮层要让每一行都背一个 `@floating-ui` 的定位与订阅；而这个组件只在用户
 * **真的复制失败**时才被下载（调用方用 `next/dynamic`）。
 *
 * 文案也住在按需模块里（`lib/copy.share.dialog.ts`，评审 R-1）：
 * 三句长提示只有看见这个对话框的人需要，首屏不必为它付预算。
 *
 * 内容三件套，缺一不可：
 *
 * 1. 一个 `readOnly` 的输入框（聚焦即全选，手指或 Ctrl+C 都能复制）；
 * 2. 「长按或用 Ctrl+C 复制」；
 * 3. 「对方需要能访问本站；报告被删除后链接会失效」——分享的是**一份可复现的链接**，
 *    不是一份永久快照，这条边界必须写在脸上（R-4）。
 */

import { useEffect, useRef } from 'react';

import { copyShareDialog } from '@/lib/copy.share.dialog';

export interface ShareFromUrlDialogProps {
  /** 已经算好的分享链接（`shareHref()` 的结果）。 */
  href: string;
  onClose: () => void;
}

export function ShareFromUrlDialog({ href, onClose }: ShareFromUrlDialogProps) {
  const input = useRef<HTMLInputElement>(null);

  useEffect(() => {
    const field = input.current;
    if (!field) return;
    field.focus({ preventScroll: true });
    field.select();
  }, [href]);

  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key !== 'Escape') return;
      event.preventDefault();
      onClose();
    };
    document.addEventListener('keydown', onKeyDown, true);
    return () => document.removeEventListener('keydown', onKeyDown, true);
  }, [onClose]);

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-label={copyShareDialog.title}
      data-testid="share-manual-dialog"
      data-print="hide"
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4"
      onClick={onClose}
    >
      <div
        className="w-full max-w-[420px] rounded-[var(--radius-md)] border border-[var(--border-strong)] bg-[var(--bg-surface-2)] p-3 shadow-[var(--shadow-pop)]"
        onClick={(event) => event.stopPropagation()}
      >
        <p className="text-[12.5px] font-medium text-[var(--text-primary)]">
          {copyShareDialog.title}
        </p>
        <input
          ref={input}
          readOnly
          value={href}
          aria-label={copyShareDialog.title}
          onFocus={(event) => event.currentTarget.select()}
          className="mono mt-2 w-full rounded-[var(--radius-sm)] border border-[var(--border-strong)] bg-[var(--bg-surface-1)] px-2 py-1.5 text-[11.5px] text-[var(--text-primary)]"
        />
        <p className="mt-1.5 text-[11px] text-[var(--text-secondary)]">
          {copyShareDialog.manualHint}
        </p>
        <p className="mt-1 text-[11px] text-[var(--text-tertiary)]">
          {copyShareDialog.persistHint}
        </p>
        <div className="mt-2 flex justify-end">
          <button
            type="button"
            onClick={onClose}
            className="inline-flex h-7 items-center rounded-[var(--radius-sm)] px-2 text-[11.5px] text-[var(--text-secondary)] hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)]"
          >
            {copyShareDialog.close}
          </button>
        </div>
      </div>
    </div>
  );
}
