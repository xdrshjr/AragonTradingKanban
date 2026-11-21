import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import AssistPanel from '@/components/workflow/AssistPanel';
import { ApiError } from '@/lib/api';
import {
  assistReducer,
  initialAssistState,
  messageFromChat,
  reviewFromEnd,
  type AssistEvent,
  type AssistState,
} from '@/lib/workflow/assistState';
import { applyOps } from '@/lib/workflow/ops';
import { buildGhostView } from '@/lib/workflow/previewModel';
import { useWorkflowStore } from '@/lib/workflow/store';
import type { ChatMessage, Finding, TemplateDetail, WorkflowDoc, WorkflowOp } from '@/lib/workflow/types';

function must<T>(value: T | undefined | null): T {
  expect(value).toBeDefined();
  expect(value).not.toBeNull();
  return value as T;
}

const workflowsApi = vi.hoisted(() => ({
  assist: vi.fn(),
  assistToken: vi.fn(),
  assistEventsUrl: vi.fn(() => 'http://sse.test/events'),
  assistCancel: vi.fn(),
  chat: vi.fn(),
  clearChat: vi.fn(),
  validate: vi.fn(),
  get: vi.fn(),
  ops: vi.fn(),
  usage: vi.fn(),
  applyFinding: vi.fn(),
  dismissFinding: vi.fn(),
}));

vi.mock('@/lib/api.admin', () => ({ adminApi: { workflows: workflowsApi } }));
vi.mock('@/lib/api', async (importOriginal) => {
  const original = await importOriginal<typeof import('@/lib/api')>();
  return { ...original, api: { ...original.api, capabilities: vi.fn(async () => ({ agentMode: 'mock' })) } };
});

type Listener = (event: MessageEvent<string>) => void;
class FakeEventSource {
  static instances: FakeEventSource[] = [];
  readonly listeners = new Map<string, Listener[]>();
  onerror: (() => void) | null = null;
  constructor(readonly url: string) {
    FakeEventSource.instances.push(this);
  }
  addEventListener(type: string, listener: Listener) {
    this.listeners.set(type, [...(this.listeners.get(type) ?? []), listener]);
  }
  close() {}
  emit(type: string, payload: Record<string, unknown>, seq: number) {
    const frame = { data: JSON.stringify(payload), lastEventId: String(seq) } as MessageEvent<string>;
    for (const listener of this.listeners.get(type) ?? []) listener(frame);
  }
}

function doc(): WorkflowDoc {
  return {
    schemaVersion: 1,
    nodes: [
      { id: 'n_start', kind: 'start', title: '开始', position: { x: 0, y: 0 }, rev: 1, config: {} },
      { id: 'n_s1', kind: 'step', title: '估值', position: { x: 300, y: 0 }, rev: 1, config: { prompt: '估值' } },
      { id: 'n_end', kind: 'end', title: '提交', position: { x: 600, y: 0 }, rev: 1, config: {} },
    ],
    edges: [
      { id: 'e_1', source: 'n_start', target: 'n_s1', label: '', rev: 1 },
      { id: 'e_2', source: 'n_s1', target: 'n_end', label: '', rev: 1 },
    ],
    policy: { maxTurns: null, maxDurationMinutes: null, progressMarkers: true },
    viewport: { x: 0, y: 0, zoom: 1 },
  };
}

function detail(): TemplateDetail {
  return {
    meta: {
      id: 'wf_1', name: '副本', description: '', isDefault: false, isBuiltin: false, status: 'active',
      latestVersion: null, stepCount: 1, dirty: false, updatedAt: '2026-01-01T00:00:00Z', updatedByName: null, runs30d: 0,
    },
    draft: { doc: doc(), revision: 3, validation: { issues: [], errorCount: 0, warningCount: 0, publishable: true, blank: false }, dirty: false },
    versions: [],
  };
}

const RENAME: WorkflowOp = { op: 'update_node', id: 'n_s1', expectRev: 1, patch: { title: '估值（含同业）' } };
const ADD: WorkflowOp = {
  op: 'add_node',
  node: { id: 'n_peer001', kind: 'step', title: '同业对比', position: { x: 450, y: 0 }, rev: 1, config: { prompt: '对比同业' } },
};
const DELETE: WorkflowOp = { op: 'delete_node', id: 'n_s1', expectRev: 1 };

function finding(id: string, overrides: Partial<Finding> = {}): Finding {
  return {
    id,
    severity: 'high',
    title: `建议 ${id}`,
    rationale: '估值步骤近 20 次里有 14 次被跳过',
    evidenceRefs: ['n_s1'],
    proposal: { ops: [RENAME], applicable: true },
    state: 'pending',
    ...overrides,
  };
}

function ev(type: AssistEvent['type'], payload: Record<string, unknown>, seq = 1): AssistEvent {
  return { type, payload, seq };
}

describe('previewModel（AC-W64）', () => {
  it('classifies_added_and_changed_nodes', () => {
    const view = must(buildGhostView(doc(), [RENAME, ADD]));
    expect(view.ghosts.n_s1).toBe('changed');
    expect(view.ghosts.n_peer001).toBe('added');
    expect(view.ghosts.n_start).toBeUndefined();
  });

  it('keeps_removed_nodes_in_the_displayed_doc_but_not_in_the_result', () => {
    const view = must(buildGhostView(doc(), [DELETE]));
    expect(view.doc.nodes.some((node) => node.id === 'n_s1')).toBe(true);
    expect(view.result.nodes.some((node) => node.id === 'n_s1')).toBe(false);
    expect(view.ghosts.n_s1).toBe('removed');
  });

  it('preview_result_is_structurally_equal_to_what_applying_the_ops_yields', () => {
    const ops = [RENAME, ADD];
    const view = must(buildGhostView(doc(), ops));
    const applied = applyOps(doc(), ops);
    expect(applied.ok).toBe(true);
    if (applied.ok) expect(view.result).toEqual(applied.doc);
  });

  it('does_not_mutate_the_draft_and_reports_drift_as_null', () => {
    const original = doc();
    buildGhostView(original, [RENAME]);
    expect(original).toEqual(doc());
    expect(buildGhostView(original, [{ op: 'delete_node', id: 'n_missing', expectRev: 1 }])).toBeNull();
  });
});

describe('review reducer', () => {
  function run(events: AssistEvent[], state: AssistState = { ...initialAssistState, loaded: true }): AssistState {
    let next = assistReducer(state, { type: 'send', localId: 'u1', text: '评审' });
    next = assistReducer(next, { type: 'started', assistId: 'as_1' });
    for (const event of events) next = assistReducer(next, { type: 'event', event });
    return next;
  }

  it('assist_end_review_attaches_findings_to_the_reply_and_never_marks_anything_applied', () => {
    const state = run([
      ev('assist.start', { assistId: 'as_1' }),
      ev('assist.reply', { reply: '发现 2 处问题', messageId: 'm1' }, 2),
      ev('assist.end', { state: 'done', mode: 'review', messageId: 7, findings: [finding('f1'), finding('f2')], applied: false }, 3),
    ]);
    const reply = must(state.messages.at(-1));
    expect(reply.content).toBe('发现 2 处问题');
    expect(reply.applied).toBeNull();
    expect(reply.review?.messageId).toBe(7);
    expect(reply.review?.findings.map((item) => item.id)).toEqual(['f1', 'f2']);
    expect(state.busy).toBe(false);
  });

  it('review_without_a_text_reply_still_creates_a_message', () => {
    const state = run([ev('assist.end', { state: 'done', mode: 'review', messageId: 9, findings: [finding('f1')], applied: false })]);
    expect(state.messages.at(-1)?.review?.findings).toHaveLength(1);
  });

  it('edit_mode_end_payload_is_untouched', () => {
    expect(reviewFromEnd({ state: 'done', applied: true })).toBeNull();
    const state = run([ev('assist.reply', { reply: 'ok', messageId: 'm' }), ev('assist.end', { state: 'done', applied: true }, 2)]);
    expect(state.messages.at(-1)?.review).toBeNull();
  });

  it('history_rows_restore_review_cards_with_a_null_applied', () => {
    const row: ChatMessage = {
      id: 12, role: 'assistant', content: '评审结果', applied: null, assistId: 'as_0', createdAt: 't',
      findings: { baseRevision: 3, findings: [finding('f1', { state: 'dismissed' })] },
    };
    const message = messageFromChat(row);
    expect(message.applied).toBeNull();
    expect(message.review).toMatchObject({ messageId: 12, baseRevision: 3 });
    expect(message.review?.findings[0]?.state).toBe('dismissed');
  });

  it('finding_state_patches_only_the_addressed_finding', () => {
    let state = run([ev('assist.end', { state: 'done', mode: 'review', messageId: 7, findings: [finding('f1'), finding('f2')], applied: false })]);
    state = assistReducer(state, { type: 'findingState', reviewMessageId: 7, findingId: 'f2', patch: { state: 'stale' } });
    expect(state.messages.at(-1)?.review?.findings.map((item) => item.state)).toEqual(['pending', 'stale']);
  });
});

function renderPanel() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <AssistPanel />
    </QueryClientProvider>,
  );
}

async function finishReview(findings: Finding[], messageId = 7) {
  await waitFor(() => expect(FakeEventSource.instances.length).toBe(1));
  const source = must(FakeEventSource.instances[0]);
  act(() => {
    source.emit('assist.start', { assistId: 'as_1' }, 1);
    source.emit('assist.reply', { reply: `发现 ${findings.length} 处`, messageId: 'm1' }, 2);
    source.emit('assist.end', { state: 'done', mode: 'review', messageId, findings, applied: false }, 3);
  });
}

describe('AssistPanel · 评审模式', () => {
  beforeEach(() => {
    FakeEventSource.instances = [];
    vi.stubGlobal('EventSource', FakeEventSource as unknown as typeof EventSource);
    Object.values(workflowsApi).forEach((fn) => fn.mockReset());
    workflowsApi.assistEventsUrl.mockReturnValue('http://sse.test/events');
    workflowsApi.chat.mockResolvedValue({ items: [] });
    workflowsApi.assistToken.mockResolvedValue({ token: 't', expiresIn: 60 });
    workflowsApi.validate.mockResolvedValue({ issues: [], errorCount: 0, warningCount: 0, publishable: true, blank: false });
    workflowsApi.ops.mockResolvedValue({ revision: 99, validation: {}, changed: true });
    workflowsApi.usage.mockResolvedValue({ byVersion: [] });
    workflowsApi.assist.mockResolvedValue({ assistId: 'as_1' });
    useWorkflowStore.getState().reset();
    useWorkflowStore.getState().load(detail());
  });

  afterEach(() => {
    vi.unstubAllGlobals();
  });

  async function startReview() {
    renderPanel();
    await waitFor(() => expect(workflowsApi.chat).toHaveBeenCalled());
    await act(async () => {
      fireEvent.click(screen.getByTestId('assist-quick-review'));
    });
  }

  it('review_quick_action_posts_mode_review_while_edit_chips_post_no_mode', async () => {
    await startReview();
    await waitFor(() => expect(workflowsApi.assist).toHaveBeenCalledTimes(1));
    expect(workflowsApi.assist.mock.calls[0]?.[1]).toMatchObject({ mode: 'review', baseRevision: 3 });

    await finishReview([]);
    await act(async () => {
      fireEvent.click(screen.getByTestId('assist-quick-simplify'));
    });
    await waitFor(() => expect(workflowsApi.assist).toHaveBeenCalledTimes(2));
    expect(workflowsApi.assist.mock.calls[1]?.[1]).not.toHaveProperty('mode');
  });

  it('optimize_is_disabled_with_an_explanation_until_there_is_run_evidence', async () => {
    renderPanel();
    await waitFor(() => expect(workflowsApi.usage).toHaveBeenCalled());
    expect(screen.getByTestId('assist-quick-optimize')).toBeDisabled();
    expect(screen.getByTestId('assist-no-evidence')).toHaveTextContent('暂无运行数据');
  });

  it('optimize_is_enabled_and_prefilled_when_the_template_has_runs', async () => {
    workflowsApi.usage.mockResolvedValue({ byVersion: [{ version: 1, runs: 5 }] });
    renderPanel();
    await waitFor(() => expect(screen.getByTestId('assist-quick-optimize')).toBeEnabled());
    await act(async () => {
      fireEvent.click(screen.getByTestId('assist-quick-optimize'));
    });
    await waitFor(() => expect(workflowsApi.assist).toHaveBeenCalled());
    expect(workflowsApi.assist.mock.calls[0]?.[1]).toMatchObject({ mode: 'review' });
    expect(String(workflowsApi.assist.mock.calls[0]?.[1].message)).toContain('evidence.json');
  });

  it('renders_finding_cards_with_icon_and_text_state_and_never_touches_the_draft', async () => {
    await startReview();
    await finishReview([finding('f1'), finding('f2', { severity: 'low', proposal: undefined })]);
    const cards = await screen.findAllByTestId(/^finding-f\d$/);
    expect(cards).toHaveLength(2);
    expect(within(must(cards[0])).getByTestId('finding-severity')).toHaveTextContent('高');
    expect(within(must(cards[0])).getByTestId('finding-state')).toHaveTextContent('待处理');
    expect(must(cards[1])).toHaveTextContent('仅提示，没有可应用的改动');
    expect(useWorkflowStore.getState().revision).toBe(3);
    expect(useWorkflowStore.getState().doc).toEqual(doc());
    expect(workflowsApi.applyFinding).not.toHaveBeenCalled();
  });

  it('a_non_applicable_proposal_is_shown_with_its_reason_but_cannot_be_applied', async () => {
    await startReview();
    await finishReview([finding('f1', { proposal: { ops: [DELETE], applicable: false, reason: 'unknown_node' } })]);
    expect(await screen.findByTestId('finding-not-applicable')).toHaveTextContent('unknown_node');
    expect(screen.getByTestId('finding-apply')).toBeDisabled();
  });

  it('preview_toggles_in_memory_ghost_ops_without_writing_anything', async () => {
    await startReview();
    await finishReview([finding('f1')]);
    fireEvent.click(await screen.findByTestId('finding-preview'));
    expect(useWorkflowStore.getState().previewOps).toEqual([RENAME]);
    expect(screen.getByTestId('finding-preview')).toHaveAttribute('aria-pressed', 'true');
    expect(useWorkflowStore.getState().revision).toBe(3);
    expect(workflowsApi.ops).not.toHaveBeenCalled();
    fireEvent.click(screen.getByTestId('finding-preview'));
    expect(useWorkflowStore.getState().previewOps).toBeNull();
  });

  it('apply_uses_the_server_stamped_ops_then_undo_restores_the_pre_apply_document（AC-W63）', async () => {
    workflowsApi.applyFinding.mockResolvedValue({
      ops: [{ ...RENAME, patch: { title: '估值（服务端盖章）' } }],
      revision: 4,
      validation: { issues: [], errorCount: 0, warningCount: 0, publishable: true, blank: false },
      changed: true,
    });
    await startReview();
    await finishReview([finding('f1')]);
    fireEvent.click(await screen.findByTestId('finding-preview'));
    await act(async () => {
      fireEvent.click(screen.getByTestId('finding-apply'));
    });
    await waitFor(() => expect(workflowsApi.applyFinding).toHaveBeenCalledWith('wf_1', 7, 'f1'));
    const state = useWorkflowStore.getState();
    expect(state.previewOps).toBeNull();
    expect(state.revision).toBe(4);
    expect(state.doc?.nodes.find((node) => node.id === 'n_s1')?.title).toBe('估值（服务端盖章）');
    expect(screen.getByTestId('finding-f1')).toHaveAttribute('data-state', 'applied');

    await act(async () => {
      fireEvent.click(screen.getByTestId('finding-undo'));
    });
    expect(useWorkflowStore.getState().doc?.nodes.find((node) => node.id === 'n_s1')?.title).toBe('估值');
    expect(screen.queryByTestId('finding-undo')).not.toBeInTheDocument();
    expect(screen.getByText('已撤销')).toBeInTheDocument();
  });

  it('a_stale_apply_marks_the_finding_stale_and_offers_a_fresh_review', async () => {
    workflowsApi.applyFinding.mockRejectedValue(
      new ApiError(409, { error: { code: 'workflow_finding_stale', message: 'stale', requestId: 'r', detail: {} } }),
    );
    await startReview();
    await finishReview([finding('f1')]);
    await act(async () => {
      fireEvent.click(await screen.findByTestId('finding-apply'));
    });
    const card = await screen.findByTestId('finding-f1');
    await waitFor(() => expect(card).toHaveAttribute('data-state', 'stale'));
    expect(within(card).getByTestId('finding-stale')).toHaveTextContent('草稿已变化，请重新评审');
    expect(useWorkflowStore.getState().revision).toBe(3);

    await act(async () => {
      fireEvent.click(within(card).getByRole('button', { name: '重新评审' }));
    });
    await waitFor(() => expect(workflowsApi.assist).toHaveBeenCalledTimes(2));
    expect(workflowsApi.assist.mock.calls[1]?.[1]).toMatchObject({ mode: 'review' });
  });

  it('dismiss_calls_the_endpoint_and_hides_the_actions', async () => {
    workflowsApi.dismissFinding.mockResolvedValue({ state: 'dismissed' });
    await startReview();
    await finishReview([finding('f1')]);
    await act(async () => {
      fireEvent.click(await screen.findByTestId('finding-dismiss'));
    });
    await waitFor(() => expect(workflowsApi.dismissFinding).toHaveBeenCalledWith('wf_1', 7, 'f1'));
    expect(screen.getByTestId('finding-f1')).toHaveAttribute('data-state', 'dismissed');
    expect(screen.queryByTestId('finding-apply')).not.toBeInTheDocument();
  });

  it('history_review_cards_keep_apply_available_but_have_no_undo_handle', async () => {
    workflowsApi.chat.mockResolvedValue({
      items: [
        { id: 12, role: 'assistant', content: '历史评审', applied: null, assistId: 'a', createdAt: 't', findings: { baseRevision: 3, findings: [finding('f1', { state: 'applied' })] } },
      ],
    });
    renderPanel();
    const card = await screen.findByTestId('finding-f1');
    expect(card).toHaveAttribute('data-state', 'applied');
    expect(within(card).queryByTestId('finding-undo')).not.toBeInTheDocument();
  });
});
