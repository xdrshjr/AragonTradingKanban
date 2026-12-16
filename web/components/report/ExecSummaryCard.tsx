'use client';

import { AlertTriangle, ArrowUpRight, Target, TrendingDown } from 'lucide-react';

import { cn } from '@/lib/cn';
import { copyEvidencePro } from '@/lib/copy.evidence.pro';
import { asOfText, percentFromRatio, price } from '@/lib/format';
import type { ExecSummaryBlock } from '@/lib/types';

import { ConfidenceMeter } from './ConfidenceMeter';

/**
 * 首屏结论卡（`execSummary` 块，spec §15.2）。
 *
 * 位置决定了它只回答四个问题：**什么评级、值多少、离现在多远、有多确定**。
 * 理由与风险各三条并排——不是装饰性的摘要，而是"为什么敢下这个结论"与
 * "什么会让它错"的对偶呈现；只列理由不列风险，就是把研究报告写成推销材料。
 *
 * 三条硬规矩：
 * 1. **不写交易指令**。「上行空间 +12.3%」是估值结论，不是"买入"；评级徽标只
 *    显示后端给的 `rating` 原文，前端不做"buy ⇒ 建议买入"这类映射。
 * 2. **`asOf` 与 `depthLevel` 弱化放右下角**。它们是口径信息（这份结论基于哪天
 *    的数据、深到第几档），不是卖点；放在标题旁会抢走目标价的注意力。
 * 3. **缺值显示 `—` 而不是隐藏整格**。隐藏会让读者以为"这家公司没有目标价"，
 *    而实际上只是这次没算出来。
 */

const RATING_TONE: Record<string, string> = {
  buy: 'border-[var(--chart-up)]/40 bg-[var(--chart-up)]/10 text-[var(--chart-up)]',
  hold: 'border-[var(--border-strong)] bg-[var(--bg-surface-2)] text-[var(--text-secondary)]',
  sell: 'border-[var(--chart-down)]/40 bg-[var(--chart-down)]/10 text-[var(--chart-down)]',
  watch: 'border-[var(--info)]/35 bg-[var(--info-weak)] text-[var(--info)]',
};

/** 评级徽标的配色：认得的四种走语义色，其余（后端自由文案）落回中性灰。 */
export function ratingToneClass(rating: string): string {
  return RATING_TONE[rating.toLowerCase()] ?? RATING_TONE.hold!;
}

export function ExecSummaryCard({
  block,
  timezone,
}: {
  block: ExecSummaryBlock;
  /** 与报告头同源的仪器时区：两处「数据时点」必须同一时区、同一格式。 */
  timezone?: string;
}) {
  const horizon = `${block.horizonDays} 天`;
  return (
    <section
      data-testid="exec-summary-card"
      aria-label={copyEvidencePro.exec.title}
      className="relative rounded-[var(--radius-md)] border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] px-3 pb-8 pt-2.5"
    >
      <header className="flex flex-wrap items-center gap-x-3 gap-y-2">
        <span
          data-testid="exec-rating"
          className={cn(
            'inline-flex items-center rounded-full border px-2 py-0.5 text-[11.5px] font-semibold',
            ratingToneClass(block.rating),
          )}
        >
          {block.rating}
        </span>

        <span className="flex items-baseline gap-1.5">
          <Target className="size-3.5 shrink-0 self-center text-[var(--text-tertiary)]" aria-hidden="true" />
          <span className="text-[9.5px] text-[var(--text-tertiary)]">{copyEvidencePro.exec.target}</span>
          <span className="num text-[16px] font-semibold tabular-nums text-[var(--text-primary)]">
            {price(block.targetPrice, 2)}
          </span>
          <span className="text-[9.5px] text-[var(--text-tertiary)]">/ {horizon}</span>
        </span>

        <span className="flex items-baseline gap-1">
          {block.upside !== null && block.upside !== undefined && block.upside < 0 ? (
            <TrendingDown className="size-3.5 shrink-0 self-center text-[var(--chart-down)]" aria-hidden="true" />
          ) : (
            <ArrowUpRight className="size-3.5 shrink-0 self-center text-[var(--chart-up)]" aria-hidden="true" />
          )}
          <span className="text-[9.5px] text-[var(--text-tertiary)]">{copyEvidencePro.exec.upside}</span>
          <span
            className={cn(
              'num text-[13px] font-semibold tabular-nums',
              block.upside !== null && block.upside !== undefined && block.upside < 0
                ? 'text-[var(--chart-down)]'
                : 'text-[var(--chart-up)]',
            )}
          >
            {percentFromRatio(block.upside, 1)}
          </span>
        </span>

        <ConfidenceMeter
          value={block.confidence}
          basis={block.confidenceBasis}
          className="ml-auto"
          size={48}
        />
      </header>

      <div className="mt-2.5 grid gap-2.5 sm:grid-cols-2">
        <ReasonList title={copyEvidencePro.exec.reasons} items={block.reasons} tone="pos" />
        <ReasonList title={copyEvidencePro.exec.risks} items={block.risks} tone="neg" />
      </div>

      {/* 口径信息：弱化放右下角（不抢目标价的注意力，但也不藏起来）。 */}
      <p className="absolute bottom-1.5 right-2.5 flex items-center gap-1.5 text-[9.5px] text-[var(--text-tertiary)]">
        <span>{copyEvidencePro.exec.asOf} {asOfText(block.asOf, timezone)}</span>
        <span aria-hidden="true">·</span>
        <span>{copyEvidencePro.exec.depth(block.depthLevel)}</span>
      </p>
    </section>
  );
}

function ReasonList({
  title,
  items,
  tone,
}: {
  title: string;
  items: readonly string[];
  tone: 'pos' | 'neg';
}) {
  return (
    <div data-testid={`exec-${tone === 'pos' ? 'reasons' : 'risks'}`}>
      <p className="mb-1 text-[9.5px] font-medium uppercase tracking-wide text-[var(--text-tertiary)]">
        {title}
      </p>
      <ul className="m-0 list-none space-y-1 pl-0">
        {items.map((item, index) => (
          <li key={index} className="flex gap-1.5 text-[11.5px] leading-snug text-[var(--text-secondary)]">
            {tone === 'pos' ? (
              <span
                aria-hidden="true"
                className="mt-[6px] size-[5px] shrink-0 rounded-full bg-[var(--accent)]"
              />
            ) : (
              <AlertTriangle
                className="mt-[2px] size-3 shrink-0 text-[var(--warn)]"
                aria-hidden="true"
              />
            )}
            <span className="min-w-0">{item}</span>
          </li>
        ))}
      </ul>
    </div>
  );
}
