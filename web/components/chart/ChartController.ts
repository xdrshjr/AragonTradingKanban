import {
  ColorType, CrosshairMode, LineStyle, PriceScaleMode, createChart,
  type IChartApi, type IPriceLine, type ISeriesApi, type SeriesType,
  type LogicalRange, type MouseEventParams, type Time,
  type UTCTimestamp, type AutoscaleInfo,
} from 'lightweight-charts';

import type {
  ChartDataset, ChartSelection, ChartTool, PanelKey,
} from '@/lib/chartDataset';
import type { ChartPreferences } from '@/lib/chartPreferences';
import { readChartPalette } from '@/lib/chartPalette';
import { formatVolume, pricePrecision } from '@/lib/chartFormat';
import {
  formatMarketSignal, isMarketSignal, marketSignalRange, MARKET_SIGNALS,
} from '@/lib/marketSignals';
import { activePanels } from '@/lib/chartPreferences';
import {
  formatStudio, isReusedKey, isStudioKey, panelSeries, studioDefinition,
  studioReferences,
} from '@/lib/indicatorStudio';
import { paneCaption } from '@/lib/chartExport';
import { MarketSignalSeries } from './MarketSignalSeries';
import type { ChartPaneCapture } from '@/lib/chartExport';

type PaneName = 'main' | 'volume' | 'oscillator' | 'oscillator2' | 'oscillator3';
/**
 * 三个并列副图位的 pane 名，下标与 `ChartPreferences.panels` 一一对应。
 * 首个沿用旧名 `oscillator`：DOM 类名、e2e 选择器与既有用例都锚在它上面。
 */
const SLOT_PANES = ['oscillator', 'oscillator2', 'oscillator3'] as const;
/** 副图槽位下标（0–2）；`main` / `volume` 不属于任何槽位。 */
export type SlotIndex = 0 | 1 | 2;
type Series = ISeriesApi<SeriesType>;
interface Range { from: number; to: number }
interface Pane {
  name: PaneName;
  container: HTMLElement;
  chart: IChartApi;
  series: Map<string, Series>;
  references: Map<string, IPriceLine[]>;
  carrier: ISeriesApi<'Line'>;
  guide: HTMLDivElement;
  rangeListener: (range: LogicalRange | null) => void;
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

function rangesEqual(a: Range | null, b: Range | null) {
  return Boolean(a && b && Math.abs(a.from - b.from) <= 1e-6
    && Math.abs(a.to - b.to) <= 1e-6);
}

/** 三槽位数组逐项相等；`null` 与缺省视为同义。 */
function slotsEqual(
  a: readonly (string | null)[] | undefined,
  b: readonly (string | null)[] | undefined,
): boolean {
  const left = a ?? [], right = b ?? [];
  return left.length === right.length
    && left.every((item, index) => (item ?? null) === (right[index] ?? null));
}

/** Keeps native chart state separate from PricePanel's data and preferences. */
export function createController(
  options: ControllerOptions,
): ChartControllerApi {
  return new ChartController(options);
}

class ChartController implements ChartControllerApi {
  private panes = new Map<PaneName, Pane>();
  private palette = readChartPalette();
  private dataset: ChartDataset | null = null;
  private settings: ChartPreferences;
  private selection: ChartSelection = { index: null, origin: 'latest' };
  private tool: ChartTool = 'pan';
  private viewport: Range | null = null;
  private pendingRange: Range | null = null;
  private rangeFrame = 0;
  private selectFrame = 0;
  private layoutFrame = 0;
  private pendingSelection: ChartSelection | null = null;
  private pendingClearPane: PaneName | null = null;
  private activePane: PaneName | null = null;
  private inputType = 'mouse';
  private syncing = false;
  private destroyed = false;
  private axisWidth = 72;
  /** 槽位级呈现覆盖：由 `studioPaneModel` 算好后推进来，控制器不自算指标。 */
  private slotDomains = new Map<number, [number, number]>();
  private slotReferences = new Map<number, { value: number; label: string }[]>();
  private observer: ResizeObserver;

  constructor(private options: ControllerOptions) {
    this.settings = options.initialSettings;
    this.observer = new ResizeObserver(() => this.resize());
    this.addPane('main');
    this.reconcilePanes();
    this.resize();
  }

  private axisDate(time: Time) {
    const ts = Number(time);
    const index = this.dataset?.indexByTimestamp.get(ts);
    return index === undefined ? '' : this.dataset!.stats[index]!.periodEnd;
  }

  private addPane(name: PaneName) {
    const container = this.options.containers[name];
    // 没有 DOM 宿主就不建 pane：槽位为空时 DOM 本来就不渲染该副图。
    if (!container) return;
    const axes = this.palette.axes;
    const chart = createChart(container, {
      width: Math.max(1, container.clientWidth),
      height: Math.max(this.paneMinHeight(name), container.clientHeight),
      layout: { ...axes.layout, fontSize: 10,
        background: { type: ColorType.Solid, color: 'transparent' } },
      grid: axes.grid,
      crosshair: { mode: CrosshairMode.Normal,
        vertLine: { ...axes.crosshair.vertLine, visible: false },
        horzLine: axes.crosshair.horzLine },
      rightPriceScale: { minimumWidth: this.axisWidth,
        ...axes.rightPriceScale, scaleMargins: { top: .1, bottom: .08 } },
      leftPriceScale: { visible: false },
      timeScale: { rightOffset: 3, minBarSpacing: .01,
        ...axes.timeScale,
        tickMarkFormatter: (time: Time) => this.axisDate(time) },
      localization: { locale: 'zh-CN',
        timeFormatter: (time: Time) => this.axisDate(time) },
    });
    const carrier = chart.addLineSeries({ priceScaleId: '_carrier',
      color: 'transparent', lineVisible: false, priceLineVisible: false,
      lastValueVisible: false, crosshairMarkerVisible: false,
      autoscaleInfoProvider: () => null });
    chart.priceScale('_carrier').applyOptions({ visible: false });
    const guide = document.createElement('div');
    guide.className = 'chart-shared-crosshair';
    guide.hidden = true; container.appendChild(guide);
    this.registerPane({ name, container, chart, carrier, guide,
      pointerHost: container.parentElement ?? container,
      series: new Map(), references: new Map(), rangeListener: () => {},
      crosshairListener: () => {}, pointerListener: () => {} });
  }

  private registerPane(pane: Pane) {
    pane.rangeListener = (range) => this.queueRange(range);
    pane.crosshairListener = (event) => this.onCrosshair(pane, event);
    pane.pointerListener = (event) => {
      this.activePane = pane.name; this.inputType = event.pointerType;
    };
    pane.chart.timeScale()
      .subscribeVisibleLogicalRangeChange(pane.rangeListener);
    pane.chart.subscribeCrosshairMove(pane.crosshairListener);
    pane.pointerHost.addEventListener('pointermove', pane.pointerListener);
    pane.pointerHost.addEventListener('pointerenter', pane.pointerListener);
    this.observer.observe(pane.container);
    this.panes.set(pane.name, pane);
  }

  private removePane(pane: Pane) {
    this.observer.unobserve(pane.container);
    pane.pointerHost.removeEventListener('pointermove', pane.pointerListener);
    pane.pointerHost.removeEventListener('pointerenter', pane.pointerListener);
    pane.chart.timeScale()
      .unsubscribeVisibleLogicalRangeChange(pane.rangeListener);
    pane.chart.unsubscribeCrosshairMove(pane.crosshairListener);
    pane.guide.remove(); pane.chart.remove();
    this.panes.delete(pane.name);
  }

  private reconcilePanes() {
    const desired: PaneName[] = ['main'];
    if (this.settings.volume) desired.push('volume');
    for (const name of this.slotPanes()) {
      if (this.options.containers[name]) desired.push(name);
    }
    for (const pane of this.panes.values()) {
      if (!desired.includes(pane.name)) this.removePane(pane);
    }
    for (const name of desired) {
      if (!this.panes.has(name)) this.addPane(name);
    }
    const present = desired.filter(name => this.panes.has(name));
    present.forEach((name, index) => this.panes.get(name)!.chart
      .timeScale().applyOptions({ visible: index === present.length - 1 }));
  }

  /** 生效槽位里非空的那些 → 它们的 pane 名（spec §4.5 的三个并列副图）。 */
  private slotPanes(): PaneName[] {
    return activePanels(this.settings).flatMap((panel, position) => {
      // 旧 `atr` 不映射到任何槽位（新目录无 ATR 线），但它是 v2 的合法单值，
      // 仍应保留原来的 atr14 副图，不能让老用户升级后凭空少一张图。
      const legacyAtr = position === 0 && panel === null
        && this.settings.oscillator === 'atr';
      return panel !== null || legacyAtr ? [SLOT_PANES[position]!] : [];
    });
  }

  /** pane → 槽位下标；`main` / `volume` 返回 -1。 */
  private slotIndex(pane: Pane): number {
    return (SLOT_PANES as readonly string[]).indexOf(pane.name);
  }

  private panelAt(slot: number): PanelKey | null {
    return activePanels(this.settings)[slot] ?? null;
  }

  /**
   * 一个槽位要画的列。
   *
   * 统计线一条、经典振荡展开成它自己的那组列。`activePanels()` 已把旧
   * `oscillator` 单值协调进 `panels[0]`，因此既有「单值切副图」的调用点与
   * 三槽位走同一条路径，行为不会分叉。
   */
  private slotKeys(slot: number): string[] {
    const panel = this.panelAt(slot);
    if (panel === null) {
      return slot === 0 && this.settings.oscillator === 'atr' ? ['atr14'] : [];
    }
    if (isStudioKey(panel)) return [panel];
    if (panel === 'macd') return ['macd', 'macdSignal', 'macdHistogram'];
    if (panel === 'kdjK') return ['kdjK', 'kdjD', 'kdjJ'];
    return [panel];
  }

  private keysFor(pane: Pane) {
    if (pane.name === 'volume') return ['volume', 'volumeMa5', 'volumeMa10'];
    const slot = this.slotIndex(pane);
    if (slot >= 0) return this.slotKeys(slot);
    const keys: string[] = [this.settings.style];
    Object.entries(this.settings.main).forEach(([key, enabled]) => {
      if (!enabled) return;
      if (key === 'ema') keys.push('ema12', 'ema26');
      else if (key === 'boll') {
        keys.push('bollUpper', 'bollMiddle', 'bollLower');
      }
      else keys.push(key);
    });
    return keys;
  }

  private values(key: string): (number | null)[] {
    if (!this.dataset) return [];
    if (isStudioKey(key)) {
      // 复用六项在旧服务上只由 `marketSignals` 提供，必须走同一条回退链
      // （`panelSeries`），否则同一指标在新旧服务上会表现不一致。
      return panelSeries(this.dataset.chart, this.dataset.studio, key);
    }
    if (isMarketSignal(key)) return this.dataset.chart.marketSignals?.series[key] ?? [];
    if (key === 'volume') return this.dataset.bars.map((bar) => bar.v);
    if (key === 'line' || key === 'candlestick') {
      return this.dataset.bars.map((bar) => bar.c);
    }
    const fields = this.dataset.indicators as unknown as
      Record<string, (number | null)[]>;
    return fields[key] ?? this.dataset.bars.map(() => null);
  }

  private valueAt(key: string, index: number): number | null {
    if (!this.dataset) return null;
    if (isStudioKey(key)) {
      return panelSeries(this.dataset.chart, this.dataset.studio, key)[index] ?? null;
    }
    if (isMarketSignal(key)) return this.dataset.chart.marketSignals?.series[key][index] ?? null;
    const bar = this.dataset.bars[index];
    if (key === 'volume') return bar?.v ?? null;
    if (key === 'line' || key === 'candlestick') return bar?.c ?? null;
    const fields = this.dataset.indicators as unknown as
      Record<string, (number | null)[]>;
    return fields[key]?.[index] ?? null;
  }

  private paneRange(pane: Pane): AutoscaleInfo | null {
    // 呈现模型推来的固定轴域**先于任何数据判断**：目录决定轴域，数据只决定点
    // 落在哪里（spec §14.3 规则 1）。放在「无有效值 → null」之后，会让整段
    // 全空或短历史的副图丢掉固定刻度，正好丢在最需要它的时候。
    const pushedSlot = this.slotIndex(pane);
    const pushedDomain = pushedSlot >= 0
      ? this.slotDomains.get(pushedSlot) : undefined;
    if (pushedDomain) {
      return {
        priceRange: { minValue: pushedDomain[0], maxValue: pushedDomain[1] },
      };
    }
    const from = Math.max(0, Math.floor(this.viewport?.from ?? 0));
    const to = Math.min(this.dataset?.bars.length ?? 0,
      Math.ceil(this.viewport?.to ?? Infinity) + 1);
    const values = this.keysFor(pane).flatMap((key) =>
      this.values(key).slice(from, to).filter((v): v is number => v !== null));
    if (!values.length) return null;
    let min = Math.min(...values), max = Math.max(...values);
    const slot = this.slotIndex(pane);
    const studioKey = this.keysFor(pane).find(
      (key): key is PanelKey => isStudioKey(key)
        && !isReusedKey(this.dataset?.chart, key),
    );
    if (slot >= 0 && studioKey) {
      // 固定轴：线的高低必须能横向比较，不让每条线自己缩放到满屏（spec §4.5）。
      const definition = studioDefinition(this.dataset?.chart, studioKey);
      if (definition) {
        return {
          priceRange: {
            minValue: definition.min ?? (min < 0 ? min : 0),
            maxValue: definition.max ?? (max > 0 ? max : 1),
          },
        };
      }
    }
    const panel = slot >= 0 ? this.panelAt(slot) : null;
    if (panel !== null && isMarketSignal(panel)) {
      return { priceRange: marketSignalRange(panel, min, max) };
    }
    if (pane.name === 'volume' || panel === 'rsi14') min = 0;
    if (panel === 'kdjK') {
      min = Math.min(min, 20); max = Math.max(max, 80);
    } else if (slot >= 0 && panel === null && this.settings.oscillator === 'atr') {
      min = 0;
    } else if (slot >= 0) {
      min = Math.min(min, 0); max = Math.max(max, 0);
    }
    return { priceRange: { minValue: min, maxValue: min === max && max === 0 ? 1 : max } };
  }

  private addSeries(pane: Pane, key: string): Series {
    const theme = this.palette;
    const common = { priceLineVisible: false, lastValueVisible: false };
    if (key === 'candlestick') return pane.chart.addCandlestickSeries({
      ...common, ...theme.candles, borderVisible: false, lastValueVisible: true,
    });
    const autoscale = pane.name === 'main' ? undefined
      : () => this.paneRange(pane);
    if (isStudioKey(key)) {
      // 统计线走 `MarketSignalSeries`：原生折线会跨空点相连，中间缺口被画成
      // 连续线就成了误导（spec R4）。
      const definition = studioDefinition(this.dataset?.chart, key);
      const line = pane.chart.addCustomSeries(new MarketSignalSeries(), {
        ...common, color: theme.seriesColor(key), autoscaleInfoProvider: autoscale,
        priceFormat: {
          type: 'custom',
          minMove: definition?.unit === 'percent' || definition?.unit === 'multiple'
            ? 0.1 : 0.01,
          formatter: (value: number) => (definition
            ? formatStudio(definition, value) ?? '' : String(value)),
        },
      });
      this.addReferences(pane, key, line);
      return line;
    }
    if (isMarketSignal(key)) {
      const line = pane.chart.addCustomSeries(new MarketSignalSeries(), {
        ...common, color: theme.seriesColor(key), autoscaleInfoProvider: autoscale,
        priceFormat: { type: 'custom', minMove: MARKET_SIGNALS[key].unit ? .01 : .001,
          formatter: (value: number) => formatMarketSignal(key, value) },
      });
      this.addReferences(pane, key, line);
      return line;
    }
    if (key === 'volume' || key === 'macdHistogram') {
      return pane.chart.addHistogramSeries({ ...common,
        autoscaleInfoProvider: autoscale });
    }
    const line = pane.chart.addLineSeries({ ...common,
      color: theme.seriesColor(key), lineWidth: 1,
      crosshairMarkerVisible: false, autoscaleInfoProvider: autoscale });
    if (pane.name !== 'main' && pane.name !== 'volume') this.addReferences(pane, key, line);
    return line;
  }

  private addReferences(pane: Pane, key: string, line: Series) {
    const reference = isMarketSignal(key) ? MARKET_SIGNALS[key].reference : undefined;
    const levels: Record<string, number[]> = {
      rsi14: [30, 70], kdjK: [20, 80], macd: [0],
    };
    // 统计线的参考线取目录里的 `reference`（恐慌/情绪 50、差值/背离 0、
    // 波动率分位/尾部风险 80、趋势强度 25 与 50）。漏掉这一条，固定轴会画成
    // 一条没有任何刻度提示的空副图，用户无从判断「80 算高还是低」（spec §4.5）。
    const definition = isStudioKey(key)
      ? studioDefinition(this.dataset?.chart, key) : undefined;
    const slot = this.slotIndex(pane);
    const pushed = slot >= 0 ? this.slotReferences.get(slot) : undefined;
    const studioLevels = definition ? studioReferences(definition) : undefined;
    const prices = pushed?.length ? pushed.map(ref => ref.value)
      : studioLevels?.length ? studioLevels
        : (reference === undefined ? levels[key] : [reference]);
    if (!prices) return;
    pane.references.set(key, prices.map(price => line.createPriceLine({
      price, color: this.palette.text, lineStyle: LineStyle.Dashed,
      lineWidth: 1, axisLabelVisible: false,
    })));
  }

  private setSeriesData(pane: Pane, key: string, series: Series) {
    if (!this.dataset) return;
    const theme = this.palette;
    const values = this.values(key);
    const points = this.dataset.bars.map((bar, index) => {
      const time = bar.ts as UTCTimestamp;
      if (key === 'candlestick') return { time,
        open: bar.o, high: bar.h, low: bar.l, close: bar.c };
      const value = values[index];
      if (value === null || value === undefined) return { time };
      const isUp = key === 'volume' ? bar.c >= bar.o : value >= 0;
      const isHistogram = key === 'volume' || key === 'macdHistogram';
      return { time, value,
        color: isHistogram ? (isUp ? theme.up : theme.down) : undefined };
    });
    series.setData(points);
    // 统计线与量价代理在 `addSeries` 里已写好自定义精度与 formatter，
    // 这里不能再用通用 `price` 格式把它盖掉（否则 1 位小数的刻度会变成价格精度）。
    if (isMarketSignal(key) || isStudioKey(key)) return;
    const numeric = values.filter((v): v is number => v !== null);
    const priceKeys = ['ma5', 'ma10', 'ma20', 'ma60', 'ema12', 'ema26',
      'bollUpper', 'bollMiddle', 'bollLower'];
    const priceValues = pane.name === 'main'
      ? [...this.dataset.bars.flatMap((b) => [b.o, b.h, b.l, b.c]),
        ...priceKeys.flatMap((field) => this.values(field))] : numeric;
    const slot = this.slotIndex(pane);
    const panel = slot >= 0 ? this.panelAt(slot) : null;
    const classic = panel === 'macd'
      ? OSCILLATORS.macd!.flatMap(field => this.values(field)) : priceValues;
    const precision = slot >= 0 && (panel === 'rsi14' || panel === 'kdjK')
      ? 2 : pricePrecision(slot >= 0 ? classic : priceValues);
    const isVolume = pane.name === 'volume';
    series.applyOptions({ priceFormat: isVolume ? {
      type: 'custom', minMove: 1,
      formatter: (value: number) => formatVolume(value, this.dataset!.chart),
    }
      : { type: 'price', precision, minMove: 10 ** -precision } });
  }

  private renderData(onlySlots = false) {
    if (!this.dataset) return;
    for (const pane of this.panes.values()) {
      if (onlySlots && this.slotIndex(pane) < 0) continue;
      const keys = this.keysFor(pane);
      for (const [key, series] of pane.series) {
        if (!keys.includes(key)) {
          pane.chart.removeSeries(series); pane.series.delete(key);
          pane.references.delete(key);
        }
      }
      for (const key of keys) {
        if (!pane.series.has(key)) {
          pane.series.set(key, this.addSeries(pane, key));
        }
        this.setSeriesData(pane, key, pane.series.get(key)!);
      }
      pane.carrier.setData(this.dataset.bars.map((bar) => ({
        time: bar.ts as UTCTimestamp, value: 0,
      })));
    }
    this.applyScale(); this.scheduleLayout();
  }

  setDataset(dataset: ChartDataset) {
    if (this.dataset === dataset) return;
    const previous = this.dataset;
    const runtime = previous ? this.snapshotRuntime() : null;
    this.dataset = dataset;
    this.renderData();
    if (runtime) this.restoreRuntime(runtime);
    else this.fit();
    this.syncAllCrosshairs();
    this.publishSelection(this.selection.index, this.selection.origin, true);
  }

  applySettings(settings: ChartPreferences) {
    if (this.destroyed) return;
    const viewport = this.viewport;
    const previous = this.settings;
    // 只有副图相关字段变了才走「只重绘副图」的快路径；主图开关、图形、
    // 坐标任何一项变化都要全量重绘。
    const onlySlots = previous.main === settings.main
      && previous.volume === settings.volume && previous.style === settings.style
      && previous.scale === settings.scale
      && previous.oscillator === settings.oscillator
      && slotsEqual(previous.panels, settings.panels);
    this.settings = settings; this.reconcilePanes(); this.renderData(onlySlots);
    if (viewport) this.setViewport(viewport);
    this.syncAllCrosshairs();
  }

  private applyScale() {
    this.panes.get('main')?.chart.priceScale('right').applyOptions({
      mode: this.settings.scale === 'log'
        ? PriceScaleMode.Logarithmic : PriceScaleMode.Normal,
    });
  }

  private queueRange(range: LogicalRange | null) {
    if (!range || this.syncing || this.destroyed
      || rangesEqual(this.viewport, range)) return;
    this.pendingRange = { from: range.from, to: range.to };
    if (this.rangeFrame) return;
    this.rangeFrame = requestAnimationFrame(() => {
      this.rangeFrame = 0;
      if (this.pendingRange) this.setViewport(this.pendingRange);
      this.pendingRange = null;
    });
  }

  setViewport(range: Range) {
    if (this.destroyed) return;
    if (this.rangeFrame) cancelAnimationFrame(this.rangeFrame);
    this.rangeFrame = 0; this.pendingRange = null;
    this.viewport = range; this.syncing = true;
    try {
      for (const pane of this.panes.values()) {
        const current = pane.chart.timeScale().getVisibleLogicalRange();
        if (!rangesEqual(current, range)) {
          pane.chart.timeScale().setVisibleLogicalRange(range);
        }
      }
    } finally { this.syncing = false; }
    this.options.onViewport?.(range);
    this.drawGuides();
    this.scheduleLayout();
  }

  fit() {
    const n = this.dataset?.bars.length ?? 0;
    if (n) this.setViewport({ from: -.5, to: n - 1 + 3 });
    this.panes.get('main')?.chart.priceScale('right')
      .applyOptions({ autoScale: true });
  }

  zoom(factor: number) {
    const n = this.dataset?.bars.length ?? 0;
    if (!n || !this.viewport) return;
    const middle = (this.viewport.from + this.viewport.to) / 2;
    const width = Math.max(Math.min(10, n), Math.min(Math.max(n, 10) + 6,
      (this.viewport.to - this.viewport.from) * factor));
    this.setViewport({ from: middle - width / 2, to: middle + width / 2 });
  }

  latest() {
    const n = this.dataset?.bars.length ?? 0;
    if (!n) return;
    const width = this.viewport ? this.viewport.to - this.viewport.from : n;
    this.setViewport({ from: n + 2 - width, to: n + 2 });
    this.setSelection(null, 'latest');
  }

  locate(index: number) {
    const n = this.dataset?.bars.length ?? 0;
    if (n <= 40) {
      this.fit(); this.setSelection(index, 'keyboard'); return;
    }
    const width = Math.min(40, n);
    this.setViewport({ from: index - width / 2, to: index + width / 2 });
    this.setSelection(index, 'keyboard');
  }

  private onCrosshair(pane: Pane, event: MouseEventParams<Time>) {
    if (this.destroyed || this.syncing || !event.sourceEvent
      || this.activePane !== pane.name
      || this.inputType === 'touch') return;
    const index = event.time === undefined ? null
      : this.dataset?.indexByTimestamp.get(Number(event.time)) ?? null;
    if (index === null && this.selection.origin !== 'pointer'
      && this.selection.origin !== 'latest') return;
    this.pendingSelection = {
      index, origin: index === null ? 'latest' : 'pointer',
    };
    this.pendingClearPane = index === null ? pane.name : null;
    if (this.selectFrame) return;
    this.selectFrame = requestAnimationFrame(() => {
      this.selectFrame = 0;
      const selection = this.pendingSelection;
      this.pendingSelection = null;
      if (this.pendingClearPane
        && this.pendingClearPane !== this.activePane) return;
      if (selection) this.setSelection(selection.index, selection.origin);
    });
  }

  setSelection(index: number | null, origin: ChartSelection['origin']) {
    if (this.destroyed) return;
    if (index !== null && !this.dataset?.bars[index]) return;
    if (this.selection.index === index
      && this.selection.origin === origin) return;
    if (index !== null && origin === 'keyboard') this.ensureVisible(index);
    this.publishSelection(index, origin);
    this.syncAllCrosshairs();
  }

  private syncAllCrosshairs() {
    this.syncing = true;
    try { for (const pane of this.panes.values()) this.syncCrosshair(pane); }
    finally { this.syncing = false; }
    this.drawGuides();
  }

  private ensureVisible(index: number) {
    if (!this.viewport || index >= this.viewport.from
      && index <= this.viewport.to) return;
    const width = this.viewport.to - this.viewport.from;
    const from = Math.max(-.5, index - width / 2);
    this.setViewport({ from, to: from + width });
  }

  private publishSelection(index: number | null,
    origin: ChartSelection['origin'], force = false) {
    if (!force && this.selection.index === index
      && this.selection.origin === origin) return;
    this.selection = { index, origin };
    this.options.onSelection(this.selection);
  }

  private syncCrosshair(pane: Pane) {
    const index = this.selection.index;
    const bar = index === null ? null : this.dataset?.bars[index];
    if (!bar || index === null) { pane.chart.clearCrosshairPosition(); return; }
    const key = this.keysFor(pane).find((field) =>
      this.valueAt(field, index) != null);
    const series = key ? pane.series.get(key) : null;
    if (!series || !key) { pane.chart.clearCrosshairPosition(); return; }
    pane.chart.setCrosshairPosition(this.valueAt(key, index)!,
      bar.ts as UTCTimestamp, series);
  }

  private drawGuides() {
    const bar = this.selection.index === null ? null
      : this.dataset?.bars[this.selection.index];
    for (const pane of this.panes.values()) {
      const x = bar ? pane.chart.timeScale()
        .timeToCoordinate(bar.ts as UTCTimestamp) : null;
      const width = pane.container.clientWidth - this.axisWidth;
      pane.guide.hidden = x === null || x < 0 || x > width;
      if (x !== null) pane.guide.style.left = `${x}px`;
    }
  }

  releasePointer() {
    this.activePane = null;
    if (this.selectFrame) cancelAnimationFrame(this.selectFrame);
    this.selectFrame = 0; this.pendingSelection = null;
    if (this.selection.origin === 'pointer') this.setSelection(null, 'latest');
  }

  coordinateToIndex(target: HTMLElement, clientX: number,
    clamp = false, clientY?: number) {
    const pane = [...this.panes.values()]
      .find(p => p.container.contains(target));
    if (!pane || !this.dataset?.bars.length) return null;
    const rect = pane.container.getBoundingClientRect();
    const rawX = clientX - rect.left;
    if (clientY !== undefined && !clamp) {
      const y = clientY - rect.top;
      const height = pane.container.clientHeight
        - pane.chart.timeScale().height();
      if (y < 0 || y >= height) return null;
    }
    const width = pane.container.clientWidth - this.axisWidth;
    if (!clamp && (rawX < 0 || rawX > width)) return null;
    const x = Math.max(0, Math.min(width, rawX));
    const logical = pane.chart.timeScale().coordinateToLogical(x);
    if (logical === null) return null;
    if (!clamp && (logical < -.5
      || logical > this.dataset.bars.length - .5)) return null;
    return Math.max(0,
      Math.min(this.dataset.bars.length - 1, Math.round(logical)));
  }

  setTool(tool: ChartTool) { this.tool = tool; }

  setGesturing(active: boolean) {
    for (const pane of this.panes.values()) pane.chart.applyOptions({
      handleScroll: { pressedMouseMove: !active,
        horzTouchDrag: !active, vertTouchDrag: false, mouseWheel: !active },
      handleScale: { mouseWheel: !active, pinch: !active,
        axisPressedMouseMove: !active },
    });
  }

  snapshotRuntime(): ChartRuntime {
    const bars = this.dataset?.bars ?? [];
    const limit = (index: number) => Math.max(0,
      Math.min(bars.length - 1, index));
    const left = limit(Math.floor(this.viewport?.from ?? 0));
    const right = limit(Math.ceil(this.viewport?.to ?? 0));
    return { datasetVersion: this.dataset?.datasetVersion,
      viewport: this.viewport, selection: this.selection,
      tool: this.tool,
      selectionTs: this.selection.index === null ? undefined
        : bars[this.selection.index]?.ts,
      leftTs: bars[left]?.ts, rightTs: bars[right]?.ts,
      leftOffset: (this.viewport?.from ?? 0) - left,
      rightOffset: (this.viewport?.to ?? 0) - right,
      followsLatest: (this.viewport?.to ?? 0) >= bars.length - 1 };
  }

  restoreRuntime(runtime: ChartRuntime) {
    if (!this.dataset) return;
    this.tool = runtime.tool;
    const index = runtime.selectionTs === undefined ? null
      : this.dataset.indexByTimestamp.get(runtime.selectionTs) ?? null;
    this.setSelection(index,
      index === null ? 'latest' : runtime.selection.origin);
    if (!runtime.viewport) return;
    if (runtime.datasetVersion === this.dataset.datasetVersion) {
      this.setViewport(runtime.viewport); return;
    }
    const width = runtime.viewport.to - runtime.viewport.from;
    if (runtime.followsLatest) {
      const to = this.dataset.bars.length + 2;
      this.setViewport({ from: to - width, to }); return;
    }
    const left = this.anchorIndex(runtime.leftTs);
    const right = this.anchorIndex(runtime.rightTs);
    this.setViewport({ from: left + (runtime.leftOffset ?? 0),
      to: Math.max(left + 1, right + (runtime.rightOffset ?? 0)) });
  }

  private anchorIndex(ts: number | undefined) {
    const bars = this.dataset!.bars;
    if (ts === undefined) return 0;
    let low = 0, high = bars.length;
    while (low < high) {
      const middle = (low + high) >>> 1;
      if (bars[middle]!.ts < ts) low = middle + 1; else high = middle;
    }
    const index = Math.min(low, Math.max(0, bars.length - 1));
    if (bars[index]?.ts !== ts) this.options.onMessage?.('视区边界已按新数据调整');
    return index;
  }

  /** 当前交互的槽位；没有交互过就用首个副图位。 */
  private activeSlot(): number {
    const pane = this.activePane ? this.panes.get(this.activePane) : undefined;
    const slot = pane ? this.slotIndex(pane) : -1;
    return slot >= 0 ? slot : 0;
  }

  /** 目标槽位：显式给定时用它，否则退回当前交互的槽位。 */
  private resolveSlot(slot?: SlotIndex): number {
    return slot ?? this.activeSlot();
  }

  setDomain(domain: [number, number] | null, slot?: SlotIndex) {
    if (this.destroyed) return;
    const target = this.resolveSlot(slot);
    if (domain === null) {
      this.slotDomains.delete(target);
      this.repaintSlots();
      return;
    }
    const [min, max] = domain;
    if (!Number.isFinite(min) || !Number.isFinite(max) || max <= min) return;
    this.slotDomains.set(target, [min, max]);
    this.repaintSlots();
  }

  setReferences(refs: { value: number; label: string }[], slot?: SlotIndex) {
    if (this.destroyed) return;
    const target = this.resolveSlot(slot);
    // 空数组不是「没给参考线」，而是「这一槽位不要参考线」：照样写入并清旧线，
    // 否则切到自适应轴域的经典振荡槽位会留着上一项的刻度提示（spec §14.3）。
    const kept = refs.filter(ref => Number.isFinite(ref.value));
    this.slotReferences.set(target, kept);
    const pane = this.panes.get(SLOT_PANES[target]!);
    if (!pane) return;
    // 参考线与网格共用同一次重绘：先摘旧线，再按新列表重建。
    // 销毁必须走 `removePriceLine`——调 `lineWidth: 0` 不是合法取值，也删不掉线。
    for (const [field, lines] of pane.references) {
      const series = pane.series.get(field);
      lines.forEach(line => series?.removePriceLine(line));
      pane.references.delete(field);
    }
    if (!kept.length) {
      // 空数组 = 撤掉这一槽位的推送覆盖，回落到目录自带的参考线（rsi14 的
      // 30/70、kdjK 的 20/80、macd 的零轴）。只删不建会让经典副图丢掉刻度提示。
      this.slotReferences.delete(target);
      for (const field of this.keysFor(pane)) {
        const series = pane.series.get(field);
        if (series) this.addReferences(pane, field, series);
      }
      this.repaintSlots();
      return;
    }
    // 一个槽位可能有多条绘制列（`macd` 展开成三条），逐条重建，
    // 只挑第一条会静默丢掉其余列的参考线。
    for (const field of this.keysFor(pane)) {
      const series = pane.series.get(field);
      if (series) this.addReferences(pane, field, series);
    }
    this.repaintSlots();
  }

  /** 槽位覆盖变化后重算轴域并重绘十字线，不重建 pane。 */
  private repaintSlots() {
    for (const pane of this.panes.values()) {
      const slot = this.slotIndex(pane);
      if (slot < 0) continue;
      pane.chart.priceScale('right').applyOptions({ autoScale: true });
    }
    this.scheduleLayout();
  }

  capturePanes() {
    if (this.destroyed) throw new Error('图表已关闭，请重新导出');
    const order: PaneName[] = ['main', 'volume', ...SLOT_PANES];
    return order.flatMap((name) => {
      const pane = this.panes.get(name);
      if (!pane) return [];
      const slot = this.slotIndex(pane);
      return [{
        canvas: pane.chart.takeScreenshot(),
        guideX: pane.guide.hidden ? null : parseFloat(pane.guide.style.left),
        width: pane.container.clientWidth, height: pane.container.clientHeight,
        // 副图标题带中文短名与单位，导出的 PNG 才能自解释（spec §5.3）。
        label: name === 'main' ? '价格'
          : name === 'volume' ? 'VOL · MAVOL5 · MAVOL10'
            : this.slotCaptureLabel(slot),
      }];
    });
  }

  /** 副图标题：量价代理沿用旧格式（带当期读数），统计线用目录短名与单位。 */
  private slotCaptureLabel(slot: number): string {
    const panel = this.panelAt(slot);
    if (panel === null) return this.slotKeys(slot).join(' · ').toUpperCase();
    if (isStudioKey(panel) && !isReusedKey(this.dataset?.chart, panel)) {
      return this.dataset ? paneCaption(this.dataset, panel) : panel;
    }
    return this.signalCaptureLabel(panel)
      ?? (this.dataset ? paneCaption(this.dataset, panel) : panel);
  }

  private signalCaptureLabel(key: string) {
    if (!isMarketSignal(key) || !this.dataset) return null;
    const { label, unit } = MARKET_SIGNALS[key];
    const index = this.selection.index ?? this.dataset.bars.length - 1;
    const value = this.valueAt(key, index);
    const date = this.dataset.stats[index]?.periodEnd ?? '';
    return `${label} · ${unit || '无量纲'} · ${date} · ${formatMarketSignal(key, value) ?? '—'}`;
  }

  private resize() {
    if (this.destroyed) return;
    for (const pane of this.panes.values()) pane.chart.applyOptions({
      width: Math.max(1, pane.container.clientWidth),
      height: Math.max(this.paneMinHeight(pane.name), pane.container.clientHeight),
    });
    this.scheduleLayout();
  }

  /** 副图高度比 3:2:2（首个为主副图）；`main` 另有下限。 */
  private paneMinHeight(name: PaneName): number {
    if (name === 'main') return 220;
    if (name === 'volume') return 96;
    return name === 'oscillator' ? 96 : 72;
  }

  private scheduleLayout() {
    if (this.layoutFrame || this.destroyed) return;
    this.layoutFrame = requestAnimationFrame(() => {
      this.layoutFrame = 0;
      const width = Math.max(72, ...[...this.panes.values()]
        .map((pane) => pane.chart.priceScale('right').width()));
      if (Math.abs(width - this.axisWidth) > 1) {
        this.axisWidth = width;
        for (const pane of this.panes.values()) pane.chart
          .priceScale('right').applyOptions({ minimumWidth: width });
        this.scheduleLayout();
      }
      this.syncAllCrosshairs();
    });
  }

  refreshTheme() {
    this.palette = readChartPalette();
    const theme = this.palette;
    for (const pane of this.panes.values()) {
      pane.chart.applyOptions(theme.axes);
      for (const [key, series] of pane.series) {
        if (key === 'candlestick') series.applyOptions(theme.candles);
        else if (key === 'volume' || key === 'macdHistogram') {
          this.setSeriesData(pane, key, series);
        } else series.applyOptions({ color: theme.seriesColor(key) });
      }
      for (const lines of pane.references.values()) {
        lines.forEach(line => line.applyOptions({ color: theme.text }));
      }
    }
  }

  destroy() {
    if (this.destroyed) return;
    this.destroyed = true;
    [this.rangeFrame, this.selectFrame, this.layoutFrame]
      .forEach((frame) => cancelAnimationFrame(frame));
    this.observer.disconnect();
    [...this.panes.values()].forEach((pane) => this.removePane(pane));
  }
}
