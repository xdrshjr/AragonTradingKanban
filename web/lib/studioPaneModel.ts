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

/** 刻度份数：5 个刻度 = 4 段等分。 */
const TICK_STEPS = 4;

/** 空态骨架的 4 条水平虚线：告诉用户「这里本该有线」（spec §14.6）。 */
export const SKELETON_ROWS = 4;

/** ADX 的首条参考线是「趋势起步」，第二条 50 由目录外补入（spec §14.3 规则 3）。 */
const ADX_REFERENCES: PaneReference[] = [
  { value: 25, label: '趋势起步' },
  { value: 50, label: '趋势确立' },
];

/**
 * 目录里的参考线 → 带标签的参考线（`adx14` 含 25 与 50 两条）。
 *
 * 经典振荡三件（`macd` / `rsi14` / `kdjK`）**在此返回空**：它们没有目录项，
 * 参考线由渲染侧 `ChartController.addReferences` 的 `levels` 表给出。本模块
 * 曾并存一份 `{rsi14: [30, 70], kdjK: [20, 80], macd: [0]}` 的平行定义，既与
 * 渲染侧重复、又没有 spec 授权（spec §14.3 规则 3），删掉它才是消除 D2/D5 的
 * 正确做法（见诊断分析 §评审 7 第 3 步）。
 */
export function paneReferenceLines(key: PanelKey): PaneReference[] {
  if (!isStudioKey(key)) return [];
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

/**
 * 空态判定优先级固定：无数据 → 历史不足 → 整段全空（spec §14.3 规则 5）。
 *
 * 「整段全空」判的是**序列本身**，不是投影后的 `points`：`points` 只覆盖调用方
 * 给的观察区间，用它对 `every(... === null)` 求值等于拿一两根样本代替整条线。
 * `indices` 为空时该式恒真（`[]` 的 `every` 恒为 `true`），末根恰好是缺口时又会
 * 误报——两种误报都与序列是否健康无关，所以判据只能落在序列上。
 */
function detectEmpty(
  hasSeries: boolean, barsUsed: number, needed: number,
  series: (number | null)[],
): EmptyReason {
  if (!hasSeries) return 'no_data';
  if (barsUsed < needed) return 'short_history';
  return series.every(point => point === null) ? 'null_series' : null;
}

/**
 * 图注：`短名｜读数`，有分位时附「，分位 N」。
 *
 * `short` / `label` 由 `definition` 与 `key` 在此单点派生，不再作为形参、由调用方
 * 重复拼装同一个表达式（Clean Code §二 形参上限 5 个）。
 *
 * `hasObservation === false` 表示调用方没给观察区间：此时**无从判断**该根有没有
 * 读数，只能说「未给观察区间」，不能谎报整段全空（分析 §实施发现 2）。
 */
function buildCaption(
  definition: StudioDefinition | undefined, key: PanelKey,
  value: number | null, percentile: number | null, hasObservation: boolean,
): string {
  const short = definition?.short ?? key;
  // 经典三件（无目录项）这句是静态说明，不是读数断言，故先于观察区间判定。
  if (definition === undefined) return `${short}｜经典振荡，轴域随可见区间自适应`;
  if (!hasObservation) return `${short}｜未给观察区间`;
  const text = formatStudio(definition, value);
  if (text === null) return `${short}｜当前区间无有效读数`;
  const suffix = percentile === null ? '' : `，分位 ${Math.round(percentile)}`;
  return `${short}｜${definition.label}：${text}${suffix}`;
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
  // 分位窗口必须**截至该根**：后端 `percentile_of` 取 `series[i-119 .. i]`
  // （`api/app/services/indicator_studio.py:383-385`，`index < 119` 即返回 `None`）。
  // 传整条序列会让 `studioPercentile` 改取末 120 根，观察点不在末根时窗口就覆盖了
  // 该根**之后**的 K 线——用未来数据给当期打分，即前视泄漏。
  const windowEnd = lastIndex === null ? 0 : lastIndex + 1;
  return {
    key,
    label: definition?.label ?? key,
    short: definition?.short ?? key,
    unitSuffix: definition ? studioSuffix(definition.unit) : '',
    domain,
    references: paneReferenceLines(key),
    ticks: buildTicks(domain),
    points,
    caption: buildCaption(definition, key, value,
      studioPercentile(series.slice(0, windowEnd), value),
      indices.length > 0),
    emptyReason: detectEmpty(hasSeries, barsUsed, needed, series),
    needed: definition?.needed ?? 1,
    barsUsed,
  };
}
