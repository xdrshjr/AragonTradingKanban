import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it } from 'vitest';

import { DegradeBadge } from '@/components/report/DegradeBadge';
import { DegradePanel } from '@/components/report/DegradePanel';
import { copy } from '@/lib/copy';
import { degradeCodeLabel } from '@/lib/copy.trust';
import { degradeExplain, degradeSeparates } from '@/lib/copy.trust.panel';
import { degradeTitle } from '@/lib/grounding';

/**
 * 缺陷 3 · L2：把「降级」从比率里拆出来（spec §3.3.3 / AC-TR-7~12）。
 *
 * 线上那份报告的徽标 `title` 原文是「接地率 100% · 1 个不同数值…未能在快照中找到来源」，
 * 于是同一个徽标既说 100% 又说降级。这组用例的判据只有一句：
 *
 *   **「降级」的文案里不能出现百分比或「接地率」，除非它是在解释两者的区别。**
 *
 * 另外两条容易被做错的：
 *
 * * 成因**缺席**时不许猜原因（AC-TR-8：不许出现"早期报告"这种替后端背书的说法）；
 * * 未知码不许被吞（AC-TR-9）：后端加了新码、前端还没镜像时，宁可显示原始 code。
 *
 * ★本轮文案分两层（评审 R-1）：标签在 `copy.trust.ts`（首屏），解释与阈值句在
 * `copy.trust.panel.ts`（随面板按需加载）。所以断言也分两层取，不假设同一处。
 */

describe('DegradeBadge · 无展开形态（列表行）', () => {
  it('★AC-TR-8：成因缺席 ⇒ 只有「降级」+ 中性 title，不含百分比、不含「早期报告」', () => {
    render(<DegradeBadge reasons={null} />);

    const badge = screen.getByText(copy.report.degraded);
    const title = badge.getAttribute('title') ?? '';

    expect(title).toBe(copy.trust.degrade.unknown);
    expect(title).not.toMatch(/%/);
    expect(title).not.toContain('接地率 100');
    // 评审 R-05：后端无法保证老报告是唯一一种"无成因"的情形，界面不替它编原因。
    expect(title).not.toContain('早期报告');
    expect(title).not.toContain('早期版本');
  });

  it('★AC-TR-11：title 来自成因码表，且不含「接地率」', () => {
    render(<DegradeBadge reasons={['clamped_fields', 'missing_sections']} />);

    const title = screen.getByText(copy.report.degraded).getAttribute('title') ?? '';
    expect(title).toContain(degradeCodeLabel('clamped_fields'));
    expect(title).toContain(degradeCodeLabel('missing_sections'));
    expect(title).not.toContain('接地率');
  });

  it('★AC-TR-9：未知码原样显示，不被吞', () => {
    expect(degradeTitle(['future_reason'], copy.trust.degrade.unknown)).toBe(
      'future_reason',
    );
  });

  it('★AC-TR-12：interactive=false 时渲染 <span> 而不是 <button>（列表行不挂浮层）', () => {
    render(<DegradeBadge reasons={['clamped_fields']} />);
    expect(screen.queryByRole('button')).toBeNull();
    expect(screen.getByText(copy.report.degraded).tagName).toBe('SPAN');
  });
});

describe('DegradeBadge · 可展开面板（报告页 / 报告库行）', () => {
  it('★AC-TR-7：展开后列出成因与解释，且**不含**「100%」', async () => {
    render(<DegradeBadge reasons={['clamped_fields']} interactive testId="degrade" />);

    const trigger = screen.getByRole('button');
    // 可访问名把成因说出来：读屏用户不该只听到"降级"三个字。
    expect(trigger.getAttribute('aria-label')).toContain(degradeCodeLabel('clamped_fields'));
    await userEvent.click(trigger);

    const panel = await screen.findByTestId('degrade-panel');
    expect(within(panel).getByText(degradeCodeLabel('clamped_fields'))).toBeInTheDocument();
    expect(within(panel).getByText(degradeExplain('clamped_fields'))).toBeInTheDocument();
    expect(panel.textContent ?? '').not.toContain('100%');
    // 「接地率」只允许出现在**解释区别**的那一句里（separates / threshold）。
    expect(panel.textContent ?? '').toContain(degradeSeparates);
  });

  it('★AC-TR-10：面板里给出「低于 90%」的阈值说明', async () => {
    render(<DegradeBadge reasons={['grounding_below_threshold']} interactive testId="degrade" />);
    await userEvent.click(screen.getByRole('button'));

    const panel = await screen.findByTestId('degrade-panel');
    expect(panel.textContent ?? '').toContain('90%');
  });

  it('★AC-TR-7b：无成因时面板说「未记录具体原因」，不猜', async () => {
    render(<DegradeBadge reasons={[]} interactive testId="degrade" />);
    await userEvent.click(screen.getByRole('button'));

    const panel = await screen.findByTestId('degrade-panel');
    expect(panel.textContent ?? '').toContain(copy.trust.degrade.unknown);
    expect(panel.textContent ?? '').not.toContain('早期报告');
  });

  it('★AC-TR-9b：面板里未知码也原样显示', () => {
    render(<DegradePanel reasons={['future_reason']} verified={null} />);
    expect(screen.getByText('future_reason')).toBeInTheDocument();
  });
});
