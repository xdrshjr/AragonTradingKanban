'use client';

import { cn } from '@/lib/cn';

/**
 * 结论可信度四级色阶（spec §4.6 / §5.3）—— 全站**唯一**的强度实现。
 *
 * 四级 `strong / moderate / weak / anecdotal` 由后端按「样本量 + 跨源一致性 + 历史校准」
 * 打分决定（`evidence_strength.py`），前端不重算分数：分级规则一旦有两份实现，
 * 同一份报告在两个页面上就会出现两种颜色。
 *
 * 配色是**有序**的（不是语义红绿）：强→弱是一个连续量，用同一色系的深浅表达，
 * 避免「弱」被读成「下跌」。`anecdotal` 单独用虚线边框，因为它的含义不是「更弱」，
 * 而是「样本不足，仅供参考」——那是性质差异，不是程度差异。
 */

export type StrengthGrade = 'strong' | 'moderate' | 'weak' | 'anecdotal';

const GRADE_ORDER: StrengthGrade[] = ['strong', 'moderate', 'weak', 'anecdotal'];

const GRADE_TEXT: Record<StrengthGrade, string> = {
  strong: '强',
  moderate: '中',
  weak: '弱',
  anecdotal: '样本不足',
};

const GRADE_CLASS: Record<StrengthGrade, string> = {
  strong: 'border-[var(--accent)] text-[var(--text-primary)]',
  moderate: 'border-[var(--border-strong)] text-[var(--text-secondary)]',
  weak: 'border-[var(--border-subtle)] text-[var(--text-tertiary)]',
  anecdotal: 'border-dashed border-[var(--border-subtle)] text-[var(--text-tertiary)]',
};

export interface StrengthMeterProps {
  grade: StrengthGrade;
  score?: number | null;
  gaps?: string[];
}

export function StrengthMeter({ grade, score, gaps = [] }: StrengthMeterProps) {
  const rank = GRADE_ORDER.indexOf(grade);
  return (
    <div className="flex flex-col gap-1.5 rounded-[var(--radius-md)] border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] px-3 py-2.5">
      <div className="flex items-center gap-1.5">
        <span className="text-[10.5px] text-[var(--text-tertiary)]">结论可信度</span>
        {GRADE_ORDER.map((item, index) => (
          <span
            key={item}
            aria-hidden
            className={cn(
              'h-1.5 w-5 rounded-full transition-colors',
              index <= rank ? 'bg-[var(--accent)]' : 'bg-[var(--chart-grid)]',
            )}
          />
        ))}
        <span className={cn('ml-1 rounded border px-1.5 py-0.5 text-[10.5px]', GRADE_CLASS[grade])}>
          {GRADE_TEXT[grade]}
        </span>
        {typeof score === 'number' && Number.isFinite(score) ? (
          <span className="ml-auto text-[10.5px] tabular-nums text-[var(--text-tertiary)]">得分 {score}</span>
        ) : null}
      </div>
      {gaps.length > 0 ? (
        <ul className="flex flex-col gap-0.5">
          {gaps.map((gap) => (
            <li key={gap} className="text-[10.5px] text-[var(--text-tertiary)]">
              · {gap}
            </li>
          ))}
        </ul>
      ) : null}
    </div>
  );
}
