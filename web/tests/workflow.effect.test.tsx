import { act, render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { EffectPanel } from '@/components/workflow/EffectPanel';
import { StructurePane } from '@/components/workflow/StructurePane';
import { canShowHeat, compareVersions, heatByNode, heatLevel, metricDelta, tracedRuns } from '@/lib/workflow/effectModel';
import { useWorkflowStore } from '@/lib/workflow/store';
import type { UsageResponse, UsageRow } from '@/lib/workflow/types';

import { makeWorkflowsApi, sampleDetail } from './workflowHarness';

const workflowsApi = vi.hoisted(() => ({}) as ReturnType<typeof makeWorkflowsApi>);
vi.mock('@/lib/api.admin', () => ({ adminApi: { workflows: workflowsApi } }));

function row(version: number, overrides: Partial<UsageRow> = {}): UsageRow {
  return {
    version,
    runs: 20,
    succeeded: 18,
    failed: 2,
    adherence: { full: 10, partial: 6, none: 2 },
    fallbacks: 0,
    failRate: 0.1,
    tokens: { mean: 1000, p50: 950, n: 18 },
    costUsd: { mean: 0.01, knownRuns: 15, n: 18 },
    durationSec: { p50: 100, p90: 160, n: 18 },
    groundedRatio: { mean: 0.7, n: 16 },
    sample: 'ok',
    stepStats: [],
    ...overrides,
  };
}

function stats(skipped: number, observed = 10) {
  return [{ nodeId: 'n_s1', key: 'S1', title: '核对事实底座', observed, done: observed - skipped, skipped, unseen: 0 }];
}

describe('effectModel（AC-W58）', () => {
  it('tokens_cost_duration_lower_is_better_grounded_higher_is_better', () => {
    const later = row(3, { tokens: { mean: 1210, p50: 0, n: 18 }, groundedRatio: { mean: 0.77, n: 16 }, durationSec: { p50: 86, p90: 150, n: 18 } });
    const { deltas } = compareVersions(later, row(2));
    const by = Object.fromEntries(deltas.map((d) => [d.metric, d]));
    expect(by.tokens).toMatchObject({ arrow: 'up', verdict: 'worse', colored: true });
    expect(by.tokens?.pct).toBeCloseTo(0.21, 2);
    expect(by.grounded).toMatchObject({ arrow: 'up', verdict: 'better' });
    expect(by.grounded?.diff).toBeCloseTo(0.07, 2);
    expect(by.duration).toMatchObject({ arrow: 'down', verdict: 'better' });
  });

  it('low_sample_versions_are_never_colored', () => {
    const low = row(3, { sample: 'low', succeeded: 3, tokens: { mean: 2000, p50: 0, n: 3 } });
    const delta = metricDelta('tokens', low, row(2));
    expect(delta.colored).toBe(false);
    expect(delta.arrow).toBe('up');
  });

  it('missing_data_is_unknown_not_zero', () => {
    const delta = metricDelta('grounded', row(3, { groundedRatio: { mean: null, n: 0 } }), row(2));
    expect(delta).toMatchObject({ verdict: 'unknown', diff: null, colored: false });
  });

  it('orders_the_pair_so_the_newer_version_is_first', () => {
    const { later, earlier } = compareVersions(row(1), row(4));
    expect([later.version, earlier.version]).toEqual([4, 1]);
  });

  it('heat_levels_follow_zero_10_30_percent_buckets', () => {
    expect(heatLevel({ observed: 10, skipped: 0 })).toBe(0);
    expect(heatLevel({ observed: 100, skipped: 9 })).toBe(1);
    expect(heatLevel({ observed: 10, skipped: 2 })).toBe(2);
    expect(heatLevel({ observed: 10, skipped: 3 })).toBe(3);
    expect(heatLevel({ observed: 0, skipped: 0 })).toBe(0);
  });

  it('heat_needs_at_least_five_traced_runs', () => {
    expect(canShowHeat(row(1, { stepStats: stats(1, 4) }))).toBe(false);
    expect(tracedRuns(row(1, { stepStats: stats(1, 5) }))).toBe(5);
    expect(Object.keys(heatByNode(row(1, { stepStats: stats(1, 4) })))).toEqual([]);
    expect(heatByNode(row(1, { stepStats: stats(2, 10) })).n_s1).toMatchObject({ level: 2, skipped: 2, observed: 10 });
  });
});

function respond(response: UsageResponse): void {
  workflowsApi.usage.mockResolvedValue(response);
}

beforeEach(() => {
  Object.assign(workflowsApi, makeWorkflowsApi());
  useWorkflowStore.getState().reset();
  useWorkflowStore.getState().load(sampleDetail());
});

afterEach(() => {
  useWorkflowStore.getState().reset();
});

describe('EffectPanel（AC-W58 / W59）', () => {
  it('states_that_the_numbers_are_descriptive_not_significance_tests', async () => {
    respond({ byVersion: [row(2)] });
    render(<EffectPanel />);
    expect(await screen.findByText('描述统计，非显著性检验')).toBeInTheDocument();
  });

  it('empty_state_points_to_the_trial_tab', async () => {
    respond({ byVersion: [] });
    render(<EffectPanel />);
    expect(await screen.findByTestId('wf-effect-empty')).toHaveTextContent('先做一次【试运行】');
    await userEvent.click(screen.getByTestId('wf-effect-goto-trial'));
    expect(useWorkflowStore.getState().panes.dockTab).toBe('trial');
  });

  it('greys_low_sample_rows_and_labels_them_with_the_run_count', async () => {
    respond({ byVersion: [row(3, { sample: 'low', succeeded: 3 }), row(2)] });
    render(<EffectPanel />);
    expect(await screen.findByTestId('wf-effect-low-3')).toHaveTextContent('样本不足（n=3）');
    expect(screen.getByTestId('wf-effect-row-3')).toHaveAttribute('data-sample', 'low');
    expect(screen.queryByTestId('wf-effect-low-2')).not.toBeInTheDocument();
  });

  it('picking_two_versions_shows_a_directional_compare_bar_with_icon_and_text', async () => {
    respond({ byVersion: [row(3, { tokens: { mean: 1210, p50: 0, n: 18 } }), row(2)] });
    render(<EffectPanel />);
    await userEvent.click(await screen.findByLabelText('选择 v3 参与对比'));
    expect(screen.queryByTestId('wf-compare-bar')).not.toBeInTheDocument();
    await userEvent.click(screen.getByLabelText('选择 v2 参与对比'));
    const bar = screen.getByTestId('wf-compare-bar');
    expect(bar).toHaveTextContent('v3 vs v2');
    const tokens = within(bar).getByTestId('wf-compare-tokens');
    expect(tokens).toHaveTextContent('+21%');
    expect(tokens).toHaveTextContent('↑ 更多');
    expect(tokens).toHaveTextContent('更差');
    expect(tokens).toHaveAttribute('data-colored', 'true');
  });

  it('compare_bar_does_not_color_when_a_version_is_low_sample', async () => {
    respond({ byVersion: [row(3, { sample: 'low', succeeded: 3, tokens: { mean: 1210, p50: 0, n: 3 } }), row(2)] });
    render(<EffectPanel />);
    await userEvent.click(await screen.findByLabelText('选择 v3 参与对比'));
    await userEvent.click(screen.getByLabelText('选择 v2 参与对比'));
    expect(screen.getByTestId('wf-compare-tokens')).toHaveAttribute('data-colored', 'false');
    expect(screen.getByTestId('wf-compare-low')).toBeInTheDocument();
  });

  it('heat_button_is_disabled_with_a_reason_below_five_traced_runs', async () => {
    respond({ byVersion: [row(2, { stepStats: stats(1, 4) })] });
    render(<EffectPanel />);
    const button = await screen.findByTestId('wf-effect-heat-2');
    expect(button).toBeDisabled();
    expect(screen.getByTestId('wf-effect-heat-hint-2')).toHaveTextContent('观测不足');
  });

  it('heat_toggle_publishes_buckets_to_the_store_and_clears_on_unmount', async () => {
    respond({ byVersion: [row(2, { stepStats: stats(3, 10) })] });
    const { unmount } = render(<EffectPanel />);
    await userEvent.click(await screen.findByTestId('wf-effect-heat-2'));
    expect(useWorkflowStore.getState().heat?.n_s1).toMatchObject({ level: 3, skipped: 3, observed: 10 });
    unmount();
    expect(useWorkflowStore.getState().heat).toBeNull();
  });

  it('switching_the_window_refetches_with_the_chosen_days', async () => {
    respond({ byVersion: [row(2)] });
    render(<EffectPanel />);
    await screen.findByTestId('wf-effect-row-2');
    await userEvent.click(screen.getByTestId('wf-effect-window-90'));
    expect(workflowsApi.usage).toHaveBeenLastCalledWith('wf_1', 90);
  });

  it('shows_trials_separately_and_reports_corrupt_traces', async () => {
    respond({ byVersion: [row(2)], trials: { count: 4, succeeded: 3, tokensMean: 1, groundedMean: 0.5 }, corruptTraces: 1 });
    render(<EffectPanel />);
    expect(await screen.findByTestId('wf-effect-trials')).toHaveTextContent('试运行 4 次');
    expect(screen.getByText('1 条运行轨迹已损坏，未计入步骤统计')).toBeInTheDocument();
  });

  it('shows_an_alert_when_the_usage_request_fails', async () => {
    workflowsApi.usage.mockRejectedValue(new Error('boom'));
    render(<EffectPanel />);
    expect(await screen.findByRole('alert')).toHaveTextContent('效果统计加载失败');
  });
});

describe('StructurePane heat badge（AC-W59）', () => {
  it('shows_the_same_skip_counts_as_the_canvas_badge', () => {
    render(<StructurePane />);
    expect(screen.queryByTestId('wf-structure-heat-n_s1')).not.toBeInTheDocument();
    act(() => useWorkflowStore.getState().setHeat(heatByNode(row(2, { stepStats: stats(3, 10) }))));
    const badge = screen.getByTestId('wf-structure-heat-n_s1');
    expect(badge).toHaveTextContent('3/10');
    expect(badge).toHaveAttribute('data-level', '3');
    expect(badge).toHaveAttribute('title', '完成 7 · 跳过 3 · 未观测 0（n=10）');
  });
});
