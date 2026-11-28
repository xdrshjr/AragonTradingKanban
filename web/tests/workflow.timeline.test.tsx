import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it, vi } from 'vitest';

import { ANNOUNCE_THROTTLE_MS, WorkflowTimeline } from '@/components/generation/WorkflowTimeline';
import type { WorkflowProgressView } from '@/components/generation/useGenerationStream';

/**
 * 迭代 3 / AC-V13（`workflow-entry-visibility` §11.3.3.2）：时间线的当前步高亮、
 * 点击跳章节、报告未就绪时**可见但无副作用**、以及 `aria-live` 播报节流。
 */

function progress(overrides: Partial<WorkflowProgressView> = {}): WorkflowProgressView {
  return {
    templateName: '标准五段式研究',
    version: 4,
    fallback: false,
    total: 3,
    doneCount: 1,
    items: [
      { key: 'S1', title: '核对事实底座', state: 'done', note: null, upstream: [] },
      { key: 'S2', title: '技术面', state: 'running', note: null, upstream: ['S1'] },
      { key: 'G1', title: '检查点：口径一致？', state: 'pending', note: null, upstream: ['S2'] },
    ] as WorkflowProgressView['items'],
    ...overrides,
  };
}

describe('WorkflowTimeline（AC-V13）', () => {
  it('正在跑的那一步带 aria-current="step"，其余没有', () => {
    render(<WorkflowTimeline workflow={progress()} />);
    expect(screen.getByTestId('wf-item-S2')).toHaveAttribute('aria-current', 'step');
    expect(screen.getByTestId('wf-item-S1')).not.toHaveAttribute('aria-current');
    expect(screen.getByTestId('wf-item-G1')).not.toHaveAttribute('aria-current');
  });

  it('点击某一步：回调收到该步 key，且高亮移到它上面', async () => {
    const onJumpToStep = vi.fn();
    render(<WorkflowTimeline workflow={progress()} onJumpToStep={onJumpToStep} />);

    await userEvent.click(screen.getByRole('button', { name: 'S1 核对事实底座' }));

    expect(onJumpToStep).toHaveBeenCalledWith('S1');
    expect(screen.getByTestId('wf-item-S1')).toHaveAttribute('aria-current', 'step');
  });

  it('报告未就绪（无 onJumpToStep）：点击不报错、只高亮，title 说明「报告生成后可跳转」', async () => {
    render(<WorkflowTimeline workflow={progress()} />);

    const button = screen.getByRole('button', { name: 'S1 核对事实底座' });
    await userEvent.click(button);

    expect(screen.getByTestId('wf-item-S1')).toHaveAttribute('aria-current', 'step');
    expect(button).toHaveAttribute('title', '报告生成后可跳转');
  });

  it('每一步都有可聚焦的按钮（键盘可达）与 aria-label', () => {
    render(<WorkflowTimeline workflow={progress()} />);
    for (const key of ['S1', 'S2', 'G1']) {
      const row = screen.getByTestId(`wf-item-${key}`);
      const button = row.querySelector('button');
      expect(button).toHaveAttribute('tabindex', '0');
      expect(button).toHaveAttribute('aria-label');
    }
  });

  it('播报节流：同一进度不会重复写入 aria-live 内容', () => {
    const { rerender } = render(<WorkflowTimeline workflow={progress()} />);
    const live = screen.getByTestId('wf-timeline-announce');
    const first = live.textContent;
    rerender(<WorkflowTimeline workflow={progress()} />);
    expect(live.textContent).toBe(first);
    expect(ANNOUNCE_THROTTLE_MS).toBe(2000);
  });

  it('空计划不渲染任何东西（未知模板时不出现空壳）', () => {
    render(<WorkflowTimeline workflow={progress({ items: [], total: 0, doneCount: 0 })} />);
    expect(screen.queryByTestId('workflow-timeline')).toBeNull();
  });
});
