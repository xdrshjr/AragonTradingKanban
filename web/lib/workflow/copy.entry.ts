/**
 * 首屏与编辑器都要用的流程文案（迭代 3 · `workflow-entry-visibility`）。
 *
 * **为什么单独一个文件**：这些字符串出现在 `/[symbol]` 首屏（生成按钮旁的芯片、报告头部的
 * 流程 chip）。原先它们住在 `copy.workflow.ts` 里，而那个文件 `import { ROLES, SECTIONS }
 * from './contract'`，于是**整个 `contracts/workflow.json`（8.9 KB）被拖进首屏包**——
 * `check-bundle` 实测首屏 256.1 kB > 245 kB 预算，就是这条链。
 *
 * 拆分的纪律：字符串仍然**只在这里定义一次**，`copy.workflow.ts` 把它们原样并入
 * `copyWorkflow.entry / meta / feedback / health`，因此"单一真源"没有被打破，
 * 只是把"谁需要被下载"这件事说清楚了（R-V5 的削减手段，不是放宽预算）。
 *
 * 本文件**不得** import `contract` / 任何 JSON。
 */

export const entryCopy = {
  chipAria: '查看本次研究使用的流程：{label}',
  chipTitle: '按「{label}」研究',
  builtin: '按内置研究流程',
  closed: '按内置研究流程（流程图谱已关闭）',
  open: '查看流程',
  outlineTitle: '本次按「{name}」第 {version} 版研究',
  outlineTitleBuiltin: '本次按内置研究流程',
  stepsHeading: '研究步骤',
  gatesHeading: '检查点',
  gateNote: '不通过会重跑对应的数据步骤',
  minutes: '预计 {n} 分钟',
  footnote: '采纳度会在报告头部显示 · 流程由管理员维护',
  manage: '管理此流程',
  empty: '管理员尚未发布任何流程模板，本次按内置流程研究',
  loading: '正在读取研究流程…',
};

export const metaCopy = {
  chipTitle: '按「{label}」研究',
  chipTitleBuiltin: '按内置流程研究',
  expand: '查看逐步骤',
  stepsHeading: '逐步骤状态',
  gatesHeading: '检查点',
  countsOnly: '逐步骤明细不可用（该报告早于此版本）',
  progress: '已完成 {done}/{total} 步',
  jumpHint: '报告生成后可跳转',
  gatePassed: '已核对，继续',
  gateRerun: '已回退重跑，最多 {n} 次',
  unseen: '未观测到',
  done: '已完成',
  skipped: '已跳过',
  manage: '管理此流程',
  outlineFailed: '逐步骤明细加载失败',
  stepsCount: '步骤 {done}/{total}',
  gatesCount: '检查点 {done}/{total}',
};



/** 采纳度四态的人话（报告头部 chip 与读屏共用）。 */
export const adherenceCopy: Record<string, string> = {
  full: '完全遵循',
  partial: '部分遵循',
  none: '未汇报',
  unreported: '未要求汇报',
};

/** 编辑器状态栏与分析面板用到的短句（首屏的流程 chip 也复用 steps/gates 两行）。 */

/**
 * `{name}` 占位替换（与 `lib/copy.ts::fill` 同语义）。
 *
 * **放在这里而不是 `copy.workflow.ts`**：那个文件要 import `./contract`（整张 8.9 KB 的
 * `contracts/workflow.json`），而首屏组件只需要这个纯函数。见本文件头部说明。
 */
export function fillText(template: string, values: Record<string, string | number>): string {
  return template.replace(/\{(\w+)\}/g, (_, key: string) => String(values[key] ?? ''));
}
