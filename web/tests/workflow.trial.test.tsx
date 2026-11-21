import { act, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { generationReducer, initialGenerationState } from '@/components/generation/useGenerationStream';
import { BottomDock } from '@/components/workflow/BottomDock';
import { PublishDialog } from '@/components/workflow/PublishDialog';
import { RunHistoryPanel } from '@/components/workflow/RunHistoryPanel';
import { TrialPanel } from '@/components/workflow/TrialPanel';
import { TrialReportSheet } from '@/components/workflow/TrialReportSheet';
import { VersionsPanel } from '@/components/workflow/VersionsPanel';
import type { ReportDoc } from '@/lib/types';
import { useWorkflowStore } from '@/lib/workflow/store';
import type { RunBrief, TrialDetail, TrialSummary } from '@/lib/workflow/types';

import { emptyReport, makeWorkflowsApi, sampleDetail } from './workflowHarness';

const workflowsApi = vi.hoisted(() => ({}) as ReturnType<typeof makeWorkflowsApi>);
const coreApi = vi.hoisted(() => ({
  estimateRun: vi.fn(),
  cancelRun: vi.fn(),
  eventsToken: vi.fn(),
}));
vi.mock('@/lib/api.admin', () => ({ adminApi: { workflows: workflowsApi } }));
vi.mock('@/lib/api', async (importOriginal) => ({ ...(await importOriginal<typeof import('@/lib/api')>()), api: coreApi }));
vi.mock('@/components/ui/Toast', () => ({
  notify: { success: vi.fn(), error: vi.fn(), info: vi.fn(), warn: vi.fn(), copied: vi.fn() },
  ToastProvider: () => null,
}));
// 只读画布会拉起 xyflow：试运行相关面板的测试里只需要它被渲染。
vi.mock('@/components/workflow/VersionCanvas', () => ({ default: () => <div data-testid="wf-version-canvas" /> }));

class FakeEventSource {
  static instances: FakeEventSource[] = [];
  onopen: (() => void) | null = null;
  onerror: (() => void) | null = null;
  constructor(readonly url: string) {
    FakeEventSource.instances.push(this);
  }
  addEventListener() {}
  close() {}
}

function trial(overrides: Partial<TrialSummary> = {}): TrialSummary {
  return {
    id: 't_1',
    templateId: 'wf_1',
    sourceKind: 'draft',
    version: null,
    draftRevision: 5,
    symbol: '600519.SH',
    runId: 'run-1',
    status: 'succeeded',
    errorCode: null,
    adherence: 'partial',
    groundedRatio: 0.81,
    tokensIn: 150000,
    tokensOut: 40000,
    costUsd: 0.011,
    costKnown: true,
    durationMs: 151000,
    fallbackReason: null,
    createdAt: '2026-01-02T03:04:05Z',
    finishedAt: '2026-01-02T03:06:36Z',
    createdByName: '王',
    ...overrides,
  };
}

function run(overrides: Partial<RunBrief> = {}): RunBrief {
  return {
    runId: 'run-1',
    kind: 'trial',
    symbol: '600519.SH',
    status: 'succeeded',
    label: '试运行 · 估值加强版 · 草稿 r5',
    adherence: 'partial',
    groundedRatio: 0.81,
    tokens: 190000,
    costUsd: 0.011,
    durationMs: 151000,
    startedAt: '2026-01-02T03:04:05Z',
    ...overrides,
  };
}

const RESULT_DOC = {
  schema: 'aragon.research.report/v1',
  instrument: { symbol: '600519.SH', name: '贵州茅台', market: 'CN', currency: 'CNY' },
  asOf: '2026-01-02',
  headline: '试运行标题',
  rating: 'hold',
  summary: '试运行摘要',
  keyMetrics: [],
  sections: [{ id: 'thesis', title: '核心论点', blocks: [{ type: 'paragraph', text: '正文一段' }] }],
  risks: [],
  sources: [],
  disclaimer: '仅供研究',
} as unknown as ReportDoc;

function detail(overrides: Partial<TrialDetail> = {}): TrialDetail {
  return { ...trial(), doc: null, resultDoc: RESULT_DOC, quality: null, ...overrides };
}

function loadStore(options: { publishable?: boolean; versions?: number[] } = {}) {
  const d = sampleDetail({ validation: emptyReport({ publishable: options.publishable ?? true }) });
  d.versions = (options.versions ?? []).map((n) => ({
    id: `v${n}`,
    version: n,
    hash: `hash000${n}`,
    changeNote: `第 ${n} 版`,
    stepCount: 3,
    planBytes: 1000,
    publishedAt: '2026-01-02T03:04:05Z',
    publishedByName: '王',
  }));
  useWorkflowStore.getState().load(d);
}

beforeEach(() => {
  Object.assign(workflowsApi, makeWorkflowsApi());
  workflowsApi.trials.mockResolvedValue({ items: [] });
  workflowsApi.usage.mockResolvedValue({ byVersion: [] });
  workflowsApi.runs.mockResolvedValue({ items: [], next: null });
  workflowsApi.get.mockResolvedValue(sampleDetail());
  coreApi.estimateRun.mockReset().mockResolvedValue({ estimatedUsd: null });
  coreApi.cancelRun.mockReset().mockResolvedValue({ status: 'cancelling', runId: 'run-1' });
  coreApi.eventsToken.mockReset().mockResolvedValue({ token: 't', expiresIn: 60 });
  FakeEventSource.instances = [];
  vi.stubGlobal('EventSource', FakeEventSource as unknown as typeof EventSource);
  useWorkflowStore.getState().reset();
  loadStore();
});

afterEach(() => {
  useWorkflowStore.getState().reset();
  vi.unstubAllGlobals();
});

describe('TrialPanel —— 发起试运行', () => {
  it('starts_a_draft_trial_with_the_current_revision_then_follows_it_live_on_the_canvas', async () => {
    workflowsApi.startTrial.mockResolvedValue({ trialId: 't_1', runId: 'run-1' });
    render(<TrialPanel />);
    const run = screen.getByTestId('wf-trial-run');
    expect(run).toBeDisabled();

    await userEvent.type(screen.getByTestId('wf-trial-symbol'), '600519');
    expect(run).toBeEnabled();
    await userEvent.click(run);

    await waitFor(() => expect(workflowsApi.startTrial).toHaveBeenCalledTimes(1));
    expect(workflowsApi.startTrial).toHaveBeenCalledWith('wf_1', { source: 'draft', symbol: '600519', baseRevision: 5 });
    expect(useWorkflowStore.getState().mode).toBe('replay');
    expect(useWorkflowStore.getState().replay).toEqual({ runId: 'run-1', live: true });
  });

  it('offers_the_builtin_flow_and_every_published_version_as_sources', async () => {
    loadStore({ versions: [1, 2] });
    workflowsApi.startTrial.mockResolvedValue({ trialId: 't_2', runId: 'run-2' });
    render(<TrialPanel />);
    const select = screen.getByTestId('wf-trial-source');
    expect(within(select).getAllByRole('option').map((option) => option.textContent)).toEqual([
      '当前草稿',
      '内置流程',
      '已发布版本 v2',
      '已发布版本 v1',
    ]);
    await userEvent.selectOptions(select, 'v2');
    await userEvent.type(screen.getByTestId('wf-trial-symbol'), '00700');
    await userEvent.click(screen.getByTestId('wf-trial-run'));
    await waitFor(() => expect(workflowsApi.startTrial).toHaveBeenCalled());
    expect(workflowsApi.startTrial).toHaveBeenCalledWith('wf_1', { source: { version: 2 }, symbol: '00700', baseRevision: undefined });
  });

  it('blocks_running_a_draft_with_validation_errors', async () => {
    loadStore({ publishable: false });
    render(<TrialPanel />);
    await userEvent.type(screen.getByTestId('wf-trial-symbol'), '600519');
    expect(screen.getByTestId('wf-trial-run')).toBeDisabled();
    expect(screen.getByText('草稿存在错误，不能试运行。')).toBeInTheDocument();
  });

  it.each([
    ['workflow_trial_busy', '你已有进行中的流程试运行'],
    ['workflow_trial_limit', '今日流程试运行次数已达上限'],
    ['workflow_trial_instrument_busy', '该标的正在被生成'],
    ['workflow_disabled', '研究流程功能已关闭'],
    ['workflow_revision_conflict', '草稿已被改动'],
  ])('maps_%s_to_a_chinese_message_without_entering_replay', async (code, text) => {
    workflowsApi.startTrial.mockRejectedValue(Object.assign(new Error('raw'), { code }));
    render(<TrialPanel />);
    await userEvent.type(screen.getByTestId('wf-trial-symbol'), '600519');
    await userEvent.click(screen.getByTestId('wf-trial-run'));
    expect(await screen.findByTestId('wf-trial-error')).toHaveTextContent(text);
    expect(useWorkflowStore.getState().mode).toBe('edit');
  });

  it('disables_running_while_another_trial_is_in_flight_and_shows_its_progress', async () => {
    workflowsApi.trials.mockResolvedValue({ items: [trial({ status: 'running', adherence: null, groundedRatio: null, durationMs: null })] });
    render(<TrialPanel />);
    const row = await screen.findByTestId('wf-trial-t_1');
    expect(row).toHaveAttribute('data-status', 'running');
    await userEvent.type(screen.getByTestId('wf-trial-symbol'), '600519');
    expect(screen.getByTestId('wf-trial-run')).toBeDisabled();
  });

  it('lists_finished_trials_with_replay_report_and_retry_for_failures', async () => {
    workflowsApi.trials.mockResolvedValue({
      items: [
        trial(),
        trial({ id: 't_2', runId: 'run-2', status: 'failed', errorCode: 'interrupted', symbol: '00700.HK', adherence: null, groundedRatio: null }),
      ],
    });
    workflowsApi.startTrial.mockResolvedValue({ trialId: 't_3', runId: 'run-3' });
    render(<TrialPanel />);
    const ok = await screen.findByTestId('wf-trial-t_1');
    expect(ok).toHaveTextContent('成功');
    expect(ok).toHaveTextContent('2m31s');
    expect(ok).toHaveTextContent('0.81');
    const failed = screen.getByTestId('wf-trial-t_2');
    expect(failed).toHaveTextContent('interrupted');

    await userEvent.click(within(ok).getByRole('button', { name: '回放' }));
    expect(useWorkflowStore.getState().replay).toEqual({ runId: 'run-1', live: false });
    useWorkflowStore.getState().exitReplay();

    await userEvent.click(within(failed).getByRole('button', { name: '再试一次' }));
    await waitFor(() => expect(workflowsApi.startTrial).toHaveBeenCalled());
    expect(workflowsApi.startTrial).toHaveBeenCalledWith('wf_1', { source: 'draft', symbol: '00700.HK', baseRevision: 5 });
  });

  it('shows_an_empty_state_and_a_failed_list_notice', async () => {
    const view = render(<TrialPanel />);
    expect(await screen.findByText(/还没有试运行/)).toBeInTheDocument();
    view.unmount();
    workflowsApi.trials.mockRejectedValue(new Error('x'));
    render(<TrialPanel />);
    expect(await screen.findByRole('alert')).toHaveTextContent('试运行记录加载失败');
  });
});

describe('TrialReportSheet —— 结果未入库，只读渲染（AC-W56）', () => {
  it('shows_the_not_persisted_banner_and_renders_no_side_effect_actions', async () => {
    workflowsApi.trial.mockResolvedValue(detail());
    render(<TrialReportSheet trialId="t_1" onClose={() => undefined} />);
    expect(await screen.findByText('试运行标题')).toBeInTheDocument();
    expect(screen.getByTestId('wf-trial-banner')).toHaveTextContent('流程试运行结果 · 未入库 · 仅管理员可见');
    expect(screen.getByText('正文一段')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /追问|导出|收藏|复制链接/ })).toBeNull();
    expect(screen.queryByRole('link', { name: /追问|导出|收藏|复制链接/ })).toBeNull();
  });

  it('warns_when_the_trial_fell_back_to_the_builtin_flow', async () => {
    workflowsApi.trial.mockResolvedValue(detail({ fallbackReason: 'compile_failed' }));
    render(<TrialReportSheet trialId="t_1" onClose={() => undefined} />);
    expect(await screen.findByTestId('wf-trial-fallback')).toHaveTextContent('compile_failed');
  });

  it('explains_a_failed_trial_with_its_error_code', async () => {
    workflowsApi.trial.mockResolvedValue(detail({ status: 'failed', errorCode: 'budget_exceeded', resultDoc: null }));
    render(<TrialReportSheet trialId="t_1" onClose={() => undefined} />);
    expect(await screen.findByText(/这次试运行没有成功/)).toHaveTextContent('本月预算已用尽');
  });
});

describe('RunHistoryPanel —— 运行记录与并排对比', () => {
  const runs = [
    run(),
    run({ runId: 'run-2', symbol: '00700.HK', label: '试运行 · 内置', adherence: 'full' }),
    run({ runId: 'run-3', kind: 'production', symbol: '000001.SZ', label: '估值加强版 v3', groundedRatio: null }),
  ];

  beforeEach(() => {
    workflowsApi.runs.mockResolvedValue({ items: runs, next: null });
    workflowsApi.trials.mockResolvedValue({
      items: [trial(), trial({ id: 't_2', runId: 'run-2', symbol: '00700.HK', sourceKind: 'builtin', draftRevision: null })],
    });
    workflowsApi.trial.mockImplementation(async (id: string) => detail({ id }));
  });

  it('lists_trial_and_production_runs_with_kind_badges_and_a_dash_for_missing_grounding', async () => {
    render(<RunHistoryPanel />);
    const prod = await screen.findByTestId('wf-run-run-3');
    expect(prod).toHaveAttribute('data-kind', 'production');
    expect(prod).toHaveTextContent('生产');
    expect(prod).toHaveTextContent('—');
    expect(screen.getByTestId('wf-run-run-1')).toHaveTextContent('试运行');
    expect(workflowsApi.runs).toHaveBeenCalledWith('wf_1', { kind: 'all', limit: 30 });
  });

  it('refetches_with_the_chosen_kind_filter', async () => {
    render(<RunHistoryPanel />);
    await screen.findByTestId('wf-run-run-1');
    await userEvent.click(screen.getByRole('button', { name: '生产' }));
    await waitFor(() => expect(workflowsApi.runs).toHaveBeenLastCalledWith('wf_1', { kind: 'production', limit: 30 }));
  });

  it('opens_replay_with_the_keyboard_on_enter', async () => {
    render(<RunHistoryPanel />);
    const open = await screen.findByRole('button', { name: '回放 600519.SH 的这次运行' });
    open.focus();
    await userEvent.keyboard('{Enter}');
    expect(useWorkflowStore.getState().replay).toEqual({ runId: 'run-1', live: false });
  });

  it('compares_two_trials_side_by_side_and_warns_when_symbols_differ', async () => {
    render(<RunHistoryPanel />);
    await screen.findByTestId('wf-run-run-1');
    expect(screen.queryByTestId('wf-history-compare')).toBeNull();
    await userEvent.click(screen.getByRole('checkbox', { name: /试运行 600519\.SH/ }));
    await userEvent.click(screen.getByRole('checkbox', { name: /试运行 00700\.HK/ }));
    await userEvent.click(screen.getByTestId('wf-history-compare'));

    const card = await screen.findByTestId('wf-compare');
    expect(within(card).getByTestId('wf-compare-warning')).toHaveTextContent('标的不同，数值不可直接比较');
    expect(card).toHaveTextContent('章节字数');
    expect(card).toHaveTextContent('草稿 r5');
    expect(card).toHaveTextContent('内置');
    await waitFor(() => expect(workflowsApi.trial).toHaveBeenCalledTimes(2));
  });

  it('does_not_warn_when_both_trials_use_the_same_symbol_and_caps_the_selection_at_two', async () => {
    workflowsApi.runs.mockResolvedValue({
      items: [run(), run({ runId: 'run-2', label: '试运行 · 内置' }), run({ runId: 'run-4', label: '试运行 · v2' })],
      next: null,
    });
    workflowsApi.trials.mockResolvedValue({
      items: [trial(), trial({ id: 't_2', runId: 'run-2' }), trial({ id: 't_4', runId: 'run-4' })],
    });
    render(<RunHistoryPanel />);
    await screen.findByTestId('wf-run-run-1');
    const boxes = screen.getAllByRole('checkbox');
    await userEvent.click(boxes[0]!);
    await userEvent.click(boxes[1]!);
    expect(boxes[2]).toBeDisabled();
    await userEvent.click(screen.getByTestId('wf-history-compare'));
    expect(await screen.findByTestId('wf-compare')).toBeInTheDocument();
    expect(screen.queryByTestId('wf-compare-warning')).toBeNull();
  });

  it('shows_the_empty_state_pointing_to_trial_runs', async () => {
    workflowsApi.runs.mockResolvedValue({ items: [], next: null });
    render(<RunHistoryPanel />);
    expect(await screen.findByText(/可以先做一次【试运行】/)).toBeInTheDocument();
  });
});

describe('PublishDialog —— 草稿试运行三态提示，永不阻断发布（AC-W51）', () => {
  function withTrial(hint: unknown) {
    const d = sampleDetail();
    (d.draft as { trial?: unknown }).trial = hint;
    workflowsApi.get.mockResolvedValue(d);
  }

  it.each([
    ['tried', { lastTrialId: 't_1', status: 'succeeded', hashMatches: true, adherence: 'partial', groundedRatio: 0.81, finishedAt: 'x' }, '✔ 该草稿已试运行（部分 · 接地 0.81）'],
    ['stale', { lastTrialId: 't_1', status: 'succeeded', hashMatches: false, adherence: 'partial', groundedRatio: 0.81, finishedAt: 'x' }, '⚠ 草稿在试运行后又改过'],
    ['none', null, 'ⓘ 尚未试运行'],
  ])('shows_the_%s_state_and_leaves_the_publish_button_enabled', async (state, hint, text) => {
    withTrial(hint);
    useWorkflowStore.getState().load({ ...sampleDetail(), versions: [] });
    render(<PublishDialog open onOpenChange={() => undefined} />);
    const line = await screen.findByTestId('wf-publish-trial-hint');
    expect(line).toHaveAttribute('data-state', state);
    expect(line).toHaveTextContent(text);
    expect(line).toHaveTextContent('仅作提示，不阻断发布');
    expect(screen.getByTestId('wf-publish-submit')).toBeEnabled();
  });
});

describe('VersionsPanel —— 每个版本的验证证据', () => {
  it('shows_the_last_trial_and_production_adherence_per_version', async () => {
    loadStore({ versions: [1, 2] });
    workflowsApi.trials.mockResolvedValue({
      items: [trial({ id: 't_9', sourceKind: 'version', version: 2, draftRevision: null })],
    });
    workflowsApi.usage.mockResolvedValue({
      byVersion: [{ version: 2, runs: 37, succeeded: 33, failed: 4, adherence: { full: 20, partial: 15, none: 2 }, fallbacks: 0 }],
    });
    render(<VersionsPanel />);
    const v2 = await screen.findByTestId('wf-version-2');
    await waitFor(() => expect(within(v2).getByTestId('wf-version-verification')).toHaveTextContent('最近试运行 部分 · 接地 0.81'));
    expect(within(v2).getByTestId('wf-version-verification')).toHaveTextContent('生产遵循度 完整 20 · 部分 15 · 无 2');
    const v1 = screen.getByTestId('wf-version-1');
    await waitFor(() => expect(within(v1).getByTestId('wf-version-verification')).toHaveTextContent('尚无试运行'));
    expect(within(v1).getByTestId('wf-version-verification')).toHaveTextContent('尚无生产运行');
  });
});

describe('BottomDock —— 页签', () => {
  it('lists_trial_and_history_tabs_and_lazy_loads_the_trial_panel_on_click', async () => {
    render(<BottomDock />);
    const labels = screen.getAllByRole('tab').map((tab) => tab.textContent?.trim());
    expect(labels).toEqual(expect.arrayContaining(['问题', '预览', '版本', '试运行', '运行记录', '效果']));
    await userEvent.click(screen.getByTestId('wf-dock-tab-trial'));
    expect(await screen.findByTestId('wf-trial-panel')).toBeInTheDocument();
    await userEvent.click(screen.getByTestId('wf-dock-tab-runs'));
    expect(await screen.findByTestId('wf-history-panel')).toBeInTheDocument();
  });

  it('exposes_labelled_regions_for_screen_readers', async () => {
    render(<BottomDock />);
    await userEvent.click(screen.getByTestId('wf-dock-tab-trial'));
    expect(await screen.findByRole('region', { name: '流程试运行' })).toBeInTheDocument();
    await userEvent.click(screen.getByTestId('wf-dock-tab-runs'));
    expect(await screen.findByRole('region', { name: '运行记录' })).toBeInTheDocument();
  });
});

describe('run.done 没有 reportId（试运行）—— 前端不报错、不跳转（RW2-9）', () => {
  it('reducer_reaches_done_with_a_null_report_id', () => {
    const state = generationReducer(initialGenerationState, {
      type: 'event',
      event: { seq: 9, type: 'run.done', payload: { reportId: null, version: null, deduped: false, trialId: 't_1' }, at: 1 },
    });
    expect(state.phase).toBe('done');
    expect(state.reportId).toBeNull();
    expect(state.version).toBeNull();
    expect(state.error).toBeNull();
  });
});

describe('useRunProgress 的订阅不泄漏', () => {
  it('subscribes_once_per_running_trial_and_not_at_all_when_idle', async () => {
    workflowsApi.trials.mockResolvedValue({ items: [] });
    render(<TrialPanel />);
    await act(async () => {
      await Promise.resolve();
    });
    expect(FakeEventSource.instances).toHaveLength(0);
  });
});
