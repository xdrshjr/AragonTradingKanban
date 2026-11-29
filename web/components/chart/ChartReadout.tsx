'use client';

import { useEffect, useMemo, useState } from 'react';

import type { ChartDataset, ChartSelection } from '@/lib/chartDataset';
import type { ChartPreferences } from '@/lib/chartPreferences';
import type { MarketSignalKey, StudioKey } from '@/lib/types';
import { activePanels, type ChartPanel } from '@/lib/chartPreferences';
import {
  formatStudio, isStudioKey, panelSeries, studioDefinition, studioMeaning,
  studioMissingReason, studioPercentile, studioTrend, trendLabel,
} from '@/lib/indicatorStudio';
import {
  formatMarketSignal, indicatorValue, isMarketSignal, MARKET_SIGNALS,
  signalMissingReason,
} from '@/lib/marketSignals';
import {
  formatAmount, formatPercent, formatPrice, formatSigned,
  formatVolume, pricePrecision, timeframeLabel, volumeUnitLabel,
} from '@/lib/chartFormat';

export interface ChartReadoutProps {
  dataset: ChartDataset;
  preferences: ChartPreferences;
  selection: ChartSelection;
  onLatest?: () => void;
}

type LegacyKey = keyof ChartDataset['indicators'];
export type ReadoutIndicatorKey = LegacyKey | MarketSignalKey | StudioKey;

/** 经典振荡槽位 → 读数区要展示的列（与旧 `OSCILLATOR_KEYS` 一一对应）。 */
const CLASSIC_SLOT_KEYS: Record<string, ReadoutIndicatorKey[]> = {
  macd: ['macd', 'macdSignal', 'macdHistogram'],
  rsi14: ['rsi14'],
  kdjK: ['kdjK', 'kdjD', 'kdjJ'],
};

const INDICATOR_DETAILS: Record<LegacyKey, [string, number]> = {
  ma5: ['MA5', 5], ma10: ['MA10', 10],
  ma20: ['MA20', 20], ma60: ['MA60', 60],
  ema12: ['EMA12', 12], ema26: ['EMA26', 26],
  bollUpper: ['BOLL UP', 20], bollMiddle: ['BOLL MID', 20],
  bollLower: ['BOLL LOW', 20],
  macd: ['DIF', 26], macdSignal: ['DEA', 34],
  macdHistogram: ['MACD 柱', 34], rsi14: ['RSI14', 15],
  kdjK: ['K', 9], kdjD: ['D', 9], kdjJ: ['J', 9],
  atr14: ['ATR14', 14], volumeMa5: ['MAVOL5', 5],
  volumeMa10: ['MAVOL10', 10],
};

const OSCILLATOR_KEYS: Record<Exclude<ChartPreferences['oscillator'], MarketSignalKey>,
  ReadoutIndicatorKey[]> = {
  macd: ['macd', 'macdSignal', 'macdHistogram'], rsi: ['rsi14'],
  kdj: ['kdjK', 'kdjD', 'kdjJ'], atr: ['atr14'], none: [],
};

const PRECISION_CACHE = new WeakMap<ChartDataset,
  Partial<Record<ReadoutIndicatorKey | 'price', number>>>();

function getPrecisionCache(dataset: ChartDataset) {
  let cached = PRECISION_CACHE.get(dataset);
  if (!cached) {
    cached = {};
    PRECISION_CACHE.set(dataset, cached);
  }
  return cached;
}

/** Returns only the indicator columns enabled by display preferences. */
export function getVisibleIndicatorKeys(preferences: ChartPreferences) {
  const keys: ReadoutIndicatorKey[] = [];
  for (const key of ['ma5', 'ma10', 'ma20', 'ma60'] as const) {
    if (preferences.main[key]) keys.push(key);
  }
  if (preferences.main.ema) keys.push('ema12', 'ema26');
  if (preferences.main.boll) {
    keys.push('bollUpper', 'bollMiddle', 'bollLower');
  }
  if (preferences.volume) keys.push('volumeMa5', 'volumeMa10');
  const slotKeys: ReadoutIndicatorKey[] = [];
  for (const panel of activePanels(preferences)) {
    slotKeys.push(...getSlotReadoutKeys(panel));
  }
  // 旧服务降级路径：一个副图位都没挂，但 `oscillator` 仍指向某个振荡项时照旧显示。
  // 判据必须是「槽位没产出任何列」而不是「keys 为空」——主图与成交量的列本来
  // 就在 keys 里，用 keys.length 判空等于永不进入，旧偏好会静默丢掉副图。
  if (slotKeys.length === 0) {
    const oscillator = preferences.oscillator;
    slotKeys.push(...(isMarketSignal(oscillator)
      ? [oscillator] : OSCILLATOR_KEYS[oscillator]));
  }
  return keys.concat(slotKeys);
}

/** 一个槽位要展示的读数列：统计线一条，经典振荡展开成它自己那组列。 */
export function getSlotReadoutKeys(
  panel: ChartPanel | null | undefined,
): ReadoutIndicatorKey[] {
  if (!panel) return [];
  if (isStudioKey(panel)) return [panel];
  return CLASSIC_SLOT_KEYS[panel] ?? [];
}

/** Provides consistent labels for the readout, table and export legends. */
export function getIndicatorLabel(key: ReadoutIndicatorKey): string {
  if (isMarketSignal(key)) return MARKET_SIGNALS[key].label;
  if (isStudioKey(key)) return studioDefinition(null, key)?.short ?? key;
  return INDICATOR_DETAILS[key][0];
}

/** Matches DOM price precision to all price series in the current package. */
export function getDatasetPricePrecision(dataset: ChartDataset): number {
  const cached = getPrecisionCache(dataset);
  if (cached.price !== undefined) return cached.price;
  const prices = dataset.bars.flatMap((bar) => [bar.o, bar.h, bar.l, bar.c]);
  for (const key of [
    'ma5', 'ma10', 'ma20', 'ma60', 'ema12', 'ema26',
    'bollUpper', 'bollMiddle', 'bollLower',
  ] as const) prices.push(...dataset.indicators[key].filter(
    (value): value is number => value !== null,
  ));
  cached.price = pricePrecision(prices);
  return cached.price;
}

function getIndicatorPrecision(
  dataset: ChartDataset, key: LegacyKey,
) {
  if (key === 'rsi14' || key.startsWith('kdj')) return 2;
  if (key.startsWith('ma') && !key.startsWith('macd')
    || key.startsWith('ema') || key.startsWith('boll')) {
    return getDatasetPricePrecision(dataset);
  }
  const cached = getPrecisionCache(dataset);
  if (cached[key] !== undefined) return cached[key];
  const keys = key.startsWith('macd')
    ? ['macd', 'macdSignal', 'macdHistogram'] as const : [key];
  const precision = pricePrecision(keys.flatMap(
    (seriesKey) => dataset.indicators[seriesKey],
  ));
  for (const seriesKey of keys) cached[seriesKey] = precision;
  return precision;
}

/** Uses the same precision and units for indicator legends and table cells. */
export function formatIndicatorValue(
  dataset: ChartDataset, key: ReadoutIndicatorKey, index: number,
): string {
  if (isStudioKey(key)) {
    const definition = studioDefinition(dataset.chart, key);
    const series = panelSeries(dataset.chart, dataset.studio, key);
    const value = series[index] ?? null;
    if (definition === undefined) return '— 当前行情服务未提供多视角指标';
    if (value === null) {
      return `— ${studioMissingReason(
        dataset.chart, key, index, dataset.chart.warmupBarsCount)}`;
    }
    return formatStudio(definition, value) ?? '—';
  }
  const value = indicatorValue(dataset, key, index);
  if (isMarketSignal(key)) return value === null
    ? `— ${signalMissingReason(dataset, key, index)}` : formatMarketSignal(key, value);
  if (key.startsWith('volume')) {
    return formatVolume(value, dataset.chart.volumeUnit);
  }
  return formatPrice(value, getIndicatorPrecision(dataset, key));
}

function getChangeTone(value: number | null) {
  if (value === null || value === 0) return 'var(--text-secondary)';
  return value > 0 ? 'var(--chart-up)' : 'var(--chart-down)';
}

function Metric({
  label, value, title, tone,
}: { label: string; value: string; title?: string; tone?: string }) {
  return (
    <div className="chart-readout-metric" title={title}>
      <dt>{label}</dt>
      <dd className="num" style={{ color: tone,
        whiteSpace: value.startsWith('—') ? undefined : 'nowrap' }}>{value}</dd>
    </div>
  );
}

function ReadoutHeader({
  dataset, selection, onLatest, index,
}: ChartReadoutProps & { index: number }) {
  const stat = dataset.stats[index]!;
  const labels = {
    latest: '最新周期', pointer: '历史检视',
    keyboard: '键盘检视', touch: '固定检视',
  };
  return (
    <div className="chart-readout-heading">
      <strong>{labels[selection.origin]}</strong>
      <span className="num">
        {stat.periodStart === stat.periodEnd ? stat.periodEnd
          : `${stat.periodStart} ~ ${stat.periodEnd}`}
      </span>
      {selection.origin !== 'latest' && onLatest ? (
        <button className="chart-tool-button" onClick={onLatest}>
          返回最新
        </button>
      ) : null}
      {dataset.meta.timeframe !== '1d'
        && index === dataset.bars.length - 1 ? (
          <small>末周期可能未结束</small>
        ) : null}
    </div>
  );
}

function PriceMetrics({
  dataset, index, precision,
}: { dataset: ChartDataset; index: number; precision: number }) {
  const bar = dataset.bars[index]!;
  const stat = dataset.stats[index]!;
  const label = timeframeLabel(dataset.meta.timeframe as '1d' | '1w' | '1m');
  const tone = getChangeTone(stat.changePct);
  return (
    <dl className="chart-readout-grid">
      <Metric label="开" value={formatPrice(bar.o, precision)} />
      <Metric label="高" value={formatPrice(bar.h, precision)} />
      <Metric label="低" value={formatPrice(bar.l, precision)} />
      <Metric label="收" value={formatPrice(bar.c, precision)} />
      <Metric label="前收" value={formatPrice(stat.previousClose, precision)} />
      <Metric label={`${label}涨跌`} value={formatSigned(stat.change, precision)}
        title="相邻同复权 K 线收盘比较；可能不同于交易所公布的除权参考涨跌幅"
        tone={tone} />
      <Metric label="涨跌幅" value={formatPercent(stat.changePct)} tone={tone} />
      <Metric label="振幅" value={formatPercent(stat.amplitudePct)} />
      <Metric label="成交量"
        value={formatVolume(bar.v, dataset.chart.volumeUnit)}
        title={`${bar.v} ${volumeUnitLabel(dataset.chart.volumeUnit)}`} />
      <Metric label="成交额"
        value={formatAmount(bar.amount, dataset.chart.amountCurrency)}
        title={bar.amount == null ? '数据源未提供成交额'
          : `${bar.amount} ${dataset.chart.amountCurrency}`} />
    </dl>
  );
}

function StudioPercentile({
  dataset, panel, index,
}: { dataset: ChartDataset; panel: ChartPanel; index: number }) {
  if (panel === null || !isStudioKey(panel)) return null;
  const series = dataset.studio?.series?.[panel] ?? [];
  const value = series[index] ?? null;
  // 分位窗口必须**截至该根**：后端 `percentile_of` 取的是 `series[i-119 .. i]`，
  // 而 `studioPercentile` 默认取全序列末 120 根。光标停在历史某根时两者会算出
  // 不同数字，屏幕上就出现「分位数与箭头方向各说各话」（spec §3.3 / §15.1）。
  const percentile = studioPercentile(series.slice(0, index + 1), value);
  if (percentile === null) return null;
  const position = Math.min(100, Math.max(0, percentile));
  // 方向与报告「状态」列同源，窗口口径与上面完全一致。
  const previous = index > 0 ? series[index - 1] ?? null : null;
  const trend = studioTrend(
    value, previous,
    percentile, studioPercentile(series.slice(0, index), previous),
  );
  return (
    <div className="chart-readout-percentile"
      role="img"
      aria-label={`${getIndicatorLabel(panel)} 分位 ${Math.round(percentile)}`}>
      <span className="chart-readout-percentile-track">
        <span className="chart-readout-percentile-fill"
          style={{ width: `${position}%` }} />
        <span className="chart-readout-percentile-mark"
          style={{ left: `${position}%` }} />
      </span>
      {trend !== null ? (
        <small className="chart-pane-trend" data-trend={trend}
          aria-label={trendLabel(trend)}>
          {trend === 'rising' ? '↑' : trend === 'falling' ? '↓' : '→'}
        </small>
      ) : null}
      <small className="num">{Math.round(percentile)} 分位</small>
    </div>
  );
}

function IndicatorReadout({
  dataset, preferences, index,
}: Omit<ChartReadoutProps, 'selection'> & { index: number }) {
  const stat = dataset.stats[index]!;
  const available = dataset.chart.warmupBarsCount + index + 1
    - (dataset.stats[0]?.leadingPartial ? 1 : 0);
  const panels = activePanels(preferences);
  return (
    <>
      <dl className="chart-readout-indicators">
        {getVisibleIndicatorKeys(preferences).map((key) => {
          if (isMarketSignal(key)) return <Metric key={key} label={getIndicatorLabel(key)}
            value={formatIndicatorValue(dataset, key, index)} title={MARKET_SIGNALS[key].description} />;
          if (isStudioKey(key)) return <Metric key={key}
            label={getIndicatorLabel(key)}
            value={formatIndicatorValue(dataset, key, index)}
            title={studioMeaning(key)} />;
          const value = indicatorValue(dataset, key, index);
          const [label, needed] = INDICATOR_DETAILS[key];
          const missing = stat.leadingPartial ? '计算边界周期不完整'
            : `历史不足（需要 ${needed} 根，已有 ${available} 根）`;
          return (
          <Metric key={key} label={label}
            value={value == null ? `— ${missing}`
              : formatIndicatorValue(dataset, key, index)}
            title={key === 'atr14' ? dataset.chart.amountCurrency : undefined}
          />
        );
      })}
      </dl>
      {panels.map((panel, position) => (
        <StudioPercentile key={position} dataset={dataset}
          panel={panel} index={index} />
      ))}
    </>
  );
}

/** Shows one indexed bar while keeping mouse movements out of live regions. */
export function ChartReadout(props: ChartReadoutProps) {
  const { dataset, selection } = props;
  const index = selection.index ?? dataset.bars.length - 1;
  const [announcement, setAnnouncement] = useState('');
  const precision = useMemo(() => getDatasetPricePrecision(dataset), [dataset]);
  useEffect(() => {
    const bar = dataset.bars[index];
    const stat = dataset.stats[index];
    if (selection.origin !== 'keyboard' || !bar || !stat) return;
    const timer = window.setTimeout(() => setAnnouncement(
      `${stat.periodEnd}，收盘 `
      + `${formatPrice(bar.c, precision)}，`
      + `涨跌幅 ${formatPercent(stat.changePct)}`,
    ), 150);
    return () => window.clearTimeout(timer);
  }, [dataset, index, precision, selection.origin]);
  if (!dataset.bars[index]) return null;
  const stat = dataset.stats[index]!;
  return (
    <section className="chart-readout" aria-label="行情读数">
      <ReadoutHeader {...props} index={index} />
      <PriceMetrics dataset={dataset} index={index} precision={precision} />
      {stat.previousClose == null || stat.previousClose <= 0 ? (
          <p className="chart-readout-hint">缺少有效前收基准</p>
        ) : null}
      {stat.leadingPartial ? (
        <p className="chart-readout-hint">计算边界周期不完整</p>
      ) : null}
      <IndicatorReadout {...props} index={index} />
      <p className="sr-only" aria-live="polite" aria-atomic="true">
        {announcement}
      </p>
    </section>
  );
}
