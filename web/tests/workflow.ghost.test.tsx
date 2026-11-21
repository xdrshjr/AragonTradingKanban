import { act, render, screen } from '@testing-library/react';
import { afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';

import { useWorkflowStore } from '@/lib/workflow/store';
import type { WorkflowOp } from '@/lib/workflow/types';

import { makeWorkflowsApi, sampleDetail } from './workflowHarness';

const workflowsApi = vi.hoisted(() => ({}) as ReturnType<typeof makeWorkflowsApi>);
vi.mock('@/lib/api.admin', () => ({ adminApi: { workflows: workflowsApi } }));

beforeAll(async () => {
  await import('@/components/workflow/WorkflowCanvas');
}, 120_000);

beforeEach(() => {
  Object.assign(workflowsApi, makeWorkflowsApi());
  if (!('DOMMatrixReadOnly' in globalThis)) {
    class Matrix {
      m22 = 1;
      constructor(readonly transform = '') {}
    }
    (globalThis as unknown as Record<string, unknown>).DOMMatrixReadOnly = Matrix;
  }
  useWorkflowStore.getState().reset();
  useWorkflowStore.getState().load(sampleDetail());
});

afterEach(() => {
  useWorkflowStore.getState().reset();
});

async function renderCanvas() {
  const { default: WorkflowCanvas } = await import('@/components/workflow/WorkflowCanvas');
  return render(
    <div style={{ width: 1200, height: 800 }}>
      <WorkflowCanvas />
    </div>,
  );
}

const RENAME: WorkflowOp = { op: 'update_node', id: 'n_s2', expectRev: 1, patch: { title: '技术面（含量价）' } };
const REMOVE: WorkflowOp = { op: 'delete_node', id: 'n_s3', expectRev: 1 };

describe('画布叠加：评审预览与步骤热力', () => {
  it('ghost_preview_marks_changed_and_removed_nodes_with_text_and_leaves_the_draft_alone', async () => {
    await renderCanvas();
    await screen.findByTestId('wf-node-n_s2');
    const before = useWorkflowStore.getState().doc;
    act(() => useWorkflowStore.getState().setPreviewOps([RENAME, REMOVE]));
    expect(await screen.findByTestId('wf-preview-banner')).toHaveTextContent('正在预览 AI 建议');
    expect(screen.getByTestId('wf-node-n_s2')).toHaveTextContent('技术面（含量价）');
    expect(screen.getByTestId('wf-node-n_s2')).toHaveTextContent('修改');
    expect(screen.getByTestId('wf-node-n_s3')).toHaveTextContent('删除');
    expect(useWorkflowStore.getState().doc).toBe(before);
    expect(workflowsApi.ops).not.toHaveBeenCalled();

    act(() => screen.getByRole('button', { name: '退出预览' }).click());
    expect(screen.queryByTestId('wf-preview-banner')).not.toBeInTheDocument();
    expect(screen.getByTestId('wf-node-n_s2')).toHaveTextContent('技术面');
    expect(screen.getByTestId('wf-node-n_s2')).not.toHaveTextContent('含量价');
  });

  it('a_stale_preview_says_so_instead_of_rendering_a_wrong_graph', async () => {
    await renderCanvas();
    await screen.findByTestId('wf-node-n_s2');
    act(() => useWorkflowStore.getState().setPreviewOps([{ op: 'delete_node', id: 'n_gone', expectRev: 1 }]));
    expect(await screen.findByTestId('wf-preview-banner')).toHaveTextContent('预览已过期');
    expect(screen.queryByTestId('wf-ghost-removed')).not.toBeInTheDocument();
  });

  it('heat_badges_show_skip_counts_as_text_and_the_legend_appears', async () => {
    await renderCanvas();
    await screen.findByTestId('wf-node-n_s2');
    act(() =>
      useWorkflowStore.getState().setHeat({ n_s2: { level: 3, observed: 10, done: 6, skipped: 4, unseen: 0 } }),
    );
    const badge = await screen.findByTestId('wf-heat-badge');
    expect(badge).toHaveTextContent('跳过 4/10');
    expect(badge).toHaveAttribute('data-level', '3');
    expect(screen.getByTestId('wf-heat-legend')).toHaveTextContent('进度为观测，不是强制');
    act(() => useWorkflowStore.getState().setHeat(null));
    expect(screen.queryByTestId('wf-heat-badge')).not.toBeInTheDocument();
  });
});
