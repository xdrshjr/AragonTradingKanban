/**
 * 版本效果看板的**纯**模型（spec §10.3.4）：版本对比差值与着色语义、步骤热力分档。
 *
 * 只做描述统计，不出显著性检验（C-25）。小样本（`n < lowSampleBelow`）的版本：均值灰显、
 * 差值**不着色**（R-W22：AC-W37 单次 +21% 已经证明单次差异极易被误读）。
 * 方向永远用「图标 + 文字」表达，着色只是附加（a11y）。
 */

import contract from '../../../contracts/workflow.json';
import type { UsageRow, UsageStepStat } from './types';

export const LOW_SAMPLE_BELOW: number = contract.effect.lowSampleBelow;
export const HEAT_MIN_RUNS: number = contract.effect.heatMinRuns;
export const EFFECT_WINDOWS: readonly number[] = contract.effect.windows;

export type MetricId = 'tokens' | 'cost' | 'duration' | 'grounded' | 'failRate';
/** `up` = 数值变大；`down` = 变小；`flat` = 基本不变。 */
export type Arrow = 'up' | 'down' | 'flat';
/** 对"更好 / 更差"的判断；`unknown` = 缺数据或样本不足，不下结论。 */
export type Verdict = 'better' | 'worse' | 'same' | 'unknown';

export interface MetricDelta {
  metric: MetricId;
  arrow: Arrow;
  verdict: Verdict;
  /** 相对变化（token / 成本 / 时长）；绝对差用 `diff`。 */
  pct: number | null;
  diff: number | null;
  /** 可着色：两个版本样本都足够。低样本时为 false，UI 不得着色。 */
  colored: boolean;
}

/** 越高越好的指标；其余（token / 成本 / 时长 / 失败率）越低越好。 */
const HIGHER_IS_BETTER: ReadonlySet<MetricId> = new Set<MetricId>(['grounded']);
/** 以"绝对差"呈现的指标（比值本身已是 0–1）；其余用相对百分比。 */
const ABSOLUTE_METRICS: ReadonlySet<MetricId> = new Set<MetricId>(['grounded', 'failRate']);
const FLAT_PCT = 0.01;
const FLAT_ABSOLUTE = 0.005;
export const METRIC_ORDER: readonly MetricId[] = ['tokens', 'grounded', 'duration', 'cost', 'failRate'];

export function isLowSample(row: UsageRow): boolean {
  return row.sample === 'low' || row.succeeded < LOW_SAMPLE_BELOW;
}

function pick(row: UsageRow, metric: MetricId): number | null {
  switch (metric) {
    case 'tokens':
      return row.tokens.mean;
    case 'cost':
      return row.costUsd.mean;
    case 'duration':
      return row.durationSec.p50;
    case 'grounded':
      return row.groundedRatio.mean;
    case 'failRate':
      return row.failRate;
  }
}

function arrowOf(change: number, flat: number): Arrow {
  if (Math.abs(change) < flat) return 'flat';
  return change > 0 ? 'up' : 'down';
}

function verdictOf(metric: MetricId, arrow: Arrow): Verdict {
  if (arrow === 'flat') return 'same';
  const rose = arrow === 'up';
  return HIGHER_IS_BETTER.has(metric) === rose ? 'better' : 'worse';
}

/** `later` 相对 `earlier` 的单指标差值。任一方缺数据 ⇒ `unknown`（不画箭头方向以外的结论）。 */
export function metricDelta(metric: MetricId, later: UsageRow, earlier: UsageRow): MetricDelta {
  const a = pick(later, metric);
  const b = pick(earlier, metric);
  const colored = !isLowSample(later) && !isLowSample(earlier);
  if (a === null || b === null) return { metric, arrow: 'flat', verdict: 'unknown', pct: null, diff: null, colored: false };
  const diff = a - b;
  if (ABSOLUTE_METRICS.has(metric)) {
    const arrow = arrowOf(diff, FLAT_ABSOLUTE);
    return { metric, arrow, verdict: verdictOf(metric, arrow), pct: null, diff, colored };
  }
  const pct = b === 0 ? (a === 0 ? 0 : null) : diff / b;
  if (pct === null) return { metric, arrow: a > 0 ? 'up' : 'flat', verdict: 'unknown', pct: null, diff, colored: false };
  const arrow = arrowOf(pct, FLAT_PCT);
  return { metric, arrow, verdict: verdictOf(metric, arrow), pct, diff, colored };
}

/** 两个版本并排：`later` vs `earlier`（版本号大的在前，对比条写作 "v3 vs v2"）。 */
export function compareVersions(a: UsageRow, b: UsageRow): { later: UsageRow; earlier: UsageRow; deltas: MetricDelta[] } {
  const [later, earlier] = a.version >= b.version ? [a, b] : [b, a];
  return { later, earlier, deltas: METRIC_ORDER.map((metric) => metricDelta(metric, later, earlier)) };
}

// ── 步骤热力 ──────────────────────────────────────────────────────────────

/** 0 = 从未跳过；1 = <10%；2 = <30%；3 = ≥30%。边界取 `contract.effect.heatBuckets`。 */
export type HeatLevel = 0 | 1 | 2 | 3;

export function heatLevel(stat: Pick<UsageStepStat, 'observed' | 'skipped'>): HeatLevel {
  if (stat.observed <= 0 || stat.skipped <= 0) return 0;
  const ratio = stat.skipped / stat.observed;
  const [, low, high] = contract.effect.heatBuckets as [number, number, number];
  if (ratio < (low ?? 0.1)) return 1;
  if (ratio < (high ?? 0.3)) return 2;
  return 3;
}

/** 该版本带轨迹的 run 数：每个步骤的 `observed` 之上限（done + skipped + unseen = 带轨迹的 run 数）。 */
export function tracedRuns(row: UsageRow | undefined): number {
  if (!row) return 0;
  return row.stepStats.reduce((max, stat) => Math.max(max, stat.observed), 0);
}

export function canShowHeat(row: UsageRow | undefined): boolean {
  return tracedRuns(row) >= HEAT_MIN_RUNS;
}

/** 一个节点的热力：档位 + 计数（画布节点与结构树徽标共用同一份）。 */
export interface HeatEntry {
  level: HeatLevel;
  observed: number;
  done: number;
  skipped: number;
  unseen: number;
}

export function heatByNode(row: UsageRow | undefined): Record<string, HeatEntry> {
  const result: Record<string, HeatEntry> = {};
  if (!row || !canShowHeat(row)) return result;
  for (const stat of row.stepStats) {
    const { observed, done, skipped, unseen } = stat;
    result[stat.nodeId] = { level: heatLevel(stat), observed, done, skipped, unseen };
  }
  return result;
}
