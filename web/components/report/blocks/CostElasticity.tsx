'use client';

import { num } from '@/lib/format';
import type { ChartPayload } from '@/lib/types';

/**
 * 成本弹性（`chart.kind = "elasticity"`，spec §4.3 / §5.3）。
 *
 * 横轴是成本倍数，纵轴是绩效。**零线必须画出来**：策略「成立 / 不成立」的判据就是
 * 曲线穿过零的那一刻，没有零线读者只能靠刻度脑补。
 *
 * 盈亏平衡倍数由后端算好写在 `note` 里（四档 + 二分收敛，见 `cost_elasticity.py`），
 * 这里不重算：前端拿着一堆已舍入的点做插值，只会得到一个和后端不一致的数。
 */

export const ELASTICITY_SERIES = '年化收益';

const WIDTH = 320;
const HEIGHT = 200;
const PAD = { top: 12, right: 34, bottom: 24, left: 34 };

export function elasticityPoints(chart: ChartPayload): { x: number; y: number }[] {
  const labels = chart.xAxis.labels ?? [];
  const series = chart.series.find((item) => item.name === ELASTICITY_SERIES)?.data
    ?? chart.series[0]?.data
    ?? [];
  const points: { x: number; y: number }[] = [];
  for (let index = 0; index < series.length; index += 1) {
    const value = series[index];
    if (typeof value !== 'number' || !Number.isFinite(value)) continue;
    const factor = Number.parseFloat(String(labels[index] ?? '').replace('x', ''));
    points.push({ x: Number.isFinite(factor) ? factor : index + 1, y: value });
  }
  return points;
}

export function CostElasticity({ chart }: { chart: ChartPayload }) {
  const points = elasticityPoints(chart);
  if (points.length === 0) {
    return (
      <p className="px-2 py-6 text-center text-[11.5px] text-[var(--text-tertiary)]">没有可用的成本弹性数据</p>
    );
  }
  const xs = points.map((point) => point.x);
  const ys = points.map((point) => point.y);
  const xLow = Math.min(...xs);
  const xHigh = Math.max(...xs);
  const yLow = Math.min(0, ...ys);
  const yHigh = Math.max(0, ...ys);
  const plotW = WIDTH - PAD.left - PAD.right;
  const plotH = HEIGHT - PAD.top - PAD.bottom;
  const px = (value: number) => PAD.left + ((value - xLow) / (xHigh - xLow || 1)) * plotW;
  const py = (value: number) => PAD.top + plotH * (1 - (value - yLow) / (yHigh - yLow || 1));
  const path = points.map((point, index) => `${index === 0 ? 'M' : 'L'}${px(point.x)},${py(point.y)}`).join(' ');

  return (
    <svg
      viewBox={`0 0 ${WIDTH} ${HEIGHT}`}
      className="h-auto w-full"
      role="img"
      aria-label={`${chart.title}：成本倍数与年化收益的关系`}
    >
      <line x1={PAD.left} x2={WIDTH - PAD.right} y1={py(0)} y2={py(0)} stroke="var(--border-strong)" strokeWidth="1" />
      <path d={path} fill="none" stroke="var(--accent)" strokeWidth="2" strokeLinejoin="round" />
      {points.map((point) => (
        <g key={`${point.x}`}>
          <circle cx={px(point.x)} cy={py(point.y)} r="2.6" fill="var(--accent)" />
          <text x={px(point.x)} y={HEIGHT - 8} textAnchor="middle" fontSize="9" fill="var(--text-tertiary)">
            {num(point.x, 1)}x
          </text>
        </g>
      ))}
    </svg>
  );
}
