import { screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { OUTCOME_LABEL, WorkflowMeta } from '@/components/report/WorkflowMeta';
import type { QualityWorkflow } from '@/lib/types';
import type { WorkflowOutline } from '@/lib/workflow/effective';

import { GUEST, jsonResponse, renderWithMe } from './authHarness';

/**
 * 迭代 3 / AC-V4、V18（`workflow-entry-visibility` §11.3.3.3）：
 * 报告头部 chip、逐步骤明细、`unseen` → 「未观测到」、`traceAvailable=false` 降级、
 * 以及非管理员没有「管理此流程」深链。
 */

const fetchMock = vi.fn();

beforeEach(() => {
  fetchMock.mockReset();
  vi.stubGlobal('fetch', fetchMock);
});

afterEach(() => {
  vi.unstubAllGlobals();
});

function quality(overrides: Partial<QualityWorkflow> = {}): QualityWorkflow {
  return {
    templateId: 'wf_01',
    templateName: '标准五段式研究',
    version: 4,
    versionId: 'v_01',
    source: 'published',
    adherence: 'partial',
    steps: { total: 8, started: 8, done: 6, skipped: 1 },
    gates: { total: 1, done: 1 },
    ...overrides,
  };
}

function outline(overrides: Partial<WorkflowOutline> = {}): WorkflowOutline {
  return {
    available: true,
    templateName: '标准五段式研究',
    version: 4,
    source: 'default',
    adherence: 'partial',
    counts: { steps: { total: 8, done: 6, skipped: 1 }, gates: { total: 1, done: 1 } },
    traceAvailable: true,
    steps: [
      { key: 'S1', title: '核对事实底座', outcome: 'done' },
      { key: 'S2', title: '技术面', outcome: 'skipped' },
      { key: 'S4', title: '估值口径核对', outcome: 'unseen' },
    ],
    gates: [{ key: 'G1', title: '检查点：口径与时点一致？', outcome: 'done' }],
    ...overrides,
  };
}

describe('OUTCOME_LABEL 文案纪律（C-V8 / R-W31）', () => {
  it('unseen 恒译「未观测到」，且整张表里没有「未执行」', () => {
    expect(OUTCOME_LABEL.unseen).toBe('未观测到');
    expect(Object.values(OUTCOME_LABEL).join('')).not.toContain('未执行');
  });
});

describe('WorkflowMeta（AC-V4 / V18）', () => {
  it('没有 quality.workflow ⇒ 什么都不渲染（旧报告不回填）', () => {
    renderWithMe(<WorkflowMeta workflow={null} reportId="r1" />, { me: GUEST });
    expect(screen.queryByTestId('workflow-meta')).toBeNull();
  });

  it('chip 显示模板名与版本，且先渲染报告自带 counts（不依赖请求）', async () => {
    fetchMock.mockResolvedValue(jsonResponse(outline()));
    renderWithMe(<WorkflowMeta workflow={quality()} reportId="r1" />, { me: GUEST });

    const meta = screen.getByTestId('workflow-meta');
    expect(meta).toHaveTextContent('标准五段式研究');
    expect(screen.getByTestId('wf-meta-counts')).toHaveTextContent('6/8');
  });

  it('traceAvailable=true ⇒ 逐步骤出现，unseen 渲染为「未观测到」', async () => {
    fetchMock.mockResolvedValue(jsonResponse(outline()));
    const { container } = renderWithMe(<WorkflowMeta workflow={quality()} reportId="r1" />, { me: GUEST });

    await waitFor(() => expect(screen.getByTestId('wf-meta-steps')).toBeInTheDocument());
    expect(screen.getByTestId('wf-meta-steps')).toHaveTextContent('未观测到');
    expect(container.textContent ?? '').not.toContain('未执行');
  });

  it('traceAvailable=false ⇒ 只显示计数 + 一行说明', async () => {
    fetchMock.mockResolvedValue(jsonResponse(outline({ traceAvailable: false, steps: [], gates: [] })));
    renderWithMe(<WorkflowMeta workflow={quality()} reportId="r1" />, { me: GUEST });

    await waitFor(() =>
      expect(screen.getByTestId('workflow-meta')).toHaveTextContent('逐步骤明细不可用'),
    );
    expect(screen.getByTestId('wf-meta-counts')).toBeInTheDocument();
    expect(screen.queryByTestId('wf-meta-steps')).toBeNull();
  });

  it('非管理员：DOM 里没有「管理此流程」深链', async () => {
    fetchMock.mockResolvedValue(jsonResponse(outline()));
    renderWithMe(<WorkflowMeta workflow={quality()} reportId="r1" />, { me: GUEST });

    await waitFor(() => expect(fetchMock).toHaveBeenCalled());
    expect(screen.queryByTestId('wf-meta-manage')).toBeNull();
  });

  it('管理员：深链指向 /admin/workflows/{templateId}', async () => {
    fetchMock.mockResolvedValue(jsonResponse(outline()));
    renderWithMe(<WorkflowMeta workflow={quality()} reportId="r1" isAdmin />, { me: GUEST });

    const link = await screen.findByTestId('wf-meta-manage');
    expect(link).toHaveAttribute('href', '/admin/workflows/wf_01');
  });

  it('没有 templateId 时管理员也不渲染死链', async () => {
    fetchMock.mockResolvedValue(jsonResponse(outline()));
    renderWithMe(<WorkflowMeta workflow={quality({ templateId: null })} reportId="r1" isAdmin />, { me: GUEST });

    await waitFor(() => expect(fetchMock).toHaveBeenCalled());
    expect(screen.queryByTestId('wf-meta-manage')).toBeNull();
  });

  it('明细请求失败 ⇒ 只留计数与一行说明，不弹红字', async () => {
    fetchMock.mockRejectedValue(new Error('boom'));
    renderWithMe(<WorkflowMeta workflow={quality()} reportId="r1" />, { me: GUEST });

    await waitFor(() => expect(screen.getByTestId('workflow-meta')).toHaveTextContent('逐步骤明细加载失败'));
    expect(screen.getByTestId('wf-meta-counts')).toBeInTheDocument();
  });
});
