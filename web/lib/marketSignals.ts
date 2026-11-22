import type { ChartDataset, IndicatorKey } from './chartDataset';
import type { MarketSignalKey } from './types';

interface SignalDetails {
  label: string;
  description: string;
  needed: number;
  unit: '%' | '倍' | '';
  group: '风险与情绪' | '量价与趋势';
  limits: [number, number];
  reference?: number;
}

export const MARKET_SIGNALS: Record<MarketSignalKey, SignalDetails> = {
  downside20: {
    label: '下行压力（恐慌代理）', description: '最近 20 次涨跌中，单周期跌幅的均方根。',
    needed: 21, unit: '%', group: '风险与情绪', limits: [0, Infinity],
  },
  psy12: {
    label: '上涨占比（情绪代理）', description: '最近 12 次收盘变化中，严格上涨的比例。',
    needed: 13, unit: '%', group: '风险与情绪', limits: [0, 100],
    reference: 50,
  },
  drawdown60: {
    label: '距近期高点', description: '当前收盘相对最近 60 根最高收盘的涨跌幅。',
    needed: 60, unit: '%', group: '风险与情绪', limits: [-100, 0],
  },
  cmf20: {
    label: '量价压力（CMF）', description: '最近 20 根内，按成交量加权的收盘位置。',
    needed: 20, unit: '', group: '量价与趋势', limits: [-1, 1],
    reference: 0,
  },
  relativeVolume20: {
    label: '相对成交量', description: '当期成交量相对前 20 根平均成交量的倍数。',
    needed: 21, unit: '倍', group: '量价与趋势', limits: [0, Infinity],
    reference: 1,
  },
  efficiency10: {
    label: '趋势效率', description: '最近 10 次收盘变动中，净位移占累计变动的比例。',
    needed: 11, unit: '', group: '量价与趋势', limits: [0, 1],
  },
};

export const MARKET_SIGNAL_KEYS = Object.keys(MARKET_SIGNALS) as MarketSignalKey[];

export function isMarketSignal(key: string): key is MarketSignalKey {
  return Object.hasOwn(MARKET_SIGNALS, key);
}

export function indicatorValue(
  dataset: ChartDataset, key: MarketSignalKey | IndicatorKey, index: number,
): number | null {
  return (isMarketSignal(key) ? dataset.chart.marketSignals?.series[key]
    : dataset.indicators[key])?.[index] ?? null;
}

const formatters = [2, 3].map(digits => new Intl.NumberFormat('en-US', {
  useGrouping: false, minimumFractionDigits: digits, maximumFractionDigits: digits,
}));

/** Intl 对十进制中点向外舍入。先取绝对值可确保舍入后没有负零。 */
export function formatMarketSignal(key: MarketSignalKey, value: number): string;
export function formatMarketSignal(key: MarketSignalKey, value: number | null): string | null;
export function formatMarketSignal(key: MarketSignalKey, value: number | null) {
  if (value === null) return null;
  const { unit } = MARKET_SIGNALS[key];
  const magnitude = formatters[unit ? 0 : 1]!.format(Math.abs(value));
  const sign = value < 0 && /[1-9]/.test(magnitude) ? '-' : '';
  return sign + magnitude + unit;
}

export function marketSignalRange(key: MarketSignalKey, min: number, max: number) {
  if (key === 'drawdown60') return { minValue: min < 0 ? min : -1, maxValue: 0 };
  if (key === 'downside20') return { minValue: 0, maxValue: max > 0 ? max : 1 };
  if (key === 'relativeVolume20') return { minValue: 0, maxValue: Math.max(1, max) };
  const [minValue, maxValue] = MARKET_SIGNALS[key].limits;
  return { minValue, maxValue };
}

export function signalMissingReason(
  dataset: ChartDataset, key: MarketSignalKey, index: number,
): string {
  if (dataset.stats[index]?.leadingPartial) return '首周期不完整';
  const count = dataset.chart.warmupBarsCount + index + 1
    - Number(Boolean(dataset.stats[0]?.leadingPartial));
  const { needed } = MARKET_SIGNALS[key];
  return count < needed ? `需要 ${needed} 根，当前 ${count} 根` : '该周期无法计算';
}
