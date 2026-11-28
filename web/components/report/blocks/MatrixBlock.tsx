'use client';

import { useEffect, useMemo, useRef, useState } from 'react';

import { cn } from '@/lib/cn';
import { copyEvidencePro } from '@/lib/copy.evidence.pro';
import { CAPTION_PREFIX, hasCaptionPrefix } from '@/lib/evidence';
import { num } from '@/lib/format';
import type { MatrixBlock as MatrixBlockType, MatrixCell, MatrixValueFormat } from '@/lib/types';

import { EvidenceBadge } from '../EvidenceBadge';

/**
 * 矩阵热力块（`matrix`，spec §15.2 / §15.3）。
 *
 * 四条硬规矩，每一条都对应一个真实的使用场景：
 *
 * 1. **纯 CSS Grid，不引表格库**。12×12 的网格用 Grid 就是几十行，引一个表格库
 *    只为首屏多 40 KB（§11.2 的预算），而唯一的"额外能力"是虚拟滚动——12×12 用不上。
 * 2. **`highlight` 用描边，不用背景色**。背景色在「打印成黑白」与「高对比模式」下
 *    全部消失，那时读者会以为根本没有当前假设格；描边两种场景都活着（后端
 *    `exporter._render_matrix` 的 `class="hl"` 用的是同一条规则）。
 * 3. **数值永远显示**。颜色只是冗余编码：`valueFormat` 决定格式，色阶只帮助扫视。
 *    色盲、黑白打印、屏幕反光时，数字仍然在。
 * 4. **窄栏（< 420px）转行式列表**。12 列挤进 380px 会压缩字号到不可读，而
 *    "横向滚动"在这里救不了——读者要靠行列表头对齐才能读出含义。所以窄栏直接
 *    换成"每行一卡"，数值一个不少。判据是**容器实际宽度**（ResizeObserver），
 *    不是媒体查询：报告面板可以被拖宽拖窄，视口宽度完全说明不了问题。
 */

const NARROW_WIDTH = 420;

/**
 * 容器实际宽度。**0 或量不到时按"宽"处理**：jsdom 里 `getBoundingClientRect()`
 * 恒为 0，若把 0 当窄栏，单元测试与 SSR 首帧就会拿到行式列表——那是把"没量到"
 * 当成"很窄"，错的。窄栏只在真的量到 < 420px 时才生效。
 */
function useMeasuredWidth(): { ref: React.RefObject<HTMLDivElement | null>; width: number } {
  const ref = useRef<HTMLDivElement | null>(null);
  const [width, setWidth] = useState(0);

  useEffect(() => {
    const element = ref.current;
    if (!element) return undefined;
    const measure = (): void => {
      const next = element.getBoundingClientRect().width;
      setWidth((prev) => (prev === next ? prev : next));
    };
    measure();
    if (typeof ResizeObserver === 'undefined') return undefined;
    const observer = new ResizeObserver(measure);
    observer.observe(element);
    return () => observer.disconnect();
  }, []);

  return { ref, width };
}

/** `valueFormat` → 单元格文本。**唯一**的格式化出口（后端 `MATRIX_FORMATTERS` 同组）。 */
export function formatMatrixValue(
  value: number | null | undefined,
  format: MatrixValueFormat | null | undefined,
): string {
  if (value === null || value === undefined || !Number.isFinite(value)) return '—';
  switch (format ?? 'number') {
    case 'percent':
      // 后端存的是比值（0.31 ⇒ 31.0%），不是百分数 —— 与 `exporter` 逐字对齐。
      return `${(value * 100).toFixed(1)}%`;
    case 'price':
    case 'sharpe':
    case 'number':
    default:
      return num(value, 2);
  }
}

/** 单元格背景：5 档分位映射。返回 CSS 值；`null` 表示不上色（缺口）。 */
export function cellBackground(
  value: number | null | undefined,
  scale: { min: number; max: number; diverging: boolean },
  colorScale: 'diverging' | 'sequential' | null | undefined,
): string | null {
  if (value === null || value === undefined || !Number.isFinite(value)) return null;
  const { min, max, diverging } = scale;
  if (colorScale === 'sequential') {
    const span = max - min || 1;
    const bucket = Math.min(5, Math.max(1, Math.ceil(((value - min) / span) * 5) || 1));
    return `color-mix(in srgb, var(--accent) ${bucket * 12}%, transparent)`;
  }
  if (!diverging) return null;
  if (value === 0) return 'color-mix(in srgb, var(--text-tertiary) 12%, transparent)';
  // 负数红、正数青绿：与「涨红跌绿」的行情色**故意不同**，因为这里的正负是
  // "偏离中点多少"而不是"涨还是跌"，沿用行情色会被读成涨跌。
  const tone = value < 0 ? 'var(--danger)' : 'var(--accent)';
  const magnitude = value < 0 ? Math.abs(value) / (Math.abs(min) || 1) : value / (Math.max(max, 0) || 1);
  const bucket = Math.min(5, Math.max(1, Math.ceil(magnitude * 5)));
  return `color-mix(in srgb, ${tone} ${bucket * 12}%, transparent)`;
}

/** 标题：系统块的标题统一带「系统计算｜」前缀，已有前缀时不重复。 */
export function matrixCaption(title: string): string {
  return hasCaptionPrefix(title) ? title : `${CAPTION_PREFIX}${title}`;
}

interface ScaleModel {
  min: number;
  max: number;
  diverging: boolean;
}

function buildScale(cells: readonly MatrixCell[]): ScaleModel {
  const values = cells
    .map((cell) => cell.value)
    .filter((value): value is number => typeof value === 'number' && Number.isFinite(value));
  if (values.length === 0) return { min: 0, max: 0, diverging: false };
  const min = Math.min(...values);
  const max = Math.max(...values);
  return { min, max, diverging: min < 0 && max > 0 };
}

export function MatrixBlock({ block }: { block: MatrixBlockType }) {
  const { ref, width } = useMeasuredWidth();
  const scale = useMemo(() => buildScale(block.cells), [block.cells]);
  const grid = useMemo(() => {
    const byKey = new Map<string, MatrixCell>();
    for (const cell of block.cells) byKey.set(`${cell.row}\u0000${cell.col}`, cell);
    return byKey;
  }, [block.cells]);

  const narrow = width > 0 && width < NARROW_WIDTH;
  const rowLabel = block.rowLabel ?? '';
  const colLabel = block.colLabel ?? '';

  return (
    <figure
      ref={ref}
      data-testid="matrix-block"
      data-matrix-narrow={narrow ? 'true' : undefined}
      className="m-0 overflow-hidden rounded-[var(--radius-md)] border border-[var(--border-subtle)] bg-[var(--bg-surface-1)]"
    >
      <figcaption className="flex flex-wrap items-baseline justify-between gap-x-2 gap-y-0.5 border-b border-[var(--border-subtle)] px-3 py-1.5">
        <span className="min-w-0 text-[12px] font-medium text-[var(--text-secondary)]">
          {matrixCaption(block.title)}
          {rowLabel || colLabel ? (
            <span className="ml-1.5 text-[10.5px] font-normal text-[var(--text-tertiary)]">
              （行：{rowLabel || '—'}；列：{colLabel || '—'}）
            </span>
          ) : null}
        </span>
        <EvidenceBadge />
      </figcaption>

      {narrow ? (
        <MatrixList block={block} grid={grid} scale={scale} />
      ) : (
        <MatrixGrid block={block} grid={grid} scale={scale} />
      )}

      {narrow ? (
        <p className="border-t border-[var(--border-subtle)] px-3 py-1 text-[10px] text-[var(--text-tertiary)]">
          {copyEvidencePro.matrix.narrowHint}
        </p>
      ) : null}

      {block.footnote ? (
        <p className="border-t border-[var(--border-subtle)] px-3 py-1.5 text-[10.5px] leading-snug text-[var(--text-tertiary)]">
          {block.footnote}
        </p>
      ) : null}
    </figure>
  );
}

function MatrixGrid({
  block,
  grid,
  scale,
}: {
  block: MatrixBlockType;
  grid: Map<string, MatrixCell>;
  scale: ScaleModel;
}) {
  // 首列给行标签留 4.5rem 的下限：再窄就连"快线 5"这种标签都断行了。
  const template = `minmax(4.5rem, auto) repeat(${block.cols.length}, minmax(0, 1fr))`;
  return (
    <div
      role="table"
      aria-label={matrixCaption(block.title)}
      aria-rowcount={block.rows.length + 1}
      aria-colcount={block.cols.length + 1}
      className="overflow-visible p-2"
    >
      <div role="row" className="grid gap-px" style={{ gridTemplateColumns: template }}>
        <div
          role="columnheader"
          className="sticky left-0 z-[1] bg-[var(--bg-surface-2)] px-1.5 py-1 text-[9.5px] font-medium text-[var(--text-tertiary)]"
        >
          {block.rowLabel ? `${block.rowLabel}\\${block.colLabel}` : ''}
        </div>
        {block.cols.map((col) => (
          <div
            key={col}
            role="columnheader"
            className="sticky top-0 z-[1] truncate bg-[var(--bg-surface-2)] px-1.5 py-1 text-center text-[10px] font-medium text-[var(--text-secondary)]"
            title={col}
          >
            {col}
          </div>
        ))}
      </div>

      {block.rows.map((row) => (
        <div
          key={row}
          role="row"
          className="grid gap-px"
          style={{ gridTemplateColumns: template }}
        >
          <div
            role="rowheader"
            className="sticky left-0 z-[1] truncate bg-[var(--bg-surface-1)] px-1.5 py-1.5 text-[10.5px] font-medium text-[var(--text-secondary)]"
            title={row}
          >
            {row}
          </div>
          {block.cols.map((col) => {
            const cell = grid.get(`${row}\u0000${col}`);
            return (
              <MatrixCellView
                key={col}
                cell={cell}
                row={row}
                col={col}
                block={block}
                scale={scale}
              />
            );
          })}
        </div>
      ))}
    </div>
  );
}

function MatrixCellView({
  cell,
  row,
  col,
  block,
  scale,
}: {
  cell: MatrixCell | undefined;
  row: string;
  col: string;
  block: MatrixBlockType;
  scale: ScaleModel;
}) {
  const value = cell?.value ?? null;
  const hasValue = typeof value === 'number' && Number.isFinite(value);
  const text = hasValue ? formatMatrixValue(value, block.valueFormat) : cell?.label ?? '—';
  const background = cellBackground(value, scale, block.colorScale);
  return (
    <div
      role="cell"
      data-matrix-cell={`${row}/${col}`}
      data-highlight={cell?.highlight ? 'true' : undefined}
      // 描边表达「当前假设格」（§15.3）：打印成黑白、系统高对比模式下都不会消失。
      className={cn(
        'num relative px-1.5 py-1.5 text-center text-[11px] tabular-nums',
        hasValue ? 'text-[var(--text-primary)]' : 'text-[var(--text-tertiary)]',
        cell?.highlight && 'outline-2 -outline-offset-2 outline-[var(--text-primary)]',
      )}
      style={background ? { backgroundColor: background } : undefined}
      title={cell?.label && hasValue ? cell.label : undefined}
    >
      {text}
    </div>
  );
}

/** 窄栏：每行一张卡，列名与数值成对出现（横向滚动在这里救不了对齐问题）。 */
function MatrixList({
  block,
  grid,
  scale,
}: {
  block: MatrixBlockType;
  grid: Map<string, MatrixCell>;
  scale: ScaleModel;
}) {
  return (
    <ul data-testid="matrix-list" className="m-0 flex list-none flex-col gap-1.5 p-2">
      {block.rows.map((row) => (
        <li
          key={row}
          className="rounded-[var(--radius-sm)] border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] px-2 py-1.5"
        >
          <p className="text-[11px] font-medium text-[var(--text-secondary)]">{row}</p>
          <dl className="mt-1 grid grid-cols-2 gap-x-2 gap-y-0.5">
            {block.cols.map((col) => {
              const cell = grid.get(`${row}\u0000${col}`);
              const value = cell?.value ?? null;
              const hasValue = typeof value === 'number' && Number.isFinite(value);
              const background = cellBackground(value, scale, block.colorScale);
              return (
                <div
                  key={col}
                  data-matrix-cell={`${row}/${col}`}
                  data-highlight={cell?.highlight ? 'true' : undefined}
                  className={cn(
                    'flex min-w-0 items-baseline justify-between gap-1.5 rounded-[2px] px-1',
                    cell?.highlight && 'outline-2 -outline-offset-2 outline-[var(--text-primary)]',
                  )}
                  style={background ? { backgroundColor: background } : undefined}
                >
                  <dt className="min-w-0 truncate text-[9.5px] text-[var(--text-tertiary)]">{col}</dt>
                  <dd
                    className={cn(
                      'num m-0 shrink-0 text-[11px] tabular-nums',
                      hasValue ? 'text-[var(--text-primary)]' : 'text-[var(--text-tertiary)]',
                    )}
                  >
                    {hasValue ? formatMatrixValue(value, block.valueFormat) : cell?.label ?? '—'}
                  </dd>
                </div>
              );
            })}
          </dl>
        </li>
      ))}
    </ul>
  );
}
