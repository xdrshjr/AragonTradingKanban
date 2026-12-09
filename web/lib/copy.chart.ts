export const chartCopy = {
  legacy: '当前服务未支持完整图表数据',
  invalid: '图表数据契约错误，请重试',
  refreshingFailed: '刷新失败，保留旧数据',
  returnBasis: '相邻同复权 K 线收盘比较；可能不同于交易所公布的除权参考涨跌幅',
  partial: '计算边界周期不完整',
  lastPeriod: '末周期可能未结束',
  missingPrevious: '缺少有效前收基准',
  missingStart: '缺少有效起点价格',
  dataUpdated: '数据已更新，请重新测量',
  boundary: '已到当前区间起点',
  outside: '超出已加载区间',
  noIntersection: '日期不在已加载区间',
  logUnavailable: '当前价格包含非正数，无法使用对数坐标',
  pngDescription: '导出当前图形与图例，不含工具栏、框选矩形及测量卡',
  pngChanged: '导出期间图表已改变，请重试',
  hfqAuto: '请求后复权；数据源返回自动复权，非可验证后复权',
  /**
   * 复权口径的用户语言。页脚、PNG 水印与屏幕阅读器都读这一份，协议字面量
   * （`qfq` / `auto` / `none`）只在 CSV 这类机器可读产物里出现。
   */
  adjustLabel: {
    qfq: '前复权',
    none: '不复权',
    hfq: '后复权',
    auto: '自动复权',
    synthetic: '合成数据',
  },
  /** 请求口径与生效口径不一致时，`auto` 这一格必须说清"不是前复权价"。 */
  adjustAutoNote: '数据源按自动复权（含分红送转）返回，并非前复权价，'
    + '收益率与回撤口径与「前复权」不同',
  adjustMismatchNote: '数据源未按请求口径返回，图上价格不是所请求的复权口径',
  adjustMismatchBadge: '口径已变更',
} as const;

export type EffectiveAdjust = keyof typeof chartCopy.adjustLabel;

/** `请求前复权 / 实际自动复权`：两个值都翻成用户语言，不再直出协议字段。 */
export function adjustPairText(requested: string, effective: string): string {
  const label = (value: string) => chartCopy.adjustLabel[value as EffectiveAdjust]
    ?? value;
  return `请求${label(requested)} / 实际${label(effective)}`;
}

/**
 * 口径不一致时的那一句解释；一致（或合成数据另有徽标）时返回 `null`。
 *
 * 触发器**不能**只挂在 `hfq` 上：用户报的正是 `qfq → auto` 这一格，写死 `hfq`
 * 就等于让最常见的那次降级一句话都没有（analysis.md §8.5-A1）。
 */
export function adjustNoticeText(requested: string, effective: string): string | null {
  if (requested === effective || effective === 'synthetic') return null;
  const pair = adjustPairText(requested, effective);
  if (effective === 'auto' && requested === 'hfq') return chartCopy.hfqAuto;
  const note = effective === 'auto'
    ? chartCopy.adjustAutoNote : chartCopy.adjustMismatchNote;
  return `${pair}：${note}`;
}
