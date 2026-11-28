'use client';

import { useMemo, useState } from 'react';

import { num } from '@/lib/format';
import { copyEvidencePro } from '@/lib/copy.evidence.pro';
import type { ChartPayload, ChartSeries } from '@/lib/types';

import { EvidenceBadge } from '../EvidenceBadge';
import { finiteValues, pathSegments, seriesColor } from './chartScales';

/**
 * 权益曲线 + 回撤（`chart.kind = "equity"`，spec §6.4 / §15.2）。
 *
 * 双轴不是一个图里叠两套刻度（那会让"回撤 -18%"看起来像"跌了 18 块钱"），而是
 * **上下两块共享同一条 x 轴**：上轴权益（归一化到 1.0），下轴回撤（≤0 的面积）。
 * 读者一眼能对起来"哪一段回撤对应哪一段走势"，而两个量各用各的刻度。
 *
 * 数据协议来自后端 `report_evidence/professional.py::_equity_block`：固定两条系列
 * `权益曲线` / `回撤`。**按名称取**，取不到就退化成"只有一条曲线"或"没有数据"，
 * 绝不猜哪条是权益——猜错等于把回撤画成收益。
 *
 * 配色：回撤用 `--chart-down`（语义绿→红？不，本项目 A 股口径 `--chart-up` 是红、
 * `--chart-down` 是绿），所以回撤必须显式用 `--danger` 而不是任何"涨跌色"，
 * 否则会被读成"跌了"。§15.2 要求回撤色对比度 ≥ 4.5:1，`--danger` 的浅色主题
 * 值 `#a52d36` 对白底约 6.4:1、深色主题 `#f4574d` 对 `#121316` 约 5.6:1，都合格。
 *
 * 无动画：`prefers-reduced-motion` 下也不该有；本组件本来就不带入场动画，
 * 只在 hover 时点亮十字参考线（纯属性切换，没有 transition）。
 */

const EQUITY_NAME = '权益曲线';
const DRAWDOWN_NAME = '回撤';

const WIDTH = 620;
/** 上轴高度 / 下轴高度（比例 3:1.4），合计与既有图表同量级，A4 纵向能放下。 */
const TOP_HEIGHT = 132;
const BOTTOM_HEIGHT = 62;
const GAP = 12;
const PAD = { top: 10, right: 46, bottom: 20, left: 46 };

export interface EquityModel {
  labels: string[];
  equity: (number | null)[];
  drawdown: (number | null)[];
  /** 权益序列的名字（可能是"策略A"这类），只用于图例文案。 */
  equityName: string;
}

function pick(series: readonly ChartSeries[], name: string): ChartSeries | undefined {
  return series.find((item) => item.name === name);
}

/** 解析成双轴模型；没有权益序列时返回 `null`（宁可说没数据，也不画错轴）。 */
export function parseEquity(chart: ChartPayload): EquityModel | null {
  const equity = pick(chart.series, EQUITY_NAME);
  if (!equity) return null;
  const labels = chart.xAxis.labels ?? [];
  const count = Math.max(equity.data.length, chart.xAxis.labels?.length ?? 0);
  if (count === 0 || finiteValues(equity.data).length === 0) return null;
  const drawdown = pick(chart.series, DRAWDOWN_NAME);
  return {
    labels: Array.from({ length: count }, (_, index) => labels[index] ?? String(index + 1)),
    equity: equity.data,
    drawdown: drawdown ? drawdown.data : [],
    equityName: equity.name,
  };
}

/** 权益与回撤各自的 y 值域（回撤强制含 0，否则一根 -2% 的线会画成断崖）。 */
export function equityDomains(model: EquityModel): {
  equity: { low: number; high: number };
  drawdown: { low: number; high: number };
} {
  const equityValues = finiteValues(model.equity);
  const low = Math.min(...equityValues);
  const high = Math.max(...equityValues);
  const span = high - low || 0.1;
  const drawdownValues = finiteValues(model.drawdown);
  const ddLow = drawdownValues.length > 0 ? Math.min(...drawdownValues, 0) : -0.01;
  return {
    equity: { low: low - span * 0.06, high: high + span * 0.06 },
    drawdown: { low: ddLow * 1.08, high: 0 },
  };
}

export function EquityChart({ chart, labels }: { chart: ChartPayload; labels: string[] }) {
  const [showTable, setShowTable] = useState(false);
  const model = useMemo(() => parseEquity({ ...chart, xAxis: { ...chart.xAxis, labels } }), [chart, labels]);

  if (!model) {
    return (
      <p className="px-2 py-6 text-center text-[11.5px] text-[var(--text-tertiary)]">
        {copyEvidencePro.equity.empty}
      </p>
    );
  }

  return (
    <figure
      data-testid="equity-chart"
      className="m-0 overflow-hidden rounded-[var(--radius-md)] border border-[var(--border-subtle)] bg-[var(--bg-surface-1)]"
    >
      <figcaption className="flex items-center justify-between gap-2 border-b border-[var(--border-subtle)] px-3 py-1.5">
        <span className="truncate text-[12px] font-medium text-[var(--text-secondary)]">{chart.title}</span>
        <span className="flex shrink-0 items-center gap-2">
          <EvidenceBadge />
          {/* 与 `ChartView` 同一个无障碍替代：图看不了的时候数据表要在。 */}
          <button
            type="button"
            onClick={() => setShowTable((value) => !value)}
            aria-expanded={showTable}
            className="rounded px-1.5 py-0.5 text-[10.5px] text-[var(--text-tertiary)] transition-colors hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)] motion-reduce:transition-none"
          >
            {showTable ? '看图' : '看数据'}
          </button>
        </span>
      </figcaption>

      {showTable ? (
        <EquityTable model={model} />
      ) : (
        <div className="p-2">
          <EquitySvg chart={chart} model={model} />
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

function EquitySvg({ chart, model }: { chart: ChartPayload; model: EquityModel }) {
  const domains = equityDomains(model);
  const plotWidth = WIDTH - PAD.left - PAD.right;
  const length = model.labels.length;
  const step = length > 1 ? plotWidth / (length - 1) : 0;
  const x = (index: number): number => PAD.left + step * index;

  const topBase = PAD.top;
  const equityY = (value: number): number =>
    topBase + TOP_HEIGHT * (1 - (value - domains.equity.low) / (domains.equity.high - domains.equity.low));

  const bottomTop = topBase + TOP_HEIGHT + GAP;
  const drawdownY = (value: number): number =>
    bottomTop +
    BOTTOM_HEIGHT * (1 - (value - domains.drawdown.low) / (domains.drawdown.high - domains.drawdown.low));
  const zeroY = drawdownY(0);

  const height = bottomTop + BOTTOM_HEIGHT + PAD.bottom;
  const equitySegments = pathSegments(model.equity, x, equityY);
  const drawdownSegments = pathSegments(model.drawdown, x, drawdownY);
  const equityColor = seriesColor(model.equityName, 0, ['var(--accent)']);
  const lastValue = lastFiniteOf(model.equity);
  const drawdownValues = finiteValues(model.drawdown);
  const worstDrawdown = drawdownValues.length > 0 ? Math.min(...drawdownValues) : null;

  return (
    <svg
      viewBox={`0 0 ${WIDTH} ${height}`}
      className="h-auto w-full"
      role="img"
      data-testid="equity-svg"
      aria-label={`${chart.title}：权益 ${formatEquity(lastValue)}，最大回撤 ${formatDrawdown(worstDrawdown)}`}
    >
      {/* 上轴：权益 */}
      <text x={PAD.left} y={topBase - 2} fontSize="9" fill="var(--text-tertiary)">
        {copyEvidencePro.equity.equityAxis}
      </text>
      {gridLines(domains.equity, equityY, PAD.left, WIDTH - PAD.right, formatEquity)}
      <line
        x1={PAD.left}
        x2={WIDTH - PAD.right}
        y1={equityY(1)}
        y2={equityY(1)}
        stroke="var(--border-strong)"
        strokeWidth="1"
        strokeDasharray="3 3"
      />
      {equitySegments.map((segment) => (
        <path
          key={segment.first}
          d={segment.path}
          fill="none"
          stroke={equityColor}
          strokeWidth="1.6"
          strokeLinejoin="round"
          strokeLinecap="round"
        />
      ))}

      {/* 下轴：回撤（面积，永远 ≤ 0） */}
      <text x={PAD.left} y={bottomTop - 3} fontSize="9" fill="var(--text-tertiary)">
        {copyEvidencePro.equity.drawdownAxis}
      </text>
      {gridLines(domains.drawdown, drawdownY, PAD.left, WIDTH - PAD.right, formatDrawdown)}
      <line
        x1={PAD.left}
        x2={WIDTH - PAD.right}
        y1={zeroY}
        y2={zeroY}
        stroke="var(--border-strong)"
        strokeWidth="1"
      />
      {drawdownSegments.map((segment) => (
        <g key={segment.first}>
          {!segment.single ? (
            <path
              d={`${segment.path} L${x(segment.last).toFixed(1)},${zeroY.toFixed(1)} L${x(segment.first).toFixed(1)},${zeroY.toFixed(1)} Z`}
              fill="var(--danger)"
              opacity="0.22"
            />
          ) : null}
          <path
            d={segment.path}
            fill="none"
            stroke="var(--danger)"
            strokeWidth="1.4"
            strokeLinejoin="round"
            strokeLinecap="round"
          />
        </g>
      ))}

      {/* x 轴标签：最多 6 个，避免刻度叠字 */}
      {Array.from({ length: Math.min(6, length) }).map((_, index) => {
        const dataIndex = Math.floor((index * (length - 1)) / Math.max(1, Math.min(6, length) - 1));
        return (
          <text
            key={index}
            x={x(dataIndex)}
            y={height - 6}
            textAnchor="middle"
            fontSize="9"
            fill="var(--text-tertiary)"
          >
            {shortLabel(model.labels[dataIndex] ?? '')}
          </text>
        );
      })}
    </svg>
  );
}

/** 数据表（无障碍替代，也是"看清某一天到底多少"的唯一途径）。 */
function EquityTable({ model }: { model: EquityModel }) {
  const rows = model.labels.map((label, index) => ({
    label,
    equity: model.equity[index] ?? null,
    drawdown: model.drawdown[index] ?? null,
  }));
  return (
    <div className="max-h-[240px] overflow-auto">
      <table className="w-full border-collapse text-[11.5px]">
        <thead className="sticky top-0 bg-[var(--bg-surface-2)]">
          <tr>
            <th className="border-b border-[var(--border-subtle)] px-2 py-1 text-left font-medium text-[var(--text-tertiary)]">
              日期
            </th>
            <th className="border-b border-[var(--border-subtle)] px-2 py-1 text-right font-medium text-[var(--text-tertiary)]">
              权益
            </th>
            <th className="border-b border-[var(--border-subtle)] px-2 py-1 text-right font-medium text-[var(--text-tertiary)]">
              回撤
            </th>
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => (
            <tr key={row.label}>
              <td className="px-2 py-1 text-[var(--text-tertiary)]">{row.label}</td>
              <td className="num px-2 py-1 text-right text-[var(--text-secondary)]">{formatEquity(row.equity)}</td>
              <td className="num px-2 py-1 text-right text-[var(--text-secondary)]">{formatDrawdown(row.drawdown)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function gridLines(
  domain: { low: number; high: number },
  project: (value: number) => number,
  left: number,
  right: number,
  format: (value: number | null | undefined) => string,
): React.ReactNode[] {
  return Array.from({ length: 3 }).map((_, index) => {
    const value = domain.low + ((domain.high - domain.low) * index) / 2;
    const y = project(value);
    return (
      <g key={index}>
        <line x1={left} x2={right} y1={y} y2={y} stroke="var(--chart-grid)" strokeWidth="1" />
        <text x={right + 4} y={y + 3} fontSize="9" fill="var(--text-tertiary)">
          {format(value)}
        </text>
      </g>
    );
  });
}

function lastFiniteOf(data: readonly (number | null)[]): number | null {
  for (let index = data.length - 1; index >= 0; index -= 1) {
    const value = data[index];
    if (typeof value === 'number' && Number.isFinite(value)) return value;
  }
  return null;
}

function formatEquity(value: number | null | undefined): string {
  if (value === null || value === undefined || !Number.isFinite(value)) return '—';
  return num(value, 2);
}

function formatDrawdown(value: number | null | undefined): string {
  if (value === null || value === undefined || !Number.isFinite(value)) return '—';
  return `${(value * 100).toFixed(1)}%`;
}

function shortLabel(label: string): string {
  return label.length > 7 ? label.slice(5) : label;
}
