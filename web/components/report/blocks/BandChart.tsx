'use client';

import { useCallback, useMemo, useRef, useState } from 'react';

import { copyEvidence } from '@/lib/copy.evidence';
import { num } from '@/lib/format';
import type { ChartPayload } from '@/lib/types';

import { pathSegments } from './chartScales';

/**
 * 价格扇形图（`chart.kind = "band"`，研报深度化 §4.4 / §12.4）。
 *
 * 协议即名称：6 条系列固定为 `历史收盘 / P5 / P25 / P50 / P75 / P95`，渲染器按名称取色与填充。
 * 历史段 `P*` 为 `null`、未来段 `历史收盘` 为 `null`——`null` 一律不画、不插值。
 * 手写 SVG（与 `ChartBlock` 同技术），不把 echarts 带进首屏；颜色全部走 CSS 变量。
 * 不确定性是一等公民：用带状区间而不是单线，P50 是分布中心而不是目标价。
 */

const NAMES = ['历史收盘', 'P5', 'P25', 'P50', 'P75', 'P95'] as const;
type Name = (typeof NAMES)[number];

const WIDTH = 620;
const HEIGHT = 240;
const PAD = { top: 16, right: 30, bottom: 22, left: 48 };

interface BandModel {
  count: number;
  series: Record<Name, (number | null)[]>;
  /** 最后一根历史 K 的下标；没有历史段时为 -1。 */
  nowIndex: number;
  nowPrice: number | null;
}

function lastFinite(values: readonly (number | null)[]): number {
  for (let index = values.length - 1; index >= 0; index -= 1) {
    const value = values[index];
    if (typeof value === 'number' && Number.isFinite(value)) return index;
  }
  return -1;
}

export function parseBand(chart: ChartPayload): BandModel | null {
  const byName = new Map(chart.series.map((series) => [series.name, series.data]));
  const count = Math.max(0, ...chart.series.map((series) => series.data.length));
  if (count === 0) return null;
  const series = {} as Record<Name, (number | null)[]>;
  for (const name of NAMES) {
    const data = byName.get(name) ?? [];
    series[name] = Array.from({ length: count }, (_, index) => {
      const value = data[index];
      return typeof value === 'number' && Number.isFinite(value) ? value : null;
    });
  }
  const nowIndex = lastFinite(series['历史收盘']);
  const hasFuture = (['P5', 'P25', 'P50', 'P75', 'P95'] as const).some((name) => lastFinite(series[name]) >= 0);
  if (!hasFuture && nowIndex < 0) return null;
  // 衔接点：只有 P50 与历史收盘同值，其余分位在该点缺省——扇形从一个点张开。
  if (nowIndex >= 0) {
    const anchor = series['历史收盘'][nowIndex] ?? null;
    for (const name of ['P5', 'P25', 'P50', 'P75', 'P95'] as const) {
      if (series[name][nowIndex] === null && anchor !== null) series[name][nowIndex] = anchor;
    }
  }
  return { count, series, nowIndex, nowPrice: nowIndex >= 0 ? series['历史收盘'][nowIndex] ?? null : null };
}

function fmtPrice(value: number | null | undefined): string {
  return value === null || value === undefined ? '—' : num(value, 2);
}

function fmtRel(value: number | null | undefined, base: number | null): string {
  if (value === null || value === undefined || base === null || base === 0) return '';
  const rel = (value / base - 1) * 100;
  return `${rel >= 0 ? '+' : ''}${rel.toFixed(1)}%`;
}

export function BandChart({ chart, labels }: { chart: ChartPayload; labels: string[] }) {
  const model = useMemo(() => parseBand(chart), [chart]);
  const [hover, setHover] = useState<number | null>(null);
  const svgRef = useRef<SVGSVGElement | null>(null);

  const geometry = useMemo(() => {
    if (!model) return null;
    const values = NAMES.flatMap((name) => model.series[name]).filter((value): value is number => value !== null);
    if (values.length === 0) return null;
    const min = Math.min(...values);
    const max = Math.max(...values);
    const span = max - min || Math.abs(max) * 0.02 || 1;
    const low = min - span * 0.06;
    const high = max + span * 0.06;
    const plotWidth = WIDTH - PAD.left - PAD.right;
    const plotHeight = HEIGHT - PAD.top - PAD.bottom;
    const step = model.count > 1 ? plotWidth / (model.count - 1) : 0;
    return {
      low,
      high,
      step,
      x: (index: number) => PAD.left + step * index,
      y: (value: number) => PAD.top + plotHeight * (1 - (value - low) / (high - low)),
    };
  }, [model]);

  const onMove = useCallback(
    (clientX: number) => {
      const svg = svgRef.current;
      if (!svg || !model || !geometry || !Number.isFinite(clientX)) return;
      const rect = svg.getBoundingClientRect();
      if (rect.width <= 0) return;
      const viewX = ((clientX - rect.left) / rect.width) * WIDTH;
      const raw = geometry.step > 0 ? (viewX - PAD.left) / geometry.step : 0;
      setHover(Math.min(model.count - 1, Math.max(0, Math.round(raw))));
    },
    [model, geometry],
  );

  if (!model || !geometry) {
    return <p className="px-2 py-6 text-center text-[11.5px] text-[var(--text-tertiary)]">{copyEvidence.band.empty}</p>;
  }

  const { x, y, low, high } = geometry;
  const { series } = model;
  const lastFuture = lastFinite(series.P50);
  const median = lastFuture >= 0 ? series.P50[lastFuture] ?? null : null;
  const lo95 = lastFuture >= 0 ? series.P5[lastFuture] ?? null : null;
  const hi95 = lastFuture >= 0 ? series.P95[lastFuture] ?? null : null;
  const ariaLabel = copyEvidence.band.ariaLabel(fmtPrice(median), fmtPrice(lo95), fmtPrice(hi95));

  const shown = hover ?? (lastFuture >= 0 ? lastFuture : model.count - 1);
  const ticks = 4;
  const area = (upper: Name, lower: Name): string | null => {
    const idx = series[upper].map((value, index) => (value !== null && series[lower][index] !== null ? index : -1)).filter((index) => index >= 0);
    if (idx.length < 2) return null;
    const top = idx.map((index) => `${x(index).toFixed(1)},${y(series[upper][index] as number).toFixed(1)}`);
    const bottom = [...idx].reverse().map((index) => `${x(index).toFixed(1)},${y(series[lower][index] as number).toFixed(1)}`);
    return `M${top.join(' L')} L${bottom.join(' L')} Z`;
  };
  const outer = area('P95', 'P5');
  const inner = area('P75', 'P25');
  const xTicks = Array.from(new Set([
    0,
    Math.max(0, Math.floor(model.nowIndex / 2)),
    Math.max(0, model.nowIndex),
    Math.round(model.nowIndex + (model.count - 1 - model.nowIndex) / 3),
    Math.round(model.nowIndex + ((model.count - 1 - model.nowIndex) * 2) / 3),
    model.count - 1,
  ])).filter((index) => index >= 0 && index < model.count);

  return (
    <div data-testid="band-chart">
      <p
        data-testid="band-readout"
        className="num mb-1 min-h-[2.4em] px-1 text-[11px] leading-snug text-[var(--text-secondary)]"
      >
        <span className="font-medium text-[var(--text-primary)]">{labels[shown] ?? ''}</span>
        {series['历史收盘'][shown] !== null ? (
          <span> · {copyEvidence.band.history} {fmtPrice(series['历史收盘'][shown])}</span>
        ) : (
          (['P5', 'P25', 'P50', 'P75', 'P95'] as const).map((name) => (
            <span key={name} className="ml-2 whitespace-nowrap">
              {name} {fmtPrice(series[name][shown])}
              <span className="text-[var(--text-tertiary)]"> {fmtRel(series[name][shown], model.nowPrice)}</span>
            </span>
          ))
        )}
      </p>
      <svg
        ref={svgRef}
        viewBox={`0 0 ${WIDTH} ${HEIGHT}`}
        className="h-auto w-full touch-pan-y"
        role="img"
        aria-label={ariaLabel}
        onPointerMove={(event) => onMove(event.clientX)}
        onPointerDown={(event) => onMove(event.clientX)}
        onPointerLeave={() => setHover(null)}
      >
        {Array.from({ length: ticks + 1 }).map((_, index) => {
          const value = low + ((high - low) * index) / ticks;
          return (
            <g key={index}>
              <line x1={PAD.left} x2={WIDTH - PAD.right} y1={y(value)} y2={y(value)} stroke="var(--chart-grid)" strokeWidth="1" />
              <text x={PAD.left - 6} y={y(value) + 3} textAnchor="end" fontSize="9" fill="var(--text-tertiary)">
                {num(value, high - low < 20 ? 2 : 0)}
              </text>
            </g>
          );
        })}
        {xTicks.map((index) => (
          <text key={index} x={x(index)} y={HEIGHT - 6} textAnchor="middle" fontSize="9" fill="var(--text-tertiary)">
            {(labels[index] ?? '').length > 7 ? (labels[index] ?? '').slice(5) : labels[index] ?? ''}
          </text>
        ))}

        {outer ? <path data-testid="band-outer" d={outer} fill="var(--accent)" fillOpacity="0.12" /> : null}
        {inner ? <path data-testid="band-inner" d={inner} fill="var(--accent)" fillOpacity="0.24" /> : null}

        {model.nowIndex >= 0 ? (
          <g aria-hidden="true">
            <line
              x1={x(model.nowIndex)} x2={x(model.nowIndex)} y1={PAD.top} y2={HEIGHT - PAD.bottom}
              stroke="var(--border-strong)" strokeWidth="1" strokeDasharray="2 3"
            />
            <text x={x(model.nowIndex)} y={PAD.top - 4} textAnchor="middle" fontSize="9" fill="var(--text-tertiary)">
              {copyEvidence.band.now}
            </text>
          </g>
        ) : null}

        {(['P5', 'P95'] as const).map((name) =>
          pathSegments(series[name], x, y).map((segment) => (
            <path
              key={`${name}-${segment.first}`} d={segment.path} fill="none"
              stroke="var(--accent)" strokeOpacity="0.4" strokeWidth="1" strokeDasharray="3 3"
            />
          )),
        )}
        {pathSegments(series['历史收盘'], x, y).map((segment) => (
          <path
            key={`close-${segment.first}`} data-testid="band-close" d={segment.path} fill="none"
            stroke="var(--text-primary)" strokeWidth="1.6" strokeLinejoin="round" strokeLinecap="round"
          />
        ))}
        {pathSegments(series.P50, x, y).map((segment) => (
          <path
            key={`p50-${segment.first}`} data-testid="band-median" d={segment.path} fill="none"
            stroke="var(--accent)" strokeWidth="1.8" strokeLinejoin="round" strokeLinecap="round"
          />
        ))}

        {lastFuture >= 0 ? (
          <g aria-hidden="true" fontSize="9">
            {(['P95', 'P50', 'P5'] as const).map((name) => (
              <text key={name} x={x(lastFuture) + 4} y={y(series[name][lastFuture] as number) + 3} fill="var(--text-tertiary)">
                {name}
              </text>
            ))}
          </g>
        ) : null}

        {hover !== null ? (
          <line
            data-testid="band-crosshair" x1={x(hover)} x2={x(hover)} y1={PAD.top} y2={HEIGHT - PAD.bottom}
            stroke="var(--text-secondary)" strokeWidth="1"
          />
        ) : null}
        <rect
          data-testid="band-hit" x={PAD.left} y={PAD.top} width={WIDTH - PAD.left - PAD.right}
          height={HEIGHT - PAD.top - PAD.bottom} fill="transparent"
        />
      </svg>
    </div>
  );
}
