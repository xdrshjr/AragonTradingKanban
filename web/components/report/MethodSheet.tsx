'use client';

import { methodCopy } from '@/lib/copy.evidence.method';

import { Sheet, SheetContent } from '../ui/Sheet';

/**
 * 方法说明侧栏（懒加载：只有读者点开「方法说明」才下载）。
 * 内容是静态文案——评分卡阈值、回测假设、DSR 含义、预测方法与局限。
 */
export function MethodSheet({ open, onOpenChange }: { open: boolean; onOpenChange: (open: boolean) => void }) {
  return (
    <Sheet open={open} onOpenChange={onOpenChange}>
      <SheetContent
        title={methodCopy.sheet.title}
        description={methodCopy.sheet.description}
        closeLabel={methodCopy.sheet.close}
        data-print="hide"
      >
        <header className="border-b border-[var(--border-subtle)] px-4 py-3 pr-10">
          <h2 className="text-[13px] font-semibold text-[var(--text-primary)]">{methodCopy.sheet.title}</h2>
          <p className="mt-1 text-[11.5px] leading-snug text-[var(--text-tertiary)]">
            {methodCopy.sheet.description}
          </p>
        </header>
        <div className="min-h-0 flex-1 space-y-4 overflow-y-auto px-4 py-3">
          {methodCopy.method.map((section) => (
            <section key={section.id} aria-labelledby={`method-${section.id}`}>
              <h3 id={`method-${section.id}`} className="text-[12px] font-semibold text-[var(--text-secondary)]">
                {section.title}
              </h3>
              <ul className="mt-1.5 list-disc space-y-1 pl-4 text-[12px] leading-[1.65] text-[var(--text-secondary)]">
                {section.items.map((item) => (
                  <li key={item}>{item}</li>
                ))}
              </ul>
            </section>
          ))}
        </div>
      </SheetContent>
    </Sheet>
  );
}
