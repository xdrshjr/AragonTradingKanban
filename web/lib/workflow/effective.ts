/**
 * 迭代 3 · 可见性投影的前端镜像（spec `workflow-entry-visibility` §11.6.2）。
 *
 * **只做镜像**：真源在 `api/app/schemas/workflow_public.py`（架构不变量 3：后端 → 前端）。
 * 这里不含任何"哪个流程生效"的计算——那是服务端 `resolve_for_run()` 的唯一职责（C-V2）：
 * 前端一旦自己拼一遍，就会出现"界面说 A、实际跑 B"，比看不见更糟。
 */

/** `route` = 按市场路由命中；`default` = 站点默认；`builtin` 仅为旧客户端兼容保留。 */
export type WorkflowSource = 'default' | 'route' | 'builtin' | 'builtin-code';

/** `unseen` 恒译「未观测到」——它**不是**"跳过"，也不是"未执行"（C-V8 / R-W31）。 */
export type StepOutcome = 'done' | 'skipped' | 'unseen';

export type WorkflowMarket = 'CN' | 'HK' | 'US';

export interface OutlineItem {
  key: string;
  title: string;
}

export interface OutlinedStep extends OutlineItem {
  outcome: StepOutcome;
}

export interface EffectiveWorkflow {
  enabled: boolean;
  source: WorkflowSource;
  templateId: string | null;
  templateName: string | null;
  version: number | null;
  market: WorkflowMarket | null;
  /** 服务端拼好（含 `· 港股` 后缀）：前端**不再拼**，避免两处规则漏改（C-V7）。 */
  label: string;
  steps: OutlineItem[];
  gates: OutlineItem[];
  /** `null` ⇒ 整句「预计 N 分钟」隐藏，绝不显示 0（RV3-3）。 */
  estimatedMinutes: number | null;
}

export interface OutlineCounts {
  steps: Record<string, number>;
  gates: Record<string, number>;
}

export interface WorkflowOutline {
  available: boolean;
  templateName: string | null;
  version: number | null;
  source: WorkflowSource;
  adherence: 'full' | 'partial' | 'none' | 'unreported';
  counts: OutlineCounts | null;
  /** `false` ⇒ 只显示计数，不显示逐步骤（轨迹缺失/歧义时的设计内降级）。 */
  traceAvailable: boolean;
  steps: OutlinedStep[];
  gates: OutlinedStep[];
}

export interface WorkflowHealth {
  enabled: boolean;
  default: { templateId: string; templateName: string; version: number | null } | null;
  routes: { market: WorkflowMarket; templateName: string; version: number | null }[];
  lastTrial: { status: string; at: string; templateName: string | null } | null;
  usage7d: { total: number; fallback: number; adherenceFull: number; adherencePartial: number };
  /** `< 5` 样本时前端灰显、**不出比例**（R-W22 / R-V10）。 */
  sampleSufficient: boolean;
}

/**
 * 查询键。`symbol` 进 key 是因为同一份配置对 A 股与港股可能指向不同模板（市场路由）。
 * `staleTime: 30_000` 的搭档（C-V6）：管理员改默认后最多 30 秒体现在界面，
 * 正确性由服务端在生成时解析保证。
 */
export const effectiveKeys = {
  all: ['workflows', 'effective'] as const,
  one: (symbol: string | null) => ['workflows', 'effective', symbol] as const,
  outline: (reportId: string) => ['reports', reportId, 'workflow-outline'] as const,
  health: ['admin', 'workflows', 'health'] as const,
};

/** 生效流程的查询参数（`symbol` 省略时服务端按"无市场"解析默认）。 */
export function effectiveQueryKey(symbol: string | null | undefined): readonly unknown[] {
  return effectiveKeys.one(symbol ?? null);
}
