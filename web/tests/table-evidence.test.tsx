import { fireEvent, render, screen, within } from '@testing-library/react';
import { describe, expect, it } from 'vitest';

import { MetricGrid } from '@/components/report/blocks/MetricsBlock';
import { DataTable } from '@/components/report/blocks/TableBlock';
import { ReportRenderer } from '@/components/report/ReportRenderer';
import { CAPTION_PREFIX, EVIDENCE_CONTRACT } from '@/lib/evidence';
import type { TableBlock } from '@/lib/types';

const scoreTable = (caption: string): TableBlock => ({
  type: 'table',
  caption,
  columns: [
    { key: 'dim', label: '维度' },
    { key: 'score', label: '评分', align: 'right' },
  ],
  rows: [{ dim: '趋势', score: '+1.00' }, { dim: '量能', score: '-0.50' }, { dim: '位置', score: '0.00' }],
});

describe('系统事实表的「系统计算」角标', () => {
  it('带保留前缀的表出现角标，并去掉重复的前缀文字', () => {
    render(<DataTable block={scoreTable(`${CAPTION_PREFIX}技术评分卡｜来源 [S4]`)} sectionId="technicals" />);
    expect(screen.getByTestId('evidence-badge')).toHaveTextContent('系统计算 · 可复现');
    expect(screen.getByText('技术评分卡｜来源 [S4]')).toBeInTheDocument();
    expect(screen.queryByText(new RegExp(`^${CAPTION_PREFIX}`))).not.toBeInTheDocument();
  });

  it('模型写的普通表没有角标、没有增强单元格', () => {
    render(<DataTable block={scoreTable('同业对比')} sectionId="technicals" />);
    expect(screen.queryByTestId('evidence-badge')).not.toBeInTheDocument();
    expect(screen.queryByTestId('score-cell')).not.toBeInTheDocument();
  });

  it('点「方法说明」才懒加载侧栏，内容是静态文案', async () => {
    render(<DataTable block={scoreTable(`${CAPTION_PREFIX}x`)} sectionId="technicals" />);
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: /方法说明/ }));
    const dialog = await screen.findByRole('dialog');
    expect(within(dialog).getByText(/回测是历史上的规则表现/)).toBeInTheDocument();
    expect(within(dialog).getByText('策略回测')).toBeInTheDocument();
  });

  it('指标卡：契约白名单标签 + 深度章 ⇒ 角标；模型写的指标卡不带', () => {
    const labels = EVIDENCE_CONTRACT.metricsLabels.news!;
    const { rerender } = render(
      <MetricGrid items={labels.map((label) => ({ label, value: '1' }))} sectionId="news" />,
    );
    expect(screen.getByTestId('evidence-badge')).toBeInTheDocument();
    rerender(<MetricGrid items={[{ label: '营业收入', value: '1' }]} sectionId="news" />);
    expect(screen.queryByTestId('evidence-badge')).not.toBeInTheDocument();
  });

  it('经 ReportRenderer：块 id 的章节前缀决定是否挂角标', async () => {
    const block = scoreTable(`${CAPTION_PREFIX}x`);
    render(<ReportRenderer blocks={[block]} blockIds={['technicals#0']} />);
    expect(await screen.findByTestId('evidence-badge')).toBeInTheDocument();
  });
});

describe('评分发散条 / 判级徽标 / 落点刻度尺', () => {
  it('评分列：数字、▲▼ 与发散条并列，方向不只靠颜色', () => {
    render(<DataTable block={scoreTable(`${CAPTION_PREFIX}x`)} sectionId="technicals" />);
    const cells = screen.getAllByTestId('score-cell');
    expect(cells).toHaveLength(3);
    expect(cells[0]).toHaveTextContent('▲+1.00');
    expect(cells[1]).toHaveTextContent('▼-0.50');
    expect(cells[2]).toHaveTextContent('0.00');
    expect(cells[0]).toHaveAccessibleName('评分 +1.00');
    // 条宽与 |score|/2 成正比（半幅 50%）：+1.00 ⇒ 25%，-0.50 ⇒ 12.5%。
    const bars = screen.getAllByTestId('score-bar');
    expect(bars[0]).toHaveStyle({ width: '25%' });
    expect(bars[1]).toHaveStyle({ width: '12.5%' });
  });

  it('判级列：A/B/C/D 徽标带字母、形状与读屏文字；样本外失效保留说明', () => {
    const block: TableBlock = {
      type: 'table',
      caption: `${CAPTION_PREFIX}策略绩效`,
      columns: [{ key: 'name', label: '策略' }, { key: 'grade', label: '判级' }],
      rows: [{ name: '甲', grade: 'A' }, { name: '乙', grade: 'D（样本外失效）' }],
    };
    render(<DataTable block={block} sectionId="technicals" />);
    const badges = screen.getAllByTestId('grade-badge');
    expect(badges[0]).toHaveTextContent('A');
    expect(badges[0]).toHaveTextContent('稳健');
    expect(badges[0]).toHaveAttribute('title', '判级 A（稳健）');
    expect(badges[1]).toHaveTextContent('D');
    expect(badges[1]).toHaveTextContent('（样本外失效）');
  });

  it('落点列：五档刻度尺，识别连字符变体', () => {
    const block: TableBlock = {
      type: 'table',
      caption: `${CAPTION_PREFIX}上期预测复盘`,
      columns: [{ key: 'v', label: '版本' }, { key: 'bucket', label: '落点' }],
      rows: [{ v: 'v1', bucket: 'P25–P75' }, { v: 'v2', bucket: '>P95' }],
    };
    render(<DataTable block={block} sectionId="outlook" />);
    const cells = screen.getAllByTestId('bucket-cell');
    expect(cells[0]).toHaveAccessibleName('落点 P25-P75');
    expect(cells[1]).toHaveAccessibleName('落点 >P95');
  });
});

describe('宽表（列数 > 5）', () => {
  const wide: TableBlock = {
    type: 'table',
    caption: `${CAPTION_PREFIX}策略绩效`,
    columns: ['a', 'b', 'c', 'd', 'e', 'f'].map((key) => ({ key, label: key.toUpperCase() })),
    rows: [{ a: '1', b: '2', c: '3', d: '4', e: '5', f: '6' }],
  };

  it('首列粘性、表有最小宽度，由容器横向滚动而不是压缩', () => {
    const { container } = render(<DataTable block={wide} sectionId="technicals" />);
    const table = container.querySelector('table')!;
    expect(table.className).toContain('evidence-wide-table');
    const sticky = container.querySelectorAll('[data-sticky="true"]');
    expect(sticky).toHaveLength(2); // 表头首格 + 数据首格
    expect(container.querySelector('[data-wide="true"]')).not.toBeNull();
  });

  it('窄表不启用粘性首列', () => {
    const { container } = render(<DataTable block={scoreTable('普通')} />);
    expect(container.querySelectorAll('[data-sticky="true"]')).toHaveLength(0);
  });
});
