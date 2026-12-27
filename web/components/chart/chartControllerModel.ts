/**
 * `ChartController` 的类型与纯函数层。
 *
 * 为什么单独成文件：控制器本体（pane 生命周期、事件订阅、渲染调度）已经接近
 * 单文件 800 行的上限（spec §二 / AC-A36）。这里收走**没有 `this` 依赖**的
 * 部分——pane 命名与槽位映射、视口/轴域计算的入参形态、取值与取列——于是
 * 控制器只留下"谁来调、什么时候调"。
 *
 * 本模块不持有任何状态、不 import `lightweight-charts` 的运行时导出（只有
 * 类型），因此可以被任何测试直接引用而不需要建 chart。
 */

import type {
  AutoscaleInfo, IChartApi, IPriceLine, ISeriesApi, MouseEventParams,
  SeriesType, Time,
} from 'lightweight-charts';

import type {
  ChartDataset, ChartSelection, ChartTool, PanelKey,
} from '@/lib/chartDataset';
import type { ChartPreferences } from '@/lib/chartPreferences';
import { activePanels } from '@/lib/chartPreferences';
import {
  isMarketSignal, marketSignalRange, MARKET_SIGNALS,
} from '@/lib/marketSignals';
import {
  isReusedKey, isStudioKey, panelSeries, studioDefinition, studioReferences,
} from '@/lib/indicatorStudio';
import type { ChartPaneCapture } from '@/lib/chartExport';

export type PaneName = 'main' | 'volume' | 'oscillator' | 'oscillator2' | 'oscillator3';
/**
 * 三个并列副图位的 pane 名，下标与 `ChartPreferences.panels` 一一对应。
 * 首个沿用旧名 `oscillator`：DOM 类名、e2e 选择器与既有用例都锚在它上面。
 */
export const SLOT_PANES = ['oscillator', 'oscillator2', 'oscillator3'] as const;
/** 副图槽位下标（0–2）；`main` / `volume` 不属于任何槽位。 */
export type SlotIndex = 0 | 1 | 2;
export type Series = ISeriesApi<SeriesType>;
export interface Range { from: number; to: number }
export interface Pane {
  name: PaneName;
  container: HTMLElement;
  chart: IChartApi;
  series: Map<string, Series>;
  references: Map<string, IPriceLine[]>;
  carrier: ISeriesApi<'Line'>;
  guide: HTMLDivElement;
  rangeListener: (range: Range | null) => void;
  crosshairListener: (event: MouseEventParams<Time>) => void;
  pointerListener: (event: PointerEvent) => void;
  pointerHost: HTMLElement;
}
export interface ChartRuntime {
  datasetVersion?: number;
  viewport: Range | null;
  selection: ChartSelection;
  selectionTs?: number;
  leftTs?: number;
  leftOffset?: number;
  rightTs?: number;
  rightOffset?: number;
  followsLatest?: boolean;
  tool: ChartTool;
}
export interface ControllerOptions {
  /** 缺省的容器即「这个槽位没有 DOM 宿主」，对应 pane 不创建。 */
  containers: Partial<Record<PaneName, HTMLElement>>;
  initialSettings: ChartPreferences;
  onSelection: (selection: ChartSelection) => void;
  onViewport?: (range: Range) => void;
  onMessage?: (message: string) => void;
}
export interface ChartControllerApi {
  setDataset: (dataset: ChartDataset) => void;
  applySettings: (settings: ChartPreferences) => void;
  setTool: (tool: ChartTool) => void;
  setGesturing: (active: boolean) => void;
  setSelection: (index: number | null,
    origin: ChartSelection['origin']) => void;
  releasePointer: () => void;
  setViewport: (range: Range) => void;
  zoom: (factor: number) => void;
  fit: () => void;
  latest: () => void;
  locate: (index: number) => void;
  coordinateToIndex: (target: HTMLElement, clientX: number,
    clamp?: boolean, clientY?: number) => number | null;
  snapshotRuntime: () => ChartRuntime;
  restoreRuntime: (runtime: ChartRuntime) => void;
  capturePanes: () => ChartPaneCapture[];
  /**
   * 固定轴域：忽略数据范围，超出的点被裁剪而不是把线压扁（spec §14.3 / R13）。
   *
   * `slot` 省略时作用于**当前交互的槽位**（没有交互过则为首个副图位）；
   * 三副图并看时必须逐个推进，否则只有一张图拿到固定刻度（`A13`）。
   * 传 `null` 表示**清除**该槽位的固定域，交还数据自适应——切换槽位时必需，
   * 否则上一项指标的轴域会残留到新指标上。
   */
  setDomain: (domain: [number, number] | null, slot?: SlotIndex) => void;
  /** 参考线：与网格同一次 clear→draw 周期内绘制，不新建图层（R14）。 */
  setReferences: (refs: { value: number; label: string }[], slot?: SlotIndex) => void;
  refreshTheme: () => void;
  destroy: () => void;
}

const OSCILLATORS: Record<string, string[]> = {
  macd: ['macd', 'macdSignal', 'macdHistogram'], rsi: ['rsi14'],
  kdj: ['kdjK', 'kdjD', 'kdjJ'], atr: ['atr14'], none: [],
};

export function rangesEqual(a: Range | null, b: Range | null): boolean {
  return Boolean(a && b && Math.abs(a.from - b.from) <= 1e-6
    && Math.abs(a.to - b.to) <= 1e-6);
}

/** 三槽位数组逐项相等；`null` 与缺省视为同义。 */
export function slotsEqual(
  a: readonly (string | null)[] | undefined,
  b: readonly (string | null)[] | undefined,
): boolean {
  const left = a ?? [], right = b ?? [];
  return left.length === right.length
    && left.every((item, index) => (item ?? null) === (right[index] ?? null));
}

/** 生效槽位里非空的那些 → 它们的 pane 名（spec §4.5 的三个并列副图）。 */
export function slotPanesOf(settings: ChartPreferences): PaneName[] {
  return activePanels(settings).flatMap((panel, position) => {
    // 旧 `atr` 不映射到任何槽位（新目录无 ATR 线），但它是 v2 的合法单值，
    // 仍应保留原来的 atr14 副图，不能让老用户升级后凭空少一张图。
    const legacyAtr = position === 0 && panel === null
      && settings.oscillator === 'atr';
    return panel !== null || legacyAtr ? [SLOT_PANES[position]!] : [];
  });
}

/** pane 名 → 槽位下标；`main` / `volume` 返回 -1。 */
export function slotIndexFor(name: PaneName): number {
  return (SLOT_PANES as readonly string[]).indexOf(name);
}

/** 槽位当前生效的指标；空槽位返回 `null`。 */
export function panelAtOf(settings: ChartPreferences, slot: number): PanelKey | null {
  return activePanels(settings)[slot] ?? null;
}

/**
 * 一个槽位要画的列。
 *
 * 统计线一条、经典振荡展开成它自己的那组列。`activePanels()` 已把旧
 * `oscillator` 单值协调进 `panels[0]`，因此既有「单值切副图」的调用点与
 * 三槽位走同一条路径，行为不会分叉。
 */
export function slotKeysOf(settings: ChartPreferences, slot: number): string[] {
  const panel = panelAtOf(settings, slot);
  if (panel === null) {
    return slot === 0 && settings.oscillator === 'atr' ? ['atr14'] : [];
  }
  if (isStudioKey(panel)) return [panel];
  if (panel === 'macd') return ['macd', 'macdSignal', 'macdHistogram'];
  if (panel === 'kdjK') return ['kdjK', 'kdjD', 'kdjJ'];
  return [panel];
}

/** 一个 pane 要画的全部列：主图按偏好展开，副图按槽位映射。 */
export function keysForPane(settings: ChartPreferences, name: PaneName): string[] {
  if (name === 'volume') return ['volume', 'volumeMa5', 'volumeMa10'];
  const slot = slotIndexFor(name);
  if (slot >= 0) return slotKeysOf(settings, slot);
  const keys: string[] = [settings.style];
  Object.entries(settings.main).forEach(([key, enabled]) => {
    if (!enabled) return;
    if (key === 'ema') keys.push('ema12', 'ema26');
    else if (key === 'boll') {
      keys.push('bollUpper', 'bollMiddle', 'bollLower');
    }
    else keys.push(key);
  });
  return keys;
}

/** 某列的全序列（缺位补 `null`，不跳过，否则横轴对不齐）。 */
export function valuesOf(dataset: ChartDataset | null, key: string): (number | null)[] {
  if (!dataset) return [];
  if (isStudioKey(key)) {
    // 复用六项在旧服务上只由 `marketSignals` 提供，必须走同一条回退链
    // （`panelSeries`），否则同一指标在新旧服务上会表现不一致。
    return panelSeries(dataset.chart, dataset.studio, key);
  }
  if (isMarketSignal(key)) return dataset.chart.marketSignals?.series[key] ?? [];
  if (key === 'volume') return dataset.bars.map((bar) => bar.v);
  if (key === 'line' || key === 'candlestick') {
    return dataset.bars.map((bar) => bar.c);
  }
  const fields = dataset.indicators as unknown as
    Record<string, (number | null)[]>;
  return fields[key] ?? dataset.bars.map(() => null);
}

/** 某列在某个下标处的值；缺位返回 `null`。 */
export function valueAtOf(dataset: ChartDataset | null, key: string,
  index: number): number | null {
  if (!dataset) return null;
  if (isStudioKey(key)) {
    return panelSeries(dataset.chart, dataset.studio, key)[index] ?? null;
  }
  if (isMarketSignal(key)) return dataset.chart.marketSignals?.series[key][index] ?? null;
  const bar = dataset.bars[index];
  if (key === 'volume') return bar?.v ?? null;
  if (key === 'line' || key === 'candlestick') return bar?.c ?? null;
  const fields = dataset.indicators as unknown as
    Record<string, (number | null)[]>;
  return fields[key]?.[index] ?? null;
}

/** `paneAxisRange` 的入参：把控制器里读到的四个状态显式传进来。 */
export interface PaneAxisInput {
  paneName: PaneName;
  settings: ChartPreferences;
  dataset: ChartDataset | null;
  viewport: Range | null;
  /** 槽位级固定轴域（呈现模型推来的），key 为槽位下标。 */
  slotDomains: Map<number, [number, number]>;
}

/** 时间轴上的 `[from, to)` 窗口：域外点不参与 min/max。 */
function windowSlice(input: PaneAxisInput): { from: number; to: number } {
  const from = Math.max(0, Math.floor(input.viewport?.from ?? 0));
  const to = Math.min(input.dataset?.bars.length ?? 0,
    Math.ceil(input.viewport?.to ?? Infinity) + 1);
  return { from, to };
}

/** 该 pane 的固定轴域（若有）：统计线取目录边界，市场信号取信号定义的域。 */
function fixedRange(input: PaneAxisInput, min: number, max: number): [number, number] | null {
  const { settings, dataset, paneName } = input;
  const keys = keysForPane(settings, paneName);
  const slot = slotIndexFor(paneName);
  const studioKey = keys.find(
    (key): key is PanelKey => isStudioKey(key) && !isReusedKey(dataset?.chart, key),
  );
  if (slot >= 0 && studioKey) {
    // 固定轴：线的高低必须能横向比较，不让每条线自己缩放到满屏（spec §4.5）。
    const definition = studioDefinition(dataset?.chart, studioKey);
    if (definition) {
      return [definition.min ?? (min < 0 ? min : 0),
        definition.max ?? (max > 0 ? max : 1)];
    }
  }
  const panel = slot >= 0 ? panelAtOf(settings, slot) : null;
  if (panel !== null && isMarketSignal(panel)) {
    const range = marketSignalRange(panel, min, max);
    return [range.minValue, range.maxValue];
  }
  return null;
}

/** 无固定域时的自适应下限：零轴类副图必须钉住基线，否则形状会骗人。 */
function adaptiveBounds(input: PaneAxisInput, min: number, max: number): [number, number] {
  const { settings, paneName } = input;
  const slot = slotIndexFor(paneName);
  const panel = slot >= 0 ? panelAtOf(settings, slot) : null;
  if (paneName === 'volume' || panel === 'rsi14') min = 0;
  if (panel === 'kdjK') {
    min = Math.min(min, 20); max = Math.max(max, 80);
  } else if (slot >= 0 && panel === null && settings.oscillator === 'atr') {
    min = 0;
  } else if (slot >= 0) {
    min = Math.min(min, 0); max = Math.max(max, 0);
  }
  return [min, max];
}

/** 一个 pane 的右轴域：固定域优先，其次数据自适应。 */
export function paneAxisRange(input: PaneAxisInput): AutoscaleInfo | null {
  // 呈现模型推来的固定轴域**先于任何数据判断**：目录决定轴域，数据只决定点
  // 落在哪里（spec §14.3 规则 1）。放在「无有效值 → null」之后，会让整段
  // 全空或短历史的副图丢掉固定刻度，正好丢在最需要它的时候。
  const pushedSlot = slotIndexFor(input.paneName);
  const pushedDomain = pushedSlot >= 0
    ? input.slotDomains.get(pushedSlot) : undefined;
  if (pushedDomain) {
    return {
      priceRange: { minValue: pushedDomain[0], maxValue: pushedDomain[1] },
    };
  }
  const { from, to } = windowSlice(input);
  const values = keysForPane(input.settings, input.paneName)
    .flatMap((key) => valuesOf(input.dataset, key).slice(from, to)
      .filter((v): v is number => v !== null));
  if (!values.length) return null;
  let min = Math.min(...values), max = Math.max(...values);
  const fixed = fixedRange(input, min, max);
  if (fixed) return { priceRange: { minValue: fixed[0], maxValue: fixed[1] } };
  [min, max] = adaptiveBounds(input, min, max);
  return { priceRange: { minValue: min, maxValue: min === max && max === 0 ? 1 : max } };
}

/** 经典振荡展开成多列时用：`{'macd': [...], ...}` 的取值入口。 */
export function oscillatorKeys(name: string): string[] {
  return OSCILLATORS[name] ?? [];
}

/** 参考线的固定刻度（经典振荡 + macd 零轴）。 */
export const CLASSIC_REFERENCE_LEVELS: Record<string, number[]> = {
  rsi14: [30, 70], kdjK: [20, 80], macd: [0],
};

/** 一个 pane 的绘制列里的市场信号参考线（没有则 undefined）。 */
export function signalReferenceOf(key: string): number | undefined {
  return isMarketSignal(key) ? MARKET_SIGNALS[key].reference : undefined;
}

/** 一个 pane 的绘制列里的统计线参考线（没有则 undefined）。 */
export function studioReferenceListOf(dataset: ChartDataset | null,
  key: string): number[] | undefined {
  const definition = isStudioKey(key) ? studioDefinition(dataset?.chart, key) : undefined;
  return definition ? studioReferences(definition) : undefined;
}
