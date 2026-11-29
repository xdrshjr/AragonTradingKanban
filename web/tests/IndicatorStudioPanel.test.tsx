import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

import { IndicatorStudioPanel } from '@/components/chart/IndicatorStudioPanel';
import {
  ChartContractError, INDICATOR_KEYS, buildChartDataset,
  validateChartResponse, type ChartDataset,
} from '@/lib/chartDataset';
import {
  DEFAULT_CHART_PREFERENCES, setPanel, type ChartPanel,
  type ChartPreferences,
} from '@/lib/chartPreferences';
import { STUDIO_KEYS, studioDefinitions } from '@/lib/indicatorStudio';
import { epochToDate } from '@/lib/format';
import type {
  Bar, BarsResponse, IndicatorStudio, StudioKey,
} from '@/lib/types';

const BAR_COUNT = 130;
const BAR_TS = Date.UTC(2026, 10, 16, 7) / 1000;
const REQUEST = {
  instrumentId: 'CN:600519.SH', timeframe: '1d' as const,
  range: '1y' as const, adjust: 'qfq' as const,
};

function bar(index: number): Bar {
  const close = 100 + index;
  return {
    ts: BAR_TS - 86400 * (BAR_COUNT - index), o: close, h: close + 1,
    l: close - 1, c: close, v: 1_000 + index, amount: null,
  };
}

/** 与 `price-panel.test.tsx` 同构：先造合法响应，再交给 `buildChartDataset`。 */
function barsResponse(count = BAR_COUNT): BarsResponse {
  const bars = Array.from({ length: count }, (_, index) => bar(index));
  return {
    instrument: {
      id: REQUEST.instrumentId, symbol: '600519.SH',
      name: '贵州茅台', market: 'CN', currency: 'CNY',
    } as BarsResponse['instrument'],
    bars,
    indicators: Object.fromEntries(INDICATOR_KEYS.map(key => [
      key, bars.map(() => null),
    ])),
    meta: {
      source: 'synthetic', barsCount: bars.length,
      fromTs: bars[0]?.ts ?? null, toTs: bars.at(-1)?.ts ?? null,
      timeframe: '1d', adjust: 'qfq', cached: true, stale: false,
      warnings: [],
    },
    chart: {
      version: 'chart/v1', calculationBarsCount: bars.length,
      warmupBarsCount: 0, historyLimited: true,
      volumeUnit: 'lot', volumeUnitSize: 100, amountCurrency: 'CNY',
      effectiveAdjust: 'qfq', returnBasis: 'adjacent_close',
      indicatorConvention: 'aragon-chart-v1',
      stats: bars.map(row => ({
        ts: row.ts, periodStart: epochToDate(row.ts),
        periodEnd: epochToDate(row.ts), leadingPartial: false,
        previousClose: null, change: null, changePct: null,
        amplitudePct: null,
      })),
    },
  };
}

function nulls(count: number): (number | null)[] {
  return Array.from({ length: count }, () => null);
}

function studioPayload(
  count: number, overrides: Partial<Record<StudioKey, (number | null)[]>>,
): IndicatorStudio {
  return {
    version: 'indicator-studio/v1',
    weightsVersion: 'studio-weights/v1',
    definitions: studioDefinitions(null),
    series: Object.fromEntries(STUDIO_KEYS.map(key => [
      key, overrides[key] ?? nulls(count),
    ])) as IndicatorStudio['series'],
  };
}

/** 按需给数据集挂上新扩展：`dataset.studio` 与 `chart.indicatorStudio` 同源。 */
function attachStudio(
  dataset: ChartDataset, overrides: Partial<Record<StudioKey, (number | null)[]>>,
): ChartDataset {
  const studio = studioPayload(dataset.bars.length, overrides);
  dataset.studio = studio;
  dataset.chart.indicatorStudio = studio;
  return dataset;
}

function preferencesFor(panels: [ChartPanel, ChartPanel, ChartPanel]) {
  let settings: ChartPreferences = DEFAULT_CHART_PREFERENCES;
  for (const [index, panel] of panels.entries()) {
    settings = setPanel(settings, index as 0 | 1 | 2, panel);
  }
  return settings;
}

function renderPanel(
  dataset: ChartDataset,
  preferences: ChartPreferences,
  onClear: (index: 0 | 1 | 2) => void = () => {},
  index: number | null = dataset.bars.length - 1,
) {
  return render(
    <IndicatorStudioPanel dataset={dataset} preferences={preferences}
      index={index} onClear={onClear} />,
  );
}

describe('多视角副图位渲染', () => {
  it('三个槽位按顺序渲染并带各自高度', () => {
    const dataset = attachStudio(buildChartDataset(barsResponse(), 1), {});
    renderPanel(dataset, preferencesFor(['psy12', 'adx14', 'cmf20']));
    const slots = [...document.querySelectorAll<HTMLElement>(
      '.chart-studio-slot')];
    expect(slots).toHaveLength(3);
    expect(slots.map(slot => slot.dataset.slot)).toEqual(['0', '1', '2']);
    expect(slots.map(slot => slot.dataset.height)).toEqual(['3', '2', '2']);
    expect(slots.map(slot => slot.getAttribute('aria-label')))
      .toEqual(['副图位 1：上涨占比', '副图位 2：趋势强度', '副图位 3：量价压力']);
  });

  it('空槽位不渲染，保留原槽位序号与高度', () => {
    const dataset = attachStudio(buildChartDataset(barsResponse(), 1), {});
    renderPanel(dataset, preferencesFor(['psy12', null, 'cmf20']));
    const slots = [...document.querySelectorAll<HTMLElement>(
      '.chart-studio-slot')];
    expect(slots).toHaveLength(2);
    expect(slots.map(slot => slot.dataset.slot)).toEqual(['0', '2']);
    expect(slots.map(slot => slot.dataset.height)).toEqual(['3', '2']);
    expect(screen.queryByLabelText('清空副图位 2')).toBeNull();
  });

  it('三个槽位全空时整块不渲染', () => {
    const dataset = attachStudio(buildChartDataset(barsResponse(), 1), {});
    const { container } = renderPanel(
      dataset, preferencesFor([null, null, null]),
    );
    expect(container.querySelector('.chart-studio-panels')).toBeNull();
  });

  it('清空按钮回报自己被点的是第几个槽位', () => {
    const onClear = vi.fn();
    const dataset = attachStudio(buildChartDataset(barsResponse(), 1), {});
    renderPanel(dataset, preferencesFor(['psy12', 'adx14', 'cmf20']), onClear);
    fireEvent.click(screen.getByLabelText('清空副图位 3'));
    expect(onClear).toHaveBeenCalledWith(2);
    fireEvent.click(screen.getByLabelText('清空副图位 1'));
    expect(onClear).toHaveBeenLastCalledWith(0);
  });
});

describe('多视角副图位读数', () => {
  it('统计线显示当前值、分位与参考线说明', () => {
    // 周期为 20 的 40–59 序列：光标在最后一根时一半样本不超过它。
    const trend = Array.from({ length: BAR_COUNT }, (_, i) => 40 + (i % 20));
    const dataset = attachStudio(buildChartDataset(barsResponse(), 1), {
      sentimentIndex: trend,
    });
    renderPanel(dataset, preferencesFor(['sentimentIndex', null, null]));
    expect(screen.getByTitle('49.0')).toBeTruthy();
    expect(screen.getByText('50 分位')).toBeTruthy();
    expect(screen.getByRole('img', { name: '分位 50' })).toBeTruthy();
    expect(screen.getByText(/参考线 50/)).toBeTruthy();
    expect(screen.getByText(/范围 0–100/)).toBeTruthy();
  });

  it('分位不足时给出空分位条而不是零分位', () => {
    const dataset = attachStudio(buildChartDataset(barsResponse(), 1), {});
    renderPanel(dataset, preferencesFor(['adx14', null, null]));
    expect(screen.getByTitle('无读数')).toBeTruthy();
    expect(screen.queryByRole('img')).toBeNull();
    expect(document.querySelector('.chart-studio-bar--empty')).toBeTruthy();
    expect(screen.getByText(/参考线 25 \/ 50/)).toBeTruthy();
  });

  it('一端固定的指标把自适应端写成「自」', () => {
    const atr = Array.from({ length: BAR_COUNT }, () => 2.34);
    const dataset = attachStudio(buildChartDataset(barsResponse(), 1), {
      atrPercent20: atr,
    });
    renderPanel(dataset, preferencesFor(['atrPercent20', null, null]));
    expect(screen.getByTitle('2.3%')).toBeTruthy();
    expect(screen.getByText(/范围 0–自/)).toBeTruthy();
    expect(screen.queryByText(/参考线/)).toBeNull();
  });

  it('十字线下标决定读数，越界下标退回无读数', () => {
    const psy = Array.from({ length: BAR_COUNT }, (_, i) => 40 + (i % 20));
    const dataset = attachStudio(buildChartDataset(barsResponse(), 1), {
      psy12: psy,
    });
    const preferences = preferencesFor(['psy12', null, null]);
    const { unmount } = renderPanel(dataset, preferences, () => {}, 0);
    // 首根读数为 40；该根的分位窗口不足 120 根，按后端 `percentile_of` 的
    // 「截至该根」口径为空，因此**不显示分位**——既不是 0 分位，也不能拿
    // 全序列末 120 根冒充（那会让读数区与报告各算一套，spec §3.3 / §15.1）。
    expect(screen.getByTitle('40.00%')).toBeTruthy();
    expect(document.querySelector('.chart-studio-percentile')).toBeNull();
    unmount();
    render(
      <IndicatorStudioPanel dataset={dataset} preferences={preferences}
        index={null} onClear={() => {}} />,
    );
    expect(screen.getByTitle('49.00%')).toBeTruthy();
  });
});

describe('多视角副图位对旧服务的降级', () => {
  it('旧服务只有经典振荡时照常渲染且不出分位条', () => {
    const response = barsResponse();
    response.indicators.macd = Array.from(
      { length: BAR_COUNT }, (_, i) => (i - BAR_COUNT) / 10,
    );
    const dataset = buildChartDataset(response, 1);
    expect(dataset.studio).toBeNull();
    expect(dataset.chart.indicatorStudio).toBeUndefined();
    renderPanel(dataset, preferencesFor(['macd', null, null]));
    const slots = [...document.querySelectorAll<HTMLElement>(
      '.chart-studio-slot')];
    expect(slots).toHaveLength(1);
    expect(slots[0]!.getAttribute('aria-label')).toBe('副图位 1：MACD');
    expect(screen.getByTitle('-0.10')).toBeTruthy();
    expect(screen.queryByRole('img')).toBeNull();
    expect(document.querySelector('.chart-studio-bar')).toBeNull();
    expect(screen.getByText('经典振荡，轴域随可见区间自适应')).toBeTruthy();
  });

  it('经典 RSI 槽位带固定参考线说明', () => {
    const dataset = buildChartDataset(barsResponse(), 1);
    dataset.indicators.rsi14 = Array.from({ length: BAR_COUNT }, () => 61.234);
    const { unmount } = renderPanel(
      dataset, preferencesFor(['rsi14', null, null]),
    );
    expect(screen.getByTitle('61.23')).toBeTruthy();
    expect(screen.getByText('经典振荡，轴域随可见区间自适应')).toBeTruthy();
    unmount();
  });
});

describe('多视角副图位的契约边界', () => {
  it('统计线短于行情根数时抛图表契约错误', () => {
    const response = barsResponse();
    const studio = studioPayload(BAR_COUNT, {});
    studio.series.psy12 = [1, 2];
    response.chart!.indicatorStudio = studio;
    expect(() => validateChartResponse(response, REQUEST))
      .toThrow(ChartContractError);
    expect(() => validateChartResponse(response, REQUEST))
      .toThrow(/多视角指标 psy12 长度不一致/);
  });

  it('目录顺序错位与非有限值同样被拒绝', () => {
    const response = barsResponse();
    const studio = studioPayload(BAR_COUNT, {});
    response.chart!.indicatorStudio = studio;
    expect(validateChartResponse(response, REQUEST)).toBe(response);
    studio.definitions = [...studio.definitions].reverse();
    expect(() => validateChartResponse(response, REQUEST))
      .toThrow(/目录顺序与契约不一致/);
    studio.definitions = studioDefinitions(null);
    studio.series.adx14[0] = Number.NaN;
    expect(() => validateChartResponse(response, REQUEST))
      .toThrow(/含非有限值/);
    studio.series.adx14[0] = null;
    studio.version = 'indicator-studio/v2' as IndicatorStudio['version'];
    expect(() => validateChartResponse(response, REQUEST))
      .toThrow(/多视角指标版本无效/);
  });
});
