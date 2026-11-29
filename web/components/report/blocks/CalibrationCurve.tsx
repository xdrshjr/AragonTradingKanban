'use client';

import { num } from '@/lib/format';
import type { ChartPayload } from '@/lib/types';

import { finiteValues } from './chartScales';

/**
 * 概率可靠性曲线（`chart.kind = "reliability"`，spec §4.4 / §5.3）。
 *
 * 读法：横轴是「模型说的概率」分箱，纵轴是「实际兑现的频率」。**对角虚线是完美校准**——
 * 点落在虚线上方说明模型偏保守，下方说明偏自信。ECE 由后端算好写在 `note` 里，
 * 这里绝不重算：前端重算会让「报告里 0.031、图里 0.028」这种不一致无声发生。
 *
 * 数据协议来自 `outlook_blocks._reliability_chart`：两条系列，按名字取
 * `预测概率` / `实际频率`。取不到就退化为「没有可用数据」，不猜轴。
 */

export const RELIABILITY_PREDICTED = '预测概率';
export const RELIABILITY_ACTUAL = '实际频率';

const WIDTH = 320;
const HEIGHT = 240;
const PAD = { top: 12, right: 12, bottom: 26, left: 34 };

/** 从图表载荷里取出 `(预测, 实际)` 点对；任一序列缺失即返回空数组。 */
export function reliabilityPoints(chart: ChartPayload): { x: number; y: number }[] {
  const predicted = chart.series.find((item) => item.name === RELIABILITY_PREDICTED)?.data ?? [];
  const actual = chart.series.find((item) => item.name === RELIABILITY_ACTUAL)?.data ?? [];
  const length = Math.min(predicted.length, actual.length);
  const points: { x: number; y: number }[] = [];
  for (let index = 0; index < length; index += 1) {
    const x = predicted[index];
    const y = actual[index];
    if (typeof x === 'number' && typeof y === 'number' && Number.isFinite(x) && Number.isFinite(y)) {
      points.push({ x, y });
    }
  }
  return points;
}

export function CalibrationCurve({ chart }: { chart: ChartPayload }) {
  const points = reliabilityPoints(chart);
  if (points.length === 0) {
    return (
      <p className="px-2 py-6 text-center text-[11.5px] text-[var(--text-tertiary)]">没有可用的校准点</p>
    );
  }
  const values = finiteValues([...points.map((point) => point.x), ...points.map((point) => point.y)]);
  const low = Math.min(0, ...values);
  const high = Math.max(1, ...values);
  const plotW = WIDTH - PAD.left - PAD.right;
  const plotH = HEIGHT - PAD.top - PAD.bottom;
  const px = (value: number) => PAD.left + ((value - low) / (high - low || 1)) * plotW;
  const py = (value: number) => PAD.top + plotH * (1 - (value - low) / (high - low || 1));

  return (
    <svg
      viewBox={`0 0 ${WIDTH} ${HEIGHT}`}
      className="h-auto w-full"
      role="img"
      aria-label={`${chart.title}：预测概率与实际频率的对照`}
    >
      {[0, 0.5, 1].map((tick) => (
        <g key={tick}>
          <line
            x1={PAD.left}
            x2={WIDTH - PAD.right}
            y1={py(tick)}
            y2={py(tick)}
            stroke="var(--chart-grid)"
            strokeWidth="1"
          />
          <text x={PAD.left - 5} y={py(tick) + 3} textAnchor="end" fontSize="9" fill="var(--text-tertiary)">
            {num(tick, 1)}
          </text>
        </g>
      ))}
      {/* 对角参考线：完美校准的位置。虚线而不是实线，避免被读成数据。 */}
      <line
        x1={px(low)}
        y1={py(low)}
        x2={px(high)}
        y2={py(high)}
        stroke="var(--text-tertiary)"
        strokeWidth="1"
        strokeDasharray="3 3"
      />
      {points.map((point, index) => (
        <circle key={index} cx={px(point.x)} cy={py(point.y)} r="3" fill="var(--accent)" />
      ))}
      <text x={WIDTH - PAD.right} y={HEIGHT - 8} textAnchor="end" fontSize="9" fill="var(--text-tertiary)">
        预测概率 →
      </text>
    </svg>
  );
}
