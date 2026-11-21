'use client';

import { useId } from 'react';

import { cn } from '@/lib/cn';
import { copyRouting } from '@/lib/workflow/copy.routing';
import { fillText } from '@/lib/workflow/copy.workflow';
import type { StarterSummary } from '@/lib/workflow/types.routing';

const t = copyRouting.gallery;

/** 卡片取值：`blank` | `builtin` | `starter:<id>`。 */
export type GalleryChoice = string;

export const BUILTIN_LEVELS: string[][] = [['S1'], ['S2', 'S3'], ['G1'], ['S4'], ['S5'], ['S6']];
export const BLANK_LEVELS: string[][] = [];

const WIDTH = 56;
const HEIGHT = 36;
const PAD = 5;

interface Placed {
  key: string;
  x: number;
  y: number;
}

function place(levels: string[][]): Placed[] {
  const columns = levels.length;
  const tallest = Math.max(...levels.map((level) => level.length), 1);
  const stepX = columns > 1 ? (WIDTH - 2 * PAD) / (columns - 1) : 0;
  const stepY = tallest > 1 ? (HEIGHT - 2 * PAD) / (tallest - 1) : 0;
  const placed: Placed[] = [];
  levels.forEach((level, column) => {
    const offset = ((tallest - level.length) * stepY) / 2;
    level.forEach((key, row) => {
      placed.push({
        key,
        x: columns > 1 ? PAD + column * stepX : WIDTH / 2,
        y: tallest > 1 ? PAD + offset + row * stepY : HEIGHT / 2,
      });
    });
  });
  return placed;
}

/** 56×36 的结构缩略图：纯 SVG（不加载 `@xyflow/react`，守列表路由的包体预算）。 */
export function StarterThumbnail({ levels, label }: { levels: string[][]; label?: string }) {
  const nodes = place(levels);
  const byLevel = levels.map((level) => nodes.filter((node) => level.includes(node.key)));
  const lines: Array<[Placed, Placed]> = [];
  byLevel.forEach((from, index) => {
    for (const source of from) for (const target of byLevel[index + 1] ?? []) lines.push([source, target]);
  });
  return (
    <svg
      width={WIDTH}
      height={HEIGHT}
      viewBox={`0 0 ${WIDTH} ${HEIGHT}`}
      role={label ? 'img' : undefined}
      aria-label={label}
      aria-hidden={label ? undefined : true}
      focusable="false"
      data-testid="starter-thumbnail"
    >
      {nodes.length === 0 ? (
        <g stroke="currentColor" strokeWidth="1.2" fill="none" opacity="0.7">
          <circle cx={PAD + 3} cy={HEIGHT / 2} r="3" />
          <line x1={PAD + 7} y1={HEIGHT / 2} x2={WIDTH - PAD - 7} y2={HEIGHT / 2} strokeDasharray="2 2" />
          <circle cx={WIDTH - PAD - 3} cy={HEIGHT / 2} r="3" />
        </g>
      ) : null}
      <g stroke="currentColor" strokeWidth="0.8" opacity="0.45">
        {lines.map(([from, to]) => (
          <line key={`${from.key}-${to.key}`} x1={from.x} y1={from.y} x2={to.x} y2={to.y} />
        ))}
      </g>
      {nodes.map((node) =>
        node.key.startsWith('G') ? (
          <rect
            key={node.key}
            x={node.x - 3}
            y={node.y - 3}
            width="6"
            height="6"
            transform={`rotate(45 ${node.x} ${node.y})`}
            fill="var(--bg-surface-1)"
            stroke="var(--accent)"
            strokeWidth="1.1"
          />
        ) : (
          <rect key={node.key} x={node.x - 3} y={node.y - 2.5} width="6" height="5" rx="1" fill="var(--accent)" />
        ),
      )}
    </svg>
  );
}

interface CardSpec {
  value: GalleryChoice;
  name: string;
  hint: string;
  steps: number;
  gates: number;
  levels: string[][];
}

function cardsOf(starters: StarterSummary[]): CardSpec[] {
  const cards: CardSpec[] = [
    { value: 'blank', name: t.blank, hint: t.blankHint, steps: 0, gates: 0, levels: BLANK_LEVELS },
    { value: 'builtin', name: t.builtin, hint: t.builtinHint, steps: 6, gates: 1, levels: BUILTIN_LEVELS },
  ];
  for (const starter of starters) {
    cards.push({
      value: `starter:${starter.id}`,
      name: starter.name,
      hint: fillText(t.scenario, { text: starter.scenario }),
      steps: starter.stepCount,
      gates: starter.gateCount,
      levels: starter.levels,
    });
  }
  return cards;
}

function metaText(card: CardSpec): string {
  const gateText = card.gates > 0 ? fillText(t.gates, { n: card.gates }) : t.noGates;
  return `${fillText(t.steps, { n: card.steps })} · ${gateText}`;
}

export interface StarterGalleryProps {
  starters: StarterSummary[];
  /** 当前选中的卡片；复制已有流程时为 `null`（没有卡片被选中）。 */
  value: GalleryChoice | null;
  onChange: (value: GalleryChoice) => void;
  disabled?: boolean;
}

/** 「从模板库开始」：空白 + 内置 + 起步模板的单选卡片网格（原生 radio，键盘方向键可用）。 */
export function StarterGallery({ starters, value, onChange, disabled = false }: StarterGalleryProps) {
  const group = useId();
  return (
    <div
      role="radiogroup"
      aria-label={t.label}
      className="grid grid-cols-1 gap-2 sm:grid-cols-2"
      data-testid="starter-gallery"
    >
      {cardsOf(starters).map((card) => {
        const checked = value === card.value;
        const titleId = `${group}-${card.value}-title`;
        return (
          <label
            key={card.value}
            className={cn(
              'flex cursor-pointer items-start gap-2.5 rounded-[var(--radius-md)] border p-2.5 transition-colors',
              'focus-within:ring-2 focus-within:ring-[var(--accent-ring)]',
              checked
                ? 'border-[var(--accent)] bg-[var(--accent-weak)]'
                : 'border-[var(--border-subtle)] bg-[var(--bg-surface-1)] hover:bg-[var(--bg-hover)]',
              disabled && 'cursor-not-allowed opacity-60',
            )}
          >
            <input
              type="radio"
              name={group}
              value={card.value}
              checked={checked}
              disabled={disabled}
              aria-labelledby={titleId}
              onChange={() => onChange(card.value)}
              className="sr-only"
            />
            <span className="shrink-0 text-[var(--text-tertiary)]">
              <StarterThumbnail
                levels={card.levels}
                label={fillText(t.thumbLabel, { name: card.name, steps: card.steps })}
              />
            </span>
            <span className="min-w-0">
              <span id={titleId} className="block text-[12.5px] font-medium text-[var(--text-primary)]">
                {card.name}
              </span>
              <span className="block text-[11.5px] leading-snug text-[var(--text-tertiary)]">{card.hint}</span>
              <span className="mono mt-0.5 block text-[11px] text-[var(--text-secondary)]">{metaText(card)}</span>
            </span>
          </label>
        );
      })}
    </div>
  );
}
