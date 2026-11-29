'use client';

import type { ChartDataset } from '@/lib/chartDataset';
import {
  isPanelKey, type PanelKey,
} from '@/lib/chartDataset';
import {
  activePanels, type ChartPreferences,
} from '@/lib/chartPreferences';
import {
  formatStudio, isStudioKey, panelHeight, panelSeries, studioAxisRange,
  studioDefinition, studioPercentile, studioReferences, studioTrend,
  trendLabel,
} from '@/lib/indicatorStudio';
import { SKELETON_ROWS } from '@/lib/studioPaneModel';

export interface IndicatorStudioPanelProps {
  dataset: ChartDataset;
  preferences: ChartPreferences;
  /** 十字线所在的当根下标；与主图共用同一个下标。 */
  index: number | null;
  onClear: (index: 0 | 1 | 2) => void;
}

interface SlotReadout {
  panel: PanelKey;
  label: string;
  value: number | null;
  text: string | null;
  percentile: number | null;
  trend: ReturnType<typeof studioTrend>;
  reference: number | null;
  min: number | null;
  max: number | null;
  /** 参与计算的根数；`null` 表示旧服务未提供，文案降级为「根数未知」。 */
  barsUsed: number | null;
  needed: number | null;
}

/**
 * 从数据集里取出一个槽位要显示的读数。
 *
 * 统计线走 `dataset.studio`，经典振荡三件走 `dataset.indicators`——后者没有
 * 目录项，所以分位与方向都为 `null`，`min`/`max` 留给图表自适应。
 */
function readSlot(
  dataset: ChartDataset, panel: PanelKey, index: number,
): SlotReadout {
  const definition = studioDefinition(dataset.chart, panel);
  if (!definition) {
    const key = panel as 'macd' | 'rsi14' | 'kdjK';
    const values = dataset.indicators[key];
    const value = values?.[index] ?? null;
    return {
      panel,
      label: key === 'macd' ? 'MACD' : key === 'rsi14' ? 'RSI14' : 'KDJ·K',
      value,
      text: value === null ? null : value.toFixed(2),
      percentile: null,
      trend: null,
      reference: key === 'rsi14' ? 50 : null,
      min: null,
      max: null,
      barsUsed: null,
      needed: null,
    };
  }
  const values: (number | null)[] = isStudioKey(panel)
    ? panelSeries(dataset.chart, dataset.studio, panel)
    : [];
  const value = values[index] ?? null;
  const previous = index > 0 ? values[index - 1] ?? null : null;
  // 窗口必须**截至该根**：后端 `percentile_of` 取 `series[i-119 .. i]`，而
  // `studioPercentile` 默认取全序列末 120 根。混用会让分位与方向不同源。
  const percentile = studioPercentile(values.slice(0, index + 1), value);
  return {
    panel,
    label: definition.short,
    value,
    text: formatStudio(definition, value),
    percentile,
    trend: studioTrend(
      value, previous,
      percentile,
      studioPercentile(values.slice(0, index), previous),
    ),
    reference: definition.reference ?? null,
    min: definition.min,
    max: definition.max,
    barsUsed: dataset.studio?.barsUsed ?? values.length,
    needed: definition.needed,
  };
}

/** 0–100 分位条：当期刻线 + 入档区间，是「多角度理解」最直接的可视化。 */
function PercentileBar({ value }: { value: number | null }) {
  if (value === null) {
    return <span className="chart-studio-bar chart-studio-bar--empty"
      aria-hidden="true" />;
  }
  const position = Math.min(100, Math.max(0, value));
  return (
    <span
      className="chart-studio-bar"
      role="img"
      aria-label={`分位 ${Math.round(value)}`}
    >
      <span className="chart-studio-bar-fill" style={{ width: `${position}%` }} />
      <span className="chart-studio-bar-mark" style={{ left: `${position}%` }} />
    </span>
  );
}

/**
 * 短历史骨架：4 条水平虚线 + 「需要 N 根，当前 M 根」。
 *
 * **不画任何伪造片段**（`A15` 要求伪造点数为 0）：这里只有网格与文字，
 * 因为把缺口画成线等于撒谎（`R4`）。轴刻度与图例仍然保留——用户需要知道
 * 「这里本该有线」，而不是看到一个被抹平的空白（spec §14.6）。
 */
function ShortHistorySkeleton({ readout }: { readout: SlotReadout }) {
  const barsUsed = readout.barsUsed === null ? '根数未知' : readout.barsUsed;
  return (
    <div className="chart-studio-empty" role="status">
      <div className="chart-studio-empty-grid" aria-hidden="true">
        {Array.from({ length: SKELETON_ROWS }, (_, row) => (
          <i key={row} style={{ top: `${(row + 1) * 100 / (SKELETON_ROWS + 1)}%` }} />
        ))}
      </div>
      <p>需要 {readout.needed ?? '—'} 根，当前 {barsUsed} 根</p>
    </div>
  );
}

/**
 * 三副图位图例与空态：每个非空槽位一行（短名、读数、分位条、方向、清空）。
 *
 * 画布由既有 `ChartPane` + `ChartController.addCustomSeries` 承担——这里**没有
 * canvas**，也不自算坐标（spec §14.1 / P0-3）。把绘图另建一套会同时丢掉缩放
 * 联动、PNG 捕获与主题刷新。
 */
export function IndicatorStudioPanel({
  dataset, preferences, index, onClear,
}: IndicatorStudioPanelProps) {
  const panels = activePanels(preferences);
  const cursor = index ?? dataset.bars.length - 1;
  const slots = panels
    .map((panel, position) => ({ panel, position }))
    .filter((slot): slot is { panel: PanelKey; position: 0 | 1 | 2 } =>
      slot.panel !== null && isPanelKey(slot.panel));

  if (!slots.length) return null;

  return (
    <div className="chart-studio-panels">
      {slots.map(({ panel, position }) => {
        const readout = readSlot(dataset, panel, cursor);
        const definition = studioDefinition(dataset.chart, panel);
        const range = definition
          ? studioAxisRange(definition, 0, 100) : null;
        const short = definition
          && readout.barsUsed !== null && readout.needed !== null
          && readout.barsUsed < readout.needed;
        return (
          <section
            key={`${position}-${panel}`}
            className="chart-studio-slot"
            data-slot={position}
            data-height={panelHeight(position)}
            aria-label={`副图位 ${position + 1}：${readout.label}`}
          >
            <header className="chart-studio-slot-head">
              {/* 数值本身归读数区（避免同一数字在同屏出现两次），
                  这里只留标签；悬停给出该槽位的精确读数。 */}
              <strong title={readout.text ?? '无读数'}>{readout.label}</strong>
              {readout.trend !== null ? (
                <span className="chart-pane-trend" data-trend={readout.trend}
                  aria-label={trendLabel(readout.trend)}>
                  {readout.trend === 'rising' ? '↑'
                    : readout.trend === 'falling' ? '↓' : '→'}
                </span>
              ) : null}
              {readout.percentile !== null ? (
                <span className="chart-studio-percentile num">
                  {Math.round(readout.percentile)} 分位
                </span>
              ) : null}
              <button
                type="button"
                className="chart-studio-clear"
                onClick={() => onClear(position)}
                aria-label={`清空副图位 ${position + 1}`}
              >
                ×
              </button>
            </header>
            {range ? <PercentileBar value={readout.percentile} /> : null}
            {/* 短历史时骨架与说明**同时**保留：spec §14.6 要求空态仍给出图例与
                轴刻度，用户需要知道「这里本该有线」，而不是看到一个被抹平的空白。 */}
            {short ? <ShortHistorySkeleton readout={readout} /> : null}
            <p className="chart-studio-hint">
              {definition
                ? `${definition.label}｜范围 ${readout.min ?? '自'}–${readout.max ?? '自'}` +
                  (studioReferences(definition).length
                    ? `｜参考线 ${studioReferences(definition).join(' / ')}`
                    : '')
                : '经典振荡，轴域随可见区间自适应'}
            </p>
          </section>
        );
      })}
    </div>
  );
}

export default IndicatorStudioPanel;
