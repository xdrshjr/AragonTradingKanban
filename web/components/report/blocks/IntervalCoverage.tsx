'use client';

import { num } from '@/lib/format';
import type { ChartPayload } from '@/lib/types';

/**
 * 区间覆盖率对照（`chart.kind = "coverage"`，spec §4.4 / §5.3）。
 *
 * 每层两根条：名义覆盖率（区间设计值）与实际覆盖率（复盘样本的兑现比例）。
 * **两根条必须并排**，不能画成一个「完成度进度条」——后者会把「实际 62%、名义 80%」
 * 画成「完成了 77%」，而它其实是「区间偏窄」，语义完全不同。
 *
 * 数据协议来自 `outlook_blocks._coverage_chart`：两条系列 `名义` / `实际`，
 * 横轴标签是层（`95%` / `80%` / `50%`）。
 */

export const COVERAGE_NOMINAL = '名义';
export const COVERAGE_ACTUAL = '实际';

const WIDTH = 320;
const HEIGHT = 60;
const PAD = { left: 8, right: 8 };

interface Row {
  label: string;
  nominal: number | null;
  actual: number | null;
}

/** 逐层取 `(名义, 实际)`；缺任一侧的层仍然展示，只是那条不画（不插值）。 */
export function coverageRows(chart: ChartPayload): Row[] {
  const labels = chart.xAxis.labels ?? [];
  const nominal = chart.series.find((item) => item.name === COVERAGE_NOMINAL)?.data ?? [];
  const actual = chart.series.find((item) => item.name === COVERAGE_ACTUAL)?.data ?? [];
  const length = Math.max(labels.length, nominal.length, actual.length);
  const rows: Row[] = [];
  for (let index = 0; index < length; index += 1) {
    const read = (series: (number | null)[]) => {
      const value = series[index];
      return typeof value === 'number' && Number.isFinite(value) ? value : null;
    };
    rows.push({ label: labels[index] ?? `#${index + 1}`, nominal: read(nominal), actual: read(actual) });
  }
  return rows;
}

export function IntervalCoverage({ chart }: { chart: ChartPayload }) {
  const rows = coverageRows(chart);
  if (rows.length === 0) {
    return (
      <p className="px-2 py-6 text-center text-[11.5px] text-[var(--text-tertiary)]">没有可用的覆盖率数据</p>
    );
  }
  return (
    <div className="flex flex-col gap-3 px-1 py-2">
      {rows.map((row) => (
        <div key={row.label} className="flex flex-col gap-1">
          <div className="flex items-baseline justify-between text-[10.5px] text-[var(--text-tertiary)]">
            <span>名义 {row.label} 区间</span>
            <span>
              实际 {row.actual === null ? '—' : `${num(row.actual, 1)}%`}
              {' / '}
              名义 {row.nominal === null ? '—' : `${num(row.nominal, 1)}%`}
            </span>
          </div>
          <svg viewBox={`0 0 ${WIDTH} ${HEIGHT}`} className="h-[26px] w-full" role="img"
            aria-label={`${row.label} 区间：名义 ${row.nominal ?? '未知'}，实际 ${row.actual ?? '未知'}`}>
            {row.nominal !== null ? (
              <rect x={PAD.left} y={4} width={(WIDTH - PAD.left - PAD.right) * Math.min(1, row.nominal / 100)}
                height="8" rx="2" fill="var(--chart-grid)" />
            ) : null}
            {row.actual !== null ? (
              <rect x={PAD.left} y={16} width={(WIDTH - PAD.left - PAD.right) * Math.min(1, row.actual / 100)}
                height="8" rx="2" fill="var(--accent)" />
            ) : null}
          </svg>
        </div>
      ))}
    </div>
  );
}
