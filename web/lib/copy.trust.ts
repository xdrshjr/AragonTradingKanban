/**
 * 降级成因的**标签**真源（缺陷 3 / spec §3.3.3 / §3.3.4）。
 *
 * 为什么单独一个文件而不是塞进 `copy.ts`：`web/lib/copy.ts` 实测已 **796 行**，
 * `CLAUDE.md` §二 的阈值是 **800 行**（余量 4 行）。本轮 `copy.ts` 只加两行
 * （`import` + `degrade: trustDegrade`），把码表本体留在这里 —— 与
 * `copy.authPages.ts` / `copy.admin.ts` / `copy.arena.ts` 同一套拆法。
 *
 * **只放标签**：解释性长句与阈值句在 `copy.trust.panel.ts`（按需加载）。
 * 首屏预算只剩几 kB，这是刻意的分工（评审 R-1「能延后的全都延后了」）。
 *
 * 键集合与 `contracts/report_quality.json` 逐字相等，两边由
 * `api/tests/test_contract_report_quality.py` 与 `web/tests/trust-percent.test.ts` 守着。
 */

/** 契约里的八个成因码（与 `contracts/report_quality.json` 逐字相等）。 */
export type DegradeReason =
  | 'assembly_errors'
  | 'schema_errors'
  | 'guard_rewrite'
  | 'clamped_fields'
  | 'salvaged_from_text'
  | 'grounding_below_threshold'
  | 'missing_sections'
  | 'coverage_gap';

/** 成因码 → 一行可读的标签（首屏只带这一层）。 */
export const CODES: Record<DegradeReason, string> = {
  assembly_errors: '装配期自检失败',
  schema_errors: '结构不合规',
  guard_rewrite: '护栏改写过',
  clamped_fields: '字段被截短',
  salvaged_from_text: '从正文还原',
  grounding_below_threshold: '接地率低于阈值',
  missing_sections: '缺章节',
  coverage_gap: '覆盖度不齐',
};

export const trustDegrade = {
  /**
   * 列表行与无展开形态的 `title` 用这一句（**一个字都不提比率**）。
   *
   * 评审 R-05：**不**写"因为是早期报告" —— 后端无法保证老报告是唯一一种"无成因"的情形，
   * 界面宁可说"未记录具体原因"，也不替后端编一个原因。
   */
  unknown: '这份报告被判降级，但未记录具体原因；这不代表接地率有问题',
  /** 面板触发按钮的可访问名：`降级：字段被截短、缺章节`。 */
  open: '降级：{labels}',
  codes: CODES,
} as const;

/**
 * 成因码 → 标签（**唯一**的查表入口）。
 *
 * 为什么用函数而不是让调用方直接索引 `codes`：`noUncheckedIndexedAccess` 下
 * `codes[code]` 是 `string | undefined`，而"未知码"是**合法输入**（后端加了新码、
 * 前端还没镜像）。这里把兜底写死一次：标签退回原始 code —— 宁可难看，不可静默。
 */
export function degradeCodeLabel(code: string): string {
  return (CODES as Record<string, string | undefined>)[code] ?? code;
}
