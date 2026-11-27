'use client';

import { cn } from '@/lib/cn';
import { copyEvidence, directionWord } from '@/lib/copy.evidence';
import { num } from '@/lib/format';
import type { QuantDigest, QuantDigestDim } from '@/lib/types';

/**
 * 研判一览条（研报深度化 §12.5）：五个维度的"证据条"，三秒读懂方向、分歧与置信度。
 *
 * 数据只来自后端派生的 `quality.quant.digest`，**前端不重算**。涨跌色走 `--chart-up/down`，
 * 方向另用 ▲▼ 与文字表达（色盲友好）；数据不足的维度画虚线框并给出原因，不伪装成中性。
 */

function signed(value: number | null | undefined, digits = 2): string {
  if (value === null || value === undefined || Number.isNaN(value)) return copyEvidence.digest.insufficient;
  return `${value > 0 ? '+' : ''}${num(value, digits)}`;
}

function glyph(score: number | null | undefined): string {
  if (score === null || score === undefined) return '';
  if (score >= 0.5) return '▲';
  if (score <= -0.5) return '▼';
  return '–';
}

function toneClass(score: number | null | undefined): string {
  if (score === null || score === undefined) return 'text-[var(--text-tertiary)]';
  if (score >= 0.5) return 'text-[var(--chart-up)]';
  if (score <= -0.5) return 'text-[var(--chart-down)]';
  return 'text-[var(--text-secondary)]';
}

function bandText(digest: QuantDigest): string | null {
  const band = digest.band80;
  if (!band) return null;
  if (band.text) return band.text;
  if (band.p10 === null || band.p10 === undefined || band.p90 === null || band.p90 === undefined) return null;
  return `${num(band.p10, 0)}–${num(band.p90, 0)}`;
}

function Pips({ percent }: { percent: number }) {
  const filled = Math.max(0, Math.min(5, Math.round(percent / 20)));
  return (
    <span aria-hidden="true" className="tracking-[-0.1em] text-[var(--accent)]">
      {'▮'.repeat(filled)}
      <span className="text-[var(--border-strong)]">{'▯'.repeat(5 - filled)}</span>
    </span>
  );
}

export function ReportDigest({
  digest,
  onSelectDimension,
}: {
  digest: QuantDigest;
  onSelectDimension?: (dimension: QuantDigestDim) => void;
}) {
  const dims = digest.dims ?? [];
  const band = bandText(digest);
  const label = digest.label ?? directionWord(digest.score);
  return (
    <section
      aria-label={copyEvidence.digest.region}
      data-testid="report-digest"
      className="report-digest mt-3 rounded-[var(--radius-md)] border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] px-3 py-2"
    >
      <p className="flex flex-wrap items-baseline gap-x-4 gap-y-1 text-[11.5px] text-[var(--text-secondary)]">
        <span className="flex items-baseline gap-1.5">
          <span className="text-[var(--text-tertiary)]">{copyEvidence.digest.score}</span>
          <span className={cn('num text-[15px] font-semibold', toneClass(digest.score))}>
            {signed(digest.score)}
          </span>
          {digest.score !== null && digest.score !== undefined ? (
            <span className={cn('text-[11px]', toneClass(digest.score))}>
              <span aria-hidden="true">{glyph(digest.score)}</span>
              {label}
            </span>
          ) : null}
        </span>
        {digest.coverage !== null && digest.coverage !== undefined ? (
          <span className="flex items-baseline gap-1.5">
            <Pips percent={digest.coverage} />
            <span className="text-[var(--text-tertiary)]">{copyEvidence.digest.coverage}</span>
            <span className="num">{num(digest.coverage, 0)}%</span>
          </span>
        ) : null}
        {digest.dispersion !== null && digest.dispersion !== undefined ? (
          <span className="flex items-baseline gap-1.5">
            <span className="text-[var(--text-tertiary)]">{copyEvidence.digest.dispersion}</span>
            <span className="num">{num(digest.dispersion, 2)}</span>
          </span>
        ) : null}
        {band ? (
          <span className="flex items-baseline gap-1.5 sm:ml-auto">
            <span className="text-[var(--text-tertiary)]">{copyEvidence.digest.band}</span>
            <span className="num">{band}</span>
            <span className="text-[10.5px] text-[var(--text-tertiary)]">（{copyEvidence.digest.neutralDrift}）</span>
          </span>
        ) : null}
      </p>
      {dims.length > 0 ? (
        <ul role="list" aria-label={copyEvidence.digest.list} className="mt-2 flex flex-wrap gap-1.5">
          {dims.map((dim) => (
            <DimensionChip key={dim.id} dim={dim} onSelect={onSelectDimension} />
          ))}
        </ul>
      ) : null}
    </section>
  );
}

function DimensionChip({
  dim,
  onSelect,
}: {
  dim: QuantDigestDim;
  onSelect?: (dimension: QuantDigestDim) => void;
}) {
  const unavailable = dim.available === false || dim.score === null || dim.score === undefined;
  if (unavailable) {
    const reason = dim.reason ?? copyEvidence.digest.insufficient;
    return (
      <li
        data-dim={dim.id}
        data-available="false"
        title={copyEvidence.digest.unavailable(dim.label, reason)}
        className="rounded-full border border-dashed border-[var(--border-strong)] px-2 py-0.5 text-[11px] text-[var(--text-tertiary)]"
      >
        <span className="sr-only">{copyEvidence.digest.unavailable(dim.label, reason)}</span>
        <span aria-hidden="true">
          {dim.label} {copyEvidence.digest.insufficient}
        </span>
      </li>
    );
  }
  const score = signed(dim.score);
  const direction = dim.direction ?? directionWord(dim.score);
  return (
    <li data-dim={dim.id} data-available="true">
      <button
        type="button"
        onClick={() => onSelect?.(dim)}
        aria-label={copyEvidence.digest.jump(dim.label, score, direction)}
        className={cn(
          'inline-flex items-baseline gap-1 rounded-full border border-[var(--border-subtle)] px-2 py-0.5 text-[11px]',
          'bg-[var(--bg-canvas)] transition-colors hover:bg-[var(--bg-hover)]',
          'focus-visible:outline focus-visible:outline-2 focus-visible:outline-[var(--accent-ring)]',
        )}
      >
        <span className="text-[var(--text-secondary)]">{dim.label}</span>
        <span className={cn('num font-medium', toneClass(dim.score))}>
          <span aria-hidden="true" className="mr-0.5 text-[9px]">{glyph(dim.score)}</span>
          {score}
        </span>
      </button>
    </li>
  );
}
