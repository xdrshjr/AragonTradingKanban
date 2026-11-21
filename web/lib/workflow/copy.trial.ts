/** 试运行 / 运行记录 / 回放的中文文案（集中放这里，组件不内联，§10.3.2–§10.3.5）。 */

import type { TraceState, TrialAdherence, TrialStatus } from './types';

export const ADHERENCE_LABELS: Record<TrialAdherence, string> = {
  full: '完整',
  partial: '部分',
  none: '无',
  unreported: '未上报',
};

export const TRIAL_STATUS_LABELS: Record<TrialStatus, string> = {
  running: '运行中',
  succeeded: '成功',
  failed: '失败',
  cancelled: '已取消',
};

/** 回放节点的四态：图标 + 文字 + 颜色，不只靠颜色（a11y）。 */
export const TRACE_STATE_LABELS: Record<TraceState, { icon: string; text: string }> = {
  done: { icon: '✔', text: '已完成' },
  skip: { icon: '⤼', text: '已跳过' },
  start: { icon: '◐', text: '进行中/未收尾' },
  unseen: { icon: '○', text: '未观测到' },
};

/** 后端稳定错误码 → 一句中文说明（不识别的码原样展示）。 */
export const TRIAL_ERROR_TEXT: Record<string, string> = {
  workflow_disabled: '研究流程功能已关闭，不能发起试运行。',
  workflow_trial_busy: '你已有进行中的流程试运行，请等待其结束。',
  workflow_trial_limit: '今日流程试运行次数已达上限。',
  workflow_trial_instrument_busy: '该标的正在被生成，换一个标的或稍后再试。',
  workflow_revision_conflict: '你点下去的时候草稿已被改动，请重新试运行。',
  workflow_invalid: '草稿存在校验错误，修复后才能试运行。',
  instrument_not_found: '无法解析该标的，请检查代码。',
  budget_exceeded: '本月预算已用尽，不能发起试运行。',
  monthly_budget_exceeded: '本月预算已用尽，不能发起试运行。',
  interrupted: '服务重启，运行被中断。',
  cancelled: '试运行已取消。',
};

export const trialCopy = {
  panel: {
    ariaLabel: '流程试运行',
    heading: '试运行',
    intro: '对草稿、某个版本或内置流程挑一个真实标的跑一次真实生成。结果不入库、不影响任何用户，只在这里给你看。',
    costNote: '试运行会产生真实的模型花费，并计入本月预算（不扣用户日额度）。',
    sourceLabel: '流程来源',
    sourceDraft: '当前草稿',
    sourceBuiltin: '内置流程',
    sourceVersion: (version: number) => `已发布版本 v${version}`,
    symbolLabel: '标的代码',
    symbolPlaceholder: '例如 600519',
    symbolHint: '选冷门标的，或避开交易时段：试运行期间该标的用户暂时无法生成。',
    run: '开始试运行',
    running: '运行中…',
    estimate: (usd: number) => `预估成本约 $${usd.toFixed(3)}`,
    draftBlocked: '草稿存在错误，不能试运行。',
    disabledReadOnly: '窄屏下不能发起试运行。',
    listTitle: '最近的试运行',
    listEmpty: '还没有试运行。填一个标的，点【开始试运行】。',
    listFailed: '试运行记录加载失败。',
    started: '试运行已开始，画布会随进度点亮。',
    progress: (done: number, total: number) => `步骤进度 ${done}/${total}`,
    viewReplay: '回放',
    viewReport: '查看报告',
    retry: '再试一次',
    cancel: '取消',
    columns: { source: '来源', symbol: '标的', status: '状态', adherence: '遵循度', grounded: '接地率', tokens: 'token', cost: '成本', duration: '耗时', time: '时间' },
    sourceText: (kind: string, version: number | null, revision: number | null) =>
      kind === 'draft' ? `草稿${revision ? ` r${revision}` : ''}` : kind === 'version' ? `v${version ?? '?'}` : '内置',
    pickForCompare: (symbol: string) => `选择试运行 ${symbol} 用于并排对比`,
  },
  publish: {
    tried: (adherence: string, grounded: string) => `✔ 该草稿已试运行（${adherence} · 接地 ${grounded}）`,
    stale: '⚠ 草稿在试运行后又改过',
    none: 'ⓘ 尚未试运行',
    hint: '仅作提示，不阻断发布。',
  },
  versions: {
    verification: '验证',
    lastTrial: (adherence: string, grounded: string) => `最近试运行 ${adherence} · 接地 ${grounded}`,
    noTrial: '尚无试运行',
    production: (full: number, partial: number, none: number) => `生产遵循度 完整 ${full} · 部分 ${partial} · 无 ${none}`,
    noProduction: '尚无生产运行',
  },
  history: {
    ariaLabel: '运行记录',
    heading: '运行记录',
    filterAll: '全部',
    filterTrial: '试运行',
    filterProduction: '生产',
    kindTrial: '试运行',
    kindProduction: '生产',
    empty: '还没有基于该模板的运行。可以先做一次【试运行】。',
    failed: '运行记录加载失败。',
    columns: { kind: '类型', symbol: '标的', label: '版本', status: '状态', adherence: '遵循度', duration: '耗时', tokens: 'token', cost: '成本', grounded: '接地率' },
    open: (symbol: string) => `回放 ${symbol} 的这次运行`,
    selectTwo: '勾选 2 条已完成的试运行，可并排对比。',
    compare: '并排对比',
    noGrounded: '—',
  },
  compare: {
    title: '并排对比',
    differentSymbol: '标的不同，数值不可直接比较',
    close: '关闭对比',
    loading: '正在加载对比数据…',
    failed: '对比数据加载失败。',
    rows: { source: '来源', symbol: '标的', tokens: 'token', cost: '成本', duration: '耗时', grounded: '接地率', adherence: '遵循度', chars: '章节字数' },
  },
  replay: {
    ariaLabel: '流程回放',
    banner: (parts: string[]) => `回放 · ${parts.join(' · ')}`,
    live: '试运行进行中，画布实时更新',
    viewReport: '查看报告',
    exit: '退出回放',
    exitHint: '按 Esc 退出回放',
    loading: '正在加载回放数据…',
    failed: '回放数据加载失败。',
    unknownNodes: (count: number) => `${count} 条轨迹无法对应到图`,
    legendTitle: '图例',
    legendNote: '进度是观测，不是强制：「未观测到」不等于没有执行。',
    readOnlyTitle: '回放期间画布只读，请先退出回放',
    notesDropped: '轨迹过长，备注已省略',
    noTrace: '这次运行还没有轨迹。',
    stateAria: (title: string, state: string) => `${title}：${state}`,
  },
  sheet: {
    title: '流程试运行结果',
    banner: '流程试运行结果 · 未入库 · 仅管理员可见',
    loading: '正在加载结果…',
    failed: '结果加载失败。',
    fallback: (reason: string) => `这次试运行的流程编译失败，已回退为内置流程（原因：${reason}）。`,
    failedRun: '这次试运行没有成功。',
    noResult: '没有可展示的报告结果。',
    close: '关闭',
    risks: '风险',
    sources: '数据来源',
  },
} as const;
