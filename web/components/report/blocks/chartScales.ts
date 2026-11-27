/**
 * 报告图表的纯刻度函数（从 `ChartBlock` 拆出，保持组件在体积门禁内）。
 *
 * 两条规矩：
 * 1. 柱状图数据跨零时必须以 0 为基线，并按符号着色——否则情绪指数 -0.3 会画成一根
 *    "从底部长出来的正柱"，读者会得出相反的结论；
 * 2. `null` 表示"这一天没有数据"，**不画柱、不连线、不插值**。
 */

export interface Domain {
  low: number;
  high: number;
}

export function finiteValues(data: readonly (number | null)[]): number[] {
  return data.filter((value): value is number => typeof value === 'number' && Number.isFinite(value));
}

/** 数据里既有正数又有负数（0 不算跨零）。 */
export function crossesZero(values: readonly number[]): boolean {
  return values.some((value) => value < 0) && values.some((value) => value > 0);
}

/** 柱状图跨零 ⇒ 域必须包含 0；其余沿用折线的"两侧留 8%"。 */
export function chartDomain(values: readonly number[], kind: string): Domain {
  const min = Math.min(...values);
  const max = Math.max(...values);
  if (kind === 'bar' && crossesZero(values)) {
    const pad = (max - min || 1) * 0.08;
    return { low: Math.min(min, 0) - pad, high: Math.max(max, 0) + pad };
  }
  const span = max - min || 1;
  return { low: min - span * 0.08, high: max + span * 0.08 };
}

export interface PathSegment {
  path: string;
  first: number;
  last: number;
  single: boolean;
}

/** 把含 `null` 的序列切成连续段，每段一条 `M…L…` 路径；`single` 表示只有一个点（由调用方画点）。 */
export function pathSegments(
  data: readonly (number | null)[],
  x: (index: number) => number,
  y: (value: number) => number,
): PathSegment[] {
  const out: PathSegment[] = [];
  let current: string[] = [];
  let first = -1;
  let last = -1;
  const flush = () => {
    if (current.length > 0) {
      out.push({ path: `M${current.join(' L')}`, first, last, single: current.length === 1 });
    }
    current = [];
    first = -1;
  };
  data.forEach((value, index) => {
    if (value === null || value === undefined || !Number.isFinite(value)) {
      flush();
      return;
    }
    if (first < 0) first = index;
    last = index;
    current.push(`${x(index).toFixed(1)},${y(value).toFixed(1)}`);
  });
  flush();
  return out;
}

/** 事后挑选的参照线（样本内最优）：用虚线，避免读者误以为它是可交易的结果。 */
export function isHindsight(name: string): boolean {
  return name.includes('事后挑选');
}

/** 系列配色：按名称取色（买入持有=中性灰、等权组合=强调色），其余走调色板。 */
export function seriesColor(name: string, index: number, palette: readonly string[]): string {
  if (name === '买入持有') return 'var(--text-tertiary)';
  if (name === '等权组合') return 'var(--accent)';
  if (isHindsight(name)) return 'var(--info)';
  return palette[index % palette.length] ?? 'var(--accent)';
}

/** 线尾标签用的短名：取到第一个括号 / 逗号之前，最多 6 个字。 */
export function shortSeriesName(name: string): string {
  const head = name.split(/[（(，,]/)[0] ?? name;
  return head.length > 6 ? `${head.slice(0, 6)}…` : head;
}

/** 把一组 y 坐标推开到至少 `gap`（保持原顺序），返回与输入同序的新坐标。 */
export function spreadLabels(positions: readonly number[], gap: number): number[] {
  const order = positions.map((value, index) => ({ value, index })).sort((a, b) => a.value - b.value);
  const placed: number[] = [];
  for (const item of order) {
    const previous = placed[placed.length - 1];
    placed.push(previous === undefined ? item.value : Math.max(item.value, previous + gap));
  }
  const out = new Array<number>(positions.length);
  order.forEach((item, rank) => {
    out[item.index] = placed[rank] as number;
  });
  return out;
}
