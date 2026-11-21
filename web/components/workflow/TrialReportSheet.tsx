'use client';

import { useEffect, useState } from 'react';

import { ReportRenderer } from '@/components/report/ReportRenderer';
import { MetricGrid } from '@/components/report/blocks/MetricsBlock';
import { Sheet, SheetContent } from '@/components/ui/Sheet';
import { adminApi } from '@/lib/api.admin';
import { TRIAL_ERROR_TEXT, trialCopy } from '@/lib/workflow/copy.trial';
import type { TrialDetail } from '@/lib/workflow/types';

type Loaded = { state: 'loading' } | { state: 'failed' } | { state: 'ready'; detail: TrialDetail };

export interface TrialReportSheetProps {
  trialId: string;
  onClose: () => void;
}

/**
 * 试运行结果的只读渲染（§10.3.3.5）。结果文档**没有 Report 行**：这里只渲染文档本身，
 * 不挂载追问 / 导出 / 收藏 / 复制链接——这些入口属于 `ReportPanel`，不在 `ReportRenderer` 里，
 * 所以复用渲染器不需要 `readOnly` 属性（§10.13 末条的现场核对结论）。
 */
export function TrialReportSheet({ trialId, onClose }: TrialReportSheetProps) {
  const [loaded, setLoaded] = useState<Loaded>({ state: 'loading' });
  const s = trialCopy.sheet;

  useEffect(() => {
    let alive = true;
    setLoaded({ state: 'loading' });
    adminApi.workflows
      .trial(trialId)
      .then((detail) => alive && setLoaded({ state: 'ready', detail }))
      .catch(() => alive && setLoaded({ state: 'failed' }));
    return () => {
      alive = false;
    };
  }, [trialId]);

  return (
    <Sheet open onOpenChange={(open) => !open && onClose()}>
      <SheetContent title={s.title} closeLabel={s.close} data-testid="wf-trial-sheet">
        <div
          role="note"
          data-testid="wf-trial-banner"
          className="border-b border-[var(--warn)]/40 bg-[var(--warn-weak)] px-4 py-2 pr-10 text-[12px] font-medium text-[var(--warn)]"
        >
          {s.banner}
        </div>
        <div className="min-h-0 flex-1 overflow-auto px-4 py-3">
          <SheetBody loaded={loaded} />
        </div>
      </SheetContent>
    </Sheet>
  );
}

function SheetBody({ loaded }: { loaded: Loaded }) {
  const s = trialCopy.sheet;
  if (loaded.state === 'loading') return <p role="status" className="text-[12px] text-[var(--text-tertiary)]">{s.loading}</p>;
  if (loaded.state === 'failed') return <p role="alert" className="text-[12px] text-[var(--danger)]">{s.failed}</p>;
  const { detail } = loaded;
  const fallback = detail.fallbackReason ?? detail.quality?.workflow?.fallbackReason ?? null;
  const doc = detail.resultDoc;
  return (
    <div className="flex flex-col gap-3">
      {fallback ? (
        <p role="alert" data-testid="wf-trial-fallback" className="rounded-[var(--radius-sm)] border border-[var(--warn)]/40 bg-[var(--warn-weak)] px-3 py-1.5 text-[12px] text-[var(--warn)]">
          {s.fallback(fallback)}
        </p>
      ) : null}
      {detail.status === 'failed' || detail.status === 'cancelled' ? (
        <p role="alert" className="text-[12.5px] text-[var(--danger)]">
          {s.failedRun}
          {detail.errorCode ? ` ${TRIAL_ERROR_TEXT[detail.errorCode] ?? detail.errorCode}` : ''}
        </p>
      ) : null}
      {doc ? <ResultDoc doc={doc} /> : detail.status === 'succeeded' ? <p className="text-[12px] text-[var(--text-tertiary)]">{s.noResult}</p> : null}
    </div>
  );
}

function ResultDoc({ doc }: { doc: NonNullable<TrialDetail['resultDoc']> }) {
  const s = trialCopy.sheet;
  return (
    <article className="flex flex-col gap-3">
      <header>
        <h2 className="text-[15px] font-semibold text-[var(--text-primary)]">{doc.headline}</h2>
        <p className="mt-1 text-[12.5px] leading-relaxed text-[var(--text-secondary)]">{doc.summary}</p>
      </header>
      {doc.keyMetrics.length > 0 ? <MetricGrid items={doc.keyMetrics} compact /> : null}
      {doc.sections.map((section) => (
        <section key={section.id}>
          <h3 className="mb-1 border-b border-[var(--border-subtle)] pb-1 text-[13.5px] font-semibold">{section.title}</h3>
          <ReportRenderer blocks={section.blocks} sources={doc.sources} />
        </section>
      ))}
      {doc.risks.length > 0 ? (
        <section>
          <h3 className="mb-1 text-[13.5px] font-semibold">{s.risks}</h3>
          <ul className="list-disc pl-5 text-[12px] text-[var(--text-secondary)]">
            {doc.risks.map((risk, index) => (
              <li key={`${risk.title}-${index}`}>{risk.title}</li>
            ))}
          </ul>
        </section>
      ) : null}
    </article>
  );
}
