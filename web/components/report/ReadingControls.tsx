'use client';

import { ChevronDown, ChevronUp, RotateCcw, Search, X } from 'lucide-react';
import {
  useCallback, useEffect, useRef, useState, type KeyboardEvent, type RefObject,
} from 'react';

import { cn } from '@/lib/cn';
import { fill } from '@/lib/copy';
import { readerCopy } from '@/lib/copy.reader';
import {
  clearFindHighlights,
  createFindHighlighter,
  findMatches,
  normalizeFindQuery,
  type FindHighlighter,
  type FindOutcome,
} from '@/lib/reportFind';
import {
  applyReaderPrefs,
  attachScrollMemory,
  DEFAULT_READER_PREFS,
  loadReaderPrefs,
  READER_FONT_SIZES,
  READER_LINE_HEIGHTS,
  READER_WIDTHS,
  restoreScrollPosition,
  saveReaderPrefs,
  type ReaderPrefs,
  type ReaderScrollView,
} from '@/lib/readingPrefs';

/**
 * 阅读工具条（WP reading）：报告内查找 + 排版偏好 + tabs 视图的阅读位置记忆。
 *
 * **为什么单独一个 next/dynamic chunk**：`/[symbol]` 首屏预算只剩几 kB
 * （`scripts/check-bundle.mjs` 的 250 kB 门禁）。工具条只有正在读长文的人才需要，
 * 所以它与 `ReadingView` 一样住在 async chunk 里，由 `ReportPanel` 用
 * `next/dynamic` 懒加载（`web/tests/reading-experience.test.tsx` 有源码级断言）。
 *
 * **为什么排版偏好状态住在这里而不是 `ReportPanel`**：`ReportPanel` 属于首屏
 * 共享 chunk，把偏好档位表、CSS 变量映射与 localStorage 读写搬进去等于给首屏
 * 加重量；而工具条本来就随报告渲染，状态放这里既不额外下载也不多一层 prop 链。
 *
 * **绝不劫持浏览器 Ctrl/Cmd+F**：本组件只在 `Ctrl/Cmd+Shift+F` 上打开自己的
 * 查找栏，并且从不对「不带 Shift 的组合」调用 `preventDefault()` —— 读长文时
 * 浏览器原生查找（高亮、滚动、跨标签页）是肌肉记忆，被替换掉就是 bug 而不是功能。
 *
 * 滚动位置记忆（tabs 视图）：`targetRef` 是报告正文的滚动容器；`deepLinkActive`
 * 为真（URL 带 `?section` / `?block`）时**不恢复**旧位置，深链优先。全文视图的
 * 滚动容器在 `ReadingView` 内部，由它自己按 view='full' 记。
 */

const EMPTY_OUTCOME: FindOutcome = { query: '', matches: [], truncated: false };

export interface ReadingControlsProps {
  /** 正文滚动容器：查找高亮、排版变量、滚动位置记忆的共同目标。 */
  targetRef: RefObject<HTMLElement | null>;
  /** 当前报告 id —— 换报告时重算查找并按 reportId 分键记滚动位置。 */
  reportId: string;
  view: ReaderScrollView;
  /** `?section` / `?block` 深链在场 ⇒ 不恢复记忆位置（深链优先）。 */
  deepLinkActive?: boolean;
  className?: string;
}

function prefersReducedMotion(): boolean {
  if (typeof window === 'undefined' || typeof window.matchMedia !== 'function') {
    return false;
  }
  return window.matchMedia('(prefers-reduced-motion: reduce)').matches;
}

function scrollBehavior(): ScrollBehavior {
  return prefersReducedMotion() ? 'auto' : 'smooth';
}

/** 命中数为 0 时是「无匹配」；有命中时是 `当前/总数`（截断时总数带 `+`）。 */
function countLabel(result: FindOutcome, active: number): string {
  if (!result.query) return '';
  if (result.matches.length === 0) return readerCopy.controls.findEmpty;
  const total = `${result.matches.length}${result.truncated ? '+' : ''}`;
  return fill(readerCopy.controls.findCount, { current: active + 1, total });
}

export function ReadingControls(props: ReadingControlsProps) {
  const { targetRef, reportId, view, deepLinkActive = false, className } = props;
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState('');
  const [result, setResult] = useState<FindOutcome>(EMPTY_OUTCOME);
  const [active, setActive] = useState(0);
  const [prefs, setPrefs] = useState<ReaderPrefs>(DEFAULT_READER_PREFS);
  const inputRef = useRef<HTMLInputElement | null>(null);
  const triggerRef = useRef<HTMLButtonElement | null>(null);
  const highlighterRef = useRef<FindHighlighter | null>(null);
  const resetKey = `${reportId}:${view}`;

  /* ── 排版偏好：读盘一次，之后每次变更写盘并驱动 CSS 变量 ───────────────────── */
  useEffect(() => {
    setPrefs(loadReaderPrefs());
  }, []);

  useEffect(() => {
    applyReaderPrefs(targetRef.current, prefs);
  }, [prefs, targetRef, resetKey]);

  const updatePrefs = useCallback((next: ReaderPrefs) => {
    setPrefs(next);
    saveReaderPrefs(next);
    applyReaderPrefs(targetRef.current, next);
  }, [targetRef]);

  /* ── 阅读位置记忆（tabs）：深链优先，否则贴回上次位置 ─────────────────────── */
  /**
   * 深链优先只对**深链落到的那一版报告**成立。
   *
   * `deepLinkActive` 来自 URL 的 `?section` / `?block`，换版本后仍然为真；若把它
   * 当成永久开关，「换版本恢复阅读位置」就再也不会发生。这里记住第一次观察到的
   * `reportId:view`：那一版跳过恢复（把滚动所有权让给 `ReportPanel` 的深链
   * effect），其余版本照常按 `reportId + view` 恢复。
   */
  const deepLinkAnchorRef = useRef<string | null>(null);

  useEffect(() => {
    if (view !== 'tabs') return;
    const scroller = targetRef.current;
    if (!scroller) return;
    // 深链离开（URL 不带 ?section/?block）⇒ 下一次深链重新享有优先权。
    if (!deepLinkActive) deepLinkAnchorRef.current = null;
    const anchor = deepLinkAnchorRef.current;
    const ownsDeepLink = deepLinkActive && (anchor === null || anchor === resetKey);
    // 深链优先：只**跳过恢复**，绝不在这里写 `scrollTop` —— 滚动所有权属于
    // `ReportPanel` 的深链 effect（它先同步归零，再在 60ms 后 `scrollIntoView`
    // 到目标块）。本组件是 `next/dynamic` 懒加载的，chunk 到达常常晚于那 60ms；
    // 挂载时若再归零，会把深链刚滚到的块位置清回顶部（AC-41 落地失效）。
    if (ownsDeepLink) deepLinkAnchorRef.current = resetKey;
    else restoreScrollPosition(scroller, reportId, 'tabs');
    return attachScrollMemory(scroller, reportId, 'tabs');
  }, [view, reportId, targetRef, deepLinkActive, resetKey]);

  const clearHighlights = useCallback(() => {
    highlighterRef.current?.clear();
    highlighterRef.current = null;
  }, []);

  const closeFind = useCallback(() => {
    setOpen(false);
    setQuery('');
    setResult(EMPTY_OUTCOME);
    setActive(0);
    clearHighlights();
    triggerRef.current?.focus({ preventScroll: true });
  }, [clearHighlights]);

  /* ── 快捷键：只认 Ctrl/Cmd+Shift+F（原生 Ctrl/Cmd+F 一律让行）──────────────── */
  useEffect(() => {
    const onKeyDown = (event: globalThis.KeyboardEvent) => {
      if (!(event.ctrlKey || event.metaKey) || !event.shiftKey || event.altKey) return;
      if (event.key.toLowerCase() !== 'f') return;
      event.preventDefault();
      setOpen(true);
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, []);

  useEffect(() => {
    if (open) inputRef.current?.focus({ preventScroll: true });
  }, [open]);

  /* ── 查找：查询 / 换报告 / 换视图时重算并画命中 ─────────────────────────────── */
  useEffect(() => {
    if (!open) {
      clearHighlights();
      return;
    }
    let cancelled = false;
    /** @returns 本次是否已经出结果（还没出结果就补跑一帧）。 */
    const run = (): boolean => {
      if (cancelled) return true;
      const root = targetRef.current;
      if (!normalizeFindQuery(query)) {
        setResult(EMPTY_OUTCOME);
        setActive(0);
        clearHighlights();
        return true;
      }
      // 容器还没挂上（全文视图懒加载的中间帧）：下一帧再试。
      if (!root) return false;
      // 回退 `<mark>` 引擎会把文本节点拆成「mark + 文本」，而 `reportFind` 的
      // SKIP_ANCESTOR_SELECTOR 跳过 mark 内文本：上一轮高亮若不清掉，逐字输入时
      // 下一字符会跨节点匹配失败（「直营占」→「直营占比」抖成 0 命中）。每次匹配
      // 都在**干净 DOM** 上进行；原生高亮引擎同样幂等（清注册表后重画）。
      highlighterRef.current?.clear();
      clearFindHighlights(root);
      const outcome = findMatches(root, query);
      setResult(outcome);
      setActive(0);
      const highlighter = highlighterRef.current ?? createFindHighlighter(root);
      highlighterRef.current = highlighter;
      highlighter.render(outcome.matches, 0);
      if (outcome.matches.length > 0) {
        highlighter.scrollTo(outcome.matches, 0, scrollBehavior());
      }
      return outcome.matches.length > 0;
    };
    // 全文视图是懒加载的：切换视图后第一帧可能还取不到正文节点，只在**没拿到
    // 命中**时补跑一次。绝不无条件补跑 —— 无谓的第二轮会重建 `<mark>` 节点，
    // 让「当前命中」的 DOM 身份在两次渲染之间来回换人（读屏器与测试都不稳）。
    if (!run()) {
      const frame = requestAnimationFrame(() => {
        if (!cancelled) run();
      });
      return () => {
        cancelled = true;
        cancelAnimationFrame(frame);
      };
    }
    return () => {
      cancelled = true;
    };
  }, [open, query, resetKey, targetRef, clearHighlights]);

  /** 关闭查找 / 卸载时必须把 DOM 里的命中标记拆干净。 */
  useEffect(() => () => clearHighlights(), [clearHighlights]);

  const step = useCallback(
    (delta: 1 | -1) => {
      const total = result.matches.length;
      if (total === 0) return;
      const next = (active + delta + total) % total;
      setActive(next);
      const highlighter = highlighterRef.current;
      if (!highlighter) return;
      highlighter.render(result.matches, next);
      highlighter.scrollTo(result.matches, next, scrollBehavior());
    },
    [active, result],
  );

  const handleInputKeyDown = useCallback(
    (event: KeyboardEvent<HTMLElement>) => {
      if (event.key === 'Escape') {
        event.preventDefault();
        event.stopPropagation();
        closeFind();
        return;
      }
      if (event.key !== 'Enter') return;
      event.preventDefault();
      step(event.shiftKey ? -1 : 1);
    },
    [closeFind, step],
  );

  return (
    <div
      role="toolbar"
      aria-label={readerCopy.controls.barLabel}
      data-print="hide"
      data-testid="reading-controls"
      data-find-open={open ? 'true' : undefined}
      className={cn(
        'reading-controls flex shrink-0 flex-wrap items-center gap-1.5 px-3 py-1.5',
        className,
      )}
    >
      <button
        ref={triggerRef}
        type="button"
        aria-expanded={open}
        aria-label={readerCopy.controls.findHint}
        title={readerCopy.controls.findHint}
        onClick={() => (open ? closeFind() : setOpen(true))}
        className="inline-flex h-6 shrink-0 items-center gap-1 rounded-[var(--radius-sm)] px-1.5 text-[11px] text-[var(--text-secondary)] hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--accent-ring)]"
      >
        <Search className="size-3.5" aria-hidden="true" />
        {readerCopy.controls.find}
      </button>

      <PrefsGroup
        label={readerCopy.controls.fontSize}
        options={READER_FONT_SIZES}
        value={prefs.fontSize}
        labelOf={(v) => readerCopy.fontSize[v]}
        onChange={(fontSize) => updatePrefs({ ...prefs, fontSize })}
      />
      <PrefsGroup
        label={readerCopy.controls.lineHeight}
        options={READER_LINE_HEIGHTS}
        value={prefs.lineHeight}
        labelOf={(v) => readerCopy.lineHeight[v]}
        onChange={(lineHeight) => updatePrefs({ ...prefs, lineHeight })}
      />
      <PrefsGroup
        label={readerCopy.controls.width}
        options={READER_WIDTHS}
        value={prefs.width}
        labelOf={(v) => readerCopy.width[v]}
        onChange={(width) => updatePrefs({ ...prefs, width })}
      />

      <button
        type="button"
        aria-label={readerCopy.controls.reset}
        title={readerCopy.controls.reset}
        onClick={() => updatePrefs({ ...DEFAULT_READER_PREFS })}
        className="ml-auto inline-flex size-6 shrink-0 items-center justify-center rounded-[var(--radius-sm)] text-[var(--text-tertiary)] hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--accent-ring)]"
      >
        <RotateCcw className="size-3.5" aria-hidden="true" />
      </button>

      {open ? (
        <FindBar
          inputRef={inputRef}
          query={query}
          result={result}
          active={active}
          onQueryChange={setQuery}
          onStep={step}
          onClose={closeFind}
          onKeyDown={handleInputKeyDown}
        />
      ) : null}
    </div>
  );
}

interface FindBarProps {
  inputRef: RefObject<HTMLInputElement | null>;
  query: string;
  result: FindOutcome;
  active: number;
  onQueryChange: (value: string) => void;
  onStep: (delta: 1 | -1) => void;
  onClose: () => void;
  onKeyDown: (event: KeyboardEvent<HTMLElement>) => void;
}

function FindBar(props: FindBarProps) {
  const { inputRef, query, result, active } = props;
  const label = countLabel(result, active);
  const empty = Boolean(result.query) && result.matches.length === 0;
  return (
    <div
      role="search"
      aria-label={readerCopy.controls.findLabel}
      data-testid="reading-find"
      className="flex w-full flex-wrap items-center gap-1 rounded-[var(--radius-sm)] border border-[var(--border-strong)] bg-[var(--bg-surface-1)] px-1.5 py-1"
    >
      <input
        ref={inputRef}
        type="text"
        value={query}
        onChange={(event) => props.onQueryChange(event.target.value)}
        onKeyDown={props.onKeyDown}
        aria-label={readerCopy.controls.findLabel}
        placeholder={readerCopy.controls.findPlaceholder}
        aria-invalid={empty || undefined}
        className="min-w-[120px] flex-1 bg-transparent px-1 text-[12px] text-[var(--text-primary)] outline-none placeholder:text-[var(--text-tertiary)]"
      />
      <span
        role="status"
        aria-live="polite"
        data-testid="reading-find-count"
        className={cn(
          'num whitespace-nowrap px-1 text-[11px]',
          empty ? 'text-[var(--warn)]' : 'text-[var(--text-tertiary)]',
        )}
      >
        {label}
      </span>
      <button
        type="button"
        aria-label={readerCopy.controls.findPrev}
        title={readerCopy.controls.findPrev}
        onClick={() => props.onStep(-1)}
        className="inline-flex size-6 items-center justify-center rounded-[var(--radius-sm)] text-[var(--text-secondary)] hover:bg-[var(--bg-hover)] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--accent-ring)]"
      >
        <ChevronUp className="size-3.5" aria-hidden="true" />
      </button>
      <button
        type="button"
        aria-label={readerCopy.controls.findNext}
        title={readerCopy.controls.findNext}
        onClick={() => props.onStep(1)}
        className="inline-flex size-6 items-center justify-center rounded-[var(--radius-sm)] text-[var(--text-secondary)] hover:bg-[var(--bg-hover)] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--accent-ring)]"
      >
        <ChevronDown className="size-3.5" aria-hidden="true" />
      </button>
      <button
        type="button"
        aria-label={readerCopy.controls.findClose}
        title={readerCopy.controls.findClose}
        onClick={props.onClose}
        className="inline-flex size-6 items-center justify-center rounded-[var(--radius-sm)] text-[var(--text-tertiary)] hover:bg-[var(--bg-hover)] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--accent-ring)]"
      >
        <X className="size-3.5" aria-hidden="true" />
      </button>
      <span className="hidden w-full text-[10px] text-[var(--text-tertiary)] sm:inline">
        {readerCopy.controls.findHintKeys}
      </span>
    </div>
  );
}

interface PrefsGroupProps<T extends string> {
  label: string;
  options: readonly T[];
  value: T;
  labelOf: (value: T) => string;
  onChange: (value: T) => void;
}

function PrefsGroup<T extends string>(props: PrefsGroupProps<T>) {
  return (
    <div
      role="group"
      aria-label={props.label}
      data-testid={`reader-pref-${props.label}`}
      className="inline-flex max-w-full items-center gap-0.5 rounded-[var(--radius-sm)] border border-[var(--border-subtle)] p-0.5"
    >
      <span className="px-1 text-[10px] text-[var(--text-tertiary)]">{props.label}</span>
      {props.options.map((option) => (
        <button
          key={option}
          type="button"
          aria-pressed={props.value === option}
          data-pref-value={option}
          onClick={() => props.onChange(option)}
          className={cn(
            'h-5 rounded-[4px] px-1.5 text-[10.5px] transition-colors',
            'focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--accent-ring)]',
            props.value === option
              ? 'bg-[var(--bg-surface-3)] text-[var(--text-primary)]'
              : 'text-[var(--text-tertiary)] hover:text-[var(--text-primary)]',
          )}
        >
          {props.labelOf(option)}
        </button>
      ))}
    </div>
  );
}

export default ReadingControls;
