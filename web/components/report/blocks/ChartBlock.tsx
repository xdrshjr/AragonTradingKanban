'use client';

import dynamic from 'next/dynamic';
import { useMemo, useState } from 'react';

import { cn } from '@/lib/cn';
import { isEvidenceChart } from '@/lib/evidence';
import { num } from '@/lib/format';
import type { ChartPayload } from '@/lib/types';

import { EvidenceBadge } from '../EvidenceBadge';
import {
  chartDomain, crossesZero, finiteValues, isHindsight, pathSegments, seriesColor,
  shortSeriesName, spreadLabels,
} from './chartScales';

/** 价格扇形图：独立 async chunk，不占首屏预算（AC-RD-39）。 */
const BandChart = dynamic(() => import('./BandChart').then((module) => module.BandChart), {
  ssr: false,
  loading: () => <p className="px-2 py-6 text-center text-[11.5px] text-[var(--text-tertiary)]">图表加载中…</p>,
});

/** 加载中占位：与 `BandChart` 同一条文案，避免两块图说两种话。 */
function ChartLoading() {
  return <p className="px-2 py-6 text-center text-[11.5px] text-[var(--text-tertiary)]">图表加载中…</p>;
}

/**
 * ★本轮（spec §5.3 / R-14）：四个新 `ChartKind` 全是独立 async chunk。
 *
 * 分派点是 **`chart.kind` 的二级分派**，不是新增块类型分支 —— `ChartBlock.type`
 * 恒为 `'chart'`。`check-bundle.mjs` 的懒加载边界因此只有一条规则：报告图表一律
 * 按需加载，首屏不为「读者可能不会滚到的那张图」付任何字节。
 */
const CalibrationCurve = dynamic(() => import('./CalibrationCurve').then((module) => module.CalibrationCurve), {
  ssr: false,
  loading: () => <ChartLoading />,
});
const IntervalCoverage = dynamic(() => import('./IntervalCoverage').then((module) => module.IntervalCoverage), {
  ssr: false,
  loading: () => <ChartLoading />,
});
const CostElasticity = dynamic(() => import('./CostElasticity').then((module) => module.CostElasticity), {
  ssr: false,
  loading: () => <ChartLoading />,
});

/** 报告图表可切换为数据表，供读者核对每个数据点。 */
export function ChartView({ chart, sectionId }: { chart: ChartPayload; sectionId?: string | null }) {
  const [showTable, setShowTable] = useState(false);
  const labels = useMemo(() => chart.xAxis.labels ?? [], [chart.xAxis.labels]);

  return (
    <figure className="m-0 overflow-hidden rounded-[var(--radius-md)] border border-[var(--border-subtle)] bg-[var(--bg-surface-1)]">
      <figcaption className="flex items-center justify-between gap-2 border-b border-[var(--border-subtle)] px-3 py-1.5">
        <span className="flex min-w-0 items-baseline gap-2">
          <span className="truncate text-[12px] font-medium text-[var(--text-secondary)]">{chart.title}</span>
          {chart.unit ? <span className="shrink-0 text-[10.5px] text-[var(--text-tertiary)]">单位 {chart.unit}</span> : null}
        </span>
        <span className="flex shrink-0 items-center gap-2">
          {isEvidenceChart(chart, sectionId) ? <EvidenceBadge /> : null}
          <button
            type="button"
            onClick={() => setShowTable((value) => !value)}
            aria-expanded={showTable}
            className="shrink-0 rounded px-1.5 py-0.5 text-[10.5px] text-[var(--text-tertiary)] transition-colors hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)]"
          >
            {showTable ? '看图' : '看数据'}
          </button>
        </span>
      </figcaption>

      {showTable ? (
        <ChartDataTable chart={chart} labels={labels} />
      ) : (
        <div className="p-2">
          <ChartCanvas chart={chart} labels={labels} />
        </div>
      )}

      {chart.note ? (
        <p className="border-t border-[var(--border-subtle)] px-3 py-1.5 text-[10.5px] text-[var(--text-tertiary)]">
          {chart.note}
        </p>
      ) : null}
    </figure>
  );
}

const PALETTE = [
  'var(--accent)', 'var(--info)', 'var(--warn)', 'var(--danger)',
  'var(--series-violet)', 'var(--series-cyan)',
];

/**
 * A dependency-free SVG chart.
 *
 * Deliberately NOT ECharts: the shapes this report needs (line / bar / area) are
 * ~80 lines of SVG, and shipping a 400KB chart library for them would blow the
 * performance budget in §11.2 while adding nothing a reader can see. `scatter`
 * and `waterfall` degrade to the table view, which is honest instead of wrong.
 * `band`（价格扇形图）是单独的 async chunk（`BandChart`），不进首屏。
 */
function ChartCanvas({ chart, labels }: { chart: ChartPayload; labels: string[] }) {
  if (chart.kind === 'band') return <BandChart chart={chart} labels={labels} />;
  // ★本轮：四个新 kind 走各自的专用渲染器。它们都读同一套 `series` 协议，
  // 因此「看图 / 看数据」的切换与空态（`available=false` → 上游出 callout）不变。
  if (chart.kind === 'reliability' || chart.kind === 'calibration') {
    return <CalibrationCurve chart={chart} />;
  }
  if (chart.kind === 'coverage') return <IntervalCoverage chart={chart} />;
  if (chart.kind === 'elasticity') return <CostElasticity chart={chart} />;
  const multi = chart.series.length > 1;
  const width = 620;
  const height = 220;
  const padding = { top: 14, right: multi && chart.kind !== 'bar' ? 54 : 12, bottom: 22, left: 44 };
  const plotWidth = width - padding.left - padding.right;
  const plotHeight = height - padding.top - padding.bottom;

  const allValues = chart.series.flatMap((series) => finiteValues(series.data));
  if (allValues.length === 0) {
    return <p className="px-2 py-6 text-center text-[11.5px] text-[var(--text-tertiary)]">图表没有可用数据</p>;
  }

  const { low, high } = chartDomain(allValues, chart.kind);
  const length = Math.max(...chart.series.map((series) => series.data.length));
  const step = length > 1 ? plotWidth / (length - 1) : 0;

  const x = (index: number) => padding.left + step * index;
  const y = (value: number) => padding.top + plotHeight * (1 - (value - low) / (high - low));

  const isBar = chart.kind === 'bar';
  const isArea = chart.kind === 'area';
  const supported = chart.kind === 'line' || chart.kind === 'bar' || chart.kind === 'area';

  if (!supported) {
    return <ChartDataTable chart={chart} labels={labels} />;
  }

  const ticks = 4;
  const signed = isBar && crossesZero(allValues);
  const zeroY = y(0);

  return (
    <svg
      viewBox={`0 0 ${width} ${height}`}
      className="h-auto w-full"
      role="img"
      aria-label={`${chart.title}，${chart.series.map((series) => series.name).join('、')}`}
    >
      {Array.from({ length: ticks + 1 }).map((_, index) => {
        const value = low + ((high - low) * index) / ticks;
        const yPos = y(value);
        return (
          <g key={index}>
            <line
              x1={padding.left}
              x2={width - padding.right}
              y1={yPos}
              y2={yPos}
              stroke="var(--chart-grid)"
              strokeWidth="1"
            />
            <text x={padding.left - 6} y={yPos + 3} textAnchor="end" fontSize="9" fill="var(--text-tertiary)">
              {num(value, Math.abs(high - low) < 20 ? 1 : 0)}
            </text>
          </g>
        );
      })}
      {signed ? (
        <line
          data-testid="zero-baseline"
          x1={padding.left}
          x2={width - padding.right}
          y1={zeroY}
          y2={zeroY}
          stroke="var(--border-strong)"
          strokeWidth="1"
        />
      ) : null}

      {labels.length > 0
        ? Array.from({ length: Math.min(6, length) }).map((_, index) => {
            const dataIndex = Math.floor((index * (length - 1)) / Math.max(1, Math.min(6, length) - 1));
            const label = labels[dataIndex] ?? '';
            return (
              <text
                key={index}
                x={x(dataIndex)}
                y={height - 6}
                textAnchor="middle"
                fontSize="9"
                fill="var(--text-tertiary)"
              >
                {label.length > 7 ? label.slice(5) : label}
              </text>
            );
          })
        : null}

      {chart.series.map((series, seriesIndex) => {
        const color = seriesColor(series.name, seriesIndex, PALETTE);
        if (isBar) {
          const barWidth = Math.max(1.5, (plotWidth / Math.max(1, length)) * 0.6);
          return (
            <g key={series.name}>
              {series.data.map((value, index) => {
                if (value === null || !Number.isFinite(value)) return null;
                const top = signed ? Math.min(y(value), zeroY) : y(value);
                const barHeight = signed
                  ? Math.abs(y(value) - zeroY)
                  : Math.max(0, padding.top + plotHeight - y(value));
                const fill = signed ? (value >= 0 ? 'var(--chart-up)' : 'var(--chart-down)') : color;
                return (
                  <rect
                    key={index}
                    x={x(index) - barWidth / 2}
                    y={top}
                    width={barWidth}
                    height={barHeight}
                    fill={fill}
                    opacity="0.85"
                  />
                );
              })}
            </g>
          );
        }
        const segments = pathSegments(series.data, x, y);
        if (segments.length === 0) return null;
        const baseline = (padding.top + plotHeight).toFixed(1);
        return (
          <g key={series.name}>
            {segments.map((segment) => (
              <g key={segment.first}>
                {isArea && !segment.single ? (
                  <path
                    d={`${segment.path} L${x(segment.last).toFixed(1)},${baseline} L${x(segment.first).toFixed(1)},${baseline} Z`}
                    fill={color}
                    opacity="0.16"
                  />
                ) : null}
                <path
                  d={segment.path}
                  fill="none"
                  stroke={color}
                  strokeWidth="1.6"
                  strokeLinejoin="round"
                  strokeLinecap="round"
                  strokeDasharray={isHindsight(series.name) ? '4 3' : undefined}
                />
              </g>
            ))}
            {length <= 24 || segments.some((segment) => segment.single)
              ? series.data.map((value, index) =>
                  value === null ? null : <circle key={index} cx={x(index)} cy={y(value)} r="1.8" fill={color} />,
                )
              : null}
          </g>
        );
      })}
      {multi && !isBar ? <SeriesTails chart={chart} y={y} right={width - padding.right + 4} /> : null}
    </svg>
  );
}

/** 线尾直接标注系列名（不画图例框）；相邻标签至少隔 10px，避免叠字。 */
function SeriesTails({
  chart, y, right,
}: {
  chart: ChartPayload;
  y: (value: number) => number;
  right: number;
}) {
  const tails = chart.series
    .map((series, index) => {
      let last = -1;
      series.data.forEach((value, at) => {
        if (value !== null && Number.isFinite(value)) last = at;
      });
      return last < 0 ? null : { name: series.name, index, y: y(series.data[last] as number) };
    })
    .filter((tail): tail is { name: string; index: number; y: number } => tail !== null);
  const spread = spreadLabels(tails.map((tail) => tail.y), 10);
  return (
    <g aria-hidden="true">
      {tails.map((tail, order) => (
        <text
          key={tail.name}
          x={right}
          y={(spread[order] ?? tail.y) + 3}
          fontSize="9"
          fill={seriesColor(tail.name, tail.index, PALETTE)}
        >
          {shortSeriesName(tail.name)}
        </text>
      ))}
    </g>
  );
}

function ChartDataTable({ chart, labels }: { chart: ChartPayload; labels: string[] }) {
  const length = Math.max(...chart.series.map((series) => series.data.length));
  // Long series are truncated so the table stays a fallback, not a wall of numbers.
  const rows = Array.from({ length: Math.min(length, 40) }).map((_, index) => ({
    label: labels[index] ?? String(index + 1),
    values: chart.series.map((series) => series.data[index] ?? null),
  }));

  return (
    <div className="max-h-[240px] overflow-auto">
      <table className="w-full border-collapse text-[11.5px]">
        <thead className="sticky top-0 bg-[var(--bg-surface-2)]">
          <tr>
            <th className="border-b border-[var(--border-subtle)] px-2 py-1 text-left font-medium text-[var(--text-tertiary)]">
              项目
            </th>
            {chart.series.map((series) => (
              <th
                key={series.name}
                className="border-b border-[var(--border-subtle)] px-2 py-1 text-right font-medium text-[var(--text-tertiary)]"
              >
                {series.name}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((row, index) => (
            <tr key={index} className={cn(index % 2 === 1 && 'bg-[var(--bg-hover)]')}>
              <td className="px-2 py-1 text-[var(--text-tertiary)]">{row.label}</td>
              {row.values.map((value, valueIndex) => (
                <td key={valueIndex} className="num px-2 py-1 text-right text-[var(--text-secondary)]">
                  {value === null ? '—' : num(value, 2)}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
      {length > 40 ? (
        <p className="px-2 py-1 text-[10px] text-[var(--text-tertiary)]">仅显示前 40 个数据点（共 {length} 个）</p>
      ) : null}
    </div>
  );
}
