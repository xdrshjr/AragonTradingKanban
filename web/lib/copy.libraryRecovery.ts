/**
 * 失败报告（临时版）恢复出口的文案（审计缺陷 3 / 方案 B′-1）。
 *
 * 独立成域的理由与 `copy.share.ts` 完全一样：`copy.ts` 已经贴着 800 行阈值
 * （`CLAUDE.md` §二），而这一域自带两条二次确认的标题/正文，塞进去必然越线。
 *
 * 这一域只服务一件事：**一次失败的生成必须留下一个出口**。它们不进 `copy.ts`
 * 还有一个语义上的好处 —— 谁会读这些字，一眼就能看出来（报告库的临时版行）。
 */

export const copyLibraryRecovery = {
  /** 临时版行的两个行内动作（就地替换星标位）。 */
  actions: {
    retry: '重试',
    deleteProvisional: '删除这一版',
  },
  /**
   * 临时版行**不印版本号**。
   *
   * 失败生成仍占一个号（服务端语义，本次不动 —— 见 analysis §7.3 的反例：
   * 改 `next_version` 会撞 `uq_reports_instrument_id_version`），但把那个号印在
   * 列表上会让人以为"这里有一版 v14"，它其实是一份空报告。展示层换成这四个字。
   */
  incompleteVersion: '生成失败',
  /** 重试的二次确认（会真的消耗一次额度，`_finalize_failure` 照记成本）。 */
  retryConfirmTitle: '重新生成这份报告？',
  retryConfirmBody: '将按当前流程重新生成一次，并消耗一次生成额度。',
  retryConsumed: '已发起重新生成',
  /** 删除的二次确认（软删，30 天回收站）。 */
  deleteProvisionalConfirmTitle: '删除这一版？',
  deleteProvisionalConfirmBody: '这一版没有可读内容（生成未完成）。删除后 30 天内仍可在回收站恢复。',
  deleteProvisionalDone: '已删除这一版',
} as const;
