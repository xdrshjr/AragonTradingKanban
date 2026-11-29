import { describe, expect, it } from 'vitest';

import {
  STUDIO_GROUPS,
  STUDIO_KEYS,
  formatStudio,
  isStudioKey,
  panelHeight,
  panelLabel,
  percentileBar,
  studioAxisRange,
  studioDefinition,
  studioDefinitions,
  studioLatest,
  studioMeaning,
  studioMissingReason,
  studioPercentile,
  studioReferences,
} from '@/lib/indicatorStudio';
import { MARKET_SIGNAL_KEYS, formatMarketSignal } from '@/lib/marketSignals';
import type {
  BarStats, ChartDetails, IndicatorStudio, StudioDefinition, StudioKey,
} from '@/lib/types';

/** 契约里的固定顺序：目录顺序即展示顺序，任何重排都是破坏性变更。 */
const EXPECTED_KEYS: StudioKey[] = [
  'panicIndex', 'sentimentIndex', 'sentimentSpread',
  'volatilityPercentile', 'tailRisk25', 'divergence20',
  'rangePosition20', 'adx14', 'atrPercent20',
  'downside20', 'psy12', 'drawdown60',
  'cmf20', 'relativeVolume20', 'efficiency10',
];

function definition(key: StudioKey): StudioDefinition {
  const found = studioDefinition(null, key);
  if (!found) throw new Error(`目录缺少 ${key}`);
  return found;
}

function seriesOf(length: number, fill: number | null): (number | null)[] {
  return Array.from({ length }, () => fill);
}

function statsOf(leading: boolean[]): ChartDetails {
  return {
    stats: leading.map((flag, index): BarStats => ({
      ts: 1794873600 + index * 86400,
      periodStart: '2026-11-17', periodEnd: '2026-11-17',
      leadingPartial: flag, previousClose: null,
      change: null, changePct: null, amplitudePct: null,
    })),
  } as ChartDetails;
}

function studioOf(
  length: number, series: Partial<Record<StudioKey, (number | null)[]>>,
): IndicatorStudio {
  const all = Object.fromEntries(STUDIO_KEYS.map(key => [
    key, series[key] ?? seriesOf(length, null),
  ])) as IndicatorStudio['series'];
  return {
    version: 'indicator-studio/v1',
    weightsVersion: 'studio-weights/v1',
    definitions: studioDefinitions(null),
    series: all,
  };
}

describe('多视角指标目录', () => {
  it('恰好十五条且键顺序与契约一致', () => {
    expect(STUDIO_KEYS).toEqual(EXPECTED_KEYS);
    expect(new Set(STUDIO_KEYS).size).toBe(15);
    expect(studioDefinitions(null).map(item => item.key))
      .toEqual(EXPECTED_KEYS);
  });

  it('新增九条自带目录，复用六条标注来源为量价指标', () => {
    const definitions = studioDefinitions(null);
    const reused = definitions.filter(item =>
      item.origin === 'market-signals/v1');
    expect(definitions.length - reused.length).toBe(9);
    expect(reused.map(item => item.key)).toEqual([...MARKET_SIGNAL_KEYS]);
  });

  it('短名不带数字，分组不越界', () => {
    for (const item of studioDefinitions(null)) {
      expect(item.short).toMatch(/^[^0-9]*$/);
      expect(item.short.length).toBeGreaterThan(0);
      expect(STUDIO_GROUPS).toContain(item.group);
      expect(item.needed).toBeGreaterThan(0);
      expect(isStudioKey(item.key)).toBe(true);
    }
  });

  it('响应提供的目录优先于前端固定表', () => {
    const provided = studioDefinitions(null).map(item =>
      ({ ...item, label: `后端：${item.label}` }));
    expect(studioDefinitions({
      indicatorStudio: { definitions: provided },
    } as ChartDetails)).toBe(provided);
    expect(studioDefinitions({
      indicatorStudio: { definitions: provided.slice(0, 3) },
    } as ChartDetails)).toEqual(studioDefinitions(null));
  });
});

describe('多视角指标格式化', () => {
  it('新增项统一一位小数并带单位', () => {
    expect(formatStudio(definition('atrPercent20'), 2.34)).toBe('2.3%');
    expect(formatStudio(definition('atrPercent20'), 12)).toBe('12.0%');
    expect(formatStudio(definition('adx14'), 27.54)).toBe('27.5');
    expect(formatStudio(definition('panicIndex'), 61.28)).toBe('61.3');
    expect(formatStudio(definition('sentimentSpread'), 0)).toBe('0.0');
  });

  it('负零不显示前导减号', () => {
    expect(formatStudio(definition('sentimentSpread'), -0.04)).toBe('0.0');
    expect(formatStudio(definition('panicIndex'), -0)).toBe('0.0');
    expect(formatStudio(definition('sentimentSpread'), -1.25)).toBe('-1.3');
  });

  it('空值与非有限值不产出文本', () => {
    expect(formatStudio(definition('adx14'), null)).toBeNull();
    expect(formatStudio(definition('adx14'), Number.NaN)).toBeNull();
    expect(formatStudio(definition('adx14'), Number.POSITIVE_INFINITY))
      .toBeNull();
  });

  it('复用六项与量价指标逐字相同', () => {
    const samples = [0, -0.04, 0.333, 12.5, -1.26, 100, -100, 1.005];
    for (const key of MARKET_SIGNAL_KEYS) {
      const item = definition(key);
      expect(item.origin).toBe('market-signals/v1');
      for (const value of samples) {
        expect(formatStudio(item, value)).toBe(formatMarketSignal(key, value));
      }
    }
  });

  it('槽位标题用短名加单位，经典振荡回落到旧名', () => {
    expect(panelLabel(null, 'panicIndex')).toBe('恐慌指数（无量纲）');
    expect(panelLabel(null, 'atrPercent20')).toBe('波动率（%）');
    expect(panelLabel(null, 'relativeVolume20')).toBe('相对成交量（倍）');
    expect(panelLabel(null, 'macd')).toBe('MACD');
    expect(panelLabel(null, 'rsi14')).toBe('RSI14');
    expect(panelLabel(null, 'kdjK')).toBe('KDJ·K');
  });

  it('每条统计线都有一句话含义', () => {
    for (const key of STUDIO_KEYS) {
      expect(studioMeaning(key)).not.toBe('');
    }
  });
});

describe('多视角指标固定轴域与参考线', () => {
  it('两端固定的轴不被数据拉伸', () => {
    expect(studioAxisRange(definition('panicIndex'), -50, 500))
      .toEqual({ minValue: 0, maxValue: 100 });
    expect(studioAxisRange(definition('sentimentSpread'), -900, 900))
      .toEqual({ minValue: -100, maxValue: 100 });
    expect(studioAxisRange(definition('drawdown60'), -5, 3))
      .toEqual({ minValue: -100, maxValue: 0 });
  });

  it('只有一端固定时另一端随数据自适应', () => {
    expect(studioAxisRange(definition('atrPercent20'), 1, 9))
      .toEqual({ minValue: 0, maxValue: 9 });
    expect(studioAxisRange(definition('atrPercent20'), 0, 0))
      .toEqual({ minValue: 0, maxValue: 1 });
  });

  it('参考线按目录声明，ADX 多一条强趋势线', () => {
    expect(studioReferences(definition('adx14'))).toEqual([25, 50]);
    expect(studioReferences(definition('panicIndex'))).toEqual([50]);
    expect(studioReferences(definition('sentimentSpread'))).toEqual([0]);
    expect(studioReferences(definition('rangePosition20'))).toEqual([]);
    expect(studioReferences(definition('atrPercent20'))).toEqual([]);
  });

  it('三槽位高度比三比二比二', () => {
    expect(panelHeight(0)).toBe(3);
    expect(panelHeight(1)).toBe(2);
    expect(panelHeight(2)).toBe(2);
  });
});

describe('多视角指标分位', () => {
  it('少于一个窗口不返回分位', () => {
    const short = Array.from({ length: 119 }, (_, index) => index);
    expect(studioPercentile(short, 118)).toBeNull();
    expect(studioPercentile([], null)).toBeNull();
  });

  it('过半分位按有限值个数做分母', () => {
    const series = Array.from({ length: 120 }, (_, index) => index);
    expect(studioPercentile(series, 119)).toBeCloseTo(100);
    expect(studioPercentile(series, 0)).toBeCloseTo(100 / 120);
    expect(studioPercentile(series, 59.5)).toBeCloseTo(100 * 60 / 120);
  });

  it('空点不计入分母，窗口内有限值不足则退回 null', () => {
    const sparse = Array.from({ length: 120 },
      (_, index) => (index % 5 === 0 ? null : index));
    // 120 根里 24 个空点 → 96 个有限值，恰好过线。
    expect(studioPercentile(sparse, 999)).toBeCloseTo(100);
    expect(studioPercentile(sparse, 60)).toBeCloseTo(50);
    const thinner = Array.from({ length: 120 },
      (_, index) => (index % 5 === 0 || index === 119 ? null : index));
    // 95 个有限值低于 0.8 窗宽 → 拒绝给出分位。
    expect(studioPercentile(thinner, 999)).toBeNull();
  });

  it('窗口可缩小，分母同样只数有限值', () => {
    const series = [1, 2, 3, 4, 5, 6, 7, null, 9, 10];
    expect(studioPercentile(series, 5, 10)).toBeCloseTo(100 * 5 / 9);
    expect(studioPercentile(series, null, 10)).toBeNull();
    expect(studioPercentile(series, Number.NaN, 10)).toBeNull();
  });

  it('当期读数把最新值与分位一起给出', () => {
    const series = Array.from({ length: 120 }, (_, index) => index);
    const studio = studioOf(120, { adx14: series });
    expect(studioLatest(studio, null, 'adx14')).toEqual({
      value: 119,
      text: '119.0',
      percentile: expect.closeTo(100, 6),
    });
    expect(studioLatest(null, null, 'adx14')).toEqual({
      value: null, text: null, percentile: null,
    });
  });
});

describe('多视角指标分位条', () => {
  it('空值给出无分位而不是零点', () => {
    expect(percentileBar(null)).toEqual({ position: null, label: '无分位' });
    expect(percentileBar(Number.NaN))
      .toEqual({ position: null, label: '无分位' });
  });

  it('位置夹在零到一百之间，标签四舍五入', () => {
    expect(percentileBar(63.4)).toEqual({ position: 63.4, label: '63 分位' });
    expect(percentileBar(150)).toEqual({ position: 100, label: '150 分位' });
    expect(percentileBar(-20)).toEqual({ position: 0, label: '-20 分位' });
    expect(percentileBar(0)).toEqual({ position: 0, label: '0 分位' });
  });
});

describe('多视角指标缺数说明', () => {
  it('预热不足时说明还差几根', () => {
    const chart = statsOf([false, false, false, false]);
    expect(studioMissingReason(chart, 'adx14', 3, 0))
      .toBe('需要 28 根，当前 4 根');
    expect(studioMissingReason(null, 'adx14', 0, 0))
      .toBe('需要 28 根，当前 1 根');
  });

  it('足够的根数不再提示缺数', () => {
    const chart = statsOf([false, false, false, false]);
    expect(studioMissingReason(chart, 'adx14', 3, 30))
      .toBe('该周期无法计算');
  });

  it('首残桶扣除后仍按实际根数提示', () => {
    const chart = statsOf([true, false]);
    expect(studioMissingReason(chart, 'psy12', 0, 0))
      .toBe('首周期不完整');
    // 首残桶不计入根数：0 + 1 + 1 - 1 = 1 根。
    expect(studioMissingReason(chart, 'psy12', 1, 0))
      .toBe('需要 13 根，当前 1 根');
    expect(studioMissingReason(chart, 'psy12', 1, 20))
      .toBe('该周期无法计算');
  });
});
