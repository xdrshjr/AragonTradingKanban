/**
 * 轨迹 → 画布节点装饰（纯函数，spec §10.3.3.3）。
 *
 * 回放画布永远渲染**冻结**文档；轨迹里的 `nodeId` 若在冻结文档里找不到（不应发生，但文档可能被
 * rollback 之类绕过）就忽略该条并计数，横幅提示「N 条轨迹无法对应到图」。
 * 轨迹是**观测**而不是强制：`unseen` 读作「未观测到」，不是「未执行」（C-2 / R-W31）。
 */

import { planKeys } from './canvasModel';
import type { RunTrace, TraceState, WorkflowDoc } from './types';

export interface NodeDecoration {
  state: TraceState;
  /** 该 key 首次出现的全局序号（实际执行顺序提示）。 */
  seq: number | null;
  /** 运行产出的自由文本——只许作为纯文本渲染。 */
  note: string | null;
}

export interface ReplayDecorations {
  byNodeId: Record<string, NodeDecoration>;
  /** 轨迹里在冻结文档中找不到节点的条数。 */
  unknownCount: number;
}

export const EMPTY_DECORATIONS: ReplayDecorations = { byNodeId: {}, unknownCount: 0 };

/** 已结束的 run：按轨迹逐步骤装饰。 */
export function decorationsFromTrace(doc: WorkflowDoc, trace: RunTrace | null): ReplayDecorations {
  if (!trace) return EMPTY_DECORATIONS;
  const known = new Set(doc.nodes.map((node) => node.id));
  const byNodeId: Record<string, NodeDecoration> = {};
  let unknownCount = 0;
  for (const step of trace.steps) {
    if (!known.has(step.nodeId)) {
      unknownCount += 1;
      continue;
    }
    byNodeId[step.nodeId] = { state: step.state, seq: step.seq, note: step.note ? step.note : null };
  }
  return { byNodeId, unknownCount };
}

/** `run.workflow` 事件投影出的进行中条目（`useGenerationStream.reduceWorkflow` 的 items）。 */
export interface LiveItem {
  key: string;
  state: 'pending' | 'running' | 'done' | 'skip';
  note?: string | null;
}

/**
 * 进行中的试运行：按计划 key（S1/G1…）对到冻结文档的节点。`pending` 不装饰——
 * "还没轮到"和"未观测到"不是一回事，进行中时不该提前判决。
 */
export function decorationsFromLive(doc: WorkflowDoc, items: readonly LiveItem[]): ReplayDecorations {
  const keys = planKeys(doc);
  const nodeByKey = new Map<string, string>();
  for (const [nodeId, info] of Object.entries(keys)) nodeByKey.set(info.key, nodeId);
  const byNodeId: Record<string, NodeDecoration> = {};
  let seq = 0;
  for (const item of items) {
    const nodeId = nodeByKey.get(item.key);
    if (!nodeId || item.state === 'pending') continue;
    seq += 1;
    const state: TraceState = item.state === 'running' ? 'start' : item.state;
    byNodeId[nodeId] = { state, seq, note: item.note ? item.note : null };
  }
  return { byNodeId, unknownCount: 0 };
}

export interface TraceCounts {
  done: number;
  skip: number;
  start: number;
  unseen: number;
}

export function countStates(decorations: ReplayDecorations): TraceCounts {
  const counts: TraceCounts = { done: 0, skip: 0, start: 0, unseen: 0 };
  for (const decoration of Object.values(decorations.byNodeId)) counts[decoration.state] += 1;
  return counts;
}

/** 毫秒 → `2m31s` / `45s`。 */
export function formatDuration(ms: number | null | undefined): string {
  if (ms === null || ms === undefined || !Number.isFinite(ms) || ms < 0) return '—';
  const total = Math.round(ms / 1000);
  const minutes = Math.floor(total / 60);
  return minutes > 0 ? `${minutes}m${String(total % 60).padStart(2, '0')}s` : `${total}s`;
}
