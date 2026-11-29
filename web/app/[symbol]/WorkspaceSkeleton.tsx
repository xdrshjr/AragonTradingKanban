import { Skeleton } from '@/components/ui/Skeleton';

/**
 * ★软 404 修正：三栏骨架现在是**页面内的 Suspense fallback**，不再是路由级 `loading.tsx`。
 *
 * 为什么必须搬家：实测证明只要 `app/[symbol]/loading.tsx` 存在，该路由就会在标的存在性
 * 判定**之后**仍然把骨架当首块刷出（200 已写进状态行），此后 `notFound()` 无论放在
 * `generateMetadata` 还是页面里都只能替换子树、改不了状态码。删掉路由级 `loading.tsx`
 * 之后同一份代码立刻返回 404（`docs/diagnoses/soft-404-dynamic-segment/analysis.md`
 * §实施过程发现的方案缺陷 记录了这次反证）。
 *
 * 但「首屏不抖动」是 `loading.tsx` 注释里明写要守护的东西，不能跟着一起丢：所以骨架
 * 原样搬成组件，由页面在**判定通过之后**用 `<Suspense fallback>` 挂上去。比例保持不变，
 * 一旦换成真实内容也不会跳版。
 */
export function WorkspaceSkeleton() {
  return (
    <div className="flex h-dvh flex-col overflow-hidden">
      <div className="flex h-[var(--header-h)] shrink-0 items-center gap-3 border-b border-[var(--border-subtle)] bg-[var(--bg-surface-1)] px-3">
        <Skeleton className="size-6 rounded-[var(--radius-sm)]" />
        <Skeleton className="h-3 w-24" />
        <div className="ml-auto flex gap-2">
          <Skeleton className="h-6 w-16 rounded-full" />
        </div>
      </div>
      <div className="flex min-h-0 flex-1">
        <aside style={{ width: 'var(--rail-w)' }} className="shrink-0 border-r border-[var(--border-subtle)] p-2">
          <Skeleton className="mb-2 h-7 w-full" />
          {Array.from({ length: 8 }).map((_, index) => (
            <Skeleton key={index} className="mb-1 h-9 w-full" />
          ))}
        </aside>
        <section style={{ width: 'var(--kline-w)' }} className="shrink-0 border-r border-[var(--border-subtle)] p-3">
          <Skeleton className="mb-2 h-4 w-32" />
          <Skeleton className="h-[calc(100%-2rem)] w-full" />
        </section>
        <section className="min-w-0 flex-1 p-4">
          <Skeleton className="mb-2 h-5 w-3/4" />
          <Skeleton className="mb-4 h-3 w-1/2" />
          <div className="space-y-2">
            {Array.from({ length: 10 }).map((_, index) => (
              <Skeleton key={index} className={index % 4 === 3 ? 'h-3 w-2/3' : 'h-3 w-full'} />
            ))}
          </div>
        </section>
      </div>
    </div>
  );
}
