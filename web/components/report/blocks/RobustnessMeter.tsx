'use client';

import { cn } from '@/lib/cn';
import { num } from '@/lib/format';

/**
 * 过拟合双读数（spec §4.2 / §5.3）。
 *
 * 两个指标语义相反，配色也必须相反：
 *
 * * **DSR（有效夏普）**：越高越好 —— 它是「扣除 N 次试参后，这个夏普还有多可信」；
 * * **PBO（过拟合概率）**：越低越好 —— 它是「样本内最优在样本外掉队的概率」。
 *
 * 把两个都涂成绿色是最容易犯的错：PBO=0.8 会很直观地读成「很好」。
 * 因此本组件用**各自的阈值**着色，并在下面写清判读方向，不靠颜色单独表达。
 *
 * `available=false` 时必须显示 `reason` 原文与门槛（AC-D-14：禁止空白、禁止 `--`、
 * 禁止 0 占位）。
 */

export interface RobustnessMeterProps {
  available: boolean;
  reason?: string | null;
  dsr?: number | null;
  pbo?: number | null;
  trials?: number | null;
  basis?: string | null;
}

/** DSR 判读：≥ 0.9 可信、0.5–0.9 存疑、< 0.5 不可依赖（与 `exporter` 的 grade 同源口径）。 */
export function dsrTone(value: number | null | undefined): 'pos' | 'warn' | 'neg' {
  if (typeof value !== 'number' || !Number.isFinite(value)) return 'warn';
  if (value >= 0.9) return 'pos';
  return value >= 0.5 ? 'warn' : 'neg';
}

/** PBO 判读：≤ 0.2 稳健、0.2–0.5 存疑、≥ 0.5 过拟合风险高。 */
export function pboTone(value: number | null | undefined): 'pos' | 'warn' | 'neg' {
  if (typeof value !== 'number' || !Number.isFinite(value)) return 'warn';
  if (value <= 0.2) return 'pos';
  return value <= 0.5 ? 'warn' : 'neg';
}

const TONE_TEXT: Record<string, string> = {
  pos: 'text-[var(--chart-up)]',
  warn: 'text-[var(--text-secondary)]',
  neg: 'text-[var(--danger)]',
};

function pct(value: number | null | undefined): string {
  return typeof value === 'number' && Number.isFinite(value) ? `${num(value * 100, 0)}%` : '—';
}

export function RobustnessMeter({ available, reason, dsr, pbo, trials, basis }: RobustnessMeterProps) {
  if (!available) {
    return (
      <div className="rounded-[var(--radius-md)] border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] px-3 py-2.5">
        <p className="text-[11.5px] text-[var(--text-tertiary)]">未做多重检验</p>
        <p className="mt-1 text-[11.5px] text-[var(--text-secondary)]">{reason || '该项数据暂不可得'}</p>
      </div>
    );
  }
  return (
    <div className="grid grid-cols-2 gap-px overflow-hidden rounded-[var(--radius-md)] border border-[var(--border-subtle)] bg-[var(--border-subtle)]">
      <div className="bg-[var(--bg-surface-1)] px-3 py-2.5">
        <p className="text-[10.5px] text-[var(--text-tertiary)]">有效夏普 DSR（越高越好）</p>
        <p className={cn('mt-0.5 text-[15px] font-medium tabular-nums', TONE_TEXT[dsrTone(dsr)])}>{pct(dsr)}</p>
      </div>
      <div className="bg-[var(--bg-surface-1)] px-3 py-2.5">
        <p className="text-[10.5px] text-[var(--text-tertiary)]">过拟合概率 PBO（越低越好）</p>
        <p className={cn('mt-0.5 text-[15px] font-medium tabular-nums', TONE_TEXT[pboTone(pbo)])}>{pct(pbo)}</p>
      </div>
      <p className="col-span-2 bg-[var(--bg-surface-1)] px-3 py-1.5 text-[10.5px] text-[var(--text-tertiary)]">
        试参 {trials ?? '—'} 组{basis ? `，观测序列：${basis}` : ''}
      </p>
    </div>
  );
}
