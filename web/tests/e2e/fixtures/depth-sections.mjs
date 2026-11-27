/**
 * 研报深度化的 e2e 夹具：把五章样例升级成八章（资讯 / 技术面与回测 / 综合研判），
 * 并给出对应的 `quality.quant`。
 *
 * 形状镜像后端 `report_evidence`：事实块的 `caption` 以 `系统计算｜` 开头（读 `contracts/report_evidence.json`
 * 的同一组保留词），模型撰写的解读块是 `callout(insight)`。所有数字确定性生成，不读时钟、不摇随机数。
 */

import { readFileSync } from 'node:fs';
import { dirname, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

const HERE = dirname(fileURLToPath(import.meta.url));
const CONTRACT = JSON.parse(
  readFileSync(resolve(HERE, '..', '..', '..', '..', 'contracts', 'report_evidence.json'), 'utf8'),
);
const CAP = CONTRACT.captions;
const ML = CONTRACT.metricsLabels;
const INTERP = CONTRACT.interpretations;

const metric = (label, value, polarity = 'neutral') => ({ label, value, polarity, sourceRefs: ['S4'] });
const table = (caption, columns, rows) => ({
  type: 'table',
  caption: `${caption}｜日线 3 年，来源 akshare [S4]`,
  columns: columns.map(([key, label, align]) => ({ key, label, align: align ?? 'left' })),
  rows,
});
const insight = (key, text) => ({ type: 'callout', tone: 'insight', title: INTERP[key].title, text });

/** 未来 126 个交易日的扇形：历史 60 个收盘 + 27 个未来节点（含衔接点）。 */
function bandChart() {
  const history = Array.from({ length: 60 }, (_, index) => 1650 + index * 1.2 + Math.sin(index / 4) * 9);
  const now = history[history.length - 1];
  const steps = Array.from({ length: 27 }, (_, index) => (index === 26 ? 126 : index * 5));
  const spread = (step, k) => now * (1 + (k * 0.11 * Math.sqrt(step / 126)));
  const labels = [
    ...history.map((_, index) => `11-${String((index % 28) + 1).padStart(2, '0')}`),
    ...steps.slice(1).map((step) => `T+${step}`),
  ];
  const pad = (values) => [...Array(history.length - 1).fill(null), ...values];
  const series = (name, k) => ({
    name,
    data: pad([now, ...steps.slice(1).map((step) => Number(spread(step, k).toFixed(2)))]),
  });
  return {
    type: 'chart',
    chart: {
      kind: 'band',
      title: '价格扇形图',
      xAxis: { type: 'category', labels },
      series: [
        { name: '历史收盘', data: [...history.map((value) => Number(value.toFixed(2))), ...Array(steps.length - 1).fill(null)] },
        series('P5', -1), series('P25', -0.45), series('P50', 0), series('P75', 0.45), series('P95', 1),
      ],
      note: '中位数是分布中心，不是目标价；区间为模拟分位，不保证覆盖。',
    },
  };
}

const days = Array.from({ length: 30 }, (_, index) => `2026-10-${String(index + 1).padStart(2, '0')}`);

function newsSection() {
  return {
    id: 'news',
    title: CONTRACT.sections.news.title,
    blocks: [
      { type: 'metrics', items: [
        metric(ML.news[0], '+0.18', 'bullish'), metric(ML.news[1], '8 条（1.6×）'),
        metric(ML.news[2], '21%'), metric(ML.news[3], '5'),
      ] },
      insight('news', '近期业绩预告与机构评级偏正面，但基本面传导仍需下一期财报验证；情绪与价格走势同向，未见明显背离。[S5]'),
      {
        type: 'chart',
        chart: {
          kind: 'bar', title: '情绪趋势（近 30 日）', xAxis: { type: 'category', labels: days },
          series: [{ name: '情绪', data: days.map((_, index) => (index % 4 === 3 ? null : Number((Math.sin(index / 3) * 0.5).toFixed(2)))) }],
        },
      },
      table(CAP.newsEvents, [['event', '事件'], ['count', '条数', 'right'], ['avg', '平均情绪', 'right']], [
        { event: '业绩', count: 5, avg: '+0.31' }, { event: '增减持', count: 4, avg: '-0.12' }, { event: '机构评级', count: 4, avg: '+0.22' },
      ]),
      { type: 'timeline', events: [
        { date: '2026-11-20', title: '三季度业绩预告超预期', detail: '公告 · 业绩 · 情绪 +0.60', sourceRefs: ['S2'] },
        { date: '2026-11-12', title: '多家机构上调评级', detail: '研报 · 机构评级 · 情绪 +0.40', sourceRefs: ['S3'] },
      ] },
    ],
  };
}

function technicalsSection() {
  const line = (name, base, slope) => ({ name, data: Array.from({ length: 24 }, (_, index) => Number((base + index * slope).toFixed(4))) });
  const labels = Array.from({ length: 24 }, (_, index) => `2026-${String((index % 12) + 1).padStart(2, '0')}-15`);
  return {
    id: 'technicals',
    title: CONTRACT.sections.technicals.title,
    blocks: [
      { type: 'metrics', items: [
        metric(ML.technicals[0], '+0.79', 'bullish'), metric(ML.technicals[1], '27.4'),
        metric(ML.technicals[2], '4/6', 'bullish'), metric(ML.technicals[3], 'mixed'),
      ] },
      insight('technicals', '趋势、动量与量能同向偏多，收盘站上 MA60；关键支撑在 1,702.50，收盘有效跌破则趋势判断失效。[S4]'),
      table(CAP.scorecard, [['dim', '维度'], ['reading', '读数'], ['score', '评分', 'right'], ['direction', '方向']], [
        { dim: '趋势', reading: '收盘较 MA60 高 5.2%', score: '+1.00', direction: '偏多' },
        { dim: '动量', reading: 'RSI14=58.3', score: '+0.67', direction: '偏多' },
        { dim: '量能', reading: 'CMF20=-0.06', score: '-0.50', direction: '偏空' },
        { dim: '位置', reading: '突破前 20 日高点', score: '0.00', direction: '中性' },
      ]),
      table(CAP.levels, [['kind', '类型'], ['price', '价位', 'right'], ['basis', '依据'], ['dist', '距现价', 'right']], [
        { kind: '阻力', price: '1,780.00', basis: '摆动点×4', dist: '+3.1%' },
        { kind: '支撑', price: '1,702.50', basis: '摆动点×3', dist: '-1.4%' },
      ]),
      { type: 'bullets', items: [{ text: '2026-11-20 MA20 上穿 MA60（金叉）', sourceRefs: ['S4'] }] },
      { type: 'heading', level: 3, text: '策略回测' },
      insight('backtest', '回测是历史上的规则表现，不是预测。双均线与动量策略样本外仍为正，但多重检验后可信度为存疑。[S4]'),
      { type: 'chart', chart: { kind: 'line', title: '净值曲线', xAxis: { type: 'category', labels },
        series: [line('买入持有', 1, 0.006), line('等权组合', 1, 0.008), line('样本内最优（事后挑选，仅作参照）', 1, 0.011)] } },
      { type: 'chart', chart: { kind: 'area', title: '回撤曲线', xAxis: { type: 'category', labels },
        series: [
          { name: '买入持有', data: labels.map((_, index) => Number((-Math.abs(Math.sin(index / 3)) * 12).toFixed(2))) },
          { name: '等权组合', data: labels.map((_, index) => Number((-Math.abs(Math.sin(index / 3)) * 6).toFixed(2))) },
        ] } },
      table(CAP.perf, [
        ['name', '策略'], ['cagr', '年化', 'right'], ['sharpe', '夏普', 'right'], ['dd', '最大回撤', 'right'],
        ['win', '胜率', 'right'], ['trades', '交易数', 'right'], ['oos', '样本外夏普', 'right'],
        ['dsr', 'DSR', 'right'], ['robust', '稳健度', 'right'], ['grade', '判级'],
      ], [
        { name: '双均线趋势', cagr: '+9.8%', sharpe: '0.71', dd: '-14.2%', win: '57.1%', trades: 7, oos: '0.42', dsr: '0.61', robust: '0.67', grade: 'C' },
        { name: '通道突破', cagr: '+12.1%', sharpe: '0.93', dd: '-11.0%', win: '62.5%', trades: 9, oos: '0.55', dsr: '0.92', robust: '1.00', grade: 'A' },
        { name: '时间序列动量', cagr: '+3.0%', sharpe: '-0.10', dd: '-20.4%', win: '40.0%', trades: 5, oos: '-0.30', dsr: '0.20', robust: '0.33', grade: 'D（样本外失效）' },
      ]),
      table(CAP.assumptions, [['item', '项目'], ['value', '设定']], [
        { item: '成交', value: '次日开盘' }, { item: '佣金（单边）', value: '3 bp' }, { item: '试验数 K', value: '18' },
      ]),
    ],
  };
}

function outlookSection() {
  return {
    id: 'outlook',
    title: CONTRACT.sections.outlook.title,
    blocks: [
      { type: 'metrics', items: [
        metric(ML.outlook[0], '+0.81', 'bullish'), metric(ML.outlook[1], '85%'),
        metric(ML.outlook[2], '0.48'), metric(ML.outlook[3], '1,590–1,870'),
      ] },
      insight('outlook', '综合评分偏多但基本面与技术面分歧有限；目标价对照 6 个月概率表，达到 +10% 的概率约 21%。[S4]'),
      table(CAP.fusion, [['dim', '维度'], ['score', '评分', 'right'], ['weight', '权重', 'right'], ['basis', '依据']], [
        { dim: '基本面', score: '+1.20', weight: '0.30', basis: '营收与利润同比改善' },
        { dim: '估值', score: '数据不足', weight: '0.15', basis: '缺少 PE 分位' },
        { dim: '技术面', score: '+0.79', weight: '0.25', basis: '趋势动量同向' },
      ]),
      bandChart(),
      table(CAP.forecast, [['h', '期限'], ['p50', 'P50', 'right'], ['pup', '上涨概率', 'right'], ['var', 'VaR95', 'right']], [
        { h: '1月', p50: '1,725.40', pup: '50.1%', var: '6.8%' }, { h: '3月', p50: '1,727.00', pup: '50.4%', var: '11.0%' },
      ]),
      table(CAP.ladder, [['d', '档位', 'right'], ['price', '价位', 'right'], ['end', '到达概率', 'right'], ['touch', '触及概率', 'right']], [
        { d: '+10%', price: '1,897.94', end: '21.4%', touch: '38.2%' }, { d: '-10%', price: '1,552.86', end: '18.9%', touch: '33.0%' },
      ]),
      { type: 'scenario', scenarios: [
        { name: 'bear', targetPrice: 1512, probability: 0.21, assumptions: '需求不及预期，估值收缩。' },
        { name: 'base', targetPrice: 1727, probability: 0.5, assumptions: '渠道改革按节奏兑现。' },
        { name: 'bull', targetPrice: 1934, probability: 0.29, assumptions: '业绩超预期叠加估值修复。' },
      ] },
      { type: 'heading', level: 3, text: CONTRACT.falsifiers.heading },
      { type: 'bullets', items: [
        { text: '收盘有效跌破 1,702.50，则趋势判断失效。', sourceRefs: ['S4'] },
        { text: '综合评分回落到 0 以下。', sourceRefs: ['S4'] },
        { text: '资讯情绪转负且连续 3 日。', sourceRefs: ['S5'] },
      ] },
      table(CAP.calibration, [['h', '期限'], ['cover', '80%区间覆盖', 'right'], ['verdict', '判读']], [
        { h: '1月', cover: '77.0%', verdict: '校准良好' },
      ]),
      table(CAP.ledger, [['v', '来源版本'], ['h', '期限'], ['p50', '预测中位', 'right'], ['actual', '实际', 'right'], ['bucket', '落点']], [
        { v: 'v1', h: '1月', p50: '1,690.00', actual: '1,712.00', bucket: 'P25-P75' },
      ]),
    ],
  };
}

/** 返回八章文档（章节顺序与 `FULL_SECTION_ORDER` 一致）；入参不被修改。 */
export function withDepthSections(doc) {
  const next = JSON.parse(JSON.stringify(doc));
  const byId = new Map(next.sections.map((section) => [section.id, section]));
  const extra = { news: newsSection(), technicals: technicalsSection(), outlook: outlookSection() };
  const order = ['thesis', 'news', 'fundamentals', 'technicals', 'valuation', 'outlook', 'risks', 'catalysts'];
  next.sections = order.map((id) => byId.get(id) ?? extra[id]).filter(Boolean);
  next.sources = [
    ...next.sources,
    { id: 'S5', title: '三季度业绩预告超预期', publisher: '示例资讯', publishedAt: '2026-11-20', url: null },
  ];
  return next;
}

/** `quality.quant`：与后端 `QuantQuality` 同形（digest 由后端派生，前端不重算）。 */
export const QUANT_QUALITY = {
  version: 'quant/v1',
  status: 'ok',
  inputs: { bars: 742, lastBar: '2026-11-24', adjust: 'qfq', source: 'akshare' },
  composite: { score: 0.81, coverage: 85, dispersion: 0.48, stanceLean: 'buy' },
  interpretation: { news: 'model', technicals: 'model', backtest: 'model', outlook: 'model', falsifiers: 'model', scenario: 'model' },
  ratingConflict: null,
  digest: {
    score: 0.81,
    label: '偏多',
    coverage: 85,
    dispersion: 0.48,
    band80: { p10: 1590, p90: 1870, text: '1,590–1,870' },
    dims: [
      { id: 'fundamentals', label: '基本面', score: 1.2, direction: '偏多', available: true, section: 'fundamentals' },
      { id: 'valuation', label: '估值', score: null, available: false, section: 'valuation', reason: '缺少 PE 分位' },
      { id: 'technicals', label: '技术', score: 0.79, direction: '偏多', available: true, section: 'technicals' },
      { id: 'strategy', label: '策略', score: 0.67, direction: '偏多', available: true, section: 'technicals' },
      { id: 'news', label: '资讯', score: 0.3, direction: '中性', available: true, section: 'news' },
    ],
  },
};
