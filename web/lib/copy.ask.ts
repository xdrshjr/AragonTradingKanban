/**
 * 追问面板「深度分析不可用」的**原因分叉**文案。
 *
 * 为什么单独一个文件而不塞进 `copy.ts`：`copy.ts` 已 800/800 行
 * （`web/tests/trust-percent.test.ts` 的 AC-SH-9 断言 ≤ 800 行，`CLAUDE.md` §二）。
 * 这与 `copy.arenaGuest.ts` 同一种处理。
 *
 * 口径：「深度分析」不可用有两种完全不同的原因——
 *   - `engine`：生成引擎确实不可用（`/capabilities.agentMode != 'real'` 或能力缺失）；
 *   - `account`：引擎好得很，但当前主体没有 `ask.deep` 权限（例如游客）。
 * 两者不能共用同一句「生成引擎未就绪」，否则与顶栏「引擎已就绪」自相矛盾。
 */

export const askDeepBlockedCopy = {
  /** 账号无 `ask.deep` 权限（顶层游客等）时的文案；与顶栏「引擎已就绪」不冲突。 */
  account:
    '登录后可使用深度分析（会调用 AI 并消耗每日额度）；游客可用「引用检索」，它直接检索本报告原文',
} as const;
