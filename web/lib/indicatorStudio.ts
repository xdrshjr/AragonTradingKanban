import type {
  ChartDetails, IndicatorStudio, StudioDefinition, StudioKey,
} from './types';
import type { PanelKey } from './chartDataset';
import { formatMarketSignal, isMarketSignal } from './marketSignals';

/**
 * 多视角指标的展示目录、轴域、参考线与格式化。
 *
 * 目录的**唯一真源**是后端 `indicator_studio.STUDIO`：这里的固定表只用于
 * 旧服务（响应里没有 `definitions`）与首屏骨架，一旦响应带 definitions 就以
 * 响应为准，避免两份定义各自漂移（spec §6.2）。
 */

const STATIC_DEFINITIONS: StudioDefinition[] = [
  { key: 'panicIndex', label: '恐慌指数（标的量价代理）', short: '恐慌指数', unit: 'index', group: '风险与情绪', min: 0, max: 100, reference: 50, origin: 'indicator-studio/v1', needed: 190 },
  { key: 'sentimentIndex', label: '情绪指数（标的量价代理）', short: '情绪指数', unit: 'index', group: '风险与情绪', min: 0, max: 100, reference: 50, origin: 'indicator-studio/v1', needed: 190 },
  { key: 'sentimentSpread', label: '情绪恐慌差', short: '情绪恐慌差', unit: 'index', group: '风险与情绪', min: -100, max: 100, reference: 0, origin: 'indicator-studio/v1', needed: 190 },
  { key: 'volatilityPercentile', label: '波动率分位', short: '波动率分位', unit: 'index', group: '风险与情绪', min: 0, max: 100, reference: 80, origin: 'indicator-studio/v1', needed: 190 },
  { key: 'tailRisk25', label: '尾部风险（25 根）', short: '尾部风险', unit: 'index', group: '风险与情绪', min: 0, max: 100, reference: 80, origin: 'indicator-studio/v1', needed: 190 },
  { key: 'divergence20', label: '量价背离（20 根）', short: '量价背离', unit: 'index', group: '量价与趋势', min: -100, max: 100, reference: 0, origin: 'indicator-studio/v1', needed: 190 },
  { key: 'rangePosition20', label: '区间位置（20 根）', short: '区间位置', unit: 'index', group: '量价与趋势', min: 0, max: 100, origin: 'indicator-studio/v1', needed: 20 },
  { key: 'adx14', label: '趋势强度（ADX14）', short: '趋势强度', unit: 'index', group: '量价与趋势', min: 0, max: 100, reference: 25, origin: 'indicator-studio/v1', needed: 28 },
  { key: 'atrPercent20', label: '波动率（20 根）', short: '波动率', unit: 'percent', group: '风险与情绪', min: 0, max: null, origin: 'indicator-studio/v1', needed: 21 },
  { key: 'downside20', label: '下行压力（恐慌代理）', short: '下行压力', unit: 'percent', group: '风险与情绪', min: 0, max: null, origin: 'market-signals/v1', needed: 21 },
  { key: 'psy12', label: '上涨占比（情绪代理）', short: '上涨占比', unit: 'percent', group: '风险与情绪', min: 0, max: 100, reference: 50, origin: 'market-signals/v1', needed: 13 },
  { key: 'drawdown60', label: '距近期高点', short: '距近期高点', unit: 'percent', group: '量价与趋势', min: -100, max: 0, origin: 'market-signals/v1', needed: 60 },
  { key: 'cmf20', label: '量价压力（CMF）', short: '量价压力', unit: 'ratio', group: '量价与趋势', min: -1, max: 1, reference: 0, origin: 'market-signals/v1', needed: 20 },
  { key: 'relativeVolume20', label: '相对成交量', short: '相对成交量', unit: 'multiple', group: '量价与趋势', min: 0, max: null, reference: 1, origin: 'market-signals/v1', needed: 21 },
  { key: 'efficiency10', label: '趋势效率', short: '趋势效率', unit: 'ratio', group: '量价与趋势', min: 0, max: 1, origin: 'market-signals/v1', needed: 11 },
];

export const STUDIO_KEYS = STATIC_DEFINITIONS.map(item => item.key);

/** 槽位键是否为 15 条统计线之一（否则是经典振荡三件）。 */
export function isStudioKey(key: string): key is StudioKey {
  return (STUDIO_KEYS as readonly string[]).includes(key);
}

/**
 * 复用六项（`origin === 'market-signals/v1'`）在旧服务上也有数据：
 * 它们同时由 `chart.marketSignals` 提供。新目录只是给它们一个统一入口。
 */
export function isReusedKey(
  chart: ChartDetails | null | undefined, key: string,
): boolean {
  return studioDefinition(chart, key as StudioKey)?.origin === 'market-signals/v1';
}

/**
 * 取一条统计线的序列，按「先新扩展、后量价代理」的顺序回退。
 *
 * 复用六项必须能在只有 `marketSignals` 的旧服务上照常显示；否则同一个
 * 「相对成交量」在新旧服务上会出现「有读数 / 一片空白」两种行为。
 */
export function panelSeries(
  chart: ChartDetails | null | undefined,
  studio: IndicatorStudio | null | undefined,
  key: StudioKey,
): (number | null)[] {
  const direct = studio?.series?.[key];
  if (direct && direct.length) return direct;
  if (isReusedKey(chart, key) && isMarketSignal(key)) {
    return chart?.marketSignals?.series?.[key] ?? [];
  }
  return [];
}

/** 目录顺序即展示顺序；响应带 definitions 时以响应为准。 */
export function studioDefinitions(
  chart: ChartDetails | null | undefined,
): StudioDefinition[] {
  const provided = chart?.indicatorStudio?.definitions;
  return provided && provided.length === STUDIO_KEYS.length
    ? provided
    : STATIC_DEFINITIONS;
}

export function studioDefinition(
  chart: ChartDetails | null | undefined, key: PanelKey,
): StudioDefinition | undefined {
  return studioDefinitions(chart).find(item => item.key === key);
}

/**
 * 固定轴域（spec §4.5）：线的高低必须能横向比较，所以不给每条线各自缩放到满屏。
 * `min`/`max` 为 `null` 的一端按数据自适应。
 */
export function studioAxisRange(
  definition: StudioDefinition, min: number, max: number,
): { minValue: number; maxValue: number } {
  const minValue = definition.min ?? (min < 0 ? min : 0);
  const maxValue = definition.max ?? (max > 0 ? max : 1);
  return { minValue, maxValue };
}

export function studioReferences(definition: StudioDefinition): number[] {
  if (definition.key === 'adx14') return [25, 50];
  return definition.reference == null ? [] : [definition.reference];
}

/** 分组顺序固定，避免设置面板在不同标的下跳来跳去。 */
export const STUDIO_GROUPS = ['风险与情绪', '量价与趋势'] as const;

/** 三槽位高度比 3:2:2；空槽位不占高度（spec §4.5）。 */
export function panelHeight(position: number): number {
  return position === 0 ? 3 : 2;
}

const STUDIO_FORMATTERS = [1].map(digits => new Intl.NumberFormat('en-US', {
  useGrouping: false, minimumFractionDigits: digits, maximumFractionDigits: digits,
}));

export function studioSuffix(unit: StudioDefinition['unit']): string {
  if (unit === 'percent') return '%';
  if (unit === 'multiple') return '倍';
  return '';
}

/**
 * 显示文本分层（spec §3.4 / P1-5）：复用六项原样走 `formatMarketSignal`，
 * 只有新增九项用 1 位小数——同一指标在 `marketSignals` 与 `indicatorStudio`
 * 两处必须逐字相同。
 */
export function formatStudio(
  definition: StudioDefinition, value: number | null,
): string | null {
  if (value === null || !Number.isFinite(value)) return null;
  if (definition.origin === 'market-signals/v1' && isMarketSignal(definition.key)) {
    return formatMarketSignal(definition.key, value);
  }
  const formatter = STUDIO_FORMATTERS[0]!;
  const magnitude = formatter.format(Math.abs(value));
  const sign = value < 0 && /[1-9]/.test(magnitude) ? '-' : '';
  return sign + magnitude + studioSuffix(definition.unit);
}

/** 0–100 分位条的刻度：当期刻线与入档区间。 */
export function percentileBar(value: number | null): {
  position: number | null; label: string;
} {
  if (value === null || !Number.isFinite(value)) {
    return { position: null, label: '无分位' };
  }
  return {
    position: Math.min(100, Math.max(0, value)),
    label: `${Math.round(value)} 分位`,
  };
}

/** 一句话含义：设置面板每行右侧的解释（不重复 label）。 */
const MEANINGS: Record<StudioKey, string> = {
  panicIndex: '跌幅、回撤与波动同时偏极端的水位',
  sentimentIndex: '上涨频率、收盘强度、效率与量能的水位',
  sentimentSpread: '风险偏好占优还是避险占优',
  volatilityPercentile: '当前波动在近期算什么水位',
  tailRisk25: '最差几根相对平均波动有多极端',
  divergence20: '价格强而资金弱，或反之',
  rangePosition20: '收盘落在近期高低区间的哪一档',
  adx14: '这波是趋势还是震荡',
  atrPercent20: '平均真实波幅占价格的比例',
  downside20: '单周期跌幅的均方根',
  psy12: '严格上涨的周期占比',
  drawdown60: '相对近期最高收盘的回撤',
  cmf20: '按成交量加权的收盘位置',
  relativeVolume20: '成交量为近期均量的倍数',
  efficiency10: '净位移占累计变动的比例',
};

export function studioMeaning(key: StudioKey): string {
  return MEANINGS[key] ?? '';
}

export function studioMissingReason(
  chart: ChartDetails | null | undefined,
  key: StudioKey,
  index: number,
  warmupBarsCount: number,
): string {
  if (chart?.stats?.[index]?.leadingPartial) return '首周期不完整';
  const definition = studioDefinition(chart, key);
  if (!definition) return '该周期无法计算';
  const leading = Number(Boolean(chart?.stats?.[0]?.leadingPartial));
  const count = warmupBarsCount + index + 1 - leading;
  return count < definition.needed
    ? `需要 ${definition.needed} 根，当前 ${count} 根`
    : '该周期无法计算';
}

/** 当前读数 + 分位，供设置面板的迷你条使用。 */
export function studioLatest(
  studio: IndicatorStudio | null | undefined,
  chart: ChartDetails | null | undefined,
  key: StudioKey,
): { value: number | null; text: string | null; percentile: number | null } {
  const definition = studioDefinition(chart, key);
  const series = studio?.series?.[key];
  const value = series && series.length ? series[series.length - 1] ?? null : null;
  return {
    value,
    text: definition ? formatStudio(definition, value) : null,
    percentile: studioPercentile(series ?? [], value),
  };
}

/**
 * 前端分位：与后端 `percentile_of` 同口径（窗恒 120 根、分母为有限值个数、
 * 少于 96 根返回 `null`），只用于设置面板的迷你条与读数区，不参与报告。
 */
export function studioPercentile(
  series: (number | null)[], value: number | null, window = 120,
): number | null {
  if (value === null || !Number.isFinite(value) || series.length < window) {
    return null;
  }
  const slice = series.slice(series.length - window);
  const finite = slice.filter((item): item is number =>
    item !== null && Number.isFinite(item));
  if (finite.length < Math.ceil(0.8 * window)) return null;
  return 100 * finite.filter(item => item <= value).length / finite.length;
}

/** 槽位标题：短名 + 单位，PNG 导出与副图标题共用（spec §5.3）。 */
export function panelLabel(
  chart: ChartDetails | null | undefined, key: PanelKey,
): string {
  const definition = studioDefinition(chart, key);
  if (definition) {
    return `${definition.short}（${studioSuffix(definition.unit) || '无量纲'}）`;
  }
  return key === 'macd' ? 'MACD' : key === 'rsi14' ? 'RSI14' : 'KDJ·K';
}

/**
 * `trend` 的 `flat` 阈值：分位的最小步长。
 *
 * 分位量纲是 0–100（`100 × count / len(fin)`），窗恒 120 根，故单步是
 * `100 / 120 ≈ 0.833`。写成表达式而非小数：取 `1 / 120 ≈ 0.0083` 会让
 * `flat` 永不成立，每次都翻转成升/降（spec §15.1 P0-1 / R16）。
 */
export const TREND_EPSILON = 100 / 120;

export type StudioTrend = 'rising' | 'falling' | 'flat' | null;

/**
 * 变化方向。优先按**分位**差判定（同一量纲、跨指标可比）；
 * 无分位时退回原始值相对变化，与后端 `_trend` 逐字同源（spec §15.1）。
 */
export function studioTrend(
  current: number | null, previous: number | null,
  percentile: number | null, previousPercentile: number | null,
): StudioTrend {
  if (current === null || !Number.isFinite(current)
    || previous === null || !Number.isFinite(previous)) return null;
  const delta = percentile !== null && Number.isFinite(percentile)
    && previousPercentile !== null && Number.isFinite(previousPercentile)
    ? percentile - previousPercentile : current - previous;
  if (!Number.isFinite(delta)) return null;
  if (Math.abs(delta) <= TREND_EPSILON) return 'flat';
  return delta > 0 ? 'rising' : 'falling';
}

/** 方向的中文措辞；图表箭头与报告表格共用同一份映射。 */
export const TREND_LABELS: Record<'rising' | 'falling' | 'flat',
  string> = { rising: '上升', falling: '下降', flat: '持平' };

export function trendLabel(trend: StudioTrend): string {
  return trend === null ? '—' : TREND_LABELS[trend];
}
