'use client';

import {
  forwardRef, useEffect, useImperativeHandle, useLayoutEffect, useMemo,
  useRef, useState,
} from 'react';
import {
  createChart, ColorType, type ISeriesApi, type UTCTimestamp,
} from 'lightweight-charts';

import type {
  ChartDataset, ChartSelection, ChartTool, Measurement,
} from '@/lib/chartDataset';
import type { ChartPreferences } from '@/lib/chartPreferences';
import { activePanels } from '@/lib/chartPreferences';
import { getSeriesToken, readChartPalette } from '@/lib/chartPalette';
import { isMarketSignal } from '@/lib/marketSignals';
import {
  isReusedKey, isStudioKey, panelLabel, panelSeries, studioPercentile,
  studioTrend, trendLabel,
} from '@/lib/indicatorStudio';
import { formatVolume } from '@/lib/chartFormat';
import { useUiStore } from '@/lib/store';
import { buildStudioPaneModel } from '@/lib/studioPaneModel';
import type { SlotIndex } from './ChartController';
import type { Bar, Indicators } from '@/lib/types';
import {
  createController, type ChartControllerApi, type ChartRuntime,
} from './ChartController';
import { ChartInteraction } from './ChartInteraction';
import { ChartPane } from './ChartPane';
import {
  formatIndicatorValue, getIndicatorLabel, getSlotReadoutKeys,
  getVisibleIndicatorKeys, type ReadoutIndicatorKey,
} from './ChartReadout';

export interface CandleChartHandle {
  controller: ChartControllerApi | null;
  consumeEscape: (event: KeyboardEvent) => boolean;
  getRuntime: () => ChartRuntime | null;
  capturePanes: () => ReturnType<ChartControllerApi['capturePanes']>;
}
export interface CandleChartProps {
  bars: Bar[];
  indicators?: Partial<Indicators>;
  dataset?: ChartDataset | null;
  preferences: ChartPreferences;
  selection: ChartSelection;
  tool: ChartTool;
  rangeQueryEnabled?: boolean;
  onSelection: (selection: ChartSelection) => void;
  onToolChange: (tool: ChartTool) => void;
  onMeasurement: (measurement: Measurement) => void;
  onBrushRange?: (range: { from: string; to: string } | null) => void;
  onMessage: (message: string) => void;
  runtimeRef: { current: ChartRuntime | null };
  onReady?: () => void;
}

/** Dynamic boundary: native chart code never enters the initial page chunk. */
export const CandleChart = forwardRef<CandleChartHandle, CandleChartProps>(
  function CandleChart(props, ref) {
    if (!props.dataset) return <LegacyChart bars={props.bars}
      indicators={props.indicators} />;
    return <ChartGroup {...props} dataset={props.dataset} ref={ref} />;
  },
);

interface GroupProps extends CandleChartProps { dataset: ChartDataset }

function useNativeController(props: GroupProps) {
  const main = useRef<HTMLDivElement>(null);
  const volume = useRef<HTMLDivElement>(null);
  const slot1 = useRef<HTMLDivElement>(null);
  const slot2 = useRef<HTMLDivElement>(null);
  const slot3 = useRef<HTMLDivElement>(null);
  const native = useRef<ChartControllerApi | null>(null);
  const callbacks = useRef(props);
  callbacks.current = props;
  const escape = useRef<((event: KeyboardEvent) => boolean) | null>(null);
  const [controller, setController] = useState<ChartControllerApi | null>(null);
  const theme = useUiStore(state => state.resolvedTheme);

  useLayoutEffect(() => {
    const instance = createController({
      containers: {
        main: main.current ?? undefined, volume: volume.current ?? undefined,
        oscillator: slot1.current ?? undefined,
        oscillator2: slot2.current ?? undefined,
        oscillator3: slot3.current ?? undefined,
      },
      initialSettings: callbacks.current.preferences,
      onSelection: selection => callbacks.current.onSelection(selection),
      onMessage: message => callbacks.current.onMessage(message),
    });
    native.current = instance;
    instance.setDataset(callbacks.current.dataset);
    const runtime = callbacks.current.runtimeRef.current;
    if (runtime) instance.restoreRuntime(runtime);
    setController(instance);
    return () => {
      callbacks.current.runtimeRef.current = instance.snapshotRuntime();
      native.current = null; instance.destroy();
    };
  }, []);

  useEffect(() => { controller?.setDataset(props.dataset); },
    [controller, props.dataset]);
  useEffect(() => { controller?.applySettings(props.preferences); },
    [controller, props.preferences]);
  useEffect(() => { controller?.setTool(props.tool); },
    [controller, props.tool]);
  useLayoutEffect(() => { controller?.refreshTheme(); }, [controller, theme]);
  useEffect(() => {
    if (controller) callbacks.current.onReady?.();
  }, [controller]);
  return { main, volume, slot1, slot2, slot3, native, escape, controller };
}
type NativeState = ReturnType<typeof useNativeController>;

const ChartGroup = forwardRef<CandleChartHandle, GroupProps>(
  function ChartGroup(props, ref) {
  const state = useNativeController(props);
  const { native, escape, controller } = state;
  // 固定轴域与参考线由呈现模型逐槽推进；控制器只负责画，不自算指标。
  useStudioPaneOverrides(controller, props.dataset, props.preferences);

  useImperativeHandle(ref, () => ({
    controller,
    consumeEscape: event => escape.current?.(event) ?? false,
    getRuntime: () => native.current?.snapshotRuntime() ?? null,
    capturePanes: () => {
      if (!native.current) throw new Error('图表尚未就绪，请重试');
      return native.current.capturePanes();
    },
  }), [controller, escape, native]);
  return <ChartInteraction dataset={props.dataset} controller={controller}
    selection={props.selection} tool={props.tool}
    rangeQueryEnabled={props.rangeQueryEnabled ?? false}
    onToolChange={props.onToolChange} onMeasurement={props.onMeasurement}
    onBrushRange={props.onBrushRange} escapeRef={escape}>
    <ChartPanes props={props} native={state} />
  </ChartInteraction>;
});

/**
 * 把三个槽位的呈现模型推给控制器：固定轴域 + 参考线（spec §14.1 / §16.3）。
 *
 * 呈现模型只搬目录与序列，不做坐标映射；横轴真源仍是控制器的 `Range` 视口。
 * 复用六项（`market-signals/v1`）不推送轴域，沿用 v1 的旧契约（spec §14.3 规则 1）。
 */
function useStudioPaneOverrides(
  controller: ChartControllerApi | null,
  dataset: ChartDataset,
  preferences: ChartPreferences,
) {
  // `activePanels` 的结果用 `useMemo` 固定身份：直接内联调用会让每次渲染都产生
  // 新数组，效果随之重推并反复触发重绘（spec §14.7 资源约束）。
  const panels = useMemo(() => activePanels(preferences), [preferences]);
  // 观察区间取**末根**而不是十字光标：轴域与参考线是槽位级量，与光标无关，
  // 把光标写进依赖会让每次移动十字线都重推 `setDomain` 并触发 `repaintSlots()`
  // （spec §14.7 资源约束）。末根是真实下标，`emptyReason` 因此不再恒为
  // 「整段全空」，同时长度恒与序列一致，不会误触发越界返回 `null` 而丢掉轴域。
  const rootIndex = useMemo(
    () => (dataset.bars.length ? [dataset.bars.length - 1] : []),
    [dataset.bars.length],
  );
  useEffect(() => {
    if (!controller) return;
    panels.slice(0, 3).forEach((panel, position) => {
      const slot = position as SlotIndex;
      // 固定轴只作用于新增九项：复用六项沿用旧轴域，否则等于改 v1 契约。
      const model = panel !== null && isStudioKey(panel)
        && !isReusedKey(dataset.chart, panel)
        ? buildStudioPaneModel(dataset.chart, panel, rootIndex) : null;
      controller.setDomain(model ? model.domain : null, slot);
      controller.setReferences(model ? model.references : [], slot);
    });
  }, [controller, dataset, panels, rootIndex]);
}

/**
 * 槽位方向箭头。与报告表格「状态」列同源（`studioTrend` + `TREND_EPSILON`）。
 *
 * 分位按「截至该根」的窗口计算：用全序列算上一期分位会得到当期分位，
 * `trend` 就恒为持平，方向箭头永远不动。
 */
function SlotTrend({ dataset, panel, index }: {
  dataset: ChartDataset; panel: string; index: number;
}) {
  if (!isStudioKey(panel)) return null;
  const series = panelSeries(dataset.chart, dataset.studio, panel);
  const current = series[index] ?? null;
  const previous = index > 0 ? series[index - 1] ?? null : null;
  const trend = studioTrend(
    current, previous,
    studioPercentile(series.slice(0, index + 1), current),
    studioPercentile(series.slice(0, index), previous),
  );
  if (trend === null) return null;
  const mark = trend === 'rising' ? '\u2191'
    : trend === 'falling' ? '\u2193' : '\u2192';
  return <span className="chart-pane-trend" data-trend={trend}
    title={trendLabel(trend)} aria-label={trendLabel(trend)}>{mark}</span>;
}

function ChartPanes({ props, native }: {
  props: GroupProps; native: NativeState;
}) {
  const index = props.selection.index ?? props.dataset.bars.length - 1;
  const keys = getVisibleIndicatorKeys(props.preferences);
  const panels = activePanels(props.preferences);
  const slots = [
    { pane: 'oscillator' as const, ref: native.slot1, panel: panels[0], size: 3 },
    { pane: 'oscillator2' as const, ref: native.slot2, panel: panels[1], size: 2 },
    { pane: 'oscillator3' as const, ref: native.slot3, panel: panels[2], size: 2 },
  ];
  const legend = (names: ReadoutIndicatorKey[]) => names.map((key) => {
    return <span key={key} title={getIndicatorLabel(key)}>
      {key !== 'macdHistogram' && <i aria-hidden="true"
        className="mr-1 inline-block size-1.5 rounded-full"
        style={{ background: `var(${getSeriesToken(key)})` }} />}
      {getIndicatorLabel(key)} <span className="whitespace-nowrap">
        {formatIndicatorValue(props.dataset, key, index)}</span>
      {!isMarketSignal(key) && !isStudioKey(key)
        && props.dataset.indicators[key as keyof Indicators]?.[index] == null
        ? props.dataset.stats[index]?.leadingPartial
          ? '（计算边界周期不完整）' : '（历史不足）' : ''}
    </span>;
  });
  return (
      <div className="chart-group"
        data-dataset-version={props.dataset.datasetVersion}>
        <ChartPane name="main" label="价格" ref={native.main}>
          {legend(keys.filter(key => /^(ma\d|ema|boll)/.test(key)))}
        </ChartPane>
        <div hidden={!props.preferences.volume}>
          <ChartPane name="volume" label="成交量" ref={native.volume}>
            <span>VOL {formatVolume(props.dataset.bars[index]?.v,
              props.dataset.chart)}</span>
            {legend(['volumeMa5', 'volumeMa10'])}
          </ChartPane>
        </div>
        {/* 三个并列副图位（spec §4.5）。宿主容器始终挂载，控制器才有 DOM 可画；
            空槽位只隐藏，不卸载，避免切换槽位时重建整张图。
            `data-filled` 由非空槽位数驱动，空槽位**不占行**（spec §14.2）。 */}
        <div className="chart-panes"
          data-filled={slots.filter(slot => slot.panel !== null).length}>
          {slots.map(({ pane, ref, panel, size }, position) => {
            const label = panel ? panelLabel(props.dataset.chart, panel) : '副图';
            const visible = panel !== null;
            return (
              <div key={pane} hidden={!visible} data-slot-height={size}>
                <ChartPane name={pane} label={label} ref={ref}
                  slot={position as 0 | 1 | 2}>
                  <span tabIndex={visible ? 0 : undefined}
                    aria-label={`${label}副图`} onKeyDown={event => {
                      const last = props.dataset.bars.length - 1;
                      const positions: Record<string, number> = {
                        ArrowLeft: Math.max(0, index - 1),
                        ArrowRight: Math.min(last, index + 1),
                        Home: 0, End: last,
                      };
                      const next = positions[event.key];
                      if (next === undefined || event.altKey
                        || event.ctrlKey || event.metaKey) return;
                      event.preventDefault();
                      native.controller?.setSelection(next, 'keyboard');
                    }}>
                    {legend(getSlotReadoutKeys(panel))}
                    {panel
                      ? <SlotTrend dataset={props.dataset} panel={panel} index={index} />
                      : null}
                  </span>
                </ChartPane>
              </div>
            );
          })}
        </div>
      </div>
  );
}

function createLegacyChart(host: HTMLElement, bars: Bar[],
  indicators?: Partial<Indicators>) {
  const theme = readChartPalette();
  const chart = createChart(host, {
    ...theme.axes, height: 320, width: Math.max(1, host.clientWidth),
    layout: { ...theme.axes.layout,
      background: { type: ColorType.Solid, color: 'transparent' } },
  });
  const candles = chart.addCandlestickSeries({
    ...theme.candles, borderVisible: false,
  });
  candles.setData(bars.map(b => ({ time: b.ts as UTCTimestamp,
    open: b.o, high: b.h, low: b.l, close: b.c })));
  const lines = new Map<string, ISeriesApi<'Line'>>();
  for (const key of ['ma5', 'ma20', 'ma60'] as const) {
    const values = indicators?.[key];
    if (!values?.length) continue;
    const line = chart.addLineSeries({
      lineWidth: 1, color: theme.seriesColor(key),
    });
    line.setData(bars.map((bar, index) => {
      const time = bar.ts as UTCTimestamp;
      const value = values[index];
      return value == null ? { time } : { time, value };
    }));
    lines.set(key, line);
  }
  chart.timeScale().fitContent();
  return { chart, candles, lines };
}

/** 旧服务返回的行情保留蜡烛和已有均线。 */
function LegacyChart({ bars, indicators }: {
  bars: Bar[]; indicators?: Partial<Indicators>;
}) {
  const container = useRef<HTMLDivElement>(null);
  const native = useRef<ReturnType<typeof createLegacyChart> | null>(null);
  const resolvedTheme = useUiStore(state => state.resolvedTheme);
  useLayoutEffect(() => {
    const host = container.current;
    if (!host) return;
    const instance = createLegacyChart(host, bars, indicators);
    native.current = instance;
    const observer = new ResizeObserver(() => instance.chart.applyOptions({
      width: Math.max(1, host.clientWidth),
    }));
    observer.observe(host);
    return () => {
      native.current = null;
      observer.disconnect();
      instance.chart.remove();
    };
  }, [bars, indicators]);
  useLayoutEffect(() => {
    const instance = native.current;
    if (!instance) return;
    const theme = readChartPalette();
    instance.chart.applyOptions(theme.axes);
    instance.candles.applyOptions(theme.candles);
    instance.lines.forEach((line, key) =>
      line.applyOptions({ color: theme.seriesColor(key) }));
  }, [resolvedTheme]);
  return <div ref={container} className="chart-legacy" aria-label="简化 K 线图" />;
}
