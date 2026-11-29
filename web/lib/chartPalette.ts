import { isMarketSignal } from './marketSignals';
import { STUDIO_KEYS, isStudioKey } from './indicatorStudio';

const SERIES_TOKENS: Record<string, string> = {
  ma5: '--series-amber', ma10: '--series-blue', ma20: '--series-violet',
  ma60: '--series-cyan', ema12: '--series-orange', ema26: '--series-indigo',
  bollUpper: '--series-rose', bollMiddle: '--series-gold',
  bollLower: '--series-rose', volumeMa5: '--series-gold',
  volumeMa10: '--series-light-blue', macd: '--series-gold',
  macdSignal: '--series-violet', kdjK: '--series-gold',
  kdjD: '--series-light-blue', kdjJ: '--series-magenta',
  rsi14: '--series-orchid', atr14: '--series-sky',
};

/** 15 条统计线的配色；复用六项与 `marketSignals` 的副图保持一致。 */
const STUDIO_TOKENS: Record<string, string> = {
  panicIndex: '--series-rose', sentimentIndex: '--series-cyan',
  sentimentSpread: '--series-violet', volatilityPercentile: '--series-amber',
  tailRisk25: '--series-magenta', divergence20: '--series-indigo',
  rangePosition20: '--series-gold', adx14: '--series-orange',
  atrPercent20: '--series-sky',
  downside20: '--series-sky', psy12: '--series-sky',
  drawdown60: '--series-sky', cmf20: '--series-sky',
  relativeVolume20: '--series-sky', efficiency10: '--series-sky',
};

/** 三槽位的槽位色：首个主副图、第二/第三对比色（spec §4.5）。 */
export const SLOT_TOKENS = [
  '--series-cyan', '--series-violet', '--series-amber',
] as const;

/** 参考线统一用主题对比色，细虚线，不与数据线抢注意力。 */
export const REFERENCE_TOKEN = '--text-tertiary';

/** 返回指标、市场信号或统计线在图例和绘图中共用的 CSS 变量名。 */
export function getSeriesToken(key: string) {
  if (isMarketSignal(key)) return '--series-sky';
  if (isStudioKey(key)) return STUDIO_TOKENS[key] ?? '--series-sky';
  return SERIES_TOKENS[key] ?? '--text-tertiary';
}

/** 槽位顺序 → 槽位色；越界回落到首个槽位色。 */
export function getSlotToken(position: number): string {
  return SLOT_TOKENS[position] ?? SLOT_TOKENS[0];
}

/** 目录里的 15 条统计线（供样式与导出自检）。 */
export const PARALLEL_KEYS = STUDIO_KEYS;

/** Canvas 不解析 CSS 变量，挂载和主题切换时从同一个根节点取色。 */
export function readChartPalette() {
  const css = getComputedStyle(document.documentElement);
  const read = (key: string) => css.getPropertyValue(key).trim();
  const text = read('--text-tertiary');
  const grid = read('--chart-grid');
  const border = read('--border-strong');
  const up = read('--chart-up');
  const down = read('--chart-down');
  const crosshairLine = { color: text, labelBackgroundColor: text };
  return {
    text, up, down,
    seriesColor: (key: string) => read(getSeriesToken(key)),
    slotColor: (position: number) => read(getSlotToken(position)),
    referenceColor: read(REFERENCE_TOKEN),
    candles: { upColor: up, downColor: down,
      wickUpColor: up, wickDownColor: down },
    axes: {
      layout: { textColor: text },
      grid: { vertLines: { color: grid }, horzLines: { color: grid } },
      crosshair: { vertLine: crosshairLine, horzLine: crosshairLine },
      rightPriceScale: { borderColor: border },
      timeScale: { borderColor: border },
    },
  };
}
