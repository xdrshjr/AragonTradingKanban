import { describe, expect, it } from 'vitest';

import {
  STUDIO_KEYS, studioDefinitions, studioPercentile,
} from '@/lib/indicatorStudio';
import {
  SKELETON_ROWS, buildStudioPaneModel, buildTicks, paneReferenceLines,
} from '@/lib/studioPaneModel';
import type { ChartDetails, StudioKey } from '@/lib/types';

const COUNT = 240;

/** 一个只满足 `buildStudioPaneModel` 需要的 `ChartDetails`（不造整份行情响应）。 */
function chart(
  overrides: Partial<Record<StudioKey, (number | null)[]>> = {},
  barsUsed?: number,
): ChartDetails {
  const series = Object.fromEntries(STUDIO_KEYS.map(key => [
    key, overrides[key] ?? Array.from({ length: COUNT }, () => null),
  ])) as ChartDetails['indicatorStudio'] extends null | undefined
    ? never : Record<StudioKey, (number | null)[]>;
  return {
    indicatorStudio: {
      version: 'indicator-studio/v1',
      weightsVersion: 'indicator-studio/v1',
      definitions: studioDefinitions(null),
      series,
      ...(barsUsed === undefined ? {} : { barsUsed }),
    },
  } as ChartDetails;
}

const all = (value: number) => Array.from({ length: COUNT }, () => value);

describe('studioPaneModel：固定轴域', () => {
  it('极值远超轴域时域不变，点被裁剪而不是把线压扁', () => {
    // 恐慌指数域恒 [0,100]：塞入 480 也不应把域撑开。
    const model = buildStudioPaneModel(
      chart({ panicIndex: all(480) }), 'panicIndex', [COUNT - 1],
    )!;
    expect(model.domain).toEqual([0, 100]);
    expect(model.points).toEqual([480]);
  });

  it('双极域保留负号一侧', () => {
    const model = buildStudioPaneModel(
      chart({ sentimentSpread: all(-90) }), 'sentimentSpread', [COUNT - 1],
    )!;
    expect(model.domain).toEqual([-100, 100]);
  });

  it('一端开放的目录项按数据自适应另一端', () => {
    const values = Array.from({ length: COUNT }, (_, i) => 2 + (i % 10) / 10);
    const model = buildStudioPaneModel(
      chart({ atrPercent20: values }), 'atrPercent20', [COUNT - 1],
    )!;
    expect(model.domain[0]).toBe(0);
    expect(model.domain[1]).toBeCloseTo(2.9, 6);
    expect(model.unitSuffix).toBe('%');
  });
});

describe('studioPaneModel：参考线与刻度', () => {
  it('恐慌/情绪含 50，差值含 0', () => {
    expect(paneReferenceLines('panicIndex').map(ref => ref.value)).toEqual([50]);
    expect(paneReferenceLines('sentimentIndex').map(ref => ref.value))
      .toEqual([50]);
    expect(paneReferenceLines('sentimentSpread').map(ref => ref.value))
      .toEqual([0]);
  });

  it('波动率分位与尾部风险含 80', () => {
    expect(paneReferenceLines('volatilityPercentile').map(ref => ref.value))
      .toEqual([80]);
    expect(paneReferenceLines('tailRisk25').map(ref => ref.value)).toEqual([80]);
  });

  it('趋势强度含 25 与 50 两条', () => {
    expect(paneReferenceLines('adx14').map(ref => ref.value)).toEqual([25, 50]);
  });

  it('刻度恒 5 个且两端等于域端点', () => {
    const model = buildStudioPaneModel(chart(), 'panicIndex', [])!;
    expect(model.ticks).toHaveLength(5);
    expect(model.ticks[0]).toBe(model.domain[0]);
    expect(model.ticks.at(-1)).toBe(model.domain[1]);
    expect(buildTicks([-100, 100])).toEqual([-100, -50, 0, 50, 100]);
  });
});

describe('studioPaneModel：契约边界', () => {
  it('下标越界返回 null，绝不截断对齐', () => {
    const model = chart({ psy12: all(40) });
    expect(buildStudioPaneModel(model, 'psy12', [COUNT])).toBeNull();
    expect(buildStudioPaneModel(model, 'psy12', [-1])).toBeNull();
    expect(buildStudioPaneModel(null, 'psy12', [0])).toBeNull();
  });

  it('points 与 indices 严格等长，缺口保持 null', () => {
    const values: (number | null)[] = Array.from(
      { length: COUNT }, (_, i) => (i % 3 === 0 ? null : 50),
    );
    const model = buildStudioPaneModel(chart({ psy12: values }), 'psy12',
      [0, 1, 2, 3])!;
    expect(model.points).toEqual([null, 50, 50, null]);
  });
});

describe('studioPaneModel：空态优先级与骨架', () => {
  it('无数据集 → no_data（旧服务没有 indicatorStudio）', () => {
    const legacy = { indicatorStudio: null } as ChartDetails;
    const model = buildStudioPaneModel(legacy, 'panicIndex', [])!;
    expect(model.emptyReason).toBe('no_data');
    expect(model.points).toEqual([]);
  });

  it('根数不足 → short_history，且伪造点数为 0', () => {
    // 复合线需要 190 根，这里只有 120 根。
    const values = Array.from({ length: COUNT }, () => null);
    const model = buildStudioPaneModel(
      chart({ panicIndex: values }, 120), 'panicIndex', [0, 1, 2],
    )!;
    expect(model.emptyReason).toBe('short_history');
    expect(model.needed).toBe(190);
    expect(model.barsUsed).toBe(120);
    expect(model.points.every(point => point === null)).toBe(true);
    expect(SKELETON_ROWS).toBe(4);
  });

  it('整段全空 → null_series（而不是 short_history）', () => {
    const model = buildStudioPaneModel(
      chart({ psy12: Array.from({ length: COUNT }, () => null) }, COUNT),
      'psy12', [0, 1],
    )!;
    expect(model.emptyReason).toBe('null_series');
  });

  it('末根恰为缺口不算整段全空（空态判序列，不判观察区间）', () => {
    // 生产调用点只传末根一个下标：拿 `points` 判空会把「这一根没值」
    // 误报成「整条线全空」，把健康副图渲染成空态骨架。
    const values: (number | null)[] = Array.from(
      { length: COUNT }, (_, i) => (i === COUNT - 1 ? null : 55),
    );
    const model = buildStudioPaneModel(
      chart({ psy12: values }, COUNT), 'psy12', [COUNT - 1],
    )!;
    expect(model.points).toEqual([null]);
    expect(model.emptyReason).toBeNull();
  });

  it('有值即为空态 null，图注带读数与分位', () => {
    const values = Array.from({ length: COUNT }, (_, i) => 40 + (i % 20));
    const model = buildStudioPaneModel(
      chart({ psy12: values }, COUNT), 'psy12', [COUNT - 1],
    )!;
    expect(model.emptyReason).toBeNull();
    expect(model.caption).toContain('上涨占比');
    expect(model.caption).toContain('分位');
  });
});

describe('studioPaneModel：分位窗口必须截至该根（回归护栏）', () => {
  /** 单调递增 0..239：任意两个不同的 120 根窗口必然给出不同分位。 */
  const RAMP = Array.from({ length: COUNT }, (_, i) => i);

  it('图注分位与面板 as-of 分位逐位相等，不含前视泄漏', () => {
    const CURSOR = 200;
    // 渲染真源的口径（`IndicatorStudioPanel.tsx` 的 `values.slice(0, index + 1)`）。
    const asOf = studioPercentile(
      RAMP.slice(0, CURSOR + 1), RAMP[CURSOR] ?? null);
    const model = buildStudioPaneModel(
      chart({ panicIndex: RAMP }), 'panicIndex', [CURSOR],
    )!;
    expect(asOf).toBe(100);
    // 模型曾传整条序列 → 窗口变成末 120 根 → 67.5（前视泄漏）。
    expect(model.caption).toContain(`分位 ${Math.round(asOf!)}`);
    expect(model.caption).not.toContain('分位 68');
  });

  it('该根之前样本不足 120 根时，图注不报分位', () => {
    const CURSOR = 50;
    const model = buildStudioPaneModel(
      chart({ panicIndex: RAMP }), 'panicIndex', [CURSOR],
    )!;
    // 后端 `percentile_of` 在 `index < 119` 时返回 None，是权威口径。
    expect(model.caption).not.toContain('分位');
  });
});

describe('studioPaneModel：未给观察区间不等于无数据（回归护栏）', () => {
  it('健康序列 + 空 indices → 空态为 null 而不是 null_series', () => {
    const model = buildStudioPaneModel(
      chart({ panicIndex: Array.from({ length: COUNT }, () => 55) }, COUNT),
      'panicIndex', [],
    )!;
    // `[].every(...) === true` 曾让这里恒报「整段全空」。
    expect(model.emptyReason).toBeNull();
    expect(model.points).toEqual([]);
  });
});

describe('studioPaneModel：经典三件的呈现归属渲染侧', () => {
  it('非目录键不返回参考线（避免与面板的 rsi14=50 互斥）', () => {
    // 模型侧曾有 {rsi14:[30,70], kdjK:[20,80], macd:[0]}，与面板互斥且无 spec 授权。
    expect(paneReferenceLines('rsi14')).toEqual([]);
    expect(paneReferenceLines('kdjK')).toEqual([]);
    expect(paneReferenceLines('macd')).toEqual([]);
  });
});
