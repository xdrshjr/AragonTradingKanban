/**
 * 「系统计算」证据块的前端读法（研报深度化 §4.1 / §12.3）。
 *
 * 保留词只有一份真源：仓库根的 `contracts/report_evidence.json`，后端
 * `report_evidence/common.py` 与这里各读一次；`tests/contract.test.ts` 双向断言，
 * 任何一端不得再写第二份字面量。
 */

import contract from '../../contracts/report_evidence.json';

import type { Block, Metric } from './types';

interface EvidenceContract {
  version: number;
  sections: Record<string, { title: string; short: string }>;
  /** ★机构级（§12.1）：四章新章。**独立键**，绝不塞进 `sections`（PR-P1-7）。 */
  proSections: Record<string, { title: string; short: string; group: string }>;
  interpretations: Record<string, { section: string; tone: string; title: string; maxChars: number }>;
  falsifiers: { section: string; heading: string; minItems: number; maxItems: number };
  systemCallouts: Record<string, string>;
  forbidden: string[];
  captionPrefix: string;
  captions: Record<string, string>;
  metricsLabels: Record<string, string[]>;
}

export const EVIDENCE_CONTRACT = contract as unknown as EvidenceContract;

/** `系统计算｜`：系统事实块 `caption` 的识别前缀。 */
export const CAPTION_PREFIX = EVIDENCE_CONTRACT.captionPrefix;

/** 八章模式新增的三章（news / technicals / outlook）。 */
export const DEPTH_SECTION_IDS: readonly string[] = Object.keys(EVIDENCE_CONTRACT.sections);

/** 窄容器里用的短标签；既有五章标题本就 ≤ 4 字，没有短标。 */
export function sectionShortLabel(sectionId: string): string | null {
  return EVIDENCE_CONTRACT.sections[sectionId]?.short ?? null;
}

export function isDepthSection(sectionId: string | null | undefined): boolean {
  return Boolean(sectionId) && DEPTH_SECTION_IDS.includes(sectionId as string);
}

/** 去掉 `系统计算｜` 前缀：角标已经说明了这件事，正文里不再重复。 */
export function stripCaptionPrefix(caption: string | null | undefined): string {
  const text = caption ?? '';
  return text.startsWith(CAPTION_PREFIX) ? text.slice(CAPTION_PREFIX.length) : text;
}

export function hasCaptionPrefix(text: string | null | undefined): boolean {
  return typeof text === 'string' && text.startsWith(CAPTION_PREFIX);
}

/** 系统事实表：`table` 且 `caption` 以保留前缀开头（识别永远限定在本章，由调用方传 `sectionId`）。 */
export function isEvidenceTable(block: Block, sectionId?: string | null): boolean {
  if (block.type !== 'table' || !hasCaptionPrefix(block.caption)) return false;
  return sectionId === undefined || sectionId === null || isDepthSection(sectionId);
}

/**
 * 系统指标卡：位于三个深度章之一，且标签是契约白名单里的那一组
 * （模型写的指标卡不会恰好用满这四个保留标签）。
 */
export function isEvidenceMetrics(items: readonly Metric[], sectionId: string | null | undefined): boolean {
  if (!sectionId || !isDepthSection(sectionId) || items.length === 0) return false;
  const allowed = EVIDENCE_CONTRACT.metricsLabels[sectionId] ?? [];
  return items.every((item) => allowed.includes(item.label));
}

/** 深度章里的图表全部由系统写入（模型在这三章只写解读 callout 与证伪条件）。 */
export function isEvidenceChart(
  chart: { title?: string; note?: string | null; kind?: string },
  sectionId: string | null | undefined,
): boolean {
  return (
    isDepthSection(sectionId) ||
    chart.kind === 'band' ||
    hasCaptionPrefix(chart.title) ||
    hasCaptionPrefix(chart.note)
  );
}

/** 综合入口：块级判定（供 `ReportRenderer` 与测试使用）。 */
export function isEvidenceBlock(block: Block, sectionId?: string | null): boolean {
  switch (block.type) {
    case 'table':
      return isEvidenceTable(block, sectionId);
    case 'metrics':
      return isEvidenceMetrics(block.items, sectionId);
    case 'chart':
      return isEvidenceChart(block.chart, sectionId);
    default:
      return false;
  }
}

/** 块 id（`sectionId#index`）→ 章节 id；`keyMetrics` 之类不含 `#` 的返回 null。 */
export function sectionOfBlockId(blockId: string | null | undefined): string | null {
  if (!blockId) return null;
  const index = blockId.lastIndexOf('#');
  return index > 0 ? blockId.slice(0, index) : null;
}

/** 研判一览条的维度 → 它所在章节与定位到的系统表（`captions` 键；缺省 ⇒ 只切到章节）。 */
const DIMENSION_TARGETS: Record<string, { section: string; caption: string | null }> = {
  fundamentals: { section: 'fundamentals', caption: null },
  valuation: { section: 'valuation', caption: null },
  technicals: { section: 'technicals', caption: 'scorecard' },
  strategy: { section: 'technicals', caption: 'perf' },
  news: { section: 'news', caption: 'newsEvents' },
};

export interface DimensionTarget {
  sectionId: string;
  /** `sectionId#index`；找不到对应系统表时为 null。 */
  blockId: string | null;
}

/** 解析维度的跳转目标：优先定位到该维度所依据的系统表，找不到则只切章节。 */
export function resolveDimensionTarget(
  dimension: { id: string; section?: string | null },
  sections: readonly { id: string; blocks: readonly Block[] }[],
): DimensionTarget | null {
  const preset = DIMENSION_TARGETS[dimension.id];
  const sectionId = dimension.section ?? preset?.section ?? null;
  if (!sectionId) return null;
  const section = sections.find((item) => item.id === sectionId);
  if (!section) return null;
  const caption = preset?.caption ? EVIDENCE_CONTRACT.captions[preset.caption] : null;
  const index = caption
    ? section.blocks.findIndex((block) => block.type === 'table' && (block.caption ?? '').startsWith(caption))
    : -1;
  return { sectionId, blockId: index >= 0 ? `${sectionId}#${index}` : null };
}
