import { screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { EffectiveWorkflowChip, chipLabel } from '@/components/workflow/EffectiveWorkflowChip';
import type { EffectiveWorkflow } from '@/lib/workflow/effective';

import { GUEST, jsonResponse, renderWithMe } from './authHarness';

/**
 * 迭代 3 / AC-V1、V5、V6（`workflow-entry-visibility` §11.3.2.2）：
 * 生成前可见的「按『X vN』研究」芯片三态、Sheet 四段、失败静默降级 + `data-state`。
 */

const fetchMock = vi.fn();

beforeEach(() => {
  fetchMock.mockReset();
  vi.stubGlobal('fetch', fetchMock);
});

afterEach(() => {
  vi.unstubAllGlobals();
});

function effective(overrides: Partial<EffectiveWorkflow> = {}): EffectiveWorkflow {
  return {
    enabled: true,
    source: 'default',
    templateId: 'wf_01',
    templateName: '标准五段式研究',
    version: 4,
    market: null,
    label: '标准五段式研究 v4',
    steps: [
      { key: 'S1', title: '核对事实底座' },
      { key: 'S2', title: '技术面（最近 60 个交易日）' },
    ],
    gates: [{ key: 'G1', title: '检查点：口径与时点一致？' }],
    estimatedMinutes: 30,
    ...overrides,
  };
}

/** 一次成功响应就够了：芯片只请求一次（`staleTime` 内不重拉）。 */
function stubOnce(body: EffectiveWorkflow) {
  fetchMock.mockResolvedValueOnce(jsonResponse(body));
}

describe('chipLabel 三态（AC-V5 / V6）', () => {
  it('有模板 ⇒ 用服务端拼好的 label（含市场后缀，前端不再拼）', () => {
    expect(chipLabel(effective({ label: '港股专用流程 v2 · 港股', source: 'route', market: 'HK' }))).toBe(
      '港股专用流程 v2 · 港股',
    );
  });

  it('enabled=false ⇒ 文案含「已关闭」', () => {
    const label = chipLabel(effective({ enabled: false, label: '按内置研究流程（流程图谱已关闭）' }));
    expect(label).toContain('已关闭');
  });

  it('没有模板名 ⇒ 退回「按内置研究流程」', () => {
    expect(chipLabel(effective({ templateName: null, label: '按内置研究流程' }))).toBe('按内置研究流程');
  });

  it('还没有数据 ⇒ 不渲染空字符串', () => {
    expect(chipLabel(undefined)).toBe('按内置研究流程');
  });
});

describe('EffectiveWorkflowChip（AC-V1）', () => {
  it('渲染 data-testid 且文案含生效模板名', async () => {
    stubOnce(effective());
    renderWithMe(<EffectiveWorkflowChip symbol="600519.SH" />, { me: GUEST });

    const chip = await screen.findByTestId('wf-effective-chip');
    expect(chip).toHaveAttribute('aria-haspopup', 'dialog');
    // 数据落地前先渲染骨架文案（`按内置研究流程`），落地后换成服务端拼好的 label。
    await waitFor(() => expect(chip).toHaveTextContent('标准五段式研究 v4'));
    expect(chip).toHaveAttribute('data-state', 'ready');
  });

  it('点击打开只读概览：一句话 + 步骤 + 检查点 + 脚注（四段）', async () => {
    stubOnce(effective());
    renderWithMe(<EffectiveWorkflowChip symbol="600519.SH" />, { me: GUEST });

    await userEvent.click(await screen.findByTestId('wf-effective-chip'));

    expect(await screen.findByTestId('wf-outline-summary')).toHaveTextContent('本次按「标准五段式研究」第 4 版研究');
    expect(screen.getAllByTestId('wf-outline-step')).toHaveLength(2);
    expect(screen.getByTestId('wf-outline-gate')).toHaveTextContent('检查点：口径与时点一致？');
    expect(screen.getByTestId('wf-outline-footnote')).toHaveTextContent('预计 30 分钟');
  });

  it('estimatedMinutes=null ⇒ 整句「预计 N 分钟」不出现（RV3-3，绝不显示 0）', async () => {
    stubOnce(effective({ estimatedMinutes: null }));
    renderWithMe(<EffectiveWorkflowChip symbol="600519.SH" />, { me: GUEST });

    await userEvent.click(await screen.findByTestId('wf-effective-chip'));
    const footnote = await screen.findByTestId('wf-outline-footnote');
    expect(footnote).not.toHaveTextContent('预计');
    expect(footnote).not.toHaveTextContent('0 分钟');
  });

  it('非管理员不渲染「管理此流程」死链', async () => {
    stubOnce(effective());
    renderWithMe(<EffectiveWorkflowChip symbol="600519.SH" />, { me: GUEST });

    await userEvent.click(await screen.findByTestId('wf-effective-chip'));
    await screen.findByTestId('wf-outline-summary');
    expect(screen.queryByTestId('wf-outline-manage')).toBeNull();
  });

  it('管理员看到「管理此流程」并指向模板编辑器', async () => {
    stubOnce(effective());
    renderWithMe(<EffectiveWorkflowChip symbol="600519.SH" isAdmin />, { me: GUEST });

    await userEvent.click(await screen.findByTestId('wf-effective-chip'));
    const link = await screen.findByTestId('wf-outline-manage');
    expect(link).toHaveAttribute('href', '/admin/workflows/wf_01');
  });

  it('请求失败 ⇒ 静默降级为内置文案，但 data-state="error" 让验收看得见', async () => {
    fetchMock.mockRejectedValueOnce(new Error('boom'));
    renderWithMe(<EffectiveWorkflowChip symbol="600519.SH" />, { me: GUEST });

    await waitFor(() => expect(screen.getByTestId('wf-effective-chip')).toHaveAttribute('data-state', 'error'));
    expect(screen.getByTestId('wf-effective-chip')).toHaveTextContent('按内置研究流程');
  });
});
