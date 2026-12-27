/**
 * UI state only — never business data (§10.2). Layout, selection, theme and the
 * source drawer live here because they are view concerns; server data belongs to
 * TanStack Query so there is exactly one cache.
 */

'use client';

import { create } from 'zustand';

import {
  DEFAULT_LAYOUT,
  type LayoutState,
  loadLayout,
  saveLayout,
  type LayoutPreset,
} from './layout';
import { applyTheme, readTheme, writeTheme, type ThemeMode } from './theme';

export type { ThemeMode } from './theme';

/**
 * 选中的正文片段，等 `AskPanel` 把它写进输入框（一次预填 = 一条记录）。
 *
 * 为什么带 `reportId`：片段来自哪一版报告必须能核对 —— 换了报告版本之后，
 * 上一份报告的草稿不能被另一份吃掉。
 */
export interface AskPrefill {
  reportId: string;
  /** 已净化的片段文本（截断上限在 `SelectionAsk`）。 */
  snippet: string;
  /** 递增序号：同一片段连续选两次也算两次新预填。 */
  token: number;
}

/**
 * 预填序号：模块级单调递增，跨 `prefillAsk` 调用只增不减。
 *
 * 为什么不是 `(askPrefill?.token ?? 0) + 1`：`consumeAskPrefill` 会把
 * `askPrefill` 置空，下一次自增又从 1 开始；而 `AskPanel` 用 token 去重
 * （`lastPrefillToken.current === askPrefill.token` 即 return），于是同一次
 * 挂载里会出现「第 1 次成功、第 2 次静默丢失、第 3 次成功」。计数器独立于
 * 被清空的 `askPrefill`，保证每次预填都是一个新序号。
 */
let prefillSequence = 0;

interface SourceDrawerState {
  open: boolean;
  activeSourceId: string | null;
}

interface UiState {
  selectedInstrumentId: string | null;
  activeReportId: string | null;
  layout: LayoutState;
  /** User pressed "collapse rail" — independent of the responsive breakpoint. */
  railCollapsedByUser: boolean;
  theme: ThemeMode;
  resolvedTheme: 'dark' | 'light';
  sourceDrawer: SourceDrawerState;
  commandPaletteOpen: boolean;
  klineDrawerOpen: boolean;
  assistantOpen: boolean;
  setAssistantOpen: (open: boolean) => void;
  /**
   * 选中正文后的「追问片段」预填（WP reading ④）。
   *
   * 为什么走 store 而不是 prop 链：`AskPanel` 是 `ReportPanel` 下 `next/dynamic`
   * 的懒加载组件，草稿状态住在 `useAskConversation` 里；把片段穿过
   * `ReportPanel → ReportAssistant → AskPanel` 三层 props 只会给每次新增片段
   * 再加一条链。这里只放「待消费的一次预填」，绝不保存业务数据。
   */
  askPrefill: AskPrefill | null;
  /** 写入一次预填请求；`token` 自增，保证同文本连续两次也能被消费到。 */
  prefillAsk: (prefill: { reportId: string; snippet: string }) => void;
  /** 消费（清空）预填请求 —— 只有 `AskPanel` 在把片段写进草稿之后调用。 */
  consumeAskPrefill: () => void;
  /** The generation card is minimised to its header row. */
  overlayCollapsed: boolean;
  chartFocus: { from: string; to: string } | null;
  setSelectedInstrument: (id: string | null) => void;
  setActiveReport: (id: string | null) => void;
  setLayout: (layout: LayoutState) => void;
  patchLayout: (patch: Partial<LayoutState>) => void;
  setPreset: (preset: LayoutPreset) => void;
  resetLayout: () => void;
  hydrateLayout: () => void;
  toggleRailCollapsed: (collapsed?: boolean) => void;
  setTheme: (theme: ThemeMode) => void;
  hydrateTheme: () => void;
  toggleTheme: () => void;
  syncSystemTheme: () => void;
  openSourceDrawer: (sourceId?: string | null) => void;
  closeSourceDrawer: () => void;
  toggleCommandPalette: (open?: boolean) => void;
  setOverlayCollapsed: (collapsed: boolean) => void;
  setKlineDrawer: (open: boolean) => void;
  focusChartRange: (from: string, to: string) => void;
  clearChartFocus: () => void;
}

export const useUiStore = create<UiState>((set, get) => ({
  selectedInstrumentId: null,
  activeReportId: null,
  layout: DEFAULT_LAYOUT,
  railCollapsedByUser: false,
  theme: 'dark',
  resolvedTheme: 'dark',
  sourceDrawer: { open: false, activeSourceId: null },
  commandPaletteOpen: false,
  klineDrawerOpen: false,
  assistantOpen: false,
  setAssistantOpen: (assistantOpen) => set({ assistantOpen }),
  overlayCollapsed: false,
  chartFocus: null,

  askPrefill: null,
  prefillAsk: ({ reportId, snippet }) => {
    const trimmed = snippet.trim();
    if (!reportId || !trimmed) return;
    const token = (prefillSequence += 1);
    set({ askPrefill: { reportId, snippet: trimmed, token } });
  },
  consumeAskPrefill: () => {
    if (get().askPrefill === null) return;
    set({ askPrefill: null });
  },

  setSelectedInstrument: (id) => set({ selectedInstrumentId: id }),
  setActiveReport: (id) => set({ activeReportId: id }),

  setLayout: (layout) => {
    set({ layout });
    saveLayout(layout);
  },
  patchLayout: (patch) => {
    const next = { ...get().layout, ...patch };
    set({ layout: next });
    saveLayout(next);
  },
  setPreset: (preset) => {
    const next = { ...get().layout, preset };
    set({ layout: next });
    saveLayout(next);
  },
  resetLayout: () => {
    set({ layout: DEFAULT_LAYOUT });
    saveLayout(DEFAULT_LAYOUT);
  },
  hydrateLayout: () => set({ layout: loadLayout() }),
  toggleRailCollapsed: (collapsed) =>
    set((state) => ({ railCollapsedByUser: collapsed ?? !state.railCollapsedByUser })),

  // Theme has exactly one writer: this action persists *and* applies, so the
  // bootstrap script, the palette and the hotkey can never disagree (§6.3).
  setTheme: (theme) => set({ theme, resolvedTheme: writeTheme(theme) }),
  hydrateTheme: () => {
    const theme = readTheme();
    set({ theme, resolvedTheme: applyTheme(theme) });
  },
  toggleTheme: () => {
    const state = get();
    state.setTheme(state.resolvedTheme === 'dark' ? 'light' : 'dark');
  },
  syncSystemTheme: () => {
    if (get().theme === 'system') set({ resolvedTheme: applyTheme('system') });
  },

  openSourceDrawer: (sourceId = null) =>
    set({ sourceDrawer: { open: true, activeSourceId: sourceId } }),
  closeSourceDrawer: () => set({ sourceDrawer: { open: false, activeSourceId: null } }),

  toggleCommandPalette: (open) =>
    set((state) => ({ commandPaletteOpen: open ?? !state.commandPaletteOpen })),
  setOverlayCollapsed: (overlayCollapsed) => set({ overlayCollapsed }),
  setKlineDrawer: (klineDrawerOpen) => set({ klineDrawerOpen }),

  focusChartRange: (from, to) => set({ chartFocus: { from, to } }),
  clearChartFocus: () => set({ chartFocus: null }),
}));

/** SSR-safe selector for the widths a component needs. */
export const selectLayout = (state: UiState): LayoutState => state.layout;
