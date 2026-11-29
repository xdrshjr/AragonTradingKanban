import { INDICATOR_KEYS, type ChartDataset } from './chartDataset';
import { MARKET_SIGNAL_KEYS } from './marketSignals';
import {
  STUDIO_KEYS, studioDefinitions, studioPercentile, studioSuffix, studioTrend,
  TREND_LABELS,
} from './indicatorStudio';
import { chartCopy } from './copy.chart';
import { triggerDownload } from './download';
import type { BarsMeta } from './types';

const STAT_COLUMNS = [
  'ts', 'periodStart', 'periodEnd', 'leadingPartial',
  'o', 'h', 'l', 'c', 'v', 'amount',
  'previousClose', 'change', 'changePct', 'amplitudePct',
] as const;

const METADATA_COLUMNS = [
  'symbol', 'currency', 'source', 'requestedAdjust', 'effectiveAdjust',
  'timeframe', 'volumeUnit', 'volumeUnitSize', 'amountCurrency',
  'returnBasis', 'indicatorConvention', 'historyLimited',
  'calculationBarsCount', 'warmupBarsCount', 'cached', 'stale',
  'reasonCode', 'warnings',
] as const;

function encodeCell(value: unknown): string {
  if (value == null) return '';
  let text = String(value);
  if (typeof value === 'string' && /^[\s]*[=+@\-\t\r]/.test(text)) {
    text = `'${text}`;
  }
  return /[",\r\n]/.test(text) ? `"${text.replace(/"/g, '""')}"` : text;
}

function exportMetadata(dataset: ChartDataset): Record<string, unknown> {
  const { chart, meta, instrument } = dataset;
  return {
    symbol: instrument.symbol,
    currency: instrument.currency,
    source: meta.source,
    requestedAdjust: meta.adjust,
    effectiveAdjust: chart.effectiveAdjust,
    timeframe: meta.timeframe,
    volumeUnit: chart.volumeUnit,
    volumeUnitSize: chart.volumeUnitSize,
    amountCurrency: chart.amountCurrency,
    returnBasis: chart.returnBasis,
    indicatorConvention: chart.indicatorConvention,
    historyLimited: chart.historyLimited,
    calculationBarsCount: chart.calculationBarsCount,
    warmupBarsCount: chart.warmupBarsCount,
    cached: meta.cached,
    stale: meta.stale,
    reasonCode: meta.reasonCode ?? '',
    warnings: JSON.stringify(meta.warnings),
  };
}

/**
 * 指标全景 CSV：一行一项指标，列即报告六列表头。
 *
 * 与报告表、图表读数同源：`short` 来自同一目录，`trend` 走同一 `studioTrend`
 * （分位差 + 同一阈值），因此导出的表能逐项对上报告（spec `A18`）。
 * `null` 一律留空，不写 0。
 */
export function encodeStudioObservationsCsv(dataset: ChartDataset): string {
  const studio = dataset.chart.indicatorStudio;
  if (!studio) return '';
  const columns = ['指标', '分组', '当期', '上一期', '状态', '分位'];
  const cell = (value: number | null, suffix: string) => value === null
    || !Number.isFinite(value) ? '' : `${value.toFixed(1)}${suffix}`;
  const rows = STUDIO_KEYS.map(key => {
    const definition = studioDefinitions(dataset.chart)
      .find(item => item.key === key);
    const series = studio.series[key] ?? [];
    const current = series.at(-1) ?? null;
    const previous = series.length > 1 ? series[series.length - 2] ?? null : null;
    const suffix = definition ? studioSuffix(definition.unit) : '';
    // 与读数区、报告表完全同一口径：分位窗「截至该根」，方向再据分位差判定。
    const percentile = studioPercentile(series, current);
    const trend = studioTrend(current, previous,
      percentile, studioPercentile(series.slice(0, -1), previous));
    return [
      definition?.short ?? key,
      definition?.group ?? '',
      cell(current, suffix),
      cell(previous, suffix),
      trend === null ? '' : TREND_LABELS[trend],
      percentile === null ? '' : percentile.toFixed(1),
    ].map(encodeCell).join(',');
  });
  return `\uFEFF${[columns.join(','), ...rows].join('\r\n')}\r\n`;
}

/** Freeze the complete loaded window as RFC4180 CSV, independent of zoom. */
export function encodeChartCsv(dataset: ChartDataset): string {
  const signals = dataset.chart.marketSignals;
  const studio = dataset.chart.indicatorStudio ?? null;
  const studioKeys = studio
    ? STUDIO_KEYS.filter(key => studioDefinitions(dataset.chart)
      .find(item => item.key === key)?.origin !== 'market-signals/v1')
    : [];
  const columns = [...STAT_COLUMNS, ...INDICATOR_KEYS, ...METADATA_COLUMNS,
    ...(signals ? [...MARKET_SIGNAL_KEYS, 'marketSignalsVersion'] : []),
    ...studioKeys, ...(studio ? ['studioVersion'] : [])];
  const metadata = exportMetadata(dataset);
  const rows = dataset.bars.map((bar, index) => {
    const values: Record<string, unknown> = {
      ...bar, ...dataset.stats[index], ...metadata,
    };
    for (const key of INDICATOR_KEYS) {
      values[key] = dataset.indicators[key][index];
    }
    if (signals) {
      for (const key of MARKET_SIGNAL_KEYS) values[key] = signals.series[key][index];
      values.marketSignalsVersion = signals.version;
    }
    if (studio) {
      for (const key of studioKeys) {
        // `null` 留空：空值是「该周期无法计算」，不是 0。
        values[key] = studio.series[key as keyof typeof studio.series]?.[index];
      }
      values.studioVersion = studio.version;
    }
    return columns.map(key => encodeCell(values[key])).join(',');
  });
  return `\uFEFF${[columns.join(','), ...rows].join('\r\n')}\r\n`;
}

/** Generate a portable filename without path or control characters. */
export function chartExportFilename(
  symbol: string,
  meta: Pick<BarsMeta, 'timeframe' | 'adjust'>,
  extension: 'csv' | 'png',
  date = new Date(),
): string {
  const safe = symbol.replace(/[<>:"/\\|?*\u0000-\u001f\u007f]/g, '-')
    .replace(/^[.\s-]+|[.\s-]+$/g, '').slice(0, 80) || 'chart';
  const suffix = `${meta.timeframe}_${meta.adjust}`
    .replace(/[^a-zA-Z0-9_-]/g, '-');
  return `${safe}_${suffix}_${date.toISOString().slice(0, 10)}.${extension}`;
}

function downloadBlob(blob: Blob, filename: string): void {
  let url: string | undefined;
  try {
    url = URL.createObjectURL(blob);
    triggerDownload(url, filename);
  } finally {
    if (url) URL.revokeObjectURL(url);
  }
}

/** Encode at click time, preserving the selected response's raw precision. */
export function downloadChartCsv(
  dataset: ChartDataset,
  filename = chartExportFilename(
    dataset.instrument.symbol, dataset.meta, 'csv',
  ),
): void {
  // 逐根表保持一列不改（既有契约），指标全景表作为**同一文件**的尾段附加：
  // 空行分隔，Excel 与 pandas 都能读，且用户一次导出就拿到 `group` / `trend`
  // （spec `A18` / I-6）。没有多视角指标时退化为原文件，字节完全不变。
  const panorama = encodeStudioObservationsCsv(dataset);
  const csv = panorama ? `${encodeChartCsv(dataset)}\r\n${panorama}` : encodeChartCsv(dataset);
  downloadBlob(new Blob([csv], { type: 'text/csv;charset=utf-8' }), filename);
}

export interface ChartPaneCapture {
  canvas: HTMLCanvasElement;
  guideX?: number | null;
  width: number;
  height: number;
  label: string;
}

export interface ChartPngOptions {
  panes: ChartPaneCapture[];
  title: string;
  subtitle: string;
  source: string;
  watermark?: string;
  pixelRatio?: number;
  background?: string;
  textColor?: string;
}

/** 副图标题：中文短名 + 单位，继承来源与合成水印（spec §5.3）。 */
export function paneCaption(
  dataset: ChartDataset, panel: string,
): string {
  const definition = studioDefinitions(dataset.chart)
    .find(item => item.key === panel);
  if (!definition) return panel;
  const unit = definition.unit === 'percent' ? '%'
    : definition.unit === 'multiple' ? '倍' : '无量纲';
  return `${definition.short}（${unit}）· ${
    definition.origin === 'market-signals/v1' ? '量价代理' : '多视角指标'}`;
}

/** Compose same-task snapshots using CSS dimensions and one bounded DPR. */
export function composeChartPng(options: ChartPngOptions): HTMLCanvasElement {
  if (!options.panes.length) throw new Error('当前没有可导出的图形');
  const requestedRatio = options.pixelRatio ?? globalThis.devicePixelRatio ?? 1;
  const ratio = Number.isFinite(requestedRatio) && requestedRatio > 0
    ? Math.min(requestedRatio, 2) : 1;
  const width = Math.max(...options.panes.map(pane => pane.width));
  const height = 100 + options.panes.reduce((sum, pane) => (
    sum + pane.height + 24
  ), 0);
  if (!(width > 0) || !Number.isFinite(width) || !Number.isFinite(height)) {
    throw new Error('图形尺寸不可用，请重试');
  }
  const canvas = document.createElement('canvas');
  canvas.width = Math.round(width * ratio);
  canvas.height = Math.round(height * ratio);
  const context = canvas.getContext('2d');
  if (!context) throw new Error('浏览器画布不可用，无法导出PNG');
  context.scale(ratio, ratio);
  context.fillStyle = options.background ?? '#11161d';
  context.fillRect(0, 0, width, height);
  context.fillStyle = options.textColor ?? '#e6edf3';
  context.font = 'bold 15px sans-serif';
  context.fillText(options.title, 12, 24, width - 24);
  context.font = '11px sans-serif';
  context.fillText(options.subtitle, 12, 46, width - 24);
  let top = 64;
  for (const pane of options.panes) {
    context.fillText(pane.label, 12, top + 14, width - 24);
    context.drawImage(pane.canvas, 0, top + 24, pane.width, pane.height);
    if (pane.guideX != null) {
      context.save();
      context.strokeStyle = options.textColor ?? '#89919d';
      context.setLineDash([3, 3]);
      context.beginPath();
      context.moveTo(pane.guideX, top + 24);
      context.lineTo(pane.guideX, top + 24 + pane.height);
      context.stroke();
      context.restore();
    }
    top += pane.height + 24;
  }
  const watermark = options.watermark
    ?? (options.source === 'synthetic' ? '合成行情 · 仅供演示' : '');
  context.fillText(
    `来源：${options.source} ${watermark}`, 12, height - 16, width - 24,
  );
  return canvas;
}

export interface ChartPngDownloadOptions {
  capture: () => ChartPngOptions;
  filename: string;
  isCurrent: () => boolean;
}

function canvasBlob(canvas: HTMLCanvasElement): Promise<Blob> {
  return new Promise((resolve, reject) => {
    canvas.toBlob(blob => {
      if (blob) resolve(blob);
      else reject(new Error('PNG编码失败，请重试'));
    }, 'image/png');
  });
}

/** Cancel changed/destroyed exports and release every created object URL. */
export async function downloadChartPng(
  options: ChartPngDownloadOptions,
): Promise<void> {
  await new Promise<void>(resolve => requestAnimationFrame(() => resolve()));
  if (!options.isCurrent()) throw new Error(chartCopy.pngChanged);
  const canvas = composeChartPng(options.capture());
  const blob = await canvasBlob(canvas);
  if (!options.isCurrent()) throw new Error(chartCopy.pngChanged);
  downloadBlob(blob, options.filename);
}
