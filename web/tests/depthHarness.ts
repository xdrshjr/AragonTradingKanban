import { EVIDENCE_CONTRACT } from '@/lib/evidence';
import type { ChartPayload, QuantDigest, ReportDetail, ReportSummary } from '@/lib/types';

/** 研报深度化测试夹具：八章文档 + `quality.quant`（只含渲染所需的最小字段）。 */

const CAP = EVIDENCE_CONTRACT.captions;
const ML = EVIDENCE_CONTRACT.metricsLabels;

export function bandPayload(): ChartPayload {
  const labels = ['11-20', '11-21', '11-22', 'T+5', 'T+10', 'T+15'];
  return {
    kind: 'band',
    title: '价格扇形图',
    xAxis: { type: 'category', labels },
    series: [
      { name: '历史收盘', data: [100, 101, 102, null, null, null] },
      { name: 'P5', data: [null, null, null, 98, 96, 94] },
      { name: 'P25', data: [null, null, null, 100, 99, 98] },
      { name: 'P50', data: [null, null, 102, 102, 102.5, 103] },
      { name: 'P75', data: [null, null, null, 104, 106, 108] },
      { name: 'P95', data: [null, null, null, 106, 110, 114] },
    ],
  };
}

export const DIGEST: QuantDigest = {
  score: 0.81,
  label: '偏多',
  coverage: 85,
  dispersion: 0.48,
  band80: { p10: 1590, p90: 1870, text: '1,590–1,870' },
  dims: [
    { id: 'fundamentals', label: '基本面', score: 1.2, direction: '偏多', available: true, section: 'fundamentals' },
    { id: 'valuation', label: '估值', score: null, available: false, section: 'valuation', reason: '缺少 PE 分位' },
    { id: 'technicals', label: '技术', score: 0.79, direction: '偏多', available: true, section: 'technicals' },
    { id: 'news', label: '资讯', score: 0.3, direction: '中性', available: true, section: 'news' },
  ],
};

const SUMMARY: ReportSummary = {
  id: 'report-depth',
  instrumentId: 'CN:600519.SH',
  version: 2,
  status: 'ready',
  title: '贵州茅台 投研报告',
  headline: '八章研报',
  stance: 'buy',
  asOf: '2026-11-24T00:00:00Z',
  generatedAt: '2026-11-24T00:00:00Z',
  isLatest: true,
  pinned: false,
  archived: false,
  provisional: false,
  groundedRatio: 1,
  quality: {
    groundedRatio: 1,
    missingSections: [],
    prunedBlocks: 0,
    ungroundedCount: 0,
    source: 'aragon',
    quant: { version: 'quant/v1', status: 'ok', digest: DIGEST },
  },
  provider: 'openai',
  model: 'm',
  costUsd: null,
  costKnown: false,
  tokensIn: 1,
  tokensOut: 1,
  durationMs: 1,
  docBytes: 1,
};

const evidenceTable = (caption: string) => ({
  type: 'table' as const,
  caption: `${caption}｜来源 [S4]`,
  columns: [
    { key: 'dim', label: '维度' },
    { key: 'score', label: '评分', align: 'right' as const },
  ],
  rows: [{ dim: '趋势', score: '+1.00' }, { dim: '量能', score: '-0.50' }],
});

type SectionBlocks = ReportDetail['doc']['sections'][number]['blocks'];

export function depthDetail(options: { withQuant?: boolean } = {}): ReportDetail {
  const summary: ReportSummary = options.withQuant === false
    ? { ...SUMMARY, quality: { ...SUMMARY.quality, quant: undefined } }
    : SUMMARY;
  const section = (id: string, title: string, blocks: SectionBlocks) => ({ id, title, blocks });
  return {
    report: summary,
    doc: {
      schema: 'aragon.research.report/v1',
      instrument: { symbol: '600519.SH', name: '贵州茅台', market: 'CN', currency: 'CNY' },
      asOf: '2026-11-24T00:00:00Z',
      headline: '八章研报',
      rating: { stance: 'buy', conviction: 3, horizon: '6个月' },
      summary: '示例摘要',
      keyMetrics: [],
      sections: [
        section('thesis', '核心逻辑', [{ type: 'paragraph', text: '核心段落' }]),
        section('news', EVIDENCE_CONTRACT.sections.news!.title, [
          { type: 'metrics', items: ML.news!.map((label) => ({ label, value: '1', polarity: 'neutral' as const })) },
          evidenceTable(CAP.newsEvents!),
        ]),
        section('fundamentals', '基本面', [{ type: 'paragraph', text: '基本面段落' }]),
        section('technicals', EVIDENCE_CONTRACT.sections.technicals!.title, [
          { type: 'paragraph', text: '技术面开场' },
          evidenceTable(CAP.scorecard!),
        ]),
        section('valuation', '估值', [{ type: 'paragraph', text: '估值段落' }]),
        section('outlook', EVIDENCE_CONTRACT.sections.outlook!.title, [
          { type: 'chart', chart: bandPayload() },
          evidenceTable(CAP.fusion!),
        ]),
        section('risks', '风险', [{ type: 'paragraph', text: '风险段落' }]),
        section('catalysts', '催化剂', [{ type: 'paragraph', text: '催化剂段落' }]),
      ],
      risks: [],
      sources: [{ id: 'S4', title: '本地量化计算', publisher: 'Aragon 本地计算', publishedAt: '2026-11-24', url: null }],
      disclaimer: '仅供研究参考。',
    },
  };
}
