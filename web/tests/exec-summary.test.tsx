import { render, screen, within } from '@testing-library/react';
import { describe, expect, it } from 'vitest';

import { ConfidenceMeter, confidenceBand } from '@/components/report/ConfidenceMeter';
import { ExecSummaryCard, ratingToneClass } from '@/components/report/ExecSummaryCard';
import { percentFromRatio } from '@/lib/format';
import type { ExecSummaryBlock } from '@/lib/types';

/**
 * 首屏结论卡（spec §15.2 / §16.5）。
 *
 * 三条断言对应三件"读者真的会用到"的事：
 * 1. 三理由 + 三风险**都在**且分成两列（只列理由不列风险，就是把研报写成推销材料）；
 * 2. 置信度 0..1 → 低/中/高 三档，且**数字与档位同时显示**；
 * 3. `confidenceBasis` 通过 `title` 暴露（鼠标悬停、读屏器、键盘聚焦都能拿到）。
 */

const summary = (overrides: Partial<ExecSummaryBlock> = {}): ExecSummaryBlock => ({
  type: 'execSummary',
  rating: 'buy',
  targetPrice: 1980,
  horizonDays: 90,
  // ★缺陷 5：`execSummary.upside` 是 0–1 的**比例**（`target/last - 1`），
  // 不是已经乘过 100 的百分数。夹具曾写 12.3（= 1230%），恰好掩盖了漏乘。
  upside: 0.123,
  confidence: 0.62,
  confidenceBasis: '证据覆盖 9/12 章，技术面与基本面同向，资金面缺失。',
  reasons: ['直营渠道占比提升到 48%', '批价连续三个月企稳', '技术面中期均线多头发散'],
  risks: ['宏观利率上行压制估值', '竞品降价导致毛利率承压', '数据样本仅 3 年，回测代表性有限'],
  // ★数据时点统一：夹具用后端真实形态（ISO/UTC 全串），断言时显式给时区，
  // 结果不随运行机器的本地时区漂移。日期串形态见下方一致性回归。
  asOf: '2026-11-24T00:00:00Z',
  depthLevel: 2,
  ...overrides,
});

describe('ExecSummaryCard', () => {
  it('渲染评级、目标价、上行空间，且三理由三风险都在', () => {
    render(<ExecSummaryCard block={summary()} />);

    expect(screen.getByTestId('exec-summary-card')).toBeInTheDocument();
    expect(screen.getByTestId('exec-rating')).toHaveTextContent('buy');
    expect(screen.getByText('1,980.00')).toBeInTheDocument();
    expect(screen.getByText('+12.3%')).toBeInTheDocument();
    expect(screen.getByText('/ 90 天')).toBeInTheDocument();

    const reasons = within(screen.getByTestId('exec-reasons')).getAllByRole('listitem');
    const risks = within(screen.getByTestId('exec-risks')).getAllByRole('listitem');
    expect(reasons).toHaveLength(3);
    expect(risks).toHaveLength(3);
    expect(reasons[0]).toHaveTextContent('直营渠道占比提升到 48%');
    expect(risks[0]).toHaveTextContent('宏观利率上行压制估值');
    // 两列（理由 / 风险）各在自己的容器里，不是混在一起的列表。
    expect(screen.getByTestId('exec-reasons')).not.toBe(screen.getByTestId('exec-risks'));
  });

  it('asOf 与 depthLevel 弱化显示（右下角口径信息）', () => {
    render(<ExecSummaryCard block={summary()} timezone="Asia/Shanghai" />);
    const footer = screen.getByText(/数据时点 2026\/11\/24 08:00/);
    expect(footer).toBeInTheDocument();
    expect(screen.getByText('深度 L2')).toBeInTheDocument();
  });

  it('★数据时点统一：asOf 按仪器时区渲染，绝不原样回显 ISO/UTC 串', () => {
    // 复现缺陷：旧实现直接打印 `block.asOf`，页面出现 `2026-12-11T09:00:49Z`
    // 与头部的 `2026/12/11 04:00` 两个互不相符的时间。现在必须与头部同一格式。
    render(
      <ExecSummaryCard
        block={summary({ asOf: '2026-12-11T09:00:49Z' })}
        timezone="America/New_York"
      />,
    );
    const text = screen.getByTestId('exec-summary-card').textContent ?? '';
    expect(text).toContain('数据时点 2026/12/11 04:00');
    expect(text).not.toContain('2026-12-11T09:00:49Z');
    expect(text).not.toContain('09:00:49');
  });

  it('缺目标价/上行空间时显示 —，而不是把整格藏起来', () => {
    render(<ExecSummaryCard block={summary({ targetPrice: null, upside: null })} />);
    // 目标价与上行空间各一个 `—`。
    expect(screen.getAllByText('—').length).toBeGreaterThanOrEqual(2);
  });

  it('评级徽标：四种已知评级各自有语义色，未知评级落回中性', () => {
    expect(ratingToneClass('buy')).toContain('chart-up');
    expect(ratingToneClass('SELL')).toContain('chart-down');
    expect(ratingToneClass('hold')).toContain('text-secondary');
    expect(ratingToneClass('watch')).toContain('info');
    expect(ratingToneClass('减持')).toBe(ratingToneClass('hold'));
  });

  it('不写交易指令：卡片里不出现「买入」「卖出」「抄底」这类字眼', () => {
    const { container } = render(<ExecSummaryCard block={summary()} />);
    const text = container.textContent ?? '';
    for (const banned of ['买入', '卖出', '抄底', '满仓', '必涨']) {
      expect(text).not.toContain(banned);
    }
  });

  /**
   * ★缺陷 5（P0）：比例必须渲染成百分比。
   *
   * 这是整条缺陷里最硬的一条：`0.0796` 曾被印成 `+0.1%`，而同一字段在 HTML 导出里
   * 是 `+8.0%`（`exporter.py:268` 乘了 100）。三个数：163.79 / 151.72 − 1 = 0.0796。
   */
  it('★缺陷 5：比例按百分比渲染（0.0796 → +8.0%，不是 +0.1%）', () => {
    expect(percentFromRatio(0.0796, 1)).toBe('+8.0%');
    expect(percentFromRatio(-0.0796, 1)).toBe('-8.0%');
    expect(percentFromRatio(0, 1)).toBe('0.0%');
    expect(percentFromRatio(null, 1)).toBe('—');
    expect(percentFromRatio(Number.NaN, 1)).toBe('—');
  });

  it('★缺陷 5：卡片里的上行空间与导出口径一致（rate → percent）', () => {
    render(<ExecSummaryCard block={summary({ upside: 0.0796 })} />);
    expect(screen.getByText('+8.0%')).toBeInTheDocument();
    expect(screen.queryByText('+0.1%')).toBeNull();
  });
});

describe('ConfidenceMeter', () => {
  it('0..1 映射三档：<0.4 低、<0.7 中、其余高', () => {
    expect(confidenceBand(0)).toBe('low');
    expect(confidenceBand(0.39)).toBe('low');
    expect(confidenceBand(0.4)).toBe('medium');
    expect(confidenceBand(0.69)).toBe('medium');
    expect(confidenceBand(0.7)).toBe('high');
    expect(confidenceBand(1)).toBe('high');
    // 非有限值按 0 处理（不抛、不显示 NaN）。
    expect(confidenceBand(Number.NaN)).toBe('low');
  });

  it('档位与数字同时出现，三档各自的 data-band 正确', () => {
    const { rerender } = render(<ConfidenceMeter value={0.2} />);
    expect(screen.getByTestId('confidence-meter')).toHaveAttribute('data-band', 'low');
    expect(screen.getByText('低')).toBeInTheDocument();
    expect(screen.getByText('20')).toBeInTheDocument();

    rerender(<ConfidenceMeter value={0.55} />);
    expect(screen.getByTestId('confidence-meter')).toHaveAttribute('data-band', 'medium');
    expect(screen.getByText('中')).toBeInTheDocument();

    rerender(<ConfidenceMeter value={0.9} />);
    expect(screen.getByTestId('confidence-meter')).toHaveAttribute('data-band', 'high');
    expect(screen.getByText('高')).toBeInTheDocument();
    expect(screen.getByText('90')).toBeInTheDocument();
  });

  it('confidenceBasis 走 title 与 aria-description（悬停 / 读屏 / 键盘都能拿到）', () => {
    const basis = '证据覆盖 9/12 章，资金面缺失。';
    render(<ConfidenceMeter value={0.62} basis={basis} />);
    const meter = screen.getByTestId('confidence-meter');
    expect(meter).toHaveAttribute('title', basis);
    expect(meter).toHaveAttribute('aria-description', basis);
    expect(meter).toHaveAttribute('aria-label', expect.stringContaining(basis));
    // 有依据时容器可聚焦，键盘用户也能触发原生 tooltip。
    expect(meter).toHaveAttribute('tabindex', '0');
  });

  it('没有依据时不渲染 tooltip 入口（不伪造一句依据）', () => {
    render(<ConfidenceMeter value={0.3} />);
    const meter = screen.getByTestId('confidence-meter');
    expect(meter).not.toHaveAttribute('title');
    expect(meter).not.toHaveAttribute('tabindex');
  });

  it('越界值被夹到 [0,1]，不画出超过一圈的弧', () => {
    render(<ConfidenceMeter value={3} />);
    expect(screen.getByText('100')).toBeInTheDocument();
  });
});
