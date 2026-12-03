import { useQuery } from '@tanstack/react-query';

import { api } from '@/lib/api';
import { toGeneratedRailInstruments, type GeneratedRailInstrument } from '@/lib/library';

/**
 * 左栏「已生成」组的成员来源（`symbol-rail-report-history-not-persisted` R1）。
 *
 * ## 为什么是一个 query，而不是只用 RSC prop
 *
 * 生成发生在**同路由内**：用户在左栏对另一个标的点 ✨ 时没有任何 `router.push`，
 * RSC 树不会重新渲染，只看 prop 的话"刚生成完的标的"要等整页刷新才出现 —— 那只是把
 * R1 从"跨会话丢失"缩小成"跨刷新丢失"。
 *
 * `useGenerationStream.ts` 在 `run.done` 时已经
 * `invalidateQueries({ queryKey: ['reports','library'] })`，TanStack 的失效是**前缀匹配**，
 * 所以 key 用 `['reports','library','rail']` 就能白拿那条失效，生成端一行都不用改。
 *
 * ## 为什么必须带 `initialData`
 *
 * 服务端首屏已经取过同一个接口（`app/[symbol]/page.tsx::loadWorkspace`）。不给
 * `initialData` 的话，客户端挂载时会立刻再发一次同样的请求，而 TanStack 会用第二次
 * 的结果覆盖 prop —— RSC 那次就成了一次纯粹的白跑。给了 `initialData`（且 `enabled`）
 * 后缓存被视为新鲜，挂载期不再重取，prop 与缓存是同一份数据。
 *
 * `initial` 的三种取值刻意区分开：
 *   - `GeneratedRailInstrument[]`：RSC 取到了（哪怕是空数组）⇒ 直接用，不发请求；
 *   - `null`：RSC 取失败（网络/超时）⇒ 不伪造"没有报告"，挂载后自己补一次；
 *   - `undefined`：调用点压根没给这个 prop ⇒ 交给客户端取。
 *
 * Args:
 *   initial: 服务端首屏那一份，语义见上。
 *   enabled: `caps.features.reportLibrary === true` 才取。为假时不发请求、不抛错，
 *     结果为空数组 ⇒ 左栏退化成"当前标的 + 自选"（改动前的样子）。
 *
 * Returns:
 *   按最近生成倒序、按标的去重的行；能力不可用或首屏失败且尚未取回时为空数组。
 */
export function useGeneratedRail(
  initial: GeneratedRailInstrument[] | null | undefined,
  enabled: boolean,
): GeneratedRailInstrument[] {
  const query = useQuery({
    queryKey: ['reports', 'library', 'rail'],
    queryFn: async () =>
      toGeneratedRailInstruments(
        await api.reportLibrary({ scope: 'latest', limit: 50, withCounts: false }),
      ),
    enabled,
    // 与命令面板那份对齐（30s），避免两处对同一接口各说一套时效。
    staleTime: 30_000,
    initialData: enabled && Array.isArray(initial) ? initial : undefined,
  });
  return query.data ?? [];
}
