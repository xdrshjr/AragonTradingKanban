/**
 * 研报深度化（资讯 / 技术面与回测 / 综合研判）的全部新增文案。
 * 单独成文件：`copy.ts` 已逼近 800 行门禁（§12.3）。
 */

export const copyEvidence = {
  badge: {
    label: '系统计算 · 可复现',
    tip: '由服务端对本次冻结的行情与资讯确定性计算，方法 quant/v1；同一数据重算结果完全一致。',
    method: '方法说明',
  },
  tabs: {
    /** 窄容器下 Tab 的可访问名称仍用完整标题；短标签只用于显示。 */
    scrollHint: '章节标签可左右滚动',
  },
  optionalSection: '可选（缺省按默认协议完成）',
  band: {
    title: '价格扇形图',
    now: '现在',
    history: '历史收盘',
    ariaLabel: (median: string, low: string, high: string) =>
      `价格扇形图：6 个月中位 ${median}，90% 区间 ${low} 至 ${high}`,
    readout: (label: string) => `${label}`,
    empty: '扇形图没有可用数据',
    relative: '较现价',
    axisDate: '历史',
    axisFuture: '未来（交易日偏移）',
  },
  table: {
    grade: { A: '稳健', B: '尚可', C: '存疑', D: '无效' } as Record<string, string>,
    gradeLabel: (grade: string, word: string) => `判级 ${grade}（${word}）`,
    scoreLabel: (value: string) => `评分 ${value}`,
    scaleAxis: ['<P5', 'P5-P25', 'P25-P75', 'P75-P95', '>P95'] as readonly string[],
    scaleLabel: (bucket: string) => `落点 ${bucket}`,
    scrollHint: '可横向滚动',
  },
  digest: {
    region: '研判一览',
    list: '量化研判维度',
    score: '综合评分',
    coverage: '证据覆盖',
    dispersion: '分歧度',
    band: '3月80%区间',
    neutralDrift: '中性漂移',
    insufficient: '数据不足',
    jump: (label: string, score: string, direction: string) =>
      `${label} ${score} ${direction}，点击查看对应章节`,
    chip: (label: string, score: string, direction: string) => `${label}，${score}，${direction}`,
    unavailable: (label: string, reason: string) => `${label}：数据不足（${reason}）`,
    directionBull: '偏多',
    directionBear: '偏空',
    directionFlat: '中性',
  },
  quality: {
    fallbackBlocks: (count: number) => `${count} 处为自动汇总`,
  },
} as const;

export function directionWord(score: number | null | undefined): string {
  if (score === null || score === undefined || Number.isNaN(score)) return copyEvidence.digest.insufficient;
  if (score >= 0.5) return copyEvidence.digest.directionBull;
  if (score <= -0.5) return copyEvidence.digest.directionBear;
  return copyEvidence.digest.directionFlat;
}
