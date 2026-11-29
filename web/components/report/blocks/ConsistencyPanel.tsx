'use client';

import { AlertTriangle, CheckCircle2, Info } from 'lucide-react';

import { cn } from '@/lib/cn';

/**
 * 跨章一致性审计结果（spec §4.5 / §5.3）。
 *
 * 三种态各有独立外观，**不可合并**：
 *
 * * `pass`：绿色勾 + 「已通过 N 项」——让读者看得见系统确实检查过，而不只是没报错；
 * * `warn` / `conflict`：琥珀色，列出每一条矛盾与它的等级（P0 / P1）；
 * * `unavailable`：灰色信息条 + `reason` 原文——「没检查」绝不能被画成「通过」。
 *
 * 这条区分是本轮反复出现的同一条原则：无数据不是合格。
 */

export interface ConsistencyFinding {
  kind: string;
  risk: string;
  text: string;
}

export interface ConsistencyPanelProps {
  available: boolean;
  reason?: string | null;
  findings?: ConsistencyFinding[];
  passed?: string[];
  checked?: string[];
}

const RISK_LABEL: Record<string, string> = { P0: '严重', P1: '需关注', info: '提示' };

export function ConsistencyPanel({ available, reason, findings = [], passed = [], checked = [] }: ConsistencyPanelProps) {
  if (!available) {
    return (
      <div className="flex items-start gap-2 rounded-[var(--radius-md)] border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] px-3 py-2.5">
        <Info className="mt-0.5 size-3.5 shrink-0 text-[var(--text-tertiary)]" aria-hidden />
        <div className="min-w-0">
          <p className="text-[11.5px] text-[var(--text-tertiary)]">一致性检查未执行</p>
          <p className="mt-0.5 text-[11.5px] text-[var(--text-secondary)]">{reason || '该项数据暂不可得'}</p>
        </div>
      </div>
    );
  }
  const blocking = findings.filter((item) => item.risk === 'P0' || item.risk === 'P1');
  const notes = findings.filter((item) => item.risk !== 'P0' && item.risk !== 'P1');
  return (
    <div className="flex flex-col gap-1.5 rounded-[var(--radius-md)] border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] px-3 py-2.5">
      {blocking.length === 0 ? (
        <div className="flex items-start gap-2">
          <CheckCircle2 className="mt-0.5 size-3.5 shrink-0 text-[var(--chart-up)]" aria-hidden />
          <p className="text-[11.5px] text-[var(--text-secondary)]">
            已通过 {checked.length > 0 ? checked.length : passed.length} 项一致性检查
          </p>
        </div>
      ) : (
        blocking.map((item, index) => (
          <div key={`${item.kind}-${index}`} className="flex items-start gap-2">
            <AlertTriangle className="mt-0.5 size-3.5 shrink-0 text-[var(--warning)]" aria-hidden />
            <p className="text-[11.5px] text-[var(--text-secondary)]">
              <span className={cn('mr-1 text-[10px] uppercase tracking-wide text-[var(--text-tertiary)]')}>
                {RISK_LABEL[item.risk] ?? item.risk}
              </span>
              {item.text}
            </p>
          </div>
        ))
      )}
      {notes.map((item, index) => (
        <div key={`note-${item.kind}-${index}`} className="flex items-start gap-2 pl-[22px]">
          <p className="text-[10.5px] text-[var(--text-tertiary)]">{item.text}</p>
        </div>
      ))}
    </div>
  );
}
