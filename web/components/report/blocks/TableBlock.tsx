'use client';

import { Check, Copy } from 'lucide-react';
import { useCallback, useState } from 'react';

import { cn } from '@/lib/cn';
import { isEvidenceTable, stripCaptionPrefix } from '@/lib/evidence';
import { normalizeNumberToken, ungroundedValues } from '@/lib/grounding';
import type { GroundingQuality, TableBlock as TableBlockType } from '@/lib/types';
import { useScrollEdges } from '@/lib/useScrollEdges';

import { IconButton } from '../../ui/Button';
import { EvidenceBadge } from '../EvidenceBadge';
import { GroundingDot } from '../GroundingDot';
import { EvidenceCell, evidenceCellKind } from './EvidenceCells';

/**
 * Compare tables: numbers right-aligned, sticky header, TSV copy, horizontal scroll.
 *
 * ★v6（D2 / AC-49）：单元格带 `data-grounded`，未接地的格子挂 `GroundingDot`。
 * 财务表格是纯事实区，所以它是"数字能不能点回去"最该生效的地方。
 */
export function DataTable({
  block,
  quality,
  blockId,
  sectionId,
}: {
  block: TableBlockType;
  /** ★v6：`quality.grounding`；缺席则完全不渲染可信度痕迹。 */
  quality?: GroundingQuality | null;
  /** ★v6：块的派生 id（`lib/blocks.ts`）。 */
  blockId?: string | null;
  /** 所在章节 id：只有「系统计算｜」前缀 + 深度章里的表才挂角标与增强单元格。 */
  sectionId?: string | null;
}) {
  const [copied, setCopied] = useState(false);
  const missing = ungroundedValues(quality, blockId);
  const evidence = isEvidenceTable({ ...block }, sectionId ?? null);
  const wide = block.columns.length > 5;
  const { ref: scrollRef, edges } = useScrollEdges<HTMLDivElement>(block.rows.length);

  const copyTsv = useCallback(async () => {
    const header = block.columns.map((column) => column.label).join('\t');
    const rows = block.rows.map((row) =>
      block.columns.map((column) => String(row[column.key] ?? '')).join('\t'),
    );
    const tsv = [header, ...rows].join('\n');
    try {
      await navigator.clipboard.writeText(tsv);
      setCopied(true);
      setTimeout(() => setCopied(false), 1600);
    } catch {
      setCopied(false);
    }
  }, [block]);

  return (
    <figure className="m-0">
      <div className="overflow-hidden rounded-[var(--radius-md)] border border-[var(--border-subtle)]">
        {block.caption ? (
          <figcaption className="flex items-center justify-between gap-2 border-b border-[var(--border-subtle)] bg-[var(--bg-surface-1)] px-2.5 py-1.5">
            <span className="min-w-0 text-[11.5px] text-[var(--text-secondary)]">
              {evidence ? stripCaptionPrefix(block.caption) : block.caption}
            </span>
            <span className="flex shrink-0 items-center gap-1.5">
              {evidence ? <EvidenceBadge /> : null}
              <IconButton label={copied ? '已复制' : '复制表格'} onClick={copyTsv} className="!size-6">
                {copied ? <Check className="size-3 text-[var(--accent)]" /> : <Copy className="size-3" />}
              </IconButton>
            </span>
          </figcaption>
        ) : null}
        <div
          className="relative"
          data-fade-left={edges.left ? 'true' : undefined}
          data-fade-right={edges.right ? 'true' : undefined}
        >
        <div ref={scrollRef} className="overflow-x-auto" data-wide={wide ? 'true' : undefined}>
          <table className={cn('w-full border-collapse text-[12px]', wide && 'evidence-wide-table min-w-[560px]')}>
            <thead>
              <tr className="bg-[var(--bg-surface-1)]">
                {block.columns.map((column) => (
                  <th
                    key={column.key}
                    scope="col"
                    data-sticky={wide && column === block.columns[0] ? 'true' : undefined}
                    className={cn(
                      'whitespace-nowrap border-b border-[var(--border-subtle)] px-2.5 py-1.5',
                      'text-[11px] font-medium text-[var(--text-tertiary)]',
                      alignClass(column.align),
                    )}
                  >
                    {column.label}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {block.rows.map((row, rowIndex) => (
                <tr key={rowIndex} className="transition-colors hover:bg-[var(--bg-hover)]">
                  {block.columns.map((column) => {
                    const cell = formatCell(row[column.key]);
                    const kind = evidence ? evidenceCellKind(column) : null;
                    const ungrounded = missing.size > 0 && missing.has(normalizeNumberToken(cell));
                    return (
                      <td
                        key={column.key}
                        data-grounded={ungrounded ? 'false' : undefined}
                        data-sticky={wide && column === block.columns[0] ? 'true' : undefined}
                        className={cn(
                          'border-b border-[var(--border-subtle)] px-2.5 py-1.5 text-[var(--text-secondary)]',
                          alignClass(column.align ?? 'left'),
                          (column.align ?? 'left') === 'right' && 'num',
                        )}
                      >
                        {ungrounded ? (
                          <span className="inline-flex items-baseline gap-1">
                            {cell}
                            <GroundingDot value={cell} grounded={false} />
                          </span>
                        ) : kind ? (
                          <EvidenceCell kind={kind} value={cell} />
                        ) : (
                          cell
                        )}
                      </td>
                    );
                  })}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        {edges.right ? <span aria-hidden="true" className="table-fade table-fade-right" /> : null}
        {edges.left ? <span aria-hidden="true" className="table-fade table-fade-left" /> : null}
        </div>
      </div>
    </figure>
  );
}

function alignClass(align?: 'left' | 'right' | 'center' | null): string {
  if (align === 'right') return 'text-right';
  if (align === 'center') return 'text-center';
  return 'text-left';
}

function formatCell(value: string | number | null | undefined): string {
  if (value === null || value === undefined) return '—';
  return String(value);
}
