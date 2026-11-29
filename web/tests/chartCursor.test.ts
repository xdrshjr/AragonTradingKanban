import { describe, expect, it, vi } from 'vitest';
import { act } from '@testing-library/react';

import { createController } from '@/components/chart/ChartController';
import { resolveKeyboardIndex } from '@/components/chart/ChartInteraction';
import { DEFAULT_CHART_PREFERENCES } from '@/lib/chartPreferences';
import type { ChartDataset } from '@/lib/chartDataset';
import type { ChartSelection } from '@/lib/chartDataset';

const charts: ReturnType<typeof fakeChart>[] = [];

function fakeChart() {
  let range = { from: 0, to: 3 };
  const listeners = new Set<(value: typeof range) => void>();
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
  const customOptions: unknown[] = [];
  return {
    series, customOptions, remove: vi.fn(), applyOptions: vi.fn(),
    addCustomSeries: vi.fn((_view: unknown, options: unknown) => {
      customOptions.push(options);
      return add();
    }),
    addLineSeries: add, addCandlestickSeries: add, addHistogramSeries: add,
    removeSeries: vi.fn(),
    subscribeCrosshairMove: vi.fn(), unsubscribeCrosshairMove: vi.fn(),
    priceScale: () => ({ width: () => 72, applyOptions: vi.fn() }),
    takeScreenshot: () => document.createElement('canvas'),
    setCrosshairPosition: vi.fn(), clearCrosshairPosition: vi.fn(),
    timeScale: () => ({
      fitContent: vi.fn(),
      getVisibleLogicalRange: () => range,
      setVisibleLogicalRange: (value: typeof range) => {
        range = value;
        listeners.forEach(listener => listener(value));
      },
      subscribeVisibleLogicalRangeChange: (cb: (value: typeof range) => void) =>
        listeners.add(cb),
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

const BARS = 40;

function dataset(): ChartDataset {
  const bars = Array.from({ length: BARS }, (_, index) => ({
    ts: 1700000000 + index * 86400, o: 10, h: 11, l: 9, c: 10, v: 0,
  }));
  return {
    datasetVersion: 1, bars,
    indicators: { ma5: bars.map(() => null) },
    stats: bars.map((bar, index) => ({
      ts: bar.ts, periodStart: `2023-11-${(index % 28) + 1}`,
      periodEnd: `2023-11-${(index % 28) + 1}`, leadingPartial: false,
    })),
    indexByTimestamp: new Map(bars.map((bar, index) => [bar.ts, index])),
    chart: { volumeUnit: 'share', warmupBarsCount: 0 },
    meta: { timeframe: '1d' },
  } as unknown as ChartDataset;
}

function threeSlotController() {
  charts.length = 0;
  const hosts = {
    main: document.createElement('div'),
    oscillator: document.createElement('div'),
    oscillator2: document.createElement('div'),
    oscillator3: document.createElement('div'),
  };
  Object.values(hosts).forEach(host => {
    Object.defineProperty(host, 'clientWidth', { value: 420 });
    Object.defineProperty(host, 'clientHeight', { value: 96 });
  });
  const selections: ChartSelection[] = [];
  const controller = createController({
    containers: hosts,
    initialSettings: {
      ...DEFAULT_CHART_PREFERENCES,
      panels: ['psy12', 'adx14', 'cmf20'],
      // 槽位 0 必须是统计线：旧单值若仍是 `macd`，`activePanels` 会把它协调进
      // 槽位 0，那里只有经典三件（原生折线），没有被推送固定域的载体。
      oscillator: 'psy12' as const,
    },
    onSelection: selection => selections.push({ ...selection }),
  });
  controller.setDataset(dataset());
  return { controller, selections, charts };
}

describe('光标联动：一个下标，多处消费', () => {
  it('一次 setSelection 只派发一次，且三副图共享同一下标', () => {
    const { controller, selections, charts: panes } = threeSlotController();
    try {
      selections.length = 0;
      controller.setSelection(7, 'pointer');
      // `origin` 是回声抑制键：发起者自带来源，不需要另建一套光标真源。
      expect(selections).toHaveLength(1);
      expect(selections[0]).toEqual({ index: 7, origin: 'pointer' });
      const runtime = controller.snapshotRuntime();
      expect(runtime.selection).toEqual({ index: 7, origin: 'pointer' });
      // 三个副图位各自建了 chart：主图 + 三副图 = 4 个实例。
      expect(panes).toHaveLength(4);
    } finally {
      controller.destroy();
    }
  });

  it('同下标同来源重复调用不再回调（回声抑制）', () => {
    const { controller, selections } = threeSlotController();
    try {
      controller.setSelection(5, 'pointer');
      selections.length = 0;
      controller.setSelection(5, 'pointer');
      expect(selections).toHaveLength(0);
      // 同下标不同来源仍然发布：来源变了才算新的一次交互。
      controller.setSelection(5, 'keyboard');
      expect(selections).toEqual([{ index: 5, origin: 'keyboard' }]);
    } finally {
      controller.destroy();
    }
  });

  it('越界下标被拒绝，不发布不存在的 K 线', () => {
    const { controller, selections } = threeSlotController();
    try {
      // `setDataset` 会先发布一次 `latest`，先清掉再断言。
      selections.length = 0;
      controller.setSelection(BARS, 'keyboard');
      controller.setSelection(-1, 'keyboard');
      expect(selections).toHaveLength(0);
    } finally {
      controller.destroy();
    }
  });
});

describe('键盘等价入口', () => {
  it('ArrowLeft/Right 逐根移动，Home/End 到两端', () => {
    expect(resolveKeyboardIndex('ArrowLeft', 10, BARS)).toBe(9);
    expect(resolveKeyboardIndex('ArrowRight', 10, BARS)).toBe(11);
    expect(resolveKeyboardIndex('Home', 10, BARS)).toBe(0);
    expect(resolveKeyboardIndex('End', 10, BARS)).toBe(BARS - 1);
  });

  it('两端夹紧，无光标时从最新一根起步', () => {
    expect(resolveKeyboardIndex('ArrowLeft', 0, BARS)).toBe(0);
    expect(resolveKeyboardIndex('ArrowRight', BARS - 1, BARS)).toBe(BARS - 1);
    expect(resolveKeyboardIndex('ArrowLeft', null, BARS)).toBe(BARS - 2);
    expect(resolveKeyboardIndex('ArrowRight', null, BARS)).toBe(BARS - 1);
  });

  it('不移动光标的键返回 null，空数据集也返回 null', () => {
    expect(resolveKeyboardIndex('+', 5, BARS)).toBeNull();
    expect(resolveKeyboardIndex('ArrowRight', 5, 0)).toBeNull();
  });
});

describe('固定轴域与参考线可通过控制器推进去', () => {
  it('setDomain 后轴域不再被数据撑开', () => {
    const { controller, charts: panes } = threeSlotController();
    try {
      act(() => controller.setDomain([0, 100]));
      // 槽位 0 的统计线是唯一带 `autoscaleInfoProvider` 的自定义 series；
      // 用行为特征定位 pane，不靠数组下标（volume 默认开启会插在中间）。
      const providers = panes.flatMap(pane => (pane as unknown as {
        customOptions: { autoscaleInfoProvider?(): unknown }[];
      }).customOptions ?? [])
        .map(options => options.autoscaleInfoProvider)
        .filter((provider): provider is () => unknown => Boolean(provider));
      expect(providers.length).toBeGreaterThan(0);
      const fixed = { priceRange: { minValue: 0, maxValue: 100 } };
      // 轴域由呈现模型决定：行情只有 10 也不该被压扁成 [9,11]。
      // 只断言**槽位 0** 的 provider；其它槽位没有推送域，返回 null 是正确行为。
      expect(providers.some(provider => {
        const result = provider() as { priceRange?: { minValue: number;
          maxValue: number } } | null;
        return result?.priceRange?.minValue === fixed.priceRange.minValue
          && result?.priceRange?.maxValue === fixed.priceRange.maxValue;
      })).toBe(true);
      // 非法域被静默忽略，不写入半成品：固定轴域数量不变。
      const before = providers.filter(provider => provider() !== null).length;
      act(() => controller.setDomain([100, 0]));
      expect(providers.filter(provider => provider() !== null).length)
        .toBe(before);
    } finally {
      controller.destroy();
    }
  });

  it('setReferences 重建价格线并释放旧线', () => {
    const { controller, charts: panes } = threeSlotController();
    try {
      act(() => controller.setReferences([
        { value: 25, label: '趋势起步' }, { value: 50, label: '趋势确立' },
      ]));
      const created = panes.flatMap(pane => pane.series)
        .reduce((sum, series) => sum + series.createPriceLine.mock.calls.length, 0);
      expect(created).toBeGreaterThan(0);
      // 第二次推进同一槽位：旧线必须被 `removePriceLine` 摘掉，而不是只改样式。
      act(() => controller.setReferences([{ value: 25, label: '趋势起步' }]));
      const removed = panes.flatMap(pane => pane.series)
        .reduce((sum, series) => sum + series.removePriceLine.mock.calls.length, 0);
      expect(removed).toBeGreaterThan(0);
    } finally {
      controller.destroy();
    }
  });
});

describe('渲染不泄漏', () => {
  it('destroy 后观察者断开、实例移除', () => {
    const { controller, charts: panes } = threeSlotController();
    const copies = [...panes];
    controller.destroy();
    copies.forEach(pane => expect(pane.remove).toHaveBeenCalled());
  });
});
