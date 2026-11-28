'use client';

import { X } from 'lucide-react';
import { useEffect, useState } from 'react';

import { cn } from '@/lib/cn';
import { canvasCopy, EDITOR_SHORTCUTS } from '@/lib/workflow/copy.canvas';

import { Dialog, DialogContent } from '../ui/Dialog';

/** `localStorage` 键：写过就再也不显示首访引导（用户明确说过"知道了"）。 */
export const GUIDE_SEEN_KEY = 'wf.guide.seen';

const t = canvasCopy.guide;

export interface EditorGuideProps {
  /** 画布当前节点数：只在"几乎空白"时打扰用户（≤1 才显示首访引导）。 */
  nodeCount: number;
}

/**
 * 编辑器可发现性（spec `workflow-entry-visibility` §11.3.6, VG5）。
 *
 * 两个部件回答同一个问题——"我现在能在这里做什么"：
 *
 * 1. **首次进入引导条**：`localStorage['wf.guide.seen']` 为空且画布几乎空白时，浮出三步说明
 *    （拖/点零件 → 连线 → 发布）。点「知道了」即写 seen，之后不再出现（AC-V14）。
 * 2. **快捷键速查**：按 `?` 打开，键位来自 `copy.canvas.EDITOR_SHORTCUTS` **同一常量**，
 *    与 `useEditorShortcuts` 的实现对表（AC-V15）——两处各写一份必然漂移。
 */
export function EditorGuide({ nodeCount }: EditorGuideProps) {
  const [visible, setVisible] = useState(false);
  const [shortcutsOpen, setShortcutsOpen] = useState(false);

  // 首访判定放在 effect 里：SSR 阶段没有 localStorage，直接读会在服务端渲染时报错。
  useEffect(() => {
    if (typeof window === 'undefined') return;
    if (window.localStorage.getItem(GUIDE_SEEN_KEY)) return;
    if (nodeCount > 1) return; // 已有内容的画布不需要"从零开始"的引导
    setVisible(true);
  }, [nodeCount]);

  // `?` 打开速查（焦点在输入框里时不接管，否则 `?` 是正常字符）。
  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key !== '?' || event.metaKey || event.ctrlKey || event.altKey) return;
      const target = event.target;
      if (target instanceof HTMLElement) {
        if (target.isContentEditable || ['INPUT', 'TEXTAREA', 'SELECT'].includes(target.tagName)) return;
      }
      event.preventDefault();
      setShortcutsOpen(true);
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, []);

  const dismiss = () => {
    setVisible(false);
    if (typeof window !== 'undefined') window.localStorage.setItem(GUIDE_SEEN_KEY, '1');
  };

  return (
    <>
      {visible ? (
        <div
          data-testid="wf-guide"
          role="note"
          className={cn(
            'absolute left-1/2 top-2 z-20 w-[min(520px,calc(100%-1rem))] -translate-x-1/2',
            'rounded-[var(--radius-md)] border border-[var(--accent)]/35 bg-[var(--bg-surface-1)]',
            'px-3 py-2 text-[11.5px] text-[var(--text-secondary)] shadow-[var(--shadow-pop)]',
          )}
        >
          <div className="mb-1 flex items-center gap-2">
            <span className="font-medium text-[var(--text-primary)]">{t.title}</span>
            <button
              type="button"
              onClick={dismiss}
              aria-label={t.dismiss}
              data-testid="wf-guide-dismiss"
              className="ml-auto inline-flex items-center gap-0.5 rounded px-1.5 py-0.5 text-[11px] text-[var(--accent)] hover:bg-[var(--bg-hover)]"
            >
              {t.dismiss}
              <X className="size-3" aria-hidden="true" />
            </button>
          </div>
          <ol className="list-inside list-decimal space-y-0.5">
            <li>{t.step1}</li>
            <li>{t.step2}</li>
            <li>{t.step3}</li>
          </ol>
          <p className="mt-1 text-[10.5px] text-[var(--text-tertiary)]">{t.shortcutsHint}</p>
        </div>
      ) : null}

      <Dialog open={shortcutsOpen} onOpenChange={setShortcutsOpen}>
        <DialogContent
          title={t.shortcutsTitle}
          data-testid="wf-shortcuts"
          className="w-[min(92vw,420px)] p-4"
        >
          <h2 className="mb-2 text-[13px] font-semibold text-[var(--text-primary)]">{t.shortcutsTitle}</h2>
          <ul className="space-y-1">
            {EDITOR_SHORTCUTS.map((item) => (
              <li key={item.keys} className="flex items-center gap-2 text-[12px] text-[var(--text-secondary)]">
                <kbd className="mono inline-flex h-[18px] min-w-[2rem] items-center justify-center rounded border border-[var(--border-strong)] bg-[var(--bg-surface-2)] px-1 text-[10.5px] text-[var(--text-tertiary)]">
                  {item.keys}
                </kbd>
                <span>{item.label}</span>
              </li>
            ))}
          </ul>
        </DialogContent>
      </Dialog>
    </>
  );
}
