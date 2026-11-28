/**
 * 研究流程的**后台 / 编辑器专属**文案（迭代 3）。
 *
 * 从 `copy.entry.ts` 拆出来：那个文件在 `/[symbol]` 首屏链路上（生成按钮的芯片、报告头部的
 * 流程 chip），而这里的 `feedback`（禁用原因、保存态）与 `health`（后台健康卡）首屏一条都用不到。
 * `check-bundle` 的首屏预算是硬约束，把"谁需要被下载"说清楚就是最省钱的削减（R-V5）。
 */

export const feedbackCopy = {
  processing: '处理中…',
  saving: '正在保存…',
  savingSwitch: '正在保存开关…',
  switchSaved: '开关已保存（立即生效）',
  switchFailed: '开关保存失败，已恢复原状态',
  publishReadonly: '内置模板只读，先「复制为可编辑副本」',
  publishBlocked: '还有 {n} 个校验错误，点这里去修',
  publishNoErrors: '当前草稿没有校验错误',
  undoEmpty: '没有可撤销的修改',
  redoEmpty: '没有可重做的修改',
  saved: '已保存',
  guideSeen: '知道了',
};

export const healthCopy = {
  title: '当前生效情况',
  defaultLabel: '默认流程',
  noDefault: '尚未设置默认流程',
  routesLabel: '按市场路由',
  noRoutes: '没有按市场路由，全部走默认',
  lastTrialLabel: '最近一次试运行',
  noTrial: '还没有试运行过',
  usageLabel: '近 7 天',
  usageLine: '{total} 次生成，{fallback} 次回退内置，采纳度 全/部分 = {full}/{partial}',
  smallSample: '样本不足（少于 5 次），暂不给出比例',
  loadFailed: '健康数据加载失败',
  enabledOn: '流程图谱已启用',
  enabledOff: '流程图谱已关闭（所有人都走内置流程）',
};

export const statusCopy = {
  saved: '已自动保存',
  saving: '保存中…',
  offline: '离线，已缓存本地',
  error: '保存失败',
  rev: 'rev {n}',
  steps: '步骤 {n}',
  gates: '检查点 {n}',
  budget: '估算 ≈ {est}/{max} 回合',
  readonly: '只读',
  problems: '问题',
  errors: '{n} 个错误',
  warnings: '{n} 个警告',
};
