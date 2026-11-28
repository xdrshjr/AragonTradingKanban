/**
 * 12 章 → 5 组的**前端镜像**（spec §15.1 / AC-PR-44）。
 *
 * 三个真源，各管一段，谁也不许重写另一段的字面量：
 * 1. 章**顺序**：`api/app/schemas/report.py::FULL_SECTION_ORDER_V2`（12 章，逐字镜像）；
 * 2. 四章新章：`contracts/report_evidence.json::proSections`
 *    （`PRO_SECTION_IDS` 的键集合、标题与 `group` 都必须与它一致）；
 * 3. 标题：深度三章与四章新章来自契约，核心五章来自
 *    `api/app/services/report_evidence/sections.py::SECTION_TITLES`。
 *
 * ★为什么标题写成**字面量**而不是 `import contract from '../../contracts/...json'`：
 *
 * 1. **守的是"镜像"而不是"引用"**。若这里直接读契约，`contract.test.ts` 里那条
 *    「`proSections` 键集合 === `PRO_SECTION_IDS`」的断言就变成同义反复——它永远绿，
 *    后端把 `macro` 改名成 `macro_v2` 时前端一行不改也能通过。写成字面量，契约一变
 *    测试就红，这正是 AC-PR-44 想要的。
 * 2. **首屏预算**（§11.2，实测 246.2 / 250）。本模块被 `ReportHeader`（首屏）引用，
 *    引一次 5.4 KB 的契约 JSON 会把整份契约拖进首屏 chunk，而字段值只有二十来条。
 */

/** 5 个分组 id。其中三个与契约 `proSections[*].group` 同字面量（`facts` / `evidence` / `disclosure`）。 */
export type SectionGroupId = 'conclusion' | 'facts' | 'evidence' | 'inference' | 'disclosure';

/** 契约里四章新章的 id（键集合必须与 `contracts/report_evidence.json::proSections` 一致）。 */
export const PRO_SECTION_IDS = ['macro', 'peers', 'flows', 'disclosure'] as const;

export type ProSectionId = (typeof PRO_SECTION_IDS)[number];

/** 12 章的规范顺序，逐字镜像 `FULL_SECTION_ORDER_V2`。 */
export const SECTION_ORDER = [
  'thesis',
  'macro',
  'news',
  'fundamentals',
  'peers',
  'technicals',
  'valuation',
  'flows',
  'outlook',
  'risks',
  'catalysts',
  'disclosure',
] as const;

export type SectionId = (typeof SECTION_ORDER)[number];

export interface SectionGroup {
  id: SectionGroupId;
  /** 组标题（中文，长度 ≤ 4 字，窄栏也放得下）。 */
  title: string;
  /** 组内章节，顺序与 `SECTION_ORDER` 一致。 */
  sections: readonly SectionId[];
}

/** 5 组 12 章。组顺序即导航里的显示顺序：结论先行 → 事实 → 证据 → 推断 → 合规。 */
export const SECTION_GROUPS: readonly SectionGroup[] = [
  { id: 'conclusion', title: '结论', sections: ['thesis'] },
  {
    id: 'facts',
    title: '事实',
    sections: ['macro', 'news', 'fundamentals', 'peers'],
  },
  {
    id: 'evidence',
    title: '证据',
    sections: ['technicals', 'valuation', 'flows'],
  },
  { id: 'inference', title: '推断', sections: ['outlook', 'risks', 'catalysts'] },
  { id: 'disclosure', title: '合规', sections: ['disclosure'] },
] as const;

/** 章节标题镜像。★契约改动必须同步这里，否则 `contract.test.ts` 会红。 */
export const SECTION_TITLES: Readonly<Record<SectionId, string>> = {
  // ── 核心五章：`report_evidence/sections.py::SECTION_TITLES` ──
  // 注：`thesis` 在机构级（level 2）文档里写作「投资结论」，但后端**没有**把这个
  // 第二套标题落到任何可读常量上（只有一句注释），所以这里只镜像真实存在的字面量。
  thesis: '核心逻辑',
  fundamentals: '基本面',
  valuation: '估值',
  risks: '风险',
  catalysts: '催化剂与跟踪项',
  // ── 深度三章：`contracts/report_evidence.json::sections` ──
  news: '资讯与舆情',
  technicals: '技术面与回测',
  outlook: '综合研判与预测',
  // ── ★机构级四章：`contracts/report_evidence.json::proSections` ──
  macro: '宏观与市场背景',
  peers: '同业对比与相对估值',
  flows: '资金面与市场情绪',
  disclosure: '数据口径与合规声明',
};

/** 窄栏短标签。核心五章没有短标（标题本就 ≤ 4 字），返回 `null`。 */
export const SECTION_SHORT_TITLES: Readonly<Record<string, string>> = {
  news: '资讯',
  technicals: '技术',
  outlook: '研判',
  macro: '宏观',
  peers: '同业',
  flows: '资金',
  disclosure: '合规',
};

/** 四章新章的分组，镜像契约 `proSections[*].group`。 */
export const PRO_SECTION_GROUPS: Readonly<Record<ProSectionId, SectionGroupId>> = {
  macro: 'facts',
  peers: 'facts',
  flows: 'evidence',
  disclosure: 'disclosure',
};

/** 章节 id → 是否属于契约新增的四章。 */
export function isProSection(sectionId: string | null | undefined): boolean {
  return Boolean(sectionId) && (PRO_SECTION_IDS as readonly string[]).includes(sectionId as string);
}

/** 章节 id → 所属分组；未知 id（老文档的自由章节）返回 `null`。 */
export function sectionGroupOf(sectionId: string | null | undefined): SectionGroupId | null {
  if (!sectionId) return null;
  for (const group of SECTION_GROUPS) {
    if ((group.sections as readonly string[]).includes(sectionId)) return group.id;
  }
  return null;
}

/** 分组 id → 该组的章节 id（未知分组返回空数组）。 */
export function sectionsOfGroup(groupId: SectionGroupId): readonly SectionId[] {
  return SECTION_GROUPS.find((group) => group.id === groupId)?.sections ?? [];
}

/** 章节 id → 中文标题；未知 id 原样返回（不抛、不显示 undefined）。 */
export function sectionTitle(sectionId: string): string {
  return (SECTION_TITLES as Record<string, string>)[sectionId] ?? sectionId;
}

/** 章节 id → 窄栏短标签；没有短标时返回 `null`。 */
export function sectionShortTitle(sectionId: string): string | null {
  return SECTION_SHORT_TITLES[sectionId] ?? null;
}
