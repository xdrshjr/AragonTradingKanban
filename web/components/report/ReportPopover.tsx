'use client';

import {
  useEffect, useRef, useState, type ReactNode, type RefObject,
} from 'react';
import { createPortal } from 'react-dom';

interface ReportPopoverProps {
  id: string;
  label: string;
  align: 'start' | 'end';
  trigger: RefObject<HTMLButtonElement | null>;
  onClose: () => void;
  children: ReactNode;
  testId?: string;
}

const FOCUSABLE = 'button:not(:disabled), a[href], [tabindex="0"]';

function focusPanel(popup: HTMLDivElement) {
  const first = popup.querySelector<HTMLElement>('[aria-current="true"]')
    ?? popup.querySelector<HTMLElement>(FOCUSABLE) ?? popup;
  first.focus({ preventScroll: true });
  const item = first.getBoundingClientRect();
  const bounds = popup.getBoundingClientRect();
  if (item.bottom > bounds.bottom) popup.scrollTop += item.bottom - bounds.bottom;
  if (item.top < bounds.top) popup.scrollTop += item.top - bounds.top;
}

/** 每次打开才订阅定位、点击和键盘事件，关闭后终止所有异步回写。 */
export function ReportPopover({
  id, label, align, trigger, onClose, children, testId,
}: ReportPopoverProps) {
  const panel = useRef<HTMLDivElement>(null);
  const [inline, setInline] = useState(false);

  useEffect(() => {
    const anchor = trigger.current;
    const popup = panel.current;
    if (!anchor || !popup) return;
    if (inline) {
      focusPanel(popup);
      return;
    }
    let didFocus = false;
    let active = true;
    let cleanup: (() => void) | undefined;
    const fallback = () => { if (active) setInline(true); };
    void import('@floating-ui/dom').then((positioning) => {
      if (!active) return;
      const { autoUpdate, computePosition, flip, offset, shift, size } = positioning;
      const update = () => {
        void computePosition(anchor, popup, {
          strategy: 'fixed',
          placement: `bottom-${align}`,
          middleware: [
            offset(4), flip({ padding: 8 }), shift({ padding: 8 }),
            size({
              padding: 8,
              apply({ availableHeight }) {
                if (active) popup.style.maxHeight = `${Math.max(0, availableHeight)}px`;
              },
            }),
          ],
        }).then(({ x, y }) => {
          if (!active) return;
          Object.assign(popup.style, {
            left: `${x}px`, top: `${y}px`, visibility: 'visible',
          });
          if (!didFocus) {
            didFocus = true;
            focusPanel(popup);
          }
        }, fallback);
      };
      cleanup = autoUpdate(anchor, popup, update);
    }, fallback).catch(fallback);
    return () => { active = false; cleanup?.(); };
  }, [align, inline, trigger]);

  useEffect(() => {
    const anchor = trigger.current;
    if (!anchor) return;
    const outside = (event: PointerEvent | FocusEvent) => {
      const target = event.target as Node;
      if (!anchor.contains(target) && !panel.current?.contains(target)) onClose();
    };
    const keydown = (event: KeyboardEvent) => {
      if (event.key !== 'Tab' && event.key !== 'Escape') return;
      const stops = panel.current?.querySelectorAll<HTMLElement>(FOCUSABLE);
      if (event.key === 'Tab' && stops?.length) {
        const edge = stops[event.shiftKey ? 0 : stops.length - 1];
        if (document.activeElement !== edge && document.activeElement !== anchor) return;
      }
      if (event.key === 'Escape') {
        event.preventDefault();
        event.stopPropagation();
      }
      // 原生 Tab 的下一个停靠点应从触发器计算，避免在 body 末尾跳向地址栏。
      anchor.focus({ preventScroll: true });
      onClose();
    };
    // ★A′-5：`.report-top` 已不再是滚动容器（globals.css 改成 flex: none + overflow: visible），
    // 不能再当 IntersectionObserver 的 root —— 非滚动元素作 root 时锚点始终落在其框内，
    // 正文滚动时浮层不会收起、反而错位。退回视口语义：触发器离开视口才关闭。
    const observer = !inline && typeof IntersectionObserver === 'function'
      ? new IntersectionObserver(([entry]) => {
          if (entry && !entry.isIntersecting) onClose();
        }, { root: null })
      : null;
    observer?.observe(anchor);
    document.addEventListener('pointerdown', outside, true);
    document.addEventListener('focusin', outside, true);
    document.addEventListener('keydown', keydown, true);
    return () => {
      observer?.disconnect();
      document.removeEventListener('pointerdown', outside, true);
      document.removeEventListener('focusin', outside, true);
      document.removeEventListener('keydown', keydown, true);
    };
  }, [trigger, onClose, inline]);

  const content = (
    <div id={id} ref={panel} role="dialog" aria-label={label} tabIndex={-1}
      data-testid={testId} data-print="hide" data-report-popover={align}
      data-inline={inline || undefined}
      className="rounded-[var(--radius-md)] border border-[var(--border-strong)] bg-[var(--bg-surface-2)] p-1 shadow-[var(--shadow-pop)]"
    >
      {children}
    </div>
  );
  return inline ? content : createPortal(content, document.body);
}
