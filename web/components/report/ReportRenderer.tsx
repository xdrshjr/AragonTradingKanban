'use client';

import { AlertTriangle } from 'lucide-react';
import dynamic from 'next/dynamic';
import { memo } from 'react';

import { sectionOfBlockId } from '@/lib/evidence';
import type { Block, GroundingQuality, SourceRef } from '@/lib/types';

import { RichText } from './CitationChip';
import { CalloutCard } from './blocks/CalloutBlock';
import { ChartView } from './blocks/ChartBlock';
import { BulletList, Comparables, QuoteCard, ScenarioTable, Timeline } from './blocks/MiscBlocks';
import { MetricGrid } from './blocks/MetricsBlock';
import { DataTable } from './blocks/TableBlock';

/**
 * ★v6 G1：块脚注是**可选层**，所以它单独一个 async chunk。
 *
 * 没有 `quality.grounding` 的报告（早期版本、临时版、mock）永远不会渲染它，
 * 而这些报告本就不需要为可信度层付首屏成本（AC-35 / AC-52）。
 */
const BlockFootnote = dynamic(() => import('./BlockFootnote').then((module) => module.BlockFootnote), {
  ssr: false,
  loading: () => null,
});

/**
 * Block dispatcher (spec §5.3 / §6.3).
 *
 * `switch` on `type` with an exhaustive never-check, plus a runtime fallback for
 * unknown types so a future schema addition renders a labelled card instead of
 * crashing the page (§5.2 "未知块 → 通用降级卡片").
 *
 * ★v6（O-7）：数字溯源的呈现**不新增任何分派分支**。块外层包一层 `BlockFootnote`
 * （正文块的块脚注），`metrics` / `table` 两种**已有**结构化组件内部各自多一个
 * `GroundingDot`。12 种块的分派键一个没变 —— 所以 `?block=` 深链语义与 Tab/全文
 * 两种容器都自动共用同一套渲染。
 */

export interface ReportRendererProps {
  blocks: Block[];
  sources?: SourceRef[];
  onUnknown?: (type: string) => void;
  /**
   * Optional `blockId` per block, aligned with `blocks` (★V4-P1-2 / AC-41).
   *
   * The id itself is derived on the backend and mirrored in `lib/blocks.ts`; the
   * renderer only stamps it onto the DOM so a search hit or an ask citation can
   * scroll to it. Passing `null` means "no target" (e.g. a heading the panel hides).
   */
  blockIds?: (string | null)[];
  /**
   * ★v6 G1：`quality.grounding`。**缺席即不渲染任何可信度痕迹**（降级永不上抛）——
   * 早期报告没有这个键，界面上就该什么都没有，而不是"0 个未接地"的假安心。
   */
  quality?: GroundingQuality | null;
  /** 块脚注里点一条样本 → 跳到该块（通常等同于"就在这里"，但读屏与键盘需要它）。 */
  onJumpToBlock?: (blockId: string) => void;
}

/** DOM-safe id for a block: `business#3` → `block-business-3`. */
export function blockDomId(blockId: string): string {
  return `block-${blockId.replace(/[^A-Za-z0-9_-]/g, '-')}`;
}

const HEADING_CLASS: Record<number, string> = {
  2: 'text-[17px] font-semibold tracking-tight text-[var(--text-primary)] mt-5 first:mt-0',
  3: 'text-[15px] font-semibold text-[var(--text-primary)] mt-4 first:mt-0',
  4: 'text-[13.5px] font-semibold uppercase tracking-wide text-[var(--text-secondary)] mt-3 first:mt-0',
};

function Heading({ level, text }: { level: 2 | 3 | 4; text: string }) {
  const className = HEADING_CLASS[level] ?? HEADING_CLASS[3];
  const id = `h-${slug(text)}`;
  if (level === 2) return <h2 id={id} className={className}>{text}</h2>;
  if (level === 4) return <h4 id={id} className={className}>{text}</h4>;
  return <h3 id={id} className={className}>{text}</h3>;
}

function slug(text: string): string {
  return text
    .trim()
    .toLowerCase()
    .replace(/[^\w\u4e00-\u9fa5]+/g, '-')
    .replace(/^-+|-+$/g, '')
    .slice(0, 48);
}

export function UnknownBlock({ type }: { type: string }) {
  return (
    <div
      data-testid="unknown-block"
      className="flex items-start gap-2 rounded-[var(--radius-md)] border border-dashed border-[var(--border-strong)] bg-[var(--bg-surface-1)] px-2.5 py-2"
    >
      <AlertTriangle className="mt-0.5 size-3.5 shrink-0 text-[var(--warn)]" aria-hidden="true" />
      <p className="text-[11.5px] leading-snug text-[var(--text-tertiary)]">
        未识别的块类型 <code className="mono text-[var(--text-secondary)]">{type || 'unknown'}</code>
        ，已跳过渲染（不影响其余内容）。
      </p>
    </div>
  );
}

function BlockView({
  block,
  sources,
  quality,
  blockId,
}: {
  block: Block;
  sources: SourceRef[];
  quality?: GroundingQuality | null;
  blockId: string | null;
}) {
  switch (block.type) {
    case 'paragraph':
      return (
        <p className="text-[15px] leading-[1.8] text-[var(--text-primary)]">
          <RichText text={block.text} sources={sources} />
        </p>
      );
    case 'heading':
      return <Heading level={block.level} text={block.text} />;
    case 'bullets':
      return <BulletList items={block.items} sources={sources} />;
    case 'callout':
      return (
        <CalloutCard
          tone={block.tone}
          title={block.title}
          text={block.text}
          renderText={(value: string) => <RichText text={value} sources={sources} />}
        />
      );
    case 'metrics':
      return <MetricGrid items={block.items} compact quality={quality} blockId={blockId} sectionId={sectionOfBlockId(blockId)} />;
    case 'table':
      return <DataTable block={block} quality={quality} blockId={blockId} sectionId={sectionOfBlockId(blockId)} />;
    case 'chart':
      return <ChartView chart={block.chart} sectionId={sectionOfBlockId(blockId)} />;
    case 'quote':
      return <QuoteCard text={block.text} attribution={block.attribution} />;
    case 'timeline':
      return <Timeline events={block.events} sources={sources} />;
    case 'comparables':
      return <Comparables peers={block.peers} />;
    case 'scenario':
      return <ScenarioTable scenarios={block.scenarios} />;
    case 'divider':
      return <hr className="my-4 border-0 border-t border-[var(--border-subtle)]" />;
    default: {
      // Exhaustiveness check: if a new block type lands in `Block` and is not
      // handled above, TypeScript fails HERE rather than at runtime.
      const exhaustive: never = block;
      const unknown = exhaustive as { type?: string };
      return <UnknownBlock type={String(unknown?.type ?? 'unknown')} />;
    }
  }
}

export const ReportRenderer = memo(function ReportRenderer({
  blocks,
  sources = [],
  blockIds,
  quality,
  onJumpToBlock,
}: ReportRendererProps) {
  return (
    <div className="report-prose space-y-3">
      {blocks.map((block, index) => {
        const blockId = blockIds?.[index] ?? null;
        return (
          <div
            key={index}
            id={blockId ? blockDomId(blockId) : undefined}
            data-block-id={blockId ?? undefined}
            className="scroll-mt-4 rounded-[var(--radius-sm)] transition-colors data-[highlighted]:bg-[var(--warn-weak)]"
          >
            <BlockView block={block} sources={sources} quality={quality} blockId={blockId} />
            {/* 包在块**外层**（O-7）：分派表不动，12 种块一个分支都不加。
                只有该块真的有未接地样本时 `BlockFootnote` 自己返回 null。 */}
            {blockId ? (
              <BlockFootnote quality={quality} blockId={blockId} onJump={onJumpToBlock} />
            ) : null}
          </div>
        );
      })}
    </div>
  );
});
