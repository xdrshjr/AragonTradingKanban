import { isMarketSignal } from './marketSignals';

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

/** 返回指标或市场信号在图例和绘图中共用的 CSS 变量名。 */
export function getSeriesToken(key: string) {
  return isMarketSignal(key) ? '--series-sky'
    : SERIES_TOKENS[key] ?? '--text-tertiary';
}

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
