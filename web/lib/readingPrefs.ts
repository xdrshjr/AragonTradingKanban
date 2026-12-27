'use client';

/**
 * 阅读排版偏好与阅读位置记忆 —— `reader-prefs` 契约的唯一真源。
 *
 * 契约（跨工作包共享，不得改名或改形状）：
 * - localStorage 键 `aragon.reader.prefs.v1`，形状
 *   `{ fontSize: 'sm'|'md'|'lg'|'xl', lineHeight: 'compact'|'normal'|'loose',
 *      width: 'narrow'|'normal'|'wide' }`；
 * - 生效方式：在容器上写 CSS 变量 `--report-font-size` / `--report-line-height` /
 *   `--report-max-width`，由 `globals.css` 的 `.report-prose` 消费；
 * - 默认档与改动前的现状逐字一致（15px / 1.8 / 820px），所以"没动过偏好"的读者
 *   看到的是与之前完全相同的排版。
 *
 * 阅读位置记忆（键 `aragon.reader.scroll.v1`）与排版偏好同一份文件，因为两者都是
 * 「阅读会话」的本地状态，且共用一个 localStorage 容错边界。按 reportId + view 分键，
 * 深链（`?section` / `?block`）优先由调用方在恢复前判定，本模块不认识 URL。
 *
 * 为什么所有读写都吞掉 storage 异常并 `console.warn`：隐私模式或存储配额耗尽时
 * `localStorage` 会抛，阅读排版与位置是纯体验增强，绝不能让一条偏好把报告页打崩。
 */

import { readerCopy } from '@/lib/copy.reader';

export const READER_PREFS_KEY = 'aragon.reader.prefs.v1';
export const READER_SCROLL_KEY = 'aragon.reader.scroll.v1';

export type ReaderFontSize = 'sm' | 'md' | 'lg' | 'xl';
export type ReaderLineHeight = 'compact' | 'normal' | 'loose';
export type ReaderWidth = 'narrow' | 'normal' | 'wide';

export interface ReaderPrefs {
  fontSize: ReaderFontSize;
  lineHeight: ReaderLineHeight;
  width: ReaderWidth;
}

export const READER_FONT_SIZES: readonly ReaderFontSize[] = ['sm', 'md', 'lg', 'xl'];
export const READER_LINE_HEIGHTS: readonly ReaderLineHeight[] = ['compact', 'normal', 'loose'];
export const READER_WIDTHS: readonly ReaderWidth[] = ['narrow', 'normal', 'wide'];

export const DEFAULT_READER_PREFS: ReaderPrefs = {
  fontSize: 'md',
  lineHeight: 'normal',
  width: 'normal',
};

/**
 * 档位 → CSS 值。
 *
 * 默认档（md / normal / normal）必须与改前的现状一致：`.report-prose` 的
 * `15px` / `1.8` 与 tabs 视图正文栏的 `820px`。改这一列等于改所有读者的默认版式。
 */
const FONT_SIZE_PX: Record<ReaderFontSize, number> = { sm: 13, md: 15, lg: 17, xl: 19 };
const LINE_HEIGHT_RATIO: Record<ReaderLineHeight, number> = {
  compact: 1.55,
  normal: 1.8,
  loose: 2.1,
};
const MAX_WIDTH_PX: Record<ReaderWidth, number> = {
  narrow: 620,
  normal: 820,
  wide: 1000,
};

/** CSS 变量名。与 `globals.css` 的 `.report-prose` / `.report-measure` 逐字一致。 */
export const READER_CSS_VARS = {
  fontSize: '--report-font-size',
  lineHeight: '--report-line-height',
  maxWidth: '--report-max-width',
} as const;

/**
 * 全文视图外壳宽度（内部变量，不属于跨包契约）。
 *
 * 为什么需要它：全文视图的正文两侧还有 176px 大纲，所以 `--report-max-width`
 * 不能直接当外壳宽度用。默认档（normal）取 900px 以**逐字保持现状**
 * （`ReadingView` 原本就是 `max-w-[900px]`）；`wide` 时才把外壳放宽，
 * 否则在全文视图里调「宽」会看不出变化。
 */
const SHELL_WIDTH_PX: Record<ReaderWidth, number> = { narrow: 840, normal: 900, wide: 1220 };
export const READER_SHELL_VAR = '--report-shell-width';

export type ReaderScrollView = 'tabs' | 'full';

function safeLocalStorage(): Storage | null {
  if (typeof window === 'undefined') return null;
  try {
    return window.localStorage;
  } catch {
    return null;
  }
}

function parseJson(raw: string | null): unknown {
  if (!raw) return null;
  try {
    return JSON.parse(raw) as unknown;
  } catch {
    return null;
  }
}

function pickOption<T extends string>(value: unknown, allowed: readonly T[], fallback: T): T {
  return typeof value === 'string' && (allowed as readonly string[]).includes(value)
    ? (value as T)
    : fallback;
}

/**
 * 把任意来源（localStorage / 未来服务端偏好）的值收敛成合法的 `ReaderPrefs`。
 *
 * 非法字段逐项回落到默认档，而不是整份作废：一个被手工改坏的 `width` 不应该
 * 顺带把用户调好的字号也弄丢。
 */
export function normalizeReaderPrefs(raw: unknown): ReaderPrefs {
  if (!raw || typeof raw !== 'object' || Array.isArray(raw)) return { ...DEFAULT_READER_PREFS };
  const record = raw as Record<string, unknown>;
  return {
    fontSize: pickOption(record.fontSize, READER_FONT_SIZES, DEFAULT_READER_PREFS.fontSize),
    lineHeight: pickOption(record.lineHeight, READER_LINE_HEIGHTS, DEFAULT_READER_PREFS.lineHeight),
    width: pickOption(record.width, READER_WIDTHS, DEFAULT_READER_PREFS.width),
  };
}

/** 偏好 → 三个 CSS 变量值（已是带单位的字符串，可直接 `style.setProperty`）。 */
export function readerPrefsToVars(prefs: ReaderPrefs): Record<keyof typeof READER_CSS_VARS, string> {
  return {
    fontSize: `${FONT_SIZE_PX[prefs.fontSize]}px`,
    lineHeight: String(LINE_HEIGHT_RATIO[prefs.lineHeight]),
    maxWidth: `${MAX_WIDTH_PX[prefs.width]}px`,
  };
}

/** 全文视图外壳宽度值（见 `SHELL_WIDTH_PX`）。 */
export function readerShellWidth(prefs: ReaderPrefs): string {
  return `${SHELL_WIDTH_PX[prefs.width]}px`;
}

/** 读偏好；SSR / 存储不可用 / 内容损坏都返回默认档。 */
export function loadReaderPrefs(storage: Storage | null = safeLocalStorage()): ReaderPrefs {
  if (!storage) return { ...DEFAULT_READER_PREFS };
  let raw: string | null;
  try {
    raw = storage.getItem(READER_PREFS_KEY);
  } catch {
    return { ...DEFAULT_READER_PREFS };
  }
  if (!raw) return { ...DEFAULT_READER_PREFS };
  const parsed = parseJson(raw);
  if (parsed === null && raw.trim() !== 'null') {
    console.warn(readerCopy.storage.prefsCorrupt);
    return { ...DEFAULT_READER_PREFS };
  }
  return normalizeReaderPrefs(parsed);
}

/** 写偏好；写失败只警告，不抛（体验增强不能反过来打断阅读）。 */
export function saveReaderPrefs(
  prefs: ReaderPrefs,
  storage: Storage | null = safeLocalStorage(),
): void {
  if (!storage) return;
  try {
    storage.setItem(READER_PREFS_KEY, JSON.stringify(normalizeReaderPrefs(prefs)));
  } catch (error) {
    console.warn(readerCopy.storage.prefsWriteFailed, error);
  }
}

/**
 * 把偏好写到容器的 CSS 变量上。变量随继承生效，所以传报告滚动容器即可覆盖
 * 两种视图里的每一个 `.report-prose`（以及 `report-measure` 栏宽）。
 */
export function applyReaderPrefs(target: HTMLElement | null, prefs: ReaderPrefs): void {
  if (!target) return;
  const vars = readerPrefsToVars(prefs);
  target.style.setProperty(READER_CSS_VARS.fontSize, vars.fontSize);
  target.style.setProperty(READER_CSS_VARS.lineHeight, vars.lineHeight);
  target.style.setProperty(READER_CSS_VARS.maxWidth, vars.maxWidth);
  target.style.setProperty(READER_SHELL_VAR, readerShellWidth(prefs));
}

/* ── 阅读位置记忆 ──────────────────────────────────────────────────────────── */

interface ScrollEntry {
  top: number;
  /** 最近一次写入的时间戳，用于淘汰最旧的条目（localStorage 是共享配额）。 */
  at: number;
}

type ScrollMap = Record<string, ScrollEntry>;

const MAX_SCROLL_ENTRIES = 40;
/** 滚动停止这么久之后才落盘：滚动过程中每帧写 localStorage 会掉帧。 */
export const SCROLL_SAVE_DELAY_MS = 150;

function scrollEntryKey(reportId: string, view: ReaderScrollView): string {
  return `${view}:${reportId}`;
}

function readScrollMap(storage: Storage | null): ScrollMap {
  if (!storage) return {};
  let raw: string | null;
  try {
    raw = storage.getItem(READER_SCROLL_KEY);
  } catch {
    return {};
  }
  const parsed = parseJson(raw);
  if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) return {};
  const out: ScrollMap = {};
  for (const [key, value] of Object.entries(parsed as Record<string, unknown>)) {
    if (!value || typeof value !== 'object') continue;
    const entry = value as Record<string, unknown>;
    const top = Number(entry.top);
    const at = Number(entry.at);
    if (!Number.isFinite(top) || top < 0) continue;
    out[key] = { top, at: Number.isFinite(at) ? at : 0 };
  }
  return out;
}

function writeScrollMap(map: ScrollMap, storage: Storage | null): void {
  if (!storage) return;
  const entries = Object.entries(map)
    .sort((a, b) => a[1].at - b[1].at)
    .slice(-MAX_SCROLL_ENTRIES);
  try {
    storage.setItem(READER_SCROLL_KEY, JSON.stringify(Object.fromEntries(entries)));
  } catch (error) {
    console.warn(readerCopy.storage.scrollWriteFailed, error);
  }
}

/** 取回某份报告在某个视图下记住的滚动位置；没有记录 / 存储不可用都是 0。 */
export function loadScrollPosition(
  reportId: string,
  view: ReaderScrollView,
  storage: Storage | null = safeLocalStorage(),
): number {
  if (!reportId) return 0;
  const entry = readScrollMap(storage)[scrollEntryKey(reportId, view)];
  return entry && Number.isFinite(entry.top) ? Math.round(entry.top) : 0;
}

/** 记住滚动位置；0 也写（回到顶部同样是一个位置）。 */
export function saveScrollPosition(
  reportId: string,
  view: ReaderScrollView,
  top: number,
  storage: Storage | null = safeLocalStorage(),
): void {
  if (!reportId || !Number.isFinite(top)) return;
  const map = readScrollMap(storage);
  map[scrollEntryKey(reportId, view)] = { top: Math.max(0, Math.round(top)), at: Date.now() };
  writeScrollMap(map, storage);
}

/**
 * 把记住的位置贴回滚动容器；没有记录时归零（换报告不能把上一份的位置留下）。
 *
 * @returns 实际写入的 `scrollTop`（没有记录 / 没有 id 时为 0）。
 */
export function restoreScrollPosition(
  scroller: HTMLElement | null,
  reportId: string,
  view: ReaderScrollView,
  storage: Storage | null = safeLocalStorage(),
): number {
  if (!scroller) return 0;
  const saved = reportId ? loadScrollPosition(reportId, view, storage) : 0;
  scroller.scrollTop = saved;
  return saved;
}

/**
 * 给滚动容器挂「节流保存」的原生监听，返回解除函数（卸载时把最后一次位置落盘）。
 *
 * 为什么用原生 addEventListener 而不是 React 的 onScroll：滚动事件不冒泡，
 * 原生 `passive` 监听不拖累滚动帧；同时全视图（ReadingView 内部滚动）与
 * tabs 视图（ReportPanel 外部滚动）用同一个实现，行为不会分叉。
 */
export function attachScrollMemory(
  scroller: HTMLElement,
  reportId: string,
  view: ReaderScrollView,
  delayMs: number = SCROLL_SAVE_DELAY_MS,
): () => void {
  let timer: ReturnType<typeof setTimeout> | null = null;
  let last = scroller.scrollTop;
  const onScroll = () => {
    last = scroller.scrollTop;
    if (timer) return;
    timer = setTimeout(() => {
      timer = null;
      saveScrollPosition(reportId, view, last);
    }, delayMs);
  };
  scroller.addEventListener('scroll', onScroll, { passive: true });
  return () => {
    scroller.removeEventListener('scroll', onScroll);
    if (timer) {
      clearTimeout(timer);
      timer = null;
      saveScrollPosition(reportId, view, last);
    }
  };
}
