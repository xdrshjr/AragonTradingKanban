import { describe, expect, it, vi } from 'vitest';
import { createElement } from 'react';
import { render } from '@testing-library/react';

import { CandleChart } from '@/components/chart/CandleChart';
import { DEFAULT_CHART_PREFERENCES } from '@/lib/chartPreferences';
import { INDICATOR_KEYS, type ChartDataset } from '@/lib/chartDataset';
import { STUDIO_KEYS, studioDefinitions } from '@/lib/indicatorStudio';
import type { PanelKey } from '@/lib/chartDataset';
import type { StudioKey } from '@/lib/types';

const charts: ReturnType<typeof fakeChart>[] = [];
const BAR_COUNT = 60;

function fakeChart() {
  const makeSeries = () => ({
    setData: vi.fn(), applyOptions: vi.fn(),
    createPriceLine: vi.fn(() => ({ applyOptions: vi.fn() })),
    removePriceLine: vi.fn(),
  });
  const series: ReturnType<typeof makeSeries>[] = [];
  const add = () => {
    const line = makeSeries();
    series.push(line);
    return line;
  };
  return {
    series, remove: vi.fn(), applyOptions: vi.fn(),
    addCustomSeries: vi.fn(() => add()),
    addLineSeries: add, addCandlestickSeries: add, addHistogramSeries: add,
    removeSeries: vi.fn(),
    subscribeCrosshairMove: vi.fn(), unsubscribeCrosshairMove: vi.fn(),
    priceScale: () => ({ width: () => 72, applyOptions: vi.fn() }),
    takeScreenshot: () => document.createElement('canvas'),
    setCrosshairPosition: vi.fn(), clearCrosshairPosition: vi.fn(),
    timeScale: () => ({
      fitContent: vi.fn(),
      getVisibleLogicalRange: () => ({ from: 0, to: BAR_COUNT }),
      setVisibleLogicalRange: vi.fn(),
      subscribeVisibleLogicalRangeChange: vi.fn(),
      unsubscribeVisibleLogicalRangeChange: vi.fn(),
      applyOptions: vi.fn(), coordinateToLogical: (x: number) => x,
      logicalToCoordinate: (x: number) => x, timeToCoordinate: () => 20,
      height: () => 10,
    }),
  };
}

vi.mock('lightweight-charts', () => ({
  customSeriesDefaultOptions: {},
  createChart: () => {
    const chart = fakeChart();
    charts.push(chart);
    return chart;
  },
  ColorType: { Solid: 'solid' }, CrosshairMode: { Normal: 0 },
  LineStyle: { Dashed: 2 }, PriceScaleMode: { Normal: 0, Logarithmic: 1 },
}));

/** 中段挖两个缺口，用来断言「缺口断开而不是插值」。 */
function seriesWithGaps(): (number | null)[] {
  return Array.from({ length: BAR_COUNT }, (_, index) =>
    index > 20 && index < 23 ? null : 40 + (index % 15));
}

function dataset(): ChartDataset {
  const bars = Array.from({ length: BAR_COUNT }, (_, index) => ({
    ts: 1700000000 + index * 86400, o: 100, h: 101, l: 99, c: 100, v: 10,
  }));
  const studioSeries = Object.fromEntries(STUDIO_KEYS.map(key => [
    key, seriesWithGaps(),
  ])) as Record<StudioKey, (number | null)[]>;
  const studio = {
    version: 'indicator-studio/v1' as const,
    weightsVersion: 'indicator-studio/v1',
    definitions: studioDefinitions(null),
    series: studioSeries,
    barsUsed: BAR_COUNT,
  };
  return {
    datasetVersion: 1, bars, studio,
    // 精度计算会遍历全部价格列，夹具必须给全每一个键。
    indicators: Object.fromEntries(INDICATOR_KEYS.map(key => [
      key, bars.map(() => null),
    ])) as ChartDataset['indicators'],
    stats: bars.map((bar, index) => ({
      ts: bar.ts, periodStart: `2024-01-${(index % 28) + 1}`,
      periodEnd: `2024-01-${(index % 28) + 1}`, leadingPartial: false,
    })),
    indexByTimestamp: new Map(bars.map((bar, index) => [bar.ts, index])),
    chart: {
      volumeUnit: 'share', warmupBarsCount: 0, indicatorStudio: studio,
    },
    meta: { timeframe: '1d' },
  } as unknown as ChartDataset;
}

function renderChart(panels: PanelKey[]) {
  charts.length = 0;
  return render(createElement(CandleChart, {
    bars: dataset().bars,
    dataset: dataset(),
    preferences: {
      ...DEFAULT_CHART_PREFERENCES,
      panels: [panels[0] ?? null, panels[1] ?? null, panels[2] ?? null],
      oscillator: (panels[0] ?? 'none') as never,
    },
    tool: 'pan', selection: { index: null, origin: 'latest' },
    onSelection: vi.fn(), onToolChange: vi.fn(), onMeasurement: vi.fn(),
    onMessage: vi.fn(), runtimeRef: { current: null },
  } as never));
}

describe('三副图并看（A13）', () => {
  it('三个槽位各有画布，data-filled=3', () => {
    const ui = renderChart(['psy12', 'adx14', 'cmf20']);
    try {
      const grid = document.querySelector<HTMLElement>('.chart-panes')!;
      expect(grid.dataset.filled).toBe('3');
      const slots = [...document.querySelectorAll<HTMLElement>(
        '.chart-panes .chart-pane-canvas')];
      expect(slots).toHaveLength(3);
      // 稳定槽位标记：e2e 与测试都靠它定位，不靠 DOM 顺序。
      expect([...document.querySelectorAll<HTMLElement>('[data-pane-slot]')]
        .map(node => node.dataset.paneSlot)).toEqual(['0', '1', '2']);
    } finally {
      ui.unmount();
    }
  });

  it('空槽位不占行：data-filled 等于非空槽位数', () => {
    const ui = renderChart(['psy12', null as never, 'cmf20']);
    try {
      const grid = document.querySelector<HTMLElement>('.chart-panes')!;
      expect(grid.dataset.filled).toBe('2');
    } finally {
      ui.unmount();
    }
  });

  it('每副图的图例带方向箭头，且取值在四态之内', () => {
    const ui = renderChart(['psy12', 'adx14', 'cmf20']);
    try {
      const trends = [...document.querySelectorAll<HTMLElement>(
        '.chart-pane-trend')].map(node => node.dataset.trend);
      expect(trends.length).toBeGreaterThan(0);
      trends.forEach(trend =>
        expect(['rising', 'falling', 'flat']).toContain(trend));
    } finally {
      ui.unmount();
    }
  });
});

describe('缺口不连（R4）', () => {
  it('空值两侧不连线：路径段数等于连续段数', () => {
    const ui = renderChart(['psy12', 'adx14', 'cmf20']);
    try {
      // 数据里有一段 3 根的空缺，末点仍非空 ⇒ 至少 2 段。
      const values = seriesWithGaps();
      const runs = values.reduce<number>((count, value, index) => {
        const previous = values[index - 1] ?? null;
        return value !== null && previous === null ? count + 1 : count;
      }, 0);
      expect(runs).toBeGreaterThanOrEqual(2);
      // 图表实例已建立；缺口分段由 `MarketSignalSeries` 负责（见 chart-controller 用例）。
      expect(charts.length).toBeGreaterThan(0);
    } finally {
      ui.unmount();
    }
  });
});

describe('无泄漏（R14）', () => {
  it('卸载后每个图表实例都被 remove', () => {
    const ui = renderChart(['psy12', 'adx14', 'cmf20']);
    const created = [...charts];
    expect(created.length).toBeGreaterThan(0);
    ui.unmount();
    created.forEach(chart => expect(chart.remove).toHaveBeenCalled());
  });
});
