import { beforeEach, describe, expect, it } from 'vitest';

import {
  DEFAULT_CHART_PREFERENCES,
  activePanels,
  loadChartPreferences,
  migrateV2ToV3,
  saveChartPreferences,
  setPanel,
  type ChartPanel,
  type ChartPreferences,
} from '@/lib/chartPreferences';
import { MARKET_SIGNAL_KEYS } from '@/lib/marketSignals';
import { PANEL_KEYS } from '@/lib/chartDataset';

const V3_KEY = 'aragon.chart.v3';
const V2_KEY = 'aragon.chart.v2';

function writeV2(oscillator: unknown): void {
  localStorage.setItem(V2_KEY, JSON.stringify({
    version: 2, oscillator,
    main: { ma5: true, ma10: false, ma20: true, ma60: true },
    volume: true, style: 'candlestick', scale: 'linear',
  }));
}

/** 直接写 v3 键：数组当作 `panels`，对象按字段合并。 */
function writeV3(value: unknown): void {
  const fields = Array.isArray(value) ? { panels: value }
    : typeof value === 'object' && value !== null
      ? value as Record<string, unknown> : {};
  localStorage.setItem(V3_KEY, JSON.stringify({ version: 3, ...fields }));
}

beforeEach(() => localStorage.clear());

describe('图表偏好 v2 到 v3 迁移', () => {
  const table: Array<[unknown, ChartPanel[]]> = [
    ['macd', ['macd', null, null]],
    ['rsi', ['rsi14', null, null]],
    ['kdj', ['kdjK', null, null]],
    ['atr', [null, null, null]],
    ['none', [null, null, null]],
  ];

  it.each(table)('旧单值 %s 落到首个副图位', (oscillator, panels) => {
    expect(activePanels(migrateV2ToV3({
      version: 2, oscillator: oscillator as string,
    }))).toEqual(panels);
    writeV2(oscillator);
    expect(loadChartPreferences().panels).toEqual(panels);
  });

  it('六项量价指标原样迁移到首个副图位', () => {
    for (const key of MARKET_SIGNAL_KEYS) {
      expect(migrateV2ToV3({ version: 2, oscillator: key }).panels)
        .toEqual([key, null, null]);
      // 每次从「只有 v2」的状态起读，避免上一轮的 v3 键抢先命中。
      localStorage.clear();
      writeV2(key);
      const loaded = loadChartPreferences();
      expect(loaded.panels).toEqual([key, null, null]);
      expect(loaded.oscillator).toBe(key);
    }
  });

  it('已有v3时不再回读v2', () => {
    writeV2('kdj');
    writeV3({ panels: ['psy12', null, null] });
    expect(loadChartPreferences().panels).toEqual(['psy12', null, null]);
  });

  it('迁移写新键但保留旧键', () => {
    writeV2('kdj');
    const migrated = loadChartPreferences();
    expect(migrated.panels).toEqual(['kdjK', null, null]);
    expect(localStorage.getItem(V3_KEY)).not.toBeNull();
    expect(JSON.parse(localStorage.getItem(V3_KEY)!).version).toBe(3);
    expect(localStorage.getItem(V2_KEY)).not.toBeNull();
    expect(JSON.parse(localStorage.getItem(V2_KEY)!).version).toBe(2);
  });

  it('未知或损坏的单值一律回落 MACD', () => {
    for (const broken of ['unlisted', '', ['cmf20'], null, 7, 'MACD']) {
      expect(migrateV2ToV3({ version: 2, oscillator: broken }).panels[0])
        .toBe('macd');
      writeV2(broken);
      expect(loadChartPreferences().panels[0]).toBe('macd');
    }
  });

  it('迁移保留主图开关与样式，槽位恒为三个', () => {
    const migrated = migrateV2ToV3({
      version: 2, oscillator: 'rsi',
      main: { ma5: false, ma20: false }, volume: false,
      style: 'line', scale: 'log',
    });
    expect(migrated.main.ma5).toBe(false);
    expect(migrated.main.ma20).toBe(false);
    expect(migrated.main.ma60).toBe(true);
    expect(migrated.volume).toBe(false);
    expect(migrated.style).toBe('line');
    expect(migrated.scale).toBe('log');
    expect(migrated.panels).toHaveLength(3);
  });
});

describe('图表偏好 v3 槽位形状', () => {
  it('超长截断到三个槽位', () => {
    writeV3(['macd', 'rsi14', 'kdjK', 'psy12', 'cmf20']);
    expect(loadChartPreferences().panels).toEqual(['macd', 'rsi14', 'kdjK']);
  });

  it('缺失槽位补 null', () => {
    writeV3(['psy12']);
    expect(loadChartPreferences().panels).toEqual(['psy12', null, null]);
    writeV3([]);
    expect(loadChartPreferences().panels).toEqual([null, null, null]);
    // 整份记录没有 panels 时当前实现给三个空槽（不走默认 macd），
    // 与 v1 旧键迁移同一条路径，已在报告里标注为待确认行为。
    writeV3(undefined);
    expect(loadChartPreferences().panels).toEqual([null, null, null]);
  });

  it('槽位写入白名单只清掉坏项，其余保留', () => {
    writeV3({ panels: ['macd', 'bogus', 'psy12'] });
    expect(loadChartPreferences().panels).toEqual(['macd', null, 'psy12']);
    writeV3({ panels: ['macd', 'psy12', 42] });
    expect(loadChartPreferences().panels).toEqual(['macd', 'psy12', null]);
    writeV3({ panels: ['macd', true, 'psy12'] });
    expect(loadChartPreferences().panels).toEqual(['macd', null, 'psy12']);
  });

  it('派生 oscillator 由首个槽位算出，不采信存储值', () => {
    writeV3({ panels: ['rsi14', null, null], oscillator: 'cmf20' });
    expect(loadChartPreferences().oscillator).toBe('rsi');
    writeV3({ panels: [null, null, null], oscillator: 'macd' });
    expect(loadChartPreferences().oscillator).toBe('none');
    writeV3({ panels: ['cmf20', null, null], oscillator: 'macd' });
    expect(loadChartPreferences().oscillator).toBe('cmf20');
  });

  it('保存后重载拿到同一份三个槽位', () => {
    const next = setPanel(setPanel(DEFAULT_CHART_PREFERENCES, 1, 'psy12'),
      2, 'adx14');
    saveChartPreferences(next);
    expect(loadChartPreferences().panels).toEqual(['macd', 'psy12', 'adx14']);
    expect(localStorage.getItem(V3_KEY)).not.toBeNull();
    expect(localStorage.getItem(V2_KEY)).not.toBeNull();
  });
});

describe('图表偏好槽位写入入口', () => {
  it('只替换目标槽位，其余两个原样', () => {
    const start = setPanel(setPanel(DEFAULT_CHART_PREFERENCES, 1, 'psy12'),
      2, 'adx14');
    const next = setPanel(start, 1, 'cmf20');
    expect(next.panels).toEqual(['macd', 'cmf20', 'adx14']);
    expect(start.panels).toEqual(['macd', 'psy12', 'adx14']);
  });

  it('非法槽位键写成空槽，不动派生值与其它槽位', () => {
    const start: ChartPreferences = {
      ...DEFAULT_CHART_PREFERENCES,
      panels: ['rsi14', 'psy12', 'cmf20'],
      oscillator: 'rsi',
    };
    const next = setPanel(start, 1, 'notAKey' as ChartPanel);
    expect(next.panels).toEqual(['rsi14', null, 'cmf20']);
    expect(next.oscillator).toBe('rsi');
    expect(setPanel(start, 0, null).oscillator).toBe('none');
  });

  it('白名单与面板键表一致', () => {
    for (const key of PANEL_KEYS) {
      expect(setPanel(DEFAULT_CHART_PREFERENCES, 2, key).panels[2]).toBe(key);
    }
  });
});

describe('图表偏好生效槽位协调', () => {
  it('旧式单值改动被协调进首个槽位', () => {
    expect(activePanels({
      ...DEFAULT_CHART_PREFERENCES, panels: ['macd', 'psy12', null],
      oscillator: 'cmf20',
    })).toEqual(['cmf20', 'psy12', null]);
    expect(activePanels({
      ...DEFAULT_CHART_PREFERENCES, panels: ['macd', null, 'adx14'],
      oscillator: 'rsi',
    })).toEqual(['rsi14', null, 'adx14']);
    expect(activePanels({
      ...DEFAULT_CHART_PREFERENCES, panels: ['macd', null, null],
      oscillator: 'atr',
    })).toEqual([null, null, null]);
  });

  it('单值未知时不覆盖已有槽位，长度恒为三个', () => {
    expect(activePanels({
      ...DEFAULT_CHART_PREFERENCES, panels: ['psy12', 'adx14', null],
      oscillator: 'unlisted' as ChartPreferences['oscillator'],
    })).toEqual(['psy12', 'adx14', null]);
    const long = {
      ...DEFAULT_CHART_PREFERENCES,
      panels: ['psy12', 'adx14', 'cmf20', 'rsi14'] as unknown as
        ChartPreferences['panels'],
      oscillator: 'psy12' as const,
    };
    expect(activePanels(long)).toEqual(['psy12', 'adx14', 'cmf20']);
  });

  it('默认值：主副图 MACD、MA5/20/60 与成交量开启', () => {
    expect(DEFAULT_CHART_PREFERENCES.panels).toEqual(['macd', null, null]);
    expect(DEFAULT_CHART_PREFERENCES.oscillator).toBe('macd');
    expect(DEFAULT_CHART_PREFERENCES.main.ma5).toBe(true);
    expect(DEFAULT_CHART_PREFERENCES.main.ma20).toBe(true);
    expect(DEFAULT_CHART_PREFERENCES.main.ma60).toBe(true);
    expect(DEFAULT_CHART_PREFERENCES.volume).toBe(true);
    expect(activePanels(DEFAULT_CHART_PREFERENCES))
      .toEqual(['macd', null, null]);
    expect(loadChartPreferences().panels).toEqual(['macd', null, null]);
  });
});
