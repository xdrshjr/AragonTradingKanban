import { screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { HealthCard } from '@/components/workflow/HealthCard';
import { copyWorkflow } from '@/lib/workflow/copy.workflow';
import type { WorkflowHealth } from '@/lib/workflow/effective';

import { makeClient, renderWithMe } from './authHarness';

/**
 * 迭代 3 / AC-V17（`workflow-entry-visibility` §11.3.7）：健康卡四格、小样本灰显、空库文案。
 * `adminApi.workflows.health()` 被整体 mock —— 这张卡只负责"把服务端聚合画出来"。
 */

const health = vi.fn();

vi.mock('@/lib/api.admin', () => ({
  adminApi: { workflows: { health: () => health() } },
}));

const t = copyWorkflow.health;

function view(overrides: Partial<WorkflowHealth> = {}): WorkflowHealth {
  return {
    enabled: true,
    default: { templateId: 'wf_01', templateName: '标准五段式研究', version: 4 },
    routes: [{ market: 'HK', templateName: '港股专用流程', version: 2 }],
    lastTrial: { status: 'succeeded', at: '2026-11-28T02:10:00Z', templateName: '标准五段式研究' },
    usage7d: { total: 12, fallback: 1, adherenceFull: 9, adherencePartial: 3 },
    sampleSufficient: true,
    ...overrides,
  };
}

beforeEach(() => {
  health.mockReset();
});

afterEach(() => {
  vi.clearAllMocks();
});

describe('HealthCard（AC-V17）', () => {
  it('四格齐全：默认 / 路由 / 最近试运行 / 近 7 天', async () => {
    health.mockResolvedValue(view());
    renderWithMe(<HealthCard />, { client: makeClient() });

    const card = await screen.findByTestId('wf-health');
    expect(card).toHaveTextContent('标准五段式研究');
    expect(card).toHaveTextContent('HK');
    expect(card).toHaveTextContent('港股专用流程');
    expect(card).toHaveTextContent('succeeded');
    expect(screen.getByTestId('wf-health-usage')).toHaveTextContent('12 次生成');
    expect(screen.getByTestId('wf-health-enabled')).toHaveTextContent(t.enabledOn);
  });

  it('小样本：灰显且**不出比例**，只说明样本不足', async () => {
    health.mockResolvedValue(
      view({ usage7d: { total: 2, fallback: 1, adherenceFull: 1, adherencePartial: 0 }, sampleSufficient: false }),
    );
    renderWithMe(<HealthCard />, { client: makeClient() });

    const usage = await screen.findByTestId('wf-health-usage');
    expect(usage).toHaveTextContent(t.smallSample);
    expect(usage.textContent ?? '').not.toContain('%');
    expect(usage.textContent ?? '').not.toContain('回退内置');
  });

  it('空库：没有默认 / 路由 / 试运行时的三条人话，且不报错', async () => {
    health.mockResolvedValue(view({ default: null, routes: [], lastTrial: null, usage7d: { total: 0, fallback: 0, adherenceFull: 0, adherencePartial: 0 }, sampleSufficient: false }));
    renderWithMe(<HealthCard />, { client: makeClient() });

    const card = await screen.findByTestId('wf-health');
    expect(card).toHaveTextContent(t.noDefault);
    expect(card).toHaveTextContent(t.noRoutes);
    expect(card).toHaveTextContent(t.noTrial);
  });

  it('关闭时说明"所有人都走内置流程"，而不是只把开关变灰', async () => {
    health.mockResolvedValue(view({ enabled: false }));
    renderWithMe(<HealthCard />, { client: makeClient() });

    await waitFor(() =>
      expect(screen.getByTestId('wf-health-enabled')).toHaveTextContent(t.enabledOff),
    );
  });

  it('请求失败：显示可重试的错误态，而不是空白卡片', async () => {
    health.mockRejectedValue(new Error('boom'));
    renderWithMe(<HealthCard />, { client: makeClient() });

    expect(await screen.findByText(t.loadFailed)).toBeInTheDocument();
  });
});
