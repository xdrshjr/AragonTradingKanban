import { describe, expect, it, vi } from 'vitest';
import { createElement } from 'react';
import { act, render } from '@testing-library/react';

import { createController } from '@/components/chart/ChartController';
import { CandleChart } from '@/components/chart/CandleChart';
import { useUiStore } from '@/lib/store';
import { MarketSignalSeries } from '@/components/chart/MarketSignalSeries';
import type {
  Coordinate, CustomSeriesOptions, ICustomSeriesPaneRenderer, UTCTimestamp,
} from 'lightweight-charts';
import { DEFAULT_CHART_PREFERENCES } from '@/lib/chartPreferences';
import type { ChartDataset } from '@/lib/chartDataset';
import { MARKET_SIGNAL_KEYS, MARKET_SIGNALS } from '@/lib/marketSignals';
import type { MarketSignals } from '@/lib/types';

const charts: ReturnType<typeof fakeChart>[] = [];
function fakeChart() {
  let range = { from: 0, to: 3 };
  const listeners = new Set<(value: typeof range) => void>();
  const makeSeries = () => ({
      setData: vi.fn(), applyOptions: vi.fn(),
      createPriceLine: vi.fn((_options: { price: number }) => ({
        applyOptions: vi.fn(),
      })), removePriceLine: vi.fn(),
  });
  const series: ReturnType<typeof makeSeries>[] = [];
  const fitContent = vi.fn();
  const add = () => {
    const line = makeSeries();
    series.push(line);
    return line;
  };
  return {
    series, remove: vi.fn(), applyOptions: vi.fn(),
    addCustomSeries: vi.fn((_view: unknown, _options: {
      autoscaleInfoProvider(): { priceRange: { minValue: number; maxValue: number } };
    }) => add()),
    addLineSeries: add, addCandlestickSeries: add,
    addHistogramSeries: add, removeSeries: vi.fn(),
    subscribeCrosshairMove: vi.fn(), unsubscribeCrosshairMove: vi.fn(),
    priceScale: () => ({ width: () => 72, applyOptions: vi.fn() }),
    takeScreenshot: () => document.createElement('canvas'),
    timeScale: () => ({
      fitContent,
      getVisibleLogicalRange: () => range,
      setVisibleLogicalRange: (value: typeof range) => {
        range = value;
        listeners.forEach((listener) => listener(value));
      },
      subscribeVisibleLogicalRangeChange: (cb: typeof listeners extends
        Set<infer T> ? T : never) => listeners.add(cb),
      unsubscribeVisibleLogicalRangeChange: vi.fn(),
      applyOptions: vi.fn(), coordinateToLogical: (x: number) => x,
      logicalToCoordinate: (x: number) => x,
      timeToCoordinate: () => 20,
    }),
    setCrosshairPosition: vi.fn(), clearCrosshairPosition: vi.fn(),
  };
}

vi.mock('lightweight-charts', () => ({
  customSeriesDefaultOptions: {},
  createChart: () => {
    const chart = fakeChart(); charts.push(chart); return chart;
  },
  ColorType: { Solid: 'solid' }, CrosshairMode: { Normal: 0 },
  LineStyle: { Dashed: 2 }, PriceScaleMode: { Normal: 0, Logarithmic: 1 },
}));

function dataset(): ChartDataset {
  const bars = [1, 2, 3].map((c, i) => ({
    ts: 1700000000 + i * 86400, o: c, h: c, l: c, c, v: 0,
  }));
  return {
    datasetVersion: 1, bars,
    indicators: { ma5: [null, null, null] },
    stats: bars.map((bar, i) => ({
      ts: bar.ts, periodStart: `2023-11-${14 + i}`,
      periodEnd: `2023-11-${14 + i}`, leadingPartial: false,
    })),
    indexByTimestamp: new Map(bars.map((bar, i) => [bar.ts, i])),
    chart: { volumeUnit: 'share', warmupBarsCount: 0 },
    meta: { timeframe: '1d' },
  } as unknown as ChartDataset;
}

describe('同步图表控制器', () => {
  it('切换外观时更新已有线、参考线与柱点，保留视口和选择', () => {
    charts.length = 0;
    const style = document.documentElement.style;
    const colors = {
      '--chart-up': '#ae3341', '--chart-down': '#176342',
      '--series-amber': '#805500', '--series-sky': '#006873',
      '--text-tertiary': '#58645d',
    };
    const controller = createController({
      containers: { main: document.createElement('div'),
        volume: document.createElement('div'),
        oscillator: document.createElement('div') },
      initialSettings: DEFAULT_CHART_PREFERENCES, onSelection: vi.fn(),
    });
    try {
      const source = dataset();
      source.indicators.macdHistogram = [null, -.3, .4];
      controller.setDataset(source);
      controller.setSelection(1, 'keyboard');
      controller.setViewport({ from: .1, to: 2.4 });
      const runtime = controller.snapshotRuntime();
      const [main, volume, oscillator] = charts;
      const macdLine = oscillator!.series[1]!;
      const reference = macdLine.createPriceLine.mock.results[0]!.value!;
      Object.entries(colors).forEach(([key, value]) =>
        style.setProperty(key, value));
      controller.refreshTheme();
      expect(charts).toHaveLength(3);
      expect(main!.series[1]!.applyOptions).toHaveBeenCalledWith(
        expect.objectContaining({ upColor: colors['--chart-up'] }));
      expect(main!.series[2]!.applyOptions).toHaveBeenCalledWith({
        color: colors['--series-amber'],
      });
      expect(reference.applyOptions).toHaveBeenCalledWith({
        color: colors['--text-tertiary'],
      });
      expect(volume!.series[1]!.setData.mock.lastCall![0][1].color)
        .toBe(colors['--chart-up']);
      const points = oscillator!.series[3]!.setData.mock.lastCall![0];
      expect(points.map((point: { color?: string }) => point.color)).toEqual([
        undefined, colors['--chart-down'], colors['--chart-up'],
      ]);
      expect(controller.snapshotRuntime()).toEqual(runtime);
      const settings = { ...DEFAULT_CHART_PREFERENCES, oscillator: 'rsi' as const };
      controller.applySettings(settings);
      const rsi = oscillator!.series.at(-1)!;
      controller.refreshTheme();
      for (const ref of rsi.createPriceLine.mock.results) {
        expect(ref.value!.applyOptions).toHaveBeenCalledWith({
          color: colors['--text-tertiary'],
        });
      }
      controller.applySettings({ ...settings, oscillator: 'psy12' });
      const signal = oscillator!.addCustomSeries.mock.results[0]!.value!;
      controller.refreshTheme();
      expect(oscillator!.addCustomSeries).toHaveBeenCalledTimes(1);
      expect(signal.applyOptions).toHaveBeenCalledWith({
        color: colors['--series-sky'],
      });
      expect(signal.createPriceLine.mock.results[0]!.value!.applyOptions)
        .toHaveBeenCalledWith({ color: colors['--text-tertiary'] });
      expect(main!.timeScale().getVisibleLogicalRange()).toEqual(runtime.viewport);
    } finally {
      Object.keys(colors).forEach(key => style.removeProperty(key));
      controller.destroy();
    }
  });

  it('简化图切换外观后保留缩放和实例', () => {
    charts.length = 0;
    const source = dataset();
    const ui = render(createElement(CandleChart, {
      bars: source.bars, indicators: source.indicators,
      preferences: DEFAULT_CHART_PREFERENCES,
      tool: 'pan', selection: { index: null, origin: 'latest' },
      onSelection: vi.fn(), onToolChange: vi.fn(), onMeasurement: vi.fn(),
      onMessage: vi.fn(), runtimeRef: { current: null },
    }));
    const chart = charts[0]!;
    const scale = chart.timeScale();
    const range = { from: 1.2, to: 2.6 };
    scale.setVisibleLogicalRange(range);
    const style = document.documentElement.style;
    style.setProperty('--series-amber', '#805500');
    try {
      act(() => useUiStore.setState({ resolvedTheme: 'light' }));
      expect(chart.series[1]!.applyOptions)
        .toHaveBeenCalledWith({ color: '#805500' });
      expect(charts).toHaveLength(1);
      expect(scale.fitContent).toHaveBeenCalledTimes(1);
      expect(scale.getVisibleLogicalRange()).toEqual(range);
    } finally {
      ui.unmount();
      style.removeProperty('--series-amber');
      useUiStore.setState({ resolvedTheme: 'dark' });
    }
  });
  it('只连接逻辑时间连续的点，孤点独立绘制', () => {
    const ctx = { beginPath: vi.fn(), stroke: vi.fn(), fillRect: vi.fn(),
      moveTo: vi.fn(), lineTo: vi.fn() };
    const renderer = new MarketSignalSeries();
    renderer.update({
      bars: [0, 1, 3, 5, 6].map(time => ({ time, x: time * 10,
        originalData: { time: time as UTCTimestamp, value: .5 },
        barColor: '#38bdf8' })),
      barSpacing: 10, visibleRange: { from: 0, to: 5 },
    }, { color: '#38bdf8' } as CustomSeriesOptions);
    type Draw = Parameters<ICustomSeriesPaneRenderer['draw']>;
    const target = { useMediaCoordinateSpace: (draw: (scope: unknown) => void) =>
      draw({ context: ctx }) } as unknown as Draw[0];
    const toY = () => 10 as Coordinate;
    renderer.draw(target, toY);
    expect(ctx.moveTo.mock.calls).toEqual([[0, 10], [30, 10], [50, 10]]);
    expect(ctx.lineTo.mock.calls).toEqual([[10, 10], [60, 10]]);
    expect(ctx.fillRect.mock.calls).toEqual([[28.75, 8.75, 2.5, 2.5]]);
    renderer.destroy();
    renderer.draw(target, toY);
    expect(ctx.stroke).toHaveBeenCalledTimes(1);
  });
  it('六个副图按可见域缩放，保留孤点与空点，切换释放旧线', () => {
    charts.length = 0;
    const containers = { main: document.createElement('div'),
      volume: document.createElement('div'), oscillator: document.createElement('div') };
    for (const host of Object.values(containers)) {
      Object.defineProperty(host, 'clientWidth', { value: 420 });
    }
    const controller = createController({
      containers,
      initialSettings: DEFAULT_CHART_PREFERENCES, onSelection: vi.fn(),
    });
    const data = dataset();
    const values = [2, 55, -8, -.4, 3, .7];
    data.chart.marketSignals = { version: 'market-signals/v1', series:
      Object.fromEntries(MARKET_SIGNAL_KEYS.map((key, i) =>
        [key, [values[i], null, values[i]]])) as MarketSignals['series'] };
    controller.setDataset(data);
    const plot = charts[2]!;
    const limits = [[0, 2], [0, 100], [-8, 0], [-1, 1], [0, 3], [0, 1]];
    MARKET_SIGNAL_KEYS.forEach((oscillator, i) => {
      controller.applySettings({ ...DEFAULT_CHART_PREFERENCES, oscillator });
      const line = plot.addCustomSeries.mock.results[i]!.value!;
      const options = plot.addCustomSeries.mock.calls[i]![1];
      expect(Object.values(options.autoscaleInfoProvider().priceRange)).toEqual(limits[i]);
      expect(line.setData.mock.lastCall![0][1]).toEqual({ time: data.bars[1]!.ts });
      expect(line.createPriceLine.mock.calls.map(([p]: [{ price: number }]) => p.price))
        .toEqual(MARKET_SIGNALS[oscillator].reference === undefined
          ? [] : [MARKET_SIGNALS[oscillator].reference]);
      controller.setSelection(1, 'keyboard');
      expect(controller.snapshotRuntime().selection.index).toBe(1);
      const panes = controller.capturePanes();
      expect(panes.map(pane => pane.guideX)).toEqual([20, 20, 20]);
      expect(panes.at(-1)?.label).toContain('2023-11-15 · —');
    });
    expect(plot.removeSeries).toHaveBeenCalledTimes(8);
    controller.applySettings({ ...DEFAULT_CHART_PREFERENCES, oscillator: 'psy12', volume: false });
    controller.applySettings({ ...DEFAULT_CHART_PREFERENCES, oscillator: 'psy12', volume: true });
    expect(controller.capturePanes().map(pane => pane.label)).toEqual([
      '价格', 'VOL · MAVOL5 · MAVOL10', expect.stringContaining('上涨占比'),
    ]);
    controller.destroy();
    expect(plot.remove).toHaveBeenCalledTimes(1);
  });
  it('空指标保留全部时间点，开关pane不重建主图，销毁幂等', () => {
    charts.length = 0;
    const containers = {
      main: document.createElement('div'),
      volume: document.createElement('div'),
      oscillator: document.createElement('div'),
    };
    const controller = createController({
      containers, initialSettings: DEFAULT_CHART_PREFERENCES,
      onSelection: vi.fn(),
    });
    controller.setDataset(dataset());
    const main = charts[0]!;
    expect(main.series.some((s) => s.setData.mock.calls.some(([points]) =>
      points.length === 3 && points.every((p: { time: number }) =>
        typeof p.time === 'number')))).toBe(true);
    controller.applySettings({
      ...DEFAULT_CHART_PREFERENCES, volume: false, oscillator: 'none',
    });
    expect(main.remove).not.toHaveBeenCalled();
    expect(charts[1]!.remove).toHaveBeenCalledTimes(1);
    controller.locate(0);
    expect(controller.snapshotRuntime().viewport).toEqual({ from: -.5, to: 5 });
    controller.setViewport({ from: -10, to: 20 });
    const sameDataset = controller.snapshotRuntime();
    controller.setViewport({ from: 0, to: 3 });
    controller.restoreRuntime(sameDataset);
    expect(controller.snapshotRuntime().viewport).toEqual({ from: -10, to: 20 });
    controller.setViewport({ from: -1, to: 2 });
    expect(controller.snapshotRuntime().viewport).toEqual({ from: -1, to: 2 });
    controller.setViewport({ from: 0, to: 1 });
    controller.setSelection(2, 'keyboard');
    const visible = controller.snapshotRuntime().viewport!;
    expect(visible.from).toBeLessThanOrEqual(2);
    expect(visible.to).toBeGreaterThanOrEqual(2);
    controller.destroy(); controller.destroy();
    expect(main.remove).toHaveBeenCalledTimes(1);
  });

  it('同索引刷新为null时清除旧水平光标，选择按ts恢复', () => {
    charts.length = 0;
    const onSelection = vi.fn();
    const controller = createController({
      containers: {
        main: document.createElement('div'),
        volume: document.createElement('div'),
        oscillator: document.createElement('div'),
      }, initialSettings: {
        ...DEFAULT_CHART_PREFERENCES, oscillator: 'rsi',
      }, onSelection,
    });
    const original = dataset();
    original.indicators.rsi14 = [null, 60, 70];
    controller.setDataset(original);
    controller.setSelection(1, 'keyboard');
    const oscillator = charts[2]!;
    expect(oscillator.setCrosshairPosition).toHaveBeenCalled();
    oscillator.clearCrosshairPosition.mockClear();
    const updated = { ...original, datasetVersion: 2, indicators: {
      ...original.indicators, rsi14: [null, null, null],
    } };
    controller.setDataset(updated);
    expect(oscillator.clearCrosshairPosition).toHaveBeenCalled();
    expect(controller.snapshotRuntime().selection).toEqual({
      index: 1, origin: 'keyboard',
    });
    const inserted = { ...updated, datasetVersion: 3,
      bars: [{ ...updated.bars[0]!, ts: 1699900000 }, ...updated.bars],
    };
    inserted.indexByTimestamp = new Map(inserted.bars.map((b, i) => [b.ts, i]));
    inserted.stats = [updated.stats[0]!, ...updated.stats];
    controller.setDataset(inserted);
    expect(controller.snapshotRuntime().selection.index).toBe(2);
    controller.destroy();
  });

  it('程序事件不覆盖固定选择，跨pane待清理不会闪回最新', () => {
    vi.useFakeTimers();
    charts.length = 0;
    const containers = {
      main: document.createElement('div'),
      volume: document.createElement('div'),
      oscillator: document.createElement('div'),
    };
    const controller = createController({ containers,
      initialSettings: DEFAULT_CHART_PREFERENCES, onSelection: vi.fn() });
    controller.setDataset(dataset());
    const move = charts[0]!.subscribeCrosshairMove.mock.calls[0]![0];
    containers.main.dispatchEvent(new Event('pointerenter'));
    controller.setSelection(1, 'touch');
    move({ time: undefined });
    vi.advanceTimersByTime(20);
    expect(controller.snapshotRuntime().selection.origin).toBe('touch');
    controller.setSelection(1, 'pointer');
    move({ time: undefined, sourceEvent: {} });
    containers.volume.dispatchEvent(new Event('pointerenter'));
    vi.advanceTimersByTime(20);
    expect(controller.snapshotRuntime().selection.index).toBe(1);
    controller.destroy(); vi.useRealTimers();
  });

  it('原生范围延迟应用后在下一帧重新定位共享竖线', () => {
    vi.useFakeTimers(); charts.length = 0;
    const main = document.createElement('div');
    const controller = createController({ containers: { main,
      volume: document.createElement('div'),
      oscillator: document.createElement('div'),
    }, initialSettings: DEFAULT_CHART_PREFERENCES, onSelection: vi.fn() });
    controller.setDataset(dataset());
    vi.advanceTimersByTime(40);
    let coordinate = 20;
    const chart = charts[0]!;
    const scale = chart.timeScale();
    chart.timeScale = () => ({ ...scale,
      timeToCoordinate: () => coordinate,
    });
    controller.setSelection(1, 'keyboard');
    controller.setViewport({ from: -.5, to: 2 });
    coordinate = 40;
    vi.advanceTimersByTime(20);
    expect(main.querySelector<HTMLElement>('.chart-shared-crosshair')
      ?.style.left).toBe('40px');
    controller.destroy(); vi.useRealTimers();
  });
});
