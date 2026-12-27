'use client';

import { MessageCircleQuestion } from 'lucide-react';
import { useCallback, useEffect, useRef, useState, type RefObject } from 'react';
import { createPortal } from 'react-dom';

import { readerCopy } from '@/lib/copy.reader';
import { useUiStore } from '@/lib/store';

/**
 * 选中正文文字后浮出的「追问选中片段」入口（WP reading ④）。
 *
 * 行为契约：
 * - 选区必须落在报告正文容器 `containerRef` 内（不含页头、浮层、输入框）；
 * - 选中 → 出现；点击 → 把净化后的片段写进 `useUiStore.prefillAsk` 并打开助手；
 * - **不新增任何后端接口**：片段只是 `AskPanel` 输入框里的草稿文字，
 *   发不发、发什么由读者自己按发送键决定（复用既有 store 与 AskPanel）；
 * - 选区清空 / 点击别处 → 入口消失。
 *
 * 为什么 portal 到 body：报告面板有 `overflow: hidden`，面板内 absolute 定位的
 * 浮层会被裁掉；`position: fixed` + body portal 才能贴着选区显示。
 *
 * 为什么用 `mouseup` 而不是只靠 `selectionchange`：部分浏览器（以及触摸端）
 * 选区在拖动过程中就在变，等拖完（mouseup）再算位置才不会一路抖。
 */

/** 片段上限（码点）。超出即截断，避免把整章正文塞进输入框。 */
export const MAX_SELECTION_SNIPPET_CHARS = 300;

/** 浮层与选区/视口边缘的最小留白（px）。 */
const EDGE_GAP = 8;
const ANCHOR_ABOVE_OFFSET = 40;
const ESTIMATED_BUTTON_WIDTH = 156;

/** 选区文本净化：折叠空白、去控制字符、按码点截断。 */
export function sanitizeSelection(raw: string, maxChars = MAX_SELECTION_SNIPPET_CHARS): string {
  const collapsed = raw
    .replace(/\u00a0/g, ' ')
    .replace(/[\u0000-\u001f\u007f]/g, ' ')
    .replace(/\s+/g, ' ')
    .trim();
  if (!collapsed) return '';
  const limit = Math.max(1, Math.floor(maxChars));
  return Array.from(collapsed).slice(0, limit).join('');
}

export interface SelectionAskProps {
  reportId: string;
  /** 报告正文根容器：选区必须落在它里面，才浮出追问入口。 */
  containerRef: RefObject<HTMLElement | null>;
  /** 片段上限（码点）；缺省 300。 */
  maxSnippetChars?: number;
  /** 预填成功后的回调（测试与埋点用）。 */
  onPrefill?: (snippet: string) => void;
}

interface SelectionAnchor {
  text: string;
  top: number;
  left: number;
}

function clamp(value: number, min: number, max: number): number {
  return Math.min(Math.max(value, min), Math.max(min, max));
}

function describeSelection(
  container: HTMLElement | null,
  maxChars: number,
): SelectionAnchor | null {
  if (typeof window === 'undefined' || !container) return null;
  if (typeof window.getSelection !== 'function') return null;
  const selection = window.getSelection();
  if (!selection || selection.isCollapsed || selection.rangeCount === 0) return null;
  const range = selection.getRangeAt(0);
  const anchorNode = range.commonAncestorContainer;
  const element = anchorNode.nodeType === Node.ELEMENT_NODE
    ? (anchorNode as Element)
    : anchorNode.parentElement;
  if (!element || !container.contains(element)) return null;
  // 表单控件与页头/浮层（dt-print=hide）里的选区不是「正文」。
  if (element.closest('textarea, input, select, option, [data-print="hide"]')) return null;
  const text = sanitizeSelection(selection.toString(), maxChars);
  if (!text) return null;

  // jsdom 的 Range 没有 getBoundingClientRect：真实浏览器里贴边，测试里给角落。
  const rect = typeof range.getBoundingClientRect === 'function'
    ? range.getBoundingClientRect()
    : null;
  const hasBox = rect !== null && (rect.width > 0 || rect.height > 0);
  const width = typeof window.innerWidth === 'number' ? window.innerWidth : 1024;
  const height = typeof window.innerHeight === 'number' ? window.innerHeight : 768;
  const left = hasBox
    ? clamp(rect.left, EDGE_GAP, width - ESTIMATED_BUTTON_WIDTH - EDGE_GAP)
    : EDGE_GAP;
  const top = hasBox && rect.top >= ANCHOR_ABOVE_OFFSET + EDGE_GAP
    ? rect.top - ANCHOR_ABOVE_OFFSET
    : height - ANCHOR_ABOVE_OFFSET - 56;
  return { text, top, left };
}

export function SelectionAsk(props: SelectionAskProps) {
  const { reportId, containerRef, maxSnippetChars = MAX_SELECTION_SNIPPET_CHARS } = props;
  const [anchor, setAnchor] = useState<SelectionAnchor | null>(null);
  const onPrefillRef = useRef(props.onPrefill);
  onPrefillRef.current = props.onPrefill;

  useEffect(() => {
    if (typeof document === 'undefined') return;
    let frame = 0;
    const sync = () => {
      if (frame) return;
      frame = requestAnimationFrame(() => {
        frame = 0;
        const next = describeSelection(containerRef.current, maxSnippetChars);
        setAnchor((previous) => {
          if (previous && next
            && previous.text === next.text
            && previous.top === next.top
            && previous.left === next.left) return previous;
          return next;
        });
      });
    };
    document.addEventListener('selectionchange', sync);
    document.addEventListener('mouseup', sync);
    document.addEventListener('keyup', sync);
    document.addEventListener('pointerup', sync);
    return () => {
      if (frame) cancelAnimationFrame(frame);
      document.removeEventListener('selectionchange', sync);
      document.removeEventListener('mouseup', sync);
      document.removeEventListener('keyup', sync);
      document.removeEventListener('pointerup', sync);
    };
  }, [containerRef, maxSnippetChars]);

  /** 换报告 / 容器卸载时把入口收掉（不能把上一份报告的片段带过去）。 */
  useEffect(() => {
    setAnchor(null);
  }, [reportId]);

  const prefill = useCallback(() => {
    if (!anchor) return;
    useUiStore.getState().prefillAsk({ reportId, snippet: anchor.text });
    useUiStore.getState().setAssistantOpen(true);
    onPrefillRef.current?.(anchor.text);
    setAnchor(null);
    if (typeof window !== 'undefined' && typeof window.getSelection === 'function') {
      window.getSelection()?.removeAllRanges?.();
    }
  }, [anchor, reportId]);

  if (!anchor || typeof document === 'undefined') return null;

  return createPortal(
    <button
      type="button"
      data-testid="selection-ask"
      data-print="hide"
      aria-label={readerCopy.selectionAsk.askHint}
      title={readerCopy.selectionAsk.askHint}
      // 阻止 mousedown 抢走选区：不拦的话点击瞬间选区塌陷、入口先消失再点不到。
      onMouseDown={(event) => event.preventDefault()}
      onClick={prefill}
      style={{ position: 'fixed', top: `${anchor.top}px`, left: `${anchor.left}px`, zIndex: 45 }}
      className="inline-flex h-8 items-center gap-1.5 rounded-full border border-[var(--accent)]/40 bg-[var(--bg-surface-2)] px-3 text-[12px] font-medium text-[var(--accent)] shadow-[var(--shadow-pop)] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--accent-ring)]"
    >
      <MessageCircleQuestion className="size-3.5" aria-hidden="true" />
      {readerCopy.selectionAsk.ask}
    </button>,
    document.body,
  );
}

export default SelectionAsk;
