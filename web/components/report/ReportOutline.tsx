'use client';

import { forwardRef } from 'react';

import type { ProfessionalCoverage, Section } from '@/lib/types';

import { GroupedOutline } from './GroupedOutline';

/**
 * 大纲容器（spec §19.3.4 / AC-51，★机构级 §15.1 改为分组导航）。
 *
 * 本文件现在只做一件事：把 `ReadingView` 既有的 props 原样转交给 `GroupedOutline`。
 * **为什么不直接把 `ReadingView` 改成 import `GroupedOutline`**：`ReportOutline`
 * 是 `next/dynamic` 的懒加载边界名（`check-bundle.mjs::LAZY_PANELS` 按模块名守），
 * 也是 `ReadingView` 查找 `[data-outline-item]` 的 ref 落点。保留这一层薄壳，
 * 分组改造就只是内部实现的变化，懒加载边界、焦点移动、`aria-keyshortcuts` 全部不动。
 *
 * 12 章 → 5 组的归并、折叠记忆、深链展开与组内/跨组快捷键都在 `GroupedOutline` 里。
 */

export interface ReportOutlineProps {
  sections: Section[];
  /** 当前章 —— 由父容器（滚动高亮 / 深链）决定，本组件只负责标记。 */
  activeId?: string;
  onNavigate: (sectionId: string) => void;
  /** ★机构级：章级状态点（`professionalCoverage.missing`）。缺省时一个点都不画。 */
  coverage?: ProfessionalCoverage | null;
  className?: string;
}

export const ReportOutline = forwardRef<HTMLDivElement, ReportOutlineProps>(function ReportOutline(
  { sections, activeId, onNavigate, coverage, className },
  ref,
) {
  return (
    <GroupedOutline
      ref={ref}
      sections={sections}
      activeId={activeId}
      onNavigate={onNavigate}
      coverage={coverage}
      className={className}
    />
  );
});
