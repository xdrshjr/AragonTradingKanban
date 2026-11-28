'use client';

import { cn } from '@/lib/cn';
import { copyEvidencePro } from '@/lib/copy.evidence.pro';
import type { ProfessionalCoverage } from '@/lib/types';

/**
 * 章级状态点（spec §15.1 / AC-PR-41）。
 *
 * 三态由 `professionalCoverage.missing` 决定，**只有这一个数据源**：
 *
 * | 状态 | 含义 | 判据 |
 * | --- | --- | --- |
 * | 绿 `present` | 这一章有内容 | 不在 `missing` 里 |
 * | 黄 `degraded` | 有内容但降级过（callout 说明为什么缺） | 在 `missing` 里、但页面上这章仍渲染了块 |
 * | 灰 `missing` | 这一章根本没有 | 在 `missing` 里、且没有块 |
 *
 * ★为什么不干脆"缺 = 灰"：机构级报告里 `flows` 可能"数据不可得但出了 callout"，
 * 那是**降级**而不是**缺失**——读者需要分清"这条结论没有资金面支撑"和"这份报告
 * 根本没做资金面"，前者是研究结论的一部分，后者是残次品。
 *
 * 颜色不是唯一编码：每颗点都带 `title` 与 `aria-label`（"资金面：降级"），
 * 打印成黑白时读者仍能从字数看出哪几个是问题。
 */

export type SectionStatus = 'present' | 'degraded' | 'missing';

export interface SectionStatusDotsProps {
  /** 该文档实际有的章节 id（按文档顺序）。 */
  sectionIds: readonly string[];
  coverage?: ProfessionalCoverage | null;
  className?: string;
}

/** 单章状态。`coverage == null`（老报告 / level 0-1）一律返回 `null`：**不回填**。 */
export function sectionStatus(
  sectionId: string,
  sectionIds: readonly string[],
  coverage?: ProfessionalCoverage | null,
): SectionStatus | null {
  if (!coverage) return null;
  const missing = coverage.missing ?? [];
  if (!missing.includes(sectionId)) return 'present';
  return sectionIds.includes(sectionId) ? 'degraded' : 'missing';
}

const STYLE: Record<SectionStatus, { dot: string; label: string }> = {
  present: { dot: 'bg-[var(--accent)]', label: copyEvidencePro.status.present },
  degraded: { dot: 'bg-[var(--warn)]', label: copyEvidencePro.status.degraded },
  missing: { dot: 'bg-[var(--text-tertiary)]', label: copyEvidencePro.status.missing },
};

/** 一颗点（供大纲逐行使用）。 */
export function SectionStatusDot({
  status,
  title,
}: {
  status: SectionStatus | null;
  title: string;
}) {
  if (!status) return null;
  const style = STYLE[status];
  return (
    <span
      data-testid="section-status-dot"
      data-status={status}
      title={`${title}：${style.label}`}
      aria-label={`${title}：${style.label}`}
      className={cn('inline-block size-[7px] shrink-0 rounded-full', style.dot)}
    />
  );
}

/** 一串点（供报告头做"覆盖度一览"，顺序同文档）。 */
export function SectionStatusDots({ sectionIds, coverage, className }: SectionStatusDotsProps) {
  if (!coverage) return null;
  const present = sectionIds.filter((id) => sectionStatus(id, sectionIds, coverage) === 'present').length;
  const degraded = sectionIds.filter((id) => sectionStatus(id, sectionIds, coverage) === 'degraded').length;
  const missing = Math.max(0, coverage.sectionsExpected - present - degraded);
  return (
    <span
      data-testid="section-status-dots"
      title={`${copyEvidencePro.status.coverage(coverage.sectionsPresent, coverage.sectionsExpected)} · ${
        copyEvidencePro.status.degraded
      } ${degraded} · ${copyEvidencePro.status.missing} ${missing}`}
      className={cn('inline-flex items-center gap-[3px]', className)}
    >
      {sectionIds.map((id) => (
        <SectionStatusDot key={id} status={sectionStatus(id, sectionIds, coverage)} title={id} />
      ))}
    </span>
  );
}
