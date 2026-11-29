import {
  isPanelKey, type PanelKey,
} from './chartDataset';
import type { MarketSignalKey } from './types';

/** 经典振荡三件的旧名 → 新槽位键（`PANEL_KEYS` 里的名字）。 */
const LEGACY_OSCILLATOR: Record<string, PanelKey | null> = {
  macd: 'macd', rsi: 'rsi14', kdj: 'kdjK',
  // 新目录没有 ATR 线：`atrPercent20` 是波动率百分比，语义不同，不硬凑。
  atr: null, none: null,
};

/** `panels[0]` → 旧 `oscillator` 的反向映射（保留字段的派生只读值）。 */
const PANEL_TO_OSCILLATOR = {
  macd: 'macd', rsi14: 'rsi', kdjK: 'kdj',
} as const;

const CLASSIC_OSCILLATORS = ['macd', 'rsi', 'kdj', 'atr', 'none'] as const;

export type ChartPanel = PanelKey | null;

/** Browser display preferences. URL state and temporary tools stay outside. */
export interface ChartPreferences {
  version: 3;
  main: {
    ma5: boolean;
    ma10: boolean;
    ma20: boolean;
    ma60: boolean;
    ema: boolean;
    boll: boolean;
  };
  volume: boolean;
  /**
   * 最多三个并列副图，首个为主副图；空槽位不占高度。
   * 长度恒为 3（超长截断、缺失补 `null`）。
   */
  panels: [ChartPanel, ChartPanel, ChartPanel];
  /**
   * `panels[0]` 的派生只读值，**刻意保留**：`PricePanel` 的旧降级分支与既有
   * web 用例都读它，删掉会连带打挂既有行为——向后兼容优先于字段整洁（spec §4.5）。
   */
  oscillator: 'macd' | 'rsi' | 'kdj' | 'atr' | 'none' | MarketSignalKey;
  style: 'candlestick' | 'line';
  scale: 'linear' | 'log';
}

export const DEFAULT_CHART_PREFERENCES: ChartPreferences = {
  version: 3,
  main: {
    ma5: true, ma10: false, ma20: true, ma60: true,
    ema: false, boll: false,
  },
  volume: true,
  panels: ['macd', null, null],
  oscillator: 'macd',
  style: 'candlestick',
  scale: 'linear',
};

const STORAGE_KEY_V3 = 'aragon.chart.v3';
/** 迁移源；只读一次，**不回删**，留作回滚（spec §4.5）。 */
const STORAGE_KEY_V2 = 'aragon.chart.v2';
const LEGACY_KEY_V1 = 'aragon.indicators.v1';

function defaults(): ChartPreferences {
  return {
    ...DEFAULT_CHART_PREFERENCES,
    main: { ...DEFAULT_CHART_PREFERENCES.main },
    panels: [...DEFAULT_CHART_PREFERENCES.panels],
  };
}

function parseStored(value: string | null): Record<string, unknown> | null {
  if (value === null) return null;
  try {
    const parsed: unknown = JSON.parse(value);
    return parsed && typeof parsed === 'object' && !Array.isArray(parsed)
      ? parsed as Record<string, unknown> : null;
  } catch {
    return null;
  }
}

/** 槽位白名单：不在 `PANEL_KEYS` 里的项置 `null`，不整份回落。 */
function normalizePanels(value: unknown): [ChartPanel, ChartPanel, ChartPanel] {
  const source = Array.isArray(value) ? value : [];
  const slots = [0, 1, 2].map(index => {
    const item = source[index];
    return isPanelKey(item) ? item : null;
  });
  return [slots[0]!, slots[1]!, slots[2]!];
}

/** `panels[0]` 的派生只读值；`null` 槽位写 `'none'`。 */
function deriveOscillator(panel: ChartPanel): ChartPreferences['oscillator'] {
  if (panel === null) return 'none';
  const mapped = PANEL_TO_OSCILLATOR[panel as keyof typeof PANEL_TO_OSCILLATOR];
  return mapped ?? (panel as MarketSignalKey);
}

/**
 * 单值 `oscillator` → 槽位。
 *
 * 返回 `undefined` 表示「这个单值不指向任何槽位，别动现有槽位」——`atr` 就是
 * 这种情况；返回 `null` 表示明确关闭副图（`none`）。
 */
function oscillatorPanel(oscillator: string): PanelKey | null | undefined {
  if (Object.hasOwn(LEGACY_OSCILLATOR, oscillator)) {
    return LEGACY_OSCILLATOR[oscillator] ?? null;
  }
  return isPanelKey(oscillator) ? oscillator : undefined;
}

function isStoredOscillator(
  value: unknown,
): value is ChartPreferences['oscillator'] {
  return typeof value === 'string'
    && (CLASSIC_OSCILLATORS.includes(
      value as (typeof CLASSIC_OSCILLATORS)[number],
    ) || isPanelKey(value));
}

/** 公共字段：主图开关、成交量、图形与坐标。 */
function parseCommon(
  result: ChartPreferences, stored: Record<string, unknown>,
): void {
  const main = stored.main as Record<string, unknown> | undefined;
  for (const key of Object.keys(result.main) as
    Array<keyof ChartPreferences['main']>) {
    if (typeof main?.[key] === 'boolean') result.main[key] = main[key];
  }
  if (typeof stored.volume === 'boolean') result.volume = stored.volume;
  if (['candlestick', 'line'].includes(String(stored.style))) {
    result.style = stored.style as ChartPreferences['style'];
  }
  if (['linear', 'log'].includes(String(stored.scale))) {
    result.scale = stored.scale as ChartPreferences['scale'];
  }
}

/** v3 载荷：**槽位权威**，`oscillator` 一律由 `panels[0]` 派生。 */
function parseV3(stored: Record<string, unknown>): ChartPreferences {
  const result = defaults();
  parseCommon(result, stored);
  result.panels = normalizePanels(stored.panels);
  result.oscillator = deriveOscillator(result.panels[0]);
  return result;
}

/** 旧载荷（v2 键、v1 迁移）：**单值权威**，槽位由它派生。 */
function parseLegacy(stored: Record<string, unknown>): ChartPreferences {
  const result = defaults();
  parseCommon(result, stored);
  const oscillator = isStoredOscillator(stored.oscillator)
    ? stored.oscillator : 'macd';
  const panel = oscillatorPanel(String(oscillator));
  result.panels = [panel ?? 'macd', null, null];
  if (panel === null) result.panels = [null, null, null];
  result.oscillator = oscillator;
  return result;
}

/** v2 的单值 `oscillator` → v3 的 `panels[0]`，其余槽位留空（spec §4.5 完整映射）。 */
export function migrateV2ToV3(
  stored: Record<string, unknown>,
): ChartPreferences {
  return parseLegacy(stored);
}

/** Read after mount; unavailable storage and malformed values use defaults. */
export function loadChartPreferences(): ChartPreferences {
  if (typeof window === 'undefined') return defaults();
  try {
    const current = parseStored(window.localStorage.getItem(STORAGE_KEY_V3));
    if (current?.version === 3) return parseV3(current);
    const previous = parseStored(window.localStorage.getItem(STORAGE_KEY_V2));
    // v2 键里也可能躺着 `version: 3` 的载荷（旧调用点用当前常量写这个键），
    // 一律按旧通道处理：那边只有单值字段是权威。
    if (previous && (previous.version === 2 || previous.version === 3)) {
      const migrated = parseLegacy(previous);
      saveChartPreferences(migrated);
      return migrated;
    }
    if (current?.version != null || previous?.version != null) {
      // 版本号存在但不认识 ⇒ 保守回落默认，且**不改写**存储（保留现场）。
      return defaults();
    }
    const legacy = parseStored(window.localStorage.getItem(LEGACY_KEY_V1));
    if (!legacy) return defaults();
    const migrated = parseLegacy({
      version: 3, main: legacy, volume: legacy.volume,
    });
    saveChartPreferences(migrated);
    return migrated;
  } catch {
    return defaults();
  }
}

/**
 * 写入前把 `oscillator` 与 `panels[0]` 对齐。
 *
 * 通过条件 8 要求 `oscillator` 是槽位的派生值，而既有调用点仍会直接改单值
 * 字段。这里做一次协调，让存储里的两份表示永远一致——否则「显示 A、存储 B」
 * 会在下次刷新时凭空冒出来。
 */
export function reconcilePreferences(
  settings: ChartPreferences,
): ChartPreferences {
  const panels = activePanels(settings);
  return { ...settings, panels, oscillator: deriveOscillator(panels[0]) };
}

/**
 * Persist explicit changes; private browsing failures do not block charts.
 *
 * 同时写一份 v2 形状的镜像：既有入口（`loadIndicators` / `saveIndicators` 的
 * 兼容包装）与旧用例仍读 `aragon.chart.v2`，双写让两条路径看到同一份偏好。
 */
export function saveChartPreferences(settings: ChartPreferences): void {
  const reconciled = reconcilePreferences(settings);
  try {
    window.localStorage.setItem(STORAGE_KEY_V3, JSON.stringify(reconciled));
  } catch {
    // Storage is optional: the current tab still owns the chosen preferences.
  }
  try {
    window.localStorage.setItem(STORAGE_KEY_V2, JSON.stringify({
      ...reconciled, version: 2,
    }));
  } catch {
    // 同上：镜像失败不影响当前标签页。
  }
}

/** 槽位写入的唯一入口：保证单值替换、长度恒为 3、白名单校验。 */
export function setPanel(
  settings: ChartPreferences, index: 0 | 1 | 2, panel: ChartPanel,
): ChartPreferences {
  const panels = [...settings.panels] as [ChartPanel, ChartPanel, ChartPanel];
  panels[index] = isPanelKey(panel) ? panel : null;
  return {
    ...settings,
    panels,
    oscillator: deriveOscillator(panels[0]),
  };
}

/** 设置面板改单值时的唯一入口：**同时**写 `panels[0]`。 */
export function setOscillator(
  settings: ChartPreferences, oscillator: ChartPreferences['oscillator'],
): ChartPreferences {
  const panel = oscillatorPanel(String(oscillator));
  if (panel === undefined) return { ...settings, oscillator };
  const panels: [ChartPanel, ChartPanel, ChartPanel] = [
    panel, settings.panels[1], settings.panels[2],
  ];
  return { ...settings, panels, oscillator };
}

/**
 * 生效槽位：把旧 `oscillator` 单值的改动协调进 `panels[0]`。
 *
 * 既有调用点（`{...DEFAULT_CHART_PREFERENCES, oscillator: 'cmf20'}`）只改单值
 * 字段，不做这一步协调就会「显示 A、存储 B」——正是通过条件 8 要避免的回归。
 * `atr` 不指向任何槽位，因此不改动现有槽位。
 */
export function activePanels(
  settings: ChartPreferences,
): [ChartPanel, ChartPanel, ChartPanel] {
  const panels = normalizePanels(settings.panels);
  const legacy = oscillatorPanel(String(settings.oscillator));
  if (legacy === undefined) return panels;
  if (legacy === panels[0]) return panels;
  return [legacy, panels[1], panels[2]];
}
