/**
 * 报告库「空结果」与「无权限」两族的文案（审计缺陷 2 / 缺陷 4）。
 *
 * 为什么独立成域，而不是塞进 `copy.ts`：`copy.ts` 恰好压在 `CLAUDE.md` §二 的 800 行
 * 阈值上（`web/tests/trust-percent.test.ts` 机器化断言），再往里加必定越线。
 * 这与 `copy.libraryRecovery.ts` / `copy.share.ts` 的拆法完全一致。
 *
 * 两族文案共同回答同一个问题：**列表空了 / 按键没反应时，用户怎么知道发生了什么、
 * 以及下一步能做什么**。把它们放一起，是为了让「有出口」这件事在一个地方被看全。
 */

export const copyLibraryStates = {
  /**
   * ★缺陷 2：`starred` / `archived` 的空结果**不是**「账号从未生成过报告」。
   *
   * 这两句必须与 `copy.library.empty`（真的没有报告）分开，否则一位有 22 份报告的
   * 用户点「归档 0」会读到「还没有生成的报告」——一句与事实相反的文案。
   */
  emptyStarred: '还没有星标的报告',
  emptyStarredBody: '在列表里按 P 给报告加星标，之后就能从这里直达',
  emptyArchived: '归档里还没有报告',
  emptyArchivedBody: '按 Delete 归档不再关注的版本，它们会留在这里',
  /** 空态的恢复出口（`{total}` 由调用点填入全部版本数）。 */
  clearFilter: '清除筛选 · 看全部 {total} 份',
  /** 计数为 0 的 chip 的悬停说明：点之前就知道结果必然为空。 */
  emptyHintZeroFilter: '这一项当前是 0 份',

  /**
   * ★缺陷 4：`P` 星标只对 `canCurate` 的主体生效（`pinned` 是全站可见旗标，RV-10）。
   *
   * 过去它**静默** `break`：按了没反应，用户无法区分「我没选中」与「功能坏了」。
   * 这句就是那条缺失的反馈，同时说明「谁能做」。
   */
  starRequiresCurator: '星标（置顶）只有管理员能做，你当前身份按 P 不会生效',
  /** 页脚按能力拼装：无 `canCurate` 时给这一项加注，而不是把它藏掉装作没有。 */
  keysNeedsCurator: '需管理员',
  keysNeedsManage: '仅本人可归档',
  /** 同上：`Delete` 归档受 `canManage` 门控，过去同样静默。 */
  archiveRequiresManage: '归档只有报告的所有者能做，你当前身份按 Delete 不会生效',
} as const;
