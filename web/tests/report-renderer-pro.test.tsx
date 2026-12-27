import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';

import { ReportRenderer, UnknownBlock } from '@/components/report/ReportRenderer';
import { RENDERABLE_BLOCK_TYPES } from '@/lib/blocks';
import type { Block, SourceRef } from '@/lib/types';

/**
 * ★机构级：新块分派与"未知块降级路径不变"（spec §15.2 / §16.5）。
 *
 * 两条互为对偶的约束，任何一条破了都很难被发现：
 * 1. `matrix` / `execSummary` / `chart(kind=equity)` 必须走各自的新渲染器；
 * 2. **未知块仍然降级成标签卡片**（`UnknownBlock`），且不影响同一份文档里的其它块——
 *    这条是 §5.2 的存量承诺，不是本轮新增的行为，所以改动分派表时必须一字不动地留着。
 *
 * ★为什么断言都用 `findBy`：三个重块（矩阵 / 权益曲线 / 结论卡）是 `next/dynamic`
 * 的 async chunk（首屏预算只够这样，见 `ReportRenderer` 的注释），首帧渲染的是
 * "加载中…"。用 `getBy` 断言会读到占位符，那是把懒加载边界当成 bug 来测。
 */

const SOURCES: SourceRef[] = [
  { id: 'S1', title: '行情与估值快照', publisher: 'akshare', publishedAt: '2026-02-10', url: null },
];

const matrixBlock: Block = {
  type: 'matrix',
  title: '参数敏感性（夏普）',
  rowLabel: '快线',
  colLabel: '慢线',
  rows: ['5', '10'],
  cols: ['20', '60'],
  cells: [
    { row: '5', col: '20', value: 0.42, highlight: true },
    { row: '5', col: '60', value: 0.11 },
    { row: '10', col: '20', value: -0.08 },
    { row: '10', col: '60', value: null, label: '样本不足' },
  ],
  valueFormat: 'sharpe',
  colorScale: 'diverging',
  footnote: '稳健性低于 0.4 视为孤岛最优。',
};

const execBlock: Block = {
  type: 'execSummary',
  rating: 'buy',
  targetPrice: 1980,
  horizonDays: 90,
  upside: 0.123,
  confidence: 0.72,
  confidenceBasis: '证据覆盖 9/12 章。',
  reasons: ['理由一', '理由二', '理由三'],
  risks: ['风险一', '风险二', '风险三'],
  asOf: '2026-11-24',
  depthLevel: 2,
};

const equityBlock: Block = {
  type: 'chart',
  chart: {
    kind: 'equity',
    title: '系统计算｜资金曲线与回撤',
    xAxis: { type: 'category', labels: ['d1', 'd2', 'd3', 'd4'] },
    series: [
      { name: '权益曲线', data: [1, 1.02, 0.99, 1.05] },
      { name: '回撤', data: [0, 0, -0.03, -0.01] },
    ],
    variant: 'drawdown',
    note: '上轴权益（归一化到 1.0），下轴回撤（≤0）。',
  },
};

describe('ReportRenderer · 机构级块', () => {
  it('分派 matrix 到 MatrixBlock', async () => {
    render(<ReportRenderer blocks={[matrixBlock]} sources={SOURCES} />);
    expect(await screen.findByTestId('matrix-block')).toBeInTheDocument();
    expect(screen.getByText(/系统计算｜参数敏感性/)).toBeInTheDocument();
    // sharpe 格式：两位小数。
    expect(screen.getByText('0.42')).toBeInTheDocument();
    expect(screen.getByText('-0.08')).toBeInTheDocument();
  });

  it('分派 execSummary 到首屏结论卡', async () => {
    render(<ReportRenderer blocks={[execBlock]} sources={SOURCES} />);
    expect(await screen.findByTestId('exec-summary-card')).toBeInTheDocument();
    expect(screen.getByTestId('exec-rating')).toHaveTextContent('buy');
    expect(screen.getByText('1,980.00')).toBeInTheDocument();
    expect(screen.getByText('理由二')).toBeInTheDocument();
    expect(screen.getByText('风险三')).toBeInTheDocument();
  });

  it('分派 chart(kind=equity) 到双轴权益图，而普通 chart 仍走 ChartView', async () => {
    render(<ReportRenderer blocks={[equityBlock]} sources={SOURCES} />);
    expect(await screen.findByTestId('equity-chart')).toBeInTheDocument();
    expect(screen.getByText('系统计算｜资金曲线与回撤')).toBeInTheDocument();
    // 双轴的两个量都以文本出现在无障碍描述里（不靠颜色单独传达）。
    expect(screen.getByRole('img', { name: /权益/ })).toHaveAccessibleName(/最大回撤/);
  });

  it('普通折线图不受影响（没有走 equity 分支）', async () => {
    const line: Block = {
      type: 'chart',
      chart: {
        kind: 'line',
        title: '近 5 日收盘',
        xAxis: { type: 'category', labels: ['a', 'b', 'c'] },
        series: [{ name: '收盘价', data: [1, 2, 3] }],
      },
    };
    render(<ReportRenderer blocks={[line]} sources={SOURCES} />);
    expect(screen.queryByTestId('equity-chart')).not.toBeInTheDocument();
    expect(await screen.findByRole('img', { name: /近 5 日收盘/ })).toBeInTheDocument();
  });

  it('未知块降级路径**保持不变**：标签卡片，且不影响其它块', async () => {
    const blocks = [
      { type: 'paragraph', text: '正常段落' },
      { type: 'hologram', text: '未来的块类型' },
      matrixBlock,
    ] as unknown as Block[];

    render(<ReportRenderer blocks={blocks} sources={SOURCES} />);
    expect(screen.getByText('正常段落')).toBeInTheDocument();
    expect(screen.getByTestId('unknown-block')).toBeInTheDocument();
    expect(screen.getByText('hologram')).toBeInTheDocument();
    // 同一份文档里后面的块照常渲染（懒加载到位后）。
    expect(await screen.findByTestId('matrix-block')).toBeInTheDocument();
  });

  it('UnknownBlock 仍可单独渲染', () => {
    render(<UnknownBlock type="mystery" />);
    expect(screen.getByTestId('unknown-block')).toHaveTextContent('mystery');
    expect(screen.getByTestId('unknown-block')).toHaveTextContent('不影响其余内容');
  });

  it('块 id（data-block-id）在新块上照常生效，深链不断', () => {
    const { container } = render(
      <ReportRenderer blocks={[matrixBlock]} sources={SOURCES} blockIds={['technicals#3']} />,
    );
    expect(container.querySelector('[data-block-id="technicals#3"]')).not.toBeNull();
    expect(container.querySelector('#block-technicals-3')).not.toBeNull();
  });

  it('scenario 块走概率条版本（证伪条件缺省时不出折叠入口）', async () => {
    const scenario: Block = {
      type: 'scenario',
      scenarios: [
        { name: 'bear', targetPrice: 1420, probability: 0.25, assumptions: '批价跌破 1900' },
        { name: 'base', targetPrice: 1980, probability: 0.55, assumptions: '直营占比 48%' },
        { name: 'bull', targetPrice: 2340, probability: 0.2, assumptions: '提价落地' },
      ],
    };
    render(<ReportRenderer blocks={[scenario]} sources={SOURCES} />);
    expect(await screen.findByTestId('scenario-table')).toBeInTheDocument();
    expect(await screen.findByText('悲观')).toBeInTheDocument();
    expect(await screen.findByText('1,980.00')).toBeInTheDocument();
    expect(await screen.findByText('55%')).toBeInTheDocument();
    // 概率条宽度 = prob（条只是冗余编码，数字在旁边）。
    const bar = await screen.findByTestId('scenario-bar-base');
    expect(bar).toHaveStyle({ width: '55%' });
    expect(bar).toHaveAttribute('data-prob', '0.55');
    // `invalidators` 传不过来（schema 里没有这个字段）⇒ 不渲染折叠入口，
    // 也**不**伪造一条"证伪条件"。
    expect(screen.queryByRole('button', { name: /证伪条件/ })).not.toBeInTheDocument();
  });

  it('RENDERABLE_BLOCK_TYPES 是 14 项（渲染器分派的镜像集合）', () => {
    expect(RENDERABLE_BLOCK_TYPES).toHaveLength(14);
  });
});
