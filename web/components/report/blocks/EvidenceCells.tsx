'use client';

import { copyEvidence } from '@/lib/copy.evidence';
import type { TableColumn } from '@/lib/types';

/**
 * 系统事实表里的三种增强单元格（只在带「系统计算｜」前缀的表里启用，模型自己写的表不动）：
 * - 评分：-2…+2 的发散小条（0 居中），方向用 ▲▼ 与数字并列，不只靠颜色；
 * - 判级：A/B/C/D 徽标，字母 + 形状 + 文字；
 * - 落点：五档小刻度尺，高亮当前档位。
 */

export type EvidenceCellKindName = 'score' | 'grade' | 'bucket';

const SCORE_RE = /^[+-]?\d+(?:\.\d+)?$/;
const GRADE_RE = /^([ABCD])(.*)$/;
const DASHES = /[–—−]/g;

export function evidenceCellKind(column: TableColumn): EvidenceCellKindName | null {
  const label = column.label;
  if (column.key === 'score' || label === '评分' || (label.endsWith('评分') && label.length <= 4)) return 'score';
  if (column.key === 'grade' || label === '判级') return 'grade';
  if (column.key === 'bucket' || label === '落点') return 'bucket';
  return null;
}

export function EvidenceCell({ kind, value }: { kind: EvidenceCellKindName; value: string }) {
  if (kind === 'score') return <ScoreCell value={value} />;
  if (kind === 'grade') return <GradeCell value={value} />;
  return <BucketCell value={value} />;
}

function ScoreCell({ value }: { value: string }) {
  const text = value.trim().replace(DASHES, '-');
  if (!SCORE_RE.test(text)) return <>{value}</>;
  const score = Number(text);
  const clamped = Math.max(-2, Math.min(2, score));
  const half = Math.abs(clamped) / 2 * 50;
  const positive = score > 0;
  const glyph = score > 0 ? '▲' : score < 0 ? '▼' : '–';
  const tone = score > 0 ? 'text-[var(--chart-up)]' : score < 0 ? 'text-[var(--chart-down)]' : 'text-[var(--text-tertiary)]';
  return (
    <span className="inline-flex items-center gap-1.5" data-testid="score-cell" role="img" aria-label={copyEvidence.table.scoreLabel(text)}>
      <span aria-hidden="true" className="relative inline-block h-1.5 w-12 rounded-full bg-[var(--bg-surface-2)]">
        <span className="absolute inset-y-[-1px] left-1/2 w-px bg-[var(--border-strong)]" />
        <span
          data-testid="score-bar"
          className="absolute inset-y-0 rounded-full"
          style={{
            width: `${half}%`,
            left: positive ? '50%' : `${50 - half}%`,
            background: positive ? 'var(--chart-up)' : 'var(--chart-down)',
          }}
        />
      </span>
      <span className={`num ${tone}`}>
        <span aria-hidden="true" className="mr-0.5 text-[9px]">{glyph}</span>
        {text}
      </span>
    </span>
  );
}

function GradeCell({ value }: { value: string }) {
  const match = GRADE_RE.exec(value.trim());
  if (!match) return <>{value}</>;
  const grade = match[1] as 'A' | 'B' | 'C' | 'D';
  const rest = (match[2] ?? '').trim();
  const word = copyEvidence.table.grade[grade] ?? '';
  const shape = { A: '◆', B: '●', C: '▲', D: '■' }[grade];
  const tone = grade === 'A' || grade === 'B' ? 'text-[var(--accent)]' : grade === 'C' ? 'text-[var(--warn)]' : 'text-[var(--danger)]';
  return (
    <span
      data-testid="grade-badge"
      title={copyEvidence.table.gradeLabel(grade, word)}
      className={`inline-flex items-center gap-1 rounded border border-current px-1 text-[11px] font-semibold ${tone}`}
    >
      <span aria-hidden="true" className="text-[8px]">{shape}</span>
      {grade}
      <span className="sr-only">{word}</span>
      {rest ? <span className="text-[10px] font-normal">{rest}</span> : null}
    </span>
  );
}

function BucketCell({ value }: { value: string }) {
  const normalized = value.trim().replace(DASHES, '-');
  const scale = copyEvidence.table.scaleAxis;
  const active = scale.indexOf(normalized);
  if (active < 0) return <>{value}</>;
  return (
    <span className="inline-flex items-center gap-1.5" data-testid="bucket-cell" role="img" aria-label={copyEvidence.table.scaleLabel(normalized)}>
      <span aria-hidden="true" className="inline-flex gap-px">
        {scale.map((name, index) => (
          <span
            key={name}
            className="h-2 w-3.5 rounded-[1px]"
            style={{ background: index === active ? 'var(--accent)' : 'var(--bg-surface-2)' }}
          />
        ))}
      </span>
      <span className="num">{normalized}</span>
    </span>
  );
}
