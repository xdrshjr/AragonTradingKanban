'use client';

import { ChevronRight } from 'lucide-react';
import { forwardRef, useCallback, useEffect, useMemo, useRef, useState } from 'react';

import { cn } from '@/lib/cn';
import { copy, fill } from '@/lib/copy';
import { copyEvidencePro } from '@/lib/copy.evidence.pro';
import {
  SECTION_GROUPS,
  sectionShortTitle,
} from '@/lib/reportSections';
import type { ProfessionalCoverage, Section } from '@/lib/types';

import { SectionStatusDot, sectionStatus, SectionStatusDots } from './SectionStatusDots';

/**
 * 5 组 12 章的分组导航（spec §15.1）。
 *
 * 为什么不是 12 个平铺 Tab：左栏/阅读视图的大纲宽度只有 ~176px，12 个中文标题
 * 一定溢出；而"横向滚动找第 9 个 Tab"是所有导航范式里最差的一种。分组后每组
 * 2–4 章，最长的组也能一眼看完。
 *
 * 交互规范（逐条对应 §15.1，任何一条都不能少）：
 * 1. **可折叠，默认全展开**。折叠状态写进 `localStorage['report.outline.groups']`，
 *    只记"被折叠的组"（默认展开 = 空集合），所以新增分组时老用户的偏好不会失效。
 * 2. **深链自动展开**。`?report&section=flows` 落在折叠组里时，读者会看到"大纲里
 *    没有这一章"——那是最容易被当成 bug 的体验。所以 `activeId` 一变就展开它的组，
 *    并把该项滚进视野。
 * 3. **键盘**：`⌘/Ctrl + [` / `]` **组内**切章，加 `Shift` **跨组**切。带修饰键的
 *    组合由本组件**自己**消费（`preventDefault` + `stopPropagation`），因为
 *    `ReadingView` 明确"带修饰键的一律让行"——它不会处理，也不该由它处理。
 * 4. **每章状态点**来自 `professionalCoverage.missing`（见 `SectionStatusDots`）。
 *
 * 兼容性：`data-outline-item` / `role="link"` / `aria-current` / `aria-keyshortcuts`
 * 全部保留 —— `ReadingView` 靠 `[data-outline-item]` 做焦点移动，改一处就断。
 */

const STORAGE_KEY = 'report.outline.groups';

interface OutlineGroup {
  id: string;
  title: string;
  sections: Section[];
}

function readCollapsed(): Record<string, boolean> {
  if (typeof window === 'undefined') return {};
  try {
    const raw = window.localStorage.getItem(STORAGE_KEY);
    if (!raw) return {};
    const parsed = JSON.parse(raw) as unknown;
    if (!parsed || typeof parsed !== 'object') return {};
    const out: Record<string, boolean> = {};
    for (const [key, value] of Object.entries(parsed as Record<string, unknown>)) {
      if (value === true) out[key] = true;
    }
    return out;
  } catch {
    // localStorage 被禁用 / 内容被手改坏：折叠偏好丢了就丢了，不该让大纲白屏。
    return {};
  }
}

function writeCollapsed(next: Record<string, boolean>): void {
  if (typeof window === 'undefined') return;
  try {
    window.localStorage.setItem(STORAGE_KEY, JSON.stringify(next));
  } catch {
    // 隐私模式下 setItem 会抛；偏好没记住是可接受的降级。
  }
}

/** 按 12 章规范顺序把文档章节分进 5 组；规范外的章节挂在"其他"里（不丢章）。 */
export function buildGroups(sections: readonly Section[]): OutlineGroup[] {
  const byId = new Map(sections.map((section) => [section.id, section]));
  const groups: OutlineGroup[] = [];
  const known = new Set<string>();

  for (const group of SECTION_GROUPS) {
    const items = group.sections
      .map((id) => byId.get(id))
      .filter((section): section is Section => Boolean(section));
    for (const section of items) known.add(section.id);
    if (items.length > 0) groups.push({ id: group.id, title: group.title, sections: items });
  }

  const extras = sections.filter((section) => !known.has(section.id));
  if (extras.length > 0) {
    groups.push({ id: 'other', title: '其他', sections: extras });
  }
  return groups;
}

export interface GroupedOutlineProps {
  sections: Section[];
  /** 当前章 —— 由父容器（滚动高亮 / 深链）决定，本组件只负责标记与展开。 */
  activeId?: string;
  onNavigate: (sectionId: string) => void;
  /** ★机构级：章级状态点的唯一数据源；`null` 时一个点都不渲染（老报告不回填）。 */
  coverage?: ProfessionalCoverage | null;
  className?: string;
}

export const GroupedOutline = forwardRef<HTMLDivElement, GroupedOutlineProps>(function GroupedOutline(
  { sections, activeId, onNavigate, coverage, className },
  ref,
) {
  const [collapsed, setCollapsed] = useState<Record<string, boolean>>({});
  const itemRefs = useRef(new Map<string, HTMLButtonElement>());

  const groups = useMemo(() => buildGroups(sections), [sections]);
  const sectionIds = useMemo(() => sections.map((section) => section.id), [sections]);

  // 首帧之后再读 localStorage：SSR 里没有 window，直接读会让水合前后不一致。
  useEffect(() => {
    setCollapsed(readCollapsed());
  }, []);

  const expandGroupOf = useCallback(
    (sectionId: string | undefined) => {
      if (!sectionId) return;
      const group = groups.find((entry) => entry.sections.some((section) => section.id === sectionId));
      if (!group) return;
      setCollapsed((prev) => {
        if (!prev[group.id]) return prev;
        const next = { ...prev };
        delete next[group.id];
        writeCollapsed(next);
        return next;
      });
    },
    [groups],
  );

  // 深链 / 滚动高亮：目标章在折叠组里就展开，并把该项滚进视野。
  useEffect(() => {
    if (!activeId) return;
    expandGroupOf(activeId);
    itemRefs.current.get(activeId)?.scrollIntoView?.({ block: 'nearest' });
  }, [activeId, expandGroupOf]);

  const toggle = useCallback((groupId: string) => {
    setCollapsed((prev) => {
      const next = { ...prev };
      if (next[groupId]) delete next[groupId];
      else next[groupId] = true;
      writeCollapsed(next);
      return next;
    });
  }, []);

  /** 当前章在扁平顺序里的位置；用于组内/跨组切换。 */
  const flat = useMemo(() => groups.flatMap((group) => group.sections.map((section) => section.id)), [groups]);

  const handleKeyDown = useCallback(
    (event: React.KeyboardEvent<HTMLDivElement>) => {
      if (!(event.metaKey || event.ctrlKey)) return;
      if (event.key !== '[' && event.key !== ']') return;
      // 带修饰键的组合属于我们：`ReadingView` 已经明确"带修饰键一律让行"。
      event.preventDefault();
      event.stopPropagation();

      const direction = event.key === ']' ? 1 : -1;
      const current = activeId ?? flat[0];
      if (!current) return;

      if (event.shiftKey) {
        // 跨组：跳到相邻组的第一章（后退时取该组最后一章）。
        const at = groups.findIndex((group) => group.sections.some((section) => section.id === current));
        if (at < 0) return;
        const targetGroup = groups[at + direction];
        if (!targetGroup) return;
        const target = direction > 0
          ? targetGroup.sections[0]?.id
          : targetGroup.sections[targetGroup.sections.length - 1]?.id;
        if (target) onNavigate(target);
        return;
      }

      // 组内：只在同一组里移动，到头就停（不绕回，避免"按了没反应但跳走了"）。
      const group = groups.find((entry) => entry.sections.some((section) => section.id === current));
      if (!group) return;
      const index = group.sections.findIndex((section) => section.id === current);
      const target = group.sections[index + direction]?.id;
      if (target) onNavigate(target);
    },
    [activeId, flat, groups, onNavigate],
  );

  return (
    <div
      ref={ref}
      role="navigation"
      aria-label={copy.reading.outline}
      data-report-outline=""
      data-testid="grouped-outline"
      // 键位在此一并声明（AC-51）：读屏器能播报"这个导航支持哪些键"，
      // 而真正的事件处理在 ReadingView —— 声明与实现不放在同一层是有意的。
      aria-keyshortcuts="ArrowUp ArrowDown Home End Enter Escape"
      onKeyDown={handleKeyDown}
      className={cn(
        'flex flex-col gap-0.5 rounded-[var(--radius-md)] border border-[var(--border-subtle)]',
        'bg-[var(--bg-surface-1)]/95 p-1.5 backdrop-blur',
        className,
      )}
    >
      <p className="px-1.5 pb-0.5 text-[10px] font-medium uppercase tracking-wide text-[var(--text-tertiary)]">
        {copy.reading.outline}
      </p>

      {groups.map((group) => {
        const isCollapsed = Boolean(collapsed[group.id]);
        const groupHasActive = group.sections.some((section) => section.id === activeId);
        return (
          <div key={group.id} data-outline-group={group.id} className="flex flex-col gap-px">
            <button
              type="button"
              data-outline-group-toggle={group.id}
              aria-expanded={!isCollapsed}
              aria-controls={`outline-group-${group.id}`}
              // 收起/展开的语义写进可访问名称：读屏器听到的是"事实，已展开"，而不是一个数字。
              aria-label={`${group.title}，${isCollapsed ? copyEvidencePro.outline.expand : copyEvidencePro.outline.collapse}`}
              title={isCollapsed ? copyEvidencePro.outline.expand : copyEvidencePro.outline.collapse}
              onClick={() => toggle(group.id)}
              className={cn(
                'flex w-full items-center justify-between gap-1 rounded-[var(--radius-sm)] px-1.5 py-0.5',
                'text-left text-[10px] font-medium transition-colors duration-[var(--dur-fast)]',
                'motion-reduce:transition-none',
                groupHasActive
                  ? 'text-[var(--text-secondary)]'
                  : 'text-[var(--text-tertiary)] hover:bg-[var(--bg-hover)] hover:text-[var(--text-secondary)]',
              )}
            >
              <span className="flex items-center gap-1">
                <ChevronRight
                  aria-hidden="true"
                  className={cn('size-3 shrink-0 transition-transform duration-[var(--dur-fast)] motion-reduce:transition-none', !isCollapsed && 'rotate-90')}
                />
                {group.title}
              </span>
              <span className="flex items-center gap-1.5">
                {/* 组级一览：不展开也能看出这一组里有没有缺章 / 降级章。 */}
                <SectionStatusDots
                  sectionIds={group.sections.map((section) => section.id)}
                  coverage={coverage}
                />
                <span className="tabular-nums text-[9.5px]">{group.sections.length}</span>
              </span>
            </button>

            <ol id={`outline-group-${group.id}`} hidden={isCollapsed} className="m-0 flex list-none flex-col gap-px pl-2">
              {group.sections.map((section) => {
                const active = section.id === activeId;
                const short = sectionShortTitle(section.id);
                const status = sectionStatus(section.id, sectionIds, coverage);
                return (
                  <li key={section.id}>
                    <button
                      type="button"
                      // `role="link"` + `<button>`：读屏器按"跳转"播报，但点下去只滚动、
                      // 不改路由（`<a href>` 会触发导航，全文视图里那是错的）。
                      role="link"
                      data-outline-item={section.id}
                      ref={(node) => {
                        if (node) itemRefs.current.set(section.id, node);
                        else itemRefs.current.delete(section.id);
                      }}
                      aria-current={active ? 'true' : undefined}
                      onClick={() => onNavigate(section.id)}
                      className={cn(
                        'flex w-full items-baseline justify-between gap-2 rounded-[var(--radius-sm)] px-1.5 py-1',
                        'text-left text-[11.5px] transition-colors duration-[var(--dur-fast)] motion-reduce:transition-none',
                        active
                          ? 'bg-[var(--bg-surface-3)] text-[var(--text-primary)]'
                          : 'text-[var(--text-tertiary)] hover:bg-[var(--bg-hover)] hover:text-[var(--text-secondary)]',
                      )}
                    >
                      <span className="flex min-w-0 items-baseline gap-1">
                        <SectionStatusDot status={status} title={section.title} />
                        <span className="min-w-0 truncate">{section.title}</span>
                        {short ? (
                          <span className="hidden shrink-0 text-[9.5px] text-[var(--text-tertiary)] min-[420px]:inline">
                            {short}
                          </span>
                        ) : null}
                      </span>
                      <span className="shrink-0 text-[10px] tabular-nums text-[var(--text-tertiary)]">
                        {fill(copy.reading.outlineCount, { count: section.blocks.length })}
                      </span>
                    </button>
                  </li>
                );
              })}
            </ol>
          </div>
        );
      })}

      <p className="px-1.5 pt-0.5 text-[10px] leading-snug text-[var(--text-tertiary)]">
        {copy.reading.outlineHint}
        <span className="block">{copyEvidencePro.outline.shortcutHint}</span>
      </p>
    </div>
  );
});
