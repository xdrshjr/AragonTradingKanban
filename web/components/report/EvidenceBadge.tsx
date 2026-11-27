'use client';

import { FlaskConical } from 'lucide-react';
import dynamic from 'next/dynamic';
import { useState } from 'react';

import { cn } from '@/lib/cn';
import { copyEvidence } from '@/lib/copy.evidence';

/** 方法说明侧栏只在被点开时才下载，不占首屏预算（AC-RD-39）。 */
const MethodSheet = dynamic(() => import('./MethodSheet').then((module) => module.MethodSheet), {
  ssr: false,
  loading: () => null,
});

/**
 * 「系统计算 · 可复现」角标：让读者一眼分清哪些块是机器算的、哪些是人写的。
 * 模型撰写的解读 callout **不带**角标，二分才有意义。
 */
export function EvidenceBadge({ className }: { className?: string }) {
  const [open, setOpen] = useState(false);
  const [mounted, setMounted] = useState(false);
  return (
    <span className={cn('inline-flex items-center gap-1.5', className)} data-testid="evidence-badge">
      <span
        title={copyEvidence.badge.tip}
        className={cn(
          'inline-flex items-center gap-1 rounded-full border border-[var(--border-subtle)]',
          'bg-[var(--bg-surface-2)] px-1.5 py-px text-[10px] font-medium text-[var(--text-tertiary)]',
        )}
      >
        <FlaskConical className="size-2.5" aria-hidden="true" />
        {copyEvidence.badge.label}
      </span>
      <button
        type="button"
        aria-label={`${copyEvidence.badge.method}：${copyEvidence.badge.tip}`}
        onClick={() => {
          setMounted(true);
          setOpen(true);
        }}
        className="rounded px-1 text-[10px] text-[var(--accent)] hover:underline focus-visible:outline focus-visible:outline-2 focus-visible:outline-[var(--accent-ring)]"
      >
        {copyEvidence.badge.method}
      </button>
      {mounted ? <MethodSheet open={open} onOpenChange={setOpen} /> : null}
    </span>
  );
}
