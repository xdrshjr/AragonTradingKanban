/**
 * 研究流程的类型镜像（真源：`api/app/schemas/workflow.py`，架构不变量 3：先改后端再同步这里）。
 */

import type { ReportDoc } from '../types';
import type { RoutingMarket } from './types.routing';

export type NodeKind = 'start' | 'step' | 'gate' | 'note' | 'end';
export type Role = 'data' | 'analysis' | 'synthesis' | 'review' | 'custom';
export type Effort = 'light' | 'normal' | 'deep';
export type Severity = 'error' | 'warning';
export type EntityKind = 'graph' | 'node' | 'edge';
export type Adherence = 'full' | 'partial' | 'none' | 'unreported';

export interface Position {
  x: number;
  y: number;
}

export interface Viewport {
  x: number;
  y: number;
  zoom: number;
}

/** 节点配置：按 kind 取子集（见 ops.ts 的 `CONFIG_KEYS`）。 */
export interface NodeConfig {
  role?: Role;
  prompt?: string;
  files?: string[];
  sections?: string[];
  successCriteria?: string;
  effort?: Effort;
  checklist?: string;
  body?: string;
}

export interface WorkflowNode {
  id: string;
  kind: NodeKind;
  title: string;
  position: Position;
  rev: number;
  config: NodeConfig;
}

export interface WorkflowEdge {
  id: string;
  source: string;
  target: string;
  label: string;
  rev: number;
}

export interface WorkflowPolicy {
  maxTurns: number | null;
  maxDurationMinutes: number | null;
  progressMarkers: boolean;
}

export interface WorkflowDoc {
  schemaVersion: 1;
  nodes: WorkflowNode[];
  edges: WorkflowEdge[];
  policy: WorkflowPolicy;
  viewport: Viewport;
}

/** patch 里值为 `null` = 清除该可选键。 */
export type ConfigPatch = { [K in keyof NodeConfig]?: NodeConfig[K] | null };
export type PolicyPatch = { [K in keyof WorkflowPolicy]?: WorkflowPolicy[K] | null };

export type WorkflowOp =
  | { op: 'add_node'; node: WorkflowNode }
  | { op: 'update_node'; id: string; expectRev: number; patch: { title?: string; config?: ConfigPatch } }
  | { op: 'move_node'; id: string; position: Position }
  | { op: 'delete_node'; id: string; expectRev: number }
  | { op: 'add_edge'; edge: WorkflowEdge }
  | { op: 'update_edge'; id: string; expectRev: number; patch: { label?: string | null } }
  | { op: 'delete_edge'; id: string; expectRev: number }
  | { op: 'set_policy'; patch: PolicyPatch }
  | { op: 'set_viewport'; viewport: Viewport };

export type WorkflowOpName = WorkflowOp['op'];

/** 本批不提升 `draftRevision` 的两种 op（拖动与平移）。 */
export const NON_STRUCTURAL_OPS: ReadonlySet<string> = new Set(['move_node', 'set_viewport']);

export interface OpFailure {
  opIndex: number;
  reason: string;
  message: string;
  entityId: string | null;
}

export interface OpConflict {
  entityId: string;
  expected: number;
  actual: number | null;
}

export type ApplyResult =
  | { ok: true; doc: WorkflowDoc; structural: boolean }
  | { ok: false; failure: OpFailure; conflicts: OpConflict[] };

export interface ValidationIssue {
  code: string;
  severity: Severity;
  entityKind: EntityKind;
  entityId: string | null;
  params?: Record<string, string | number | string[]>;
}

export interface ValidationReport {
  issues: ValidationIssue[];
  errorCount: number;
  warningCount: number;
  publishable: boolean;
  blank: boolean;
}

export interface TemplateSummary {
  id: string;
  name: string;
  description: string;
  isDefault: boolean;
  isBuiltin: boolean;
  status: 'active' | 'archived';
  latestVersion: number | null;
  stepCount: number;
  dirty: boolean;
  updatedAt: string;
  updatedByName: string | null;
  runs30d: number;
  /** 路由指向本模板的市场（§10.3.8）；列表页「生效于」徽标。 */
  routedMarkets?: RoutingMarket[];
}

export interface VersionSummary {
  id: string;
  version: number;
  hash: string;
  changeNote: string;
  stepCount: number;
  planBytes: number;
  publishedAt: string;
  publishedByName: string | null;
}

export interface DraftState {
  doc: WorkflowDoc;
  revision: number;
  validation: ValidationReport;
  dirty: boolean;
  /** 迭代 2：该草稿最近一次已终态的试运行；`null` = 尚未试运行。 */
  trial?: DraftTrialHint | null;
}

export interface TemplateDetail {
  meta: TemplateSummary;
  draft: DraftState;
  versions: VersionSummary[];
}

export interface TemplateList {
  enabled: boolean;
  defaultTemplateId: string | null;
  items: TemplateSummary[];
}

export type CreateFrom = 'blank' | 'builtin' | { templateId: string } | { starter: string };

export interface CreateTemplateBody {
  name: string;
  description?: string;
  from: CreateFrom;
}

export interface OpsResponse {
  revision: number;
  validation: ValidationReport;
  changed: boolean;
}

/** `409 workflow_revision_conflict` 的 `detail`：权威文档用于整体对齐。 */
export interface RevisionConflictDetail {
  currentRevision: number;
  doc: WorkflowDoc;
  conflicts?: OpConflict[];
}

export interface PublishBody {
  baseRevision: number;
  changeNote?: string;
  setDefault?: boolean;
}

export interface VersionDiffSummary {
  addedNodes: { id: string; title: string }[];
  removedNodes: { id: string; title: string }[];
  changedNodes: { id: string; title: string }[];
  addedEdges: number;
  removedEdges: number;
}

export interface VersionDetail {
  summary: VersionSummary;
  doc: WorkflowDoc;
  diffVsPrevious: VersionDiffSummary | null;
}

export interface PlanPreview {
  planMd: string;
  inlineIndex: string;
  levels: string[][];
  bytes: number;
  sha1: string;
  budget: { promptTotal: number; limit: number };
}

/** 效果看板的逐步骤观测（来自生产 run 的 `workflow_trace_json`，§10.3.4.1）。 */
export interface UsageStepStat {
  nodeId: string;
  key: string;
  title: string;
  observed: number;
  done: number;
  skipped: number;
  unseen: number;
}

export interface UsageRow {
  version: number;
  runs: number;
  succeeded: number;
  failed: number;
  adherence: { full: number; partial: number; none: number };
  fallbacks: number;
  // ── 迭代 2 追加（旧键不变）──
  failRate: number;
  tokens: { mean: number | null; p50: number | null; n: number };
  costUsd: { mean: number | null; knownRuns: number; n: number };
  durationSec: { p50: number | null; p90: number | null; n: number };
  groundedRatio: { mean: number | null; n: number };
  /** `n < 5` ⇒ `low`：前端灰显且不着色差值。 */
  sample: 'ok' | 'low';
  stepStats: UsageStepStat[];
}

export interface UsageTrials {
  count: number;
  succeeded: number;
  tokensMean: number | null;
  groundedMean: number | null;
}

export interface UsageResponse {
  byVersion: UsageRow[];
  trials?: UsageTrials;
  corruptTraces?: number;
}

export interface DefaultSummary {
  templateId: string;
  name: string;
  version: number | null;
  hash: string | null;
  enabled: boolean;
}

export type AssistMode = 'edit' | 'review';

export interface AssistBody {
  message: string;
  baseRevision: number;
  focusNodeIds?: string[];
  /** 缺省 = `edit`（迭代 1 行为不变）。 */
  mode?: AssistMode;
}

export type FindingSeverity = 'high' | 'medium' | 'low';
export type FindingState = 'pending' | 'applied' | 'dismissed' | 'stale';

/** 评审模式的一条建议卡片（§10.5.1）；`proposal.ops` 已由服务端展开、盖章并干跑过。 */
export interface Finding {
  id: string;
  severity: FindingSeverity;
  title: string;
  rationale: string;
  evidenceRefs?: string[];
  proposal?: { ops: WorkflowOp[]; applicable: boolean; reason?: string };
  state: FindingState;
}

/** `POST …/findings/{message_id}/{finding_id}/apply` 的响应：与 `assist.end` 的 `applied` 同形（RW2-7）。 */
export interface FindingApplyResponse {
  ops: WorkflowOp[];
  revision: number;
  validation: ValidationReport;
  changed: boolean;
}

export interface ChatMessage {
  id: number;
  role: 'user' | 'assistant';
  content: string;
  applied: Record<string, unknown> | null;
  /** 仅 review 消息有；review 消息的 `applied` 恒为 `null`（RW2-7）。 */
  findings?: { baseRevision: number; findings: Finding[] } | null;
  assistId: string | null;
  createdAt: string;
}

export interface AssistSummary {
  added: number;
  updated: number;
  deleted: number;
  edges: number;
}

/** 编辑器底部工具窗页签。 */
export type DockTab = 'problems' | 'plan' | 'versions' | 'trial' | 'runs' | 'effect';

// ── 迭代 2 · 试运行 / 轨迹 / 回放（spec §10.5.1；web 只读后端契约，不反向发明字段）──────────

export type TrialSourceKind = 'draft' | 'version' | 'builtin';
export type TrialStatus = 'running' | 'succeeded' | 'failed' | 'cancelled';
export type TrialAdherence = Adherence;

/** `POST …/trials` 的 `source`：草稿 / 内置 / 某个已发布版本。 */
export type TrialSource = 'draft' | 'builtin' | { version: number };

export interface StartTrialBody {
  source: TrialSource;
  symbol: string;
  /** 仅 `draft`：点下去时的草稿 revision（过期 ⇒ 409）。 */
  baseRevision?: number;
}

export interface TrialSummary {
  id: string;
  templateId: string;
  sourceKind: TrialSourceKind;
  version: number | null;
  draftRevision: number | null;
  symbol: string;
  runId: string;
  status: TrialStatus;
  errorCode: string | null;
  adherence: TrialAdherence | null;
  groundedRatio: number | null;
  tokensIn: number | null;
  tokensOut: number | null;
  costUsd: number | null;
  costKnown: boolean;
  durationMs: number | null;
  fallbackReason: string | null;
  createdAt: string;
  finishedAt: string | null;
  createdByName: string | null;
}

/** `GET …/trials/{trial_id}`：结果文档可能近 1 MB，仅详情返回。 */
export interface TrialDetail extends TrialSummary {
  doc: WorkflowDoc | null;
  resultDoc: ReportDoc | null;
  quality: { workflow?: { fallbackReason?: string | null; source?: string } | null } & Record<string, unknown> | null;
}

export type TraceState = 'done' | 'skip' | 'start' | 'unseen';

export interface TraceStep {
  key: string;
  nodeId: string;
  kind: 'step' | 'gate';
  state: TraceState;
  seq: number | null;
  /** 运行产出的自由文本：**只**在管理员 UI 里作为纯文本展示，永远不当指令。 */
  note?: string;
}

/** `runs.workflow_trace_json`（§10.3.3.1）。 */
export interface RunTrace {
  v: number;
  template: { id: string; name: string; version: number | null };
  steps: TraceStep[];
  notesDropped?: boolean;
}

export interface RunBrief {
  runId: string;
  kind: 'trial' | 'production';
  symbol: string;
  status: string;
  label: string;
  adherence: TrialAdherence | null;
  groundedRatio: number | null;
  tokens: number | null;
  costUsd: number | null;
  durationMs: number | null;
  startedAt: string;
}

/** `GET …/runs/{run_id}/trace`：`doc` 永远是**冻结**的那份，不是当前草稿。 */
export interface RunTraceResponse {
  run: RunBrief;
  doc: WorkflowDoc;
  /** 进行中的试运行可能还没有轨迹。 */
  trace: RunTrace | null;
  quality: Record<string, unknown> | null;
}

export type RunKindFilter = 'all' | 'trial' | 'production';

/** `TemplateDetail.draft.trial`：该草稿最近一次已终态的试运行（§10.3.2.7）。 */
export interface DraftTrialHint {
  lastTrialId: string;
  status: TrialStatus;
  hashMatches: boolean;
  adherence: TrialAdherence | null;
  groundedRatio: number | null;
  finishedAt: string | null;
}

/** 编辑器画布的形态（§10.3.3.3）：编辑 / 版本查看 / 回放 / 热力。 */
export type CanvasViewMode = 'edit' | 'version' | 'replay' | 'heat';

/** 要回放的 run（`live` = 试运行进行中，画布随 `run.workflow` 事件实时点亮）。 */
export interface ReplayTarget {
  runId: string;
  live: boolean;
}
