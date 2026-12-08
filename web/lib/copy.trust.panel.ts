/**
 * 「降级」面板的文案（缺陷 3 / spec §3.3.3 / 评审 R-1）。
 *
 * 为什么与 `copy.trust.ts` 分开：只有**点开**「降级」的人才需要成因解释与阈值句，
 * 而首屏预算只剩几 kB（干净基线实测 255/250，已经超了）。把解释性长句留在这个
 * 按需加载的模块里，首屏只保留一行 `unknown` 与按钮的可访问名模板。
 */

import type { DegradeReason } from './copy.trust';

/** 面板标题（`aria-label`）。 */
export const degradePanelTitle = '降级原因';

/**
 * 阈值说明。数字写死在这里是**刻意的**：它是 `GROUNDED_THRESHOLD` 的中文投影，
 * `web/tests/trust-percent.test.ts` 断言它出现 `90%`，两边改一处就会红。
 */
export const degradeThreshold = '接地率低于 90% 才算接地不足（阈值 = 0.9，前后端同源）。';

/** 为什么「降级」不能与百分比并排比较。 */
export const degradeSeparates = '「降级」是报告状态，「接地率」是数字溯源比率——两者判据不同。';

/** 成因码 → 一句解释（首屏只带标签，解释只在这里）。 */
export const degradeExplains: Record<DegradeReason, string> = {
  assembly_errors: '报告拼装阶段有一步没通过自检。这是我们这边的问题，不是模型正文写坏了。',
  schema_errors: '交回的文档没有通过结构校验，部分内容按最小可渲染形态保留。',
  guard_rewrite: '文档里有非法取值，护栏把它改成了中性值——被改那一处的原值不再可信。',
  clamped_fields: '有字段超过格式上限，已按句界截短；截掉的部分不在报告里。',
  salvaged_from_text: '结构化结果缺失，这份报告是从模型正文里还原出来的，不保证与原意逐字一致。',
  grounding_below_threshold: '散文里的数字能在快照中找到依据的比例低于 90%。',
  missing_sections: '应有一节没有产出，已补空壳：那一节没有分析结论。',
  coverage_gap: '12 章硬性块不完整，逐章记分板有缺口。',
};

/** 未知码的解释留空：标签退回原始 code（宁可难看，不可静默）。 */
export function degradeExplain(code: string): string {
  return (degradeExplains as Record<string, string | undefined>)[code] ?? '';
}
