import type { ChartDetails, StudioDefinition } from './types';
import type { PanelKey } from './chartDataset';
import {
  formatStudio, isStudioKey, panelSeries, studioAxisRange, studioDefinition,
  studioPercentile, studioReferences, studioSuffix,
} from './indicatorStudio';

/**
 * 副图的**呈现模型**：纯函数，无 DOM、无 canvas。
 *
 * 本模块**不计算任何指标**，只把 `indicatorStudio.series`（或量价代理序列）搬成
 * 刻度、参考线、空态与图注参数（spec §14.3 / R18）。指标算法只有两个真源：
 * 后端 `api/app/services/indicator_studio.py` 与前端目录 `indicatorStudio.ts`。
 *
 * 这里也**不做坐标映射**：横轴的唯一真源是 `ChartController` 的 `Range` 视口。
 * 若在此自算 `x = index / (n - 1)`，用户一缩放主副图就会错位（spec §14.4 / P0-3）。
 */

export type EmptyReason = 'no_data' | 'short_history' | 'null_series' | null;

export interface PaneReference {
  value: number;
  label: string;
}

export interface StudioPaneModel {
  key: PanelKey;
  /** 完整显示名（可含窗口数字）。 */
  label: string;
  /** 零阿拉伯数字的短名，报告与图例共用。 */
  short: string;
  /** `'%' | '倍' | ''`，由 `studioSuffix(unit)` 单点换算。 */
  unitSuffix: string;
  /** 固定轴域；超出部分裁剪而不是把线压扁（spec R13）。 */
  domain: [number, number];
  references: PaneReference[];
  /** 恒为 5 条水平刻度，含两端（spec §14.3 规则 2）。 */
  ticks: number[];
  /** 与 `indices` 等长；`null` = 该根无读数（缺口不连）。 */
  points: (number | null)[];
  caption: string;
  emptyReason: EmptyReason;
  needed: number;
  /** 未裁切时参与计算的根数；前端只用它做文案，不做任何减法（spec §16.1）。 */
  barsUsed: number;
}

/** 经典振荡三件的参考线；它们没有目录项，因此轴域随可见区间自适应。 */
const CLASSIC_REFERENCES: Record<string, PaneReference[]> = {
  macd: [{ value: 0, label: '零轴' }],
  rsi14: [{ value: 30, label: '超卖' }, { value: 70, label: '超买' }],
  kdjK: [{ value: 20, label: '超卖' }, { value: 80, label: '超买' }],
};

/** 刻度份数：5 个刻度 = 4 段等分。 */
const TICK_STEPS = 4;

/** 空态骨架的 4 条水平虚线：告诉用户「这里本该有线」（spec §14.6）。 */
export const SKELETON_ROWS = 4;

/** ADX 的首条参考线是「趋势起步」，第二条 50 由目录外补入（spec §14.3 规则 3）。 */
const ADX_REFERENCES: PaneReference[] = [
  { value: 25, label: '趋势起步' },
  { value: 50, label: '趋势确立' },
];

/** 目录里的参考线 → 带标签的参考线（`adx14` 含 25 与 50 两条）。 */
export function paneReferenceLines(key: PanelKey): PaneReference[] {
  if (!isStudioKey(key)) return CLASSIC_REFERENCES[key] ?? [];
  const definition = studioDefinition(null, key);
  if (!definition) return [];
  if (definition.key === 'adx14') return [...ADX_REFERENCES];
  return studioReferences(definition).map(value => ({ value, label: '参考' }));
}

/** 5 条水平刻度：两端必含，中间等分。 */
export function buildTicks(domain: [number, number]): number[] {
  const [min, max] = domain;
  if (!Number.isFinite(min) || !Number.isFinite(max) || max <= min) {
    return [min, max];
  }
  return Array.from({ length: TICK_STEPS + 1 }, (_, index) =>
    min + (max - min) * index / TICK_STEPS);
}

function finiteValues(points: (number | null)[]): number[] {
  return points.filter((value): value is number =>
    value !== null && Number.isFinite(value));
}

/**
 * 轴域只由目录决定，不由数据决定（spec §14.3 规则 1）。
 * `min`/`max` 为 `null` 的一端按数据自适应——目录已把它定义为开区间。
 */
function buildDomain(
  definition: StudioDefinition | undefined,
  all: (number | null)[],
): [number, number] {
  const finite = finiteValues(all);
  const low = finite.length ? Math.min(...finite) : 0;
  const high = finite.length ? Math.max(...finite) : 1;
  if (!definition) return [low, high === low ? low + 1 : high];
  const range = studioAxisRange(definition, low, high);
  return [range.minValue, range.maxValue];
}

/** 空态判定优先级固定：无数据 → 历史不足 → 整段全空（spec §14.3 规则 5）。 */
function detectEmpty(
  hasSeries: boolean, barsUsed: number, needed: number,
  points: (number | null)[],
): EmptyReason {
  if (!hasSeries) return 'no_data';
  if (barsUsed < needed) return 'short_history';
  return points.every(point => point === null) ? 'null_series' : null;
}

function buildCaption(
  definition: StudioDefinition | undefined, short: string, label: string,
  value: number | null, percentile: number | null,
): string {
  if (definition === undefined) return `${short}｜经典振荡，轴域随可见区间自适应`;
  const text = formatStudio(definition, value);
  if (text === null) return `${short}｜当前区间无有效读数`;
  const suffix = percentile === null ? '' : `，分位 ${Math.round(percentile)}`;
  return `${short}｜${label}：${text}${suffix}`;
}

/**
 * 数据集 + 槽位键 + 可见下标 → 呈现模型。
 *
 * 返回 `null` 表示调用方给的 `indices` 与序列对不上（越界或数据集缺失），
 * 由调用方抛 `ChartContractError`——本模块**绝不截断对齐**（spec §14.3 规则 4）。
 */
export function buildStudioPaneModel(
  chart: ChartDetails | null | undefined,
  key: PanelKey,
  indices: number[],
): StudioPaneModel | null {
  if (!chart) return null;
  const studio = chart.indicatorStudio ?? null;
  const definition = studioDefinition(chart, key);
  const series: (number | null)[] = isStudioKey(key)
    ? panelSeries(chart, studio, key) : [];
  const hasSeries = series.length > 0;
  // 越界一律交给调用方抛 `ChartContractError`；无数据是空态而不是契约错误。
  if (hasSeries && indices.some(index => index < 0 || index >= series.length)) {
    return null;
  }
  const points = hasSeries ? indices.map(index => series[index] ?? null)
    : indices.map(() => null);
  const needed = definition?.needed ?? 1;
  const barsUsed = studio?.barsUsed ?? series.length;
  const domain = buildDomain(definition, hasSeries ? series : points);
  const lastIndex = indices.length ? indices[indices.length - 1]! : null;
  const value = lastIndex === null || !hasSeries
    ? null : series[lastIndex] ?? null;
  return {
    key,
    label: definition?.label ?? key,
    short: definition?.short ?? key,
    unitSuffix: definition ? studioSuffix(definition.unit) : '',
    domain,
    references: paneReferenceLines(key),
    ticks: buildTicks(domain),
    points,
    caption: buildCaption(definition, definition?.short ?? key,
      definition?.label ?? key, value, studioPercentile(series, value)),
    emptyReason: detectEmpty(hasSeries, barsUsed, needed, points),
    needed: definition?.needed ?? 1,
    barsUsed,
  };
}
