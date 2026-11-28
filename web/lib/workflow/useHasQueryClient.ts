'use client';

import { QueryClientContext } from '@tanstack/react-query';
import { useContext } from 'react';

/**
 * 「有 QueryClient 就查，没有就退化成空数据」（迭代 3 的兼容层）。
 *
 * 为什么需要它：`GenerateButton` 与 `WorkflowMeta` 是**全站复用**的既有组件，被大量旧测试
 * 用裸 `render()` 渲染（没有 `QueryClientProvider`）。直接调 `useQuery` 会让这些测试当场崩在
 * `No QueryClient set` 上——那不是产品的错，却会烧掉整条回归基线。
 *
 * 语义刻意保守：**没有 client ⇒ 视为"读不到"，不抛错、不重试、不缓存**。界面表现为
 * "按内置研究流程"（`EffectiveWorkflowChip` 的静默降级），与真实请求失败时的表现一致，
 * 因此不存在"测试里好看、线上另一种行为"的分叉。
 */
export function useHasQueryClient(): boolean {
  return useContext(QueryClientContext) !== undefined;
}
