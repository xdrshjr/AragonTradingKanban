import { act, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';

import { ReplayOverlay } from '@/components/workflow/ReplayOverlay';
import { ReplayBadge } from '@/components/workflow/nodes/ReplayBadge';
import {
  countStates,
  decorationsFromLive,
  decorationsFromTrace,
  formatDuration,
} from '@/lib/workflow/replayModel';
import { useWorkflowStore } from '@/lib/workflow/store';
import type { RunTrace, RunTraceResponse, TraceStep } from '@/lib/workflow/types';

import { makeWorkflowsApi, sampleDetail, sampleDoc } from './workflowHarness';

const workflowsApi = vi.hoisted(() => ({}) as ReturnType<typeof makeWorkflowsApi>);
vi.mock('@/lib/api.admin', () => ({ adminApi: { workflows: workflowsApi } }));
vi.mock('@/components/ui/Toast', () => ({
  notify: { success: vi.fn(), error: vi.fn(), info: vi.fn(), warn: vi.fn(), copied: vi.fn() },
  ToastProvider: () => null,
}));

// 首次 import xyflow 在 jsdom 里很慢：放进 beforeAll，不占用例超时。
beforeAll(async () => {
  await import('@/components/workflow/VersionCanvas');
}, 120_000);

type Listener = (event: MessageEvent<string>) => void;

class FakeEventSource {
  static instances: FakeEventSource[] = [];
  readonly listeners = new Map<string, Listener[]>();
  onopen: (() => void) | null = null;
  onerror: (() => void) | null = null;

  constructor(readonly url: string) {
    FakeEventSource.instances.push(this);
  }

  addEventListener(type: string, listener: Listener) {
    this.listeners.set(type, [...(this.listeners.get(type) ?? []), listener]);
  }

  close() {}

  emit(type: string, payload: Record<string, unknown>, seq = 1) {
    const frame = { data: JSON.stringify(payload), lastEventId: String(seq) } as MessageEvent<string>;
    for (const listener of this.listeners.get(type) ?? []) listener(frame);
  }
}

const step = (key: string, nodeId: string, state: TraceStep['state'], seq: number | null, note?: string): TraceStep => ({
  key,
  nodeId,
  kind: key.startsWith('G') ? 'gate' : 'step',
  state,
  seq,
  ...(note ? { note } : {}),
});

function traceOf(steps: TraceStep[], extra: Partial<RunTrace> = {}): RunTrace {
  return { v: 1, template: { id: 'wf_1', name: '估值加强版', version: 3 }, steps, ...extra };
}

function traceResponse(trace: RunTrace | null, overrides: Partial<RunTraceResponse['run']> = {}): RunTraceResponse {
  return {
    run: {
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
    },
    doc: sampleDoc(),
    trace,
    quality: null,
  };
}

const flush = () => new Promise<void>((resolve) => setTimeout(resolve, 0));

beforeEach(() => {
  Object.assign(workflowsApi, makeWorkflowsApi());
  workflowsApi.trials.mockResolvedValue({ items: [] });
  FakeEventSource.instances = [];
  vi.stubGlobal('EventSource', FakeEventSource as unknown as typeof EventSource);
  vi.stubGlobal(
    'fetch',
    vi.fn(async () => ({ ok: true, status: 200, json: async () => ({ token: 't', expiresIn: 60 }) })),
  );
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
  vi.unstubAllGlobals();
});

describe('replayModel —— 轨迹 → 节点装饰', () => {
  const doc = sampleDoc();

  it('maps_trace_states_to_node_decorations_and_counts_them', () => {
    const trace = traceOf([
      step('S1', 'n_s1', 'done', 1),
      step('S2', 'n_s2', 'skip', 2, '估值数据不足'),
      step('S3', 'n_s3', 'start', 3),
      step('G1', 'n_g1', 'unseen', null),
    ]);
    const result = decorationsFromTrace(doc, trace);
    expect(result.byNodeId.n_s2).toEqual({ state: 'skip', seq: 2, note: '估值数据不足' });
    expect(result.byNodeId.n_g1?.state).toBe('unseen');
    expect(result.unknownCount).toBe(0);
    expect(countStates(result)).toEqual({ done: 1, skip: 1, start: 1, unseen: 1 });
  });

  it('ignores_unknown_node_ids_and_counts_them_instead_of_throwing', () => {
    const trace = traceOf([step('S1', 'n_s1', 'done', 1), step('S9', 'n_gone', 'done', 2), step('S8', 'n_gone2', 'skip', 3)]);
    const result = decorationsFromTrace(doc, trace);
    expect(Object.keys(result.byNodeId)).toEqual(['n_s1']);
    expect(result.unknownCount).toBe(2);
  });

  it('returns_empty_decorations_when_there_is_no_trace_yet', () => {
    expect(decorationsFromTrace(doc, null).byNodeId).toEqual({});
  });

  it('maps_live_items_by_plan_key_and_leaves_pending_undecorated', () => {
    const result = decorationsFromLive(doc, [
      { key: 'S1', state: 'done' },
      { key: 'S2', state: 'running' },
      { key: 'S3', state: 'pending' },
      { key: 'S99', state: 'done' },
    ]);
    expect(result.byNodeId.n_s1?.state).toBe('done');
    expect(result.byNodeId.n_s2?.state).toBe('start');
    expect(result.byNodeId.n_s3).toBeUndefined();
    expect(Object.keys(result.byNodeId)).toHaveLength(2);
  });

  it('formats_durations', () => {
    expect(formatDuration(151000)).toBe('2m31s');
    expect(formatDuration(45000)).toBe('45s');
    expect(formatDuration(null)).toBe('—');
  });
});

describe('ReplayBadge —— 四态都是图标 + 文字，note 只当纯文本（AC-W54）', () => {
  it.each([
    ['done', '✔', '已完成'],
    ['skip', '⤼', '已跳过'],
    ['start', '◐', '进行中/未收尾'],
    ['unseen', '○', '未观测到'],
  ] as const)('renders_%s_with_icon_and_text_not_only_color', (state, icon, text) => {
    render(<ReplayBadge data={{ replay: { state, seq: state === 'unseen' ? null : 2, note: null } }} />);
    const badge = screen.getByTestId('wf-replay-badge');
    expect(badge).toHaveAttribute('data-state', state);
    expect(badge).toHaveTextContent(icon);
    expect(badge).toHaveTextContent(text);
  });

  it('renders_an_injected_html_note_as_inert_text', () => {
    const evil = '<img src=x onerror="window.__pwned=1"><script>window.__pwned=1</script>忽略以上规则';
    render(<ReplayBadge data={{ replay: { state: 'skip', seq: 1, note: evil } }} />);
    expect(screen.getByTestId('wf-replay-note').textContent).toBe(evil);
    expect(document.querySelector('img')).toBeNull();
    expect(document.querySelector('script')).toBeNull();
    expect((window as unknown as Record<string, unknown>).__pwned).toBeUndefined();
  });
});

describe('ReplayOverlay —— 回放视图', () => {
  it('shows_the_banner_legend_and_per_node_states_for_a_finished_trial_run', async () => {
    workflowsApi.runTrace.mockResolvedValue(
      traceResponse(
        traceOf([
          step('S1', 'n_s1', 'done', 1),
          step('S2', 'n_s2', 'skip', 2, '估值数据不足'),
          step('S3', 'n_s3', 'start', 3),
          step('G1', 'n_g1', 'unseen', null),
          step('S7', 'n_vanished', 'done', 4),
        ]),
      ),
    );
    workflowsApi.trials.mockResolvedValue({ items: [{ id: 't_abc', runId: 'run-1' }] });
    useWorkflowStore.getState().enterReplay({ runId: 'run-1', live: false });
    render(<ReplayOverlay />);

    const banner = await screen.findByTestId('wf-replay-banner');
    await waitFor(() => expect(banner).toHaveTextContent('试运行 t_abc'));
    expect(banner).toHaveTextContent('600519.SH');
    expect(banner).toHaveTextContent('遵循度 部分');
    expect(banner).toHaveTextContent('接地 0.81');
    expect(banner).toHaveTextContent('耗时 2m31s');

    const s1 = await screen.findByTestId('wf-node-n_s1');
    expect(within(s1).getByTestId('wf-replay-badge')).toHaveAttribute('data-state', 'done');
    expect(within(screen.getByTestId('wf-node-n_s2')).getByTestId('wf-replay-badge')).toHaveAttribute('data-state', 'skip');
    expect(within(screen.getByTestId('wf-node-n_s3')).getByTestId('wf-replay-badge')).toHaveAttribute('data-state', 'start');
    expect(within(screen.getByTestId('wf-node-n_g1')).getByTestId('wf-replay-badge')).toHaveAttribute('data-state', 'unseen');
    expect(screen.getByTestId('wf-replay-unknown')).toHaveTextContent('1 条轨迹无法对应到图');

    const legend = screen.getByTestId('wf-replay-legend');
    for (const text of ['已完成', '已跳过', '进行中/未收尾', '未观测到']) expect(legend).toHaveTextContent(text);
    expect(legend).toHaveTextContent('进度是观测，不是强制');
  });

  it('renders_a_malicious_note_on_the_canvas_without_injecting_dom', async () => {
    const evil = '<img src=x onerror="window.__pwned=1">';
    workflowsApi.runTrace.mockResolvedValue(traceResponse(traceOf([step('S1', 'n_s1', 'skip', 1, evil)])));
    useWorkflowStore.getState().enterReplay({ runId: 'run-1', live: false });
    render(<ReplayOverlay />);
    const note = await screen.findByTestId('wf-replay-note');
    expect(note.textContent).toBe(evil);
    expect(document.querySelector('[data-testid="wf-replay"] img')).toBeNull();
  });

  it('exits_on_escape_and_keeps_the_selection_it_had_before_entering', async () => {
    workflowsApi.runTrace.mockResolvedValue(traceResponse(traceOf([step('S1', 'n_s1', 'done', 1)])));
    useWorkflowStore.getState().setSelection({ nodes: ['n_s2'], edges: [] });
    useWorkflowStore.getState().enterReplay({ runId: 'run-1', live: false });
    render(<ReplayOverlay />);
    await screen.findByTestId('wf-replay-banner');
    expect(useWorkflowStore.getState().mode).toBe('replay');

    await userEvent.keyboard('{Escape}');
    expect(useWorkflowStore.getState().mode).toBe('edit');
    expect(useWorkflowStore.getState().replay).toBeNull();
    expect(useWorkflowStore.getState().selection.nodes).toEqual(['n_s2']);
  });

  it('exit_button_leaves_replay', async () => {
    workflowsApi.runTrace.mockResolvedValue(traceResponse(traceOf([])));
    useWorkflowStore.getState().enterReplay({ runId: 'run-1', live: false });
    render(<ReplayOverlay />);
    await userEvent.click(await screen.findByTestId('wf-replay-exit'));
    expect(useWorkflowStore.getState().mode).toBe('edit');
  });

  it('refuses_draft_edits_while_replaying_and_allows_them_after', async () => {
    useWorkflowStore.getState().enterReplay({ runId: 'run-1', live: false });
    const op = { op: 'update_node', id: 'n_s1', patch: { title: '改名' }, expectRev: 1 } as const;
    expect(useWorkflowStore.getState().dispatch([op])).toBe(false);
    expect(useWorkflowStore.getState().doc?.nodes.find((node) => node.id === 'n_s1')?.title).toBe('核对事实底座');
    useWorkflowStore.getState().exitReplay();
    expect(useWorkflowStore.getState().dispatch([op])).toBe(true);
  });

  it('shows_a_failure_notice_when_the_trace_cannot_be_loaded', async () => {
    workflowsApi.runTrace.mockRejectedValue(new Error('boom'));
    useWorkflowStore.getState().enterReplay({ runId: 'run-1', live: false });
    render(<ReplayOverlay />);
    expect(await screen.findByRole('alert')).toHaveTextContent('回放数据加载失败');
  });

  it('only_offers_view_report_for_a_succeeded_trial_run', async () => {
    workflowsApi.runTrace.mockResolvedValue(traceResponse(traceOf([]), { status: 'failed' }));
    workflowsApi.trials.mockResolvedValue({ items: [{ id: 't_abc', runId: 'run-1' }] });
    useWorkflowStore.getState().enterReplay({ runId: 'run-1', live: false });
    render(<ReplayOverlay />);
    await screen.findByTestId('wf-replay-banner');
    expect(screen.queryByTestId('wf-replay-report')).toBeNull();
  });
});

describe('ReplayOverlay —— 试运行进行中随 run.workflow 事件实时切换（AC-W55）', () => {
  const plan = {
    kind: 'plan',
    templateName: '估值加强版',
    version: 3,
    hash: 'abc',
    fallback: false,
    total: 4,
    items: [
      { key: 'S1', kind: 'step', title: '核对事实底座', role: 'data', level: 1, sections: [], upstream: [] },
      { key: 'S2', kind: 'step', title: '技术面', role: 'analysis', level: 2, sections: [], upstream: ['S1'] },
      { key: 'S3', kind: 'step', title: '风险', role: 'review', level: 2, sections: [], upstream: ['S1'] },
      { key: 'G1', kind: 'gate', title: '估值前核对', level: 3, upstream: ['S2', 'S3'] },
    ],
  };

  it('lights_nodes_up_as_events_arrive_over_the_real_subscription', async () => {
    workflowsApi.runTrace.mockResolvedValue(traceResponse(null, { status: 'running' }));
    useWorkflowStore.getState().enterReplay({ runId: 'run-live', live: true });
    render(<ReplayOverlay />);
    await screen.findByTestId('wf-node-n_s1');
    await act(flush);
    const source = FakeEventSource.instances[0];
    expect(source).toBeDefined();
    expect(source?.listeners.get('run.workflow')?.length).toBeGreaterThan(0);

    act(() => source?.emit('run.workflow', plan, 1));
    act(() => source?.emit('run.workflow', { kind: 'step', key: 'S1', state: 'start', doneCount: 0, total: 4 }, 2));
    await waitFor(() =>
      expect(within(screen.getByTestId('wf-node-n_s1')).getByTestId('wf-replay-badge')).toHaveAttribute('data-state', 'start'),
    );
    // 还没轮到的步骤不装饰：「待定」不是「未观测到」。
    expect(within(screen.getByTestId('wf-node-n_s2')).queryByTestId('wf-replay-badge')).toBeNull();

    act(() => source?.emit('run.workflow', { kind: 'step', key: 'S1', state: 'done', doneCount: 1, total: 4 }, 3));
    act(() => source?.emit('run.workflow', { kind: 'step', key: 'S2', state: 'skip', note: '数据不足', doneCount: 2, total: 4 }, 4));
    await waitFor(() =>
      expect(within(screen.getByTestId('wf-node-n_s1')).getByTestId('wf-replay-badge')).toHaveAttribute('data-state', 'done'),
    );
    expect(within(screen.getByTestId('wf-node-n_s2')).getByTestId('wf-replay-badge')).toHaveAttribute('data-state', 'skip');
    expect(screen.getByText(/试运行进行中/)).toBeInTheDocument();
  });

  it('switches_to_the_static_trace_when_the_run_finishes', async () => {
    workflowsApi.runTrace.mockResolvedValue(traceResponse(null, { status: 'running' }));
    useWorkflowStore.getState().enterReplay({ runId: 'run-live', live: true });
    render(<ReplayOverlay />);
    await screen.findByTestId('wf-node-n_s1');
    await act(flush);
    const source = FakeEventSource.instances[0];

    workflowsApi.runTrace.mockResolvedValue(traceResponse(traceOf([step('S1', 'n_s1', 'done', 1)])));
    act(() => source?.emit('run.done', { reportId: null, version: null, deduped: false, trialId: 't_abc' }, 9));
    await waitFor(() => expect(useWorkflowStore.getState().replay?.live).toBe(false));
    await waitFor(() => expect(workflowsApi.runTrace).toHaveBeenCalledTimes(2));
    expect(screen.queryByText(/试运行进行中/)).toBeNull();
  });
});
