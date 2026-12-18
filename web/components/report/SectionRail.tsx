'use client';

import { useCallback, useEffect, useRef } from 'react';

import { cn } from '@/lib/cn';
import { copy } from '@/lib/copy';
import type { Section } from '@/lib/types';

/**
 * 正文容器左侧的竖向章节菜单（docs/diagnoses/report-section-tabs-layout 方案 A′）。
 *
 * 为什么不是横向页签条：12 章完整标题在任何常见报告栏宽下都放不下（实测 1106px），
 * 横向溢出只能靠滚动条找章节；竖向菜单把全部章节放进一列，宽容器可见、
 * 窄容器由页头的「目录」入口承担（`<720px` 时本组件被容器查询隐藏）。
 *
 * 文本只渲染一份完整 `section.title`（不是短标签）：`report-tabs-depth.test.tsx`
 * 的「可见文案 == 完整标题」合同继续成立，读屏器名称也与可见文字恒等。
 */
export interface SectionRailProps {
  sections: Pick<Section, 'id' | 'title'>[];
  activeSection: string;
  onNavigate: (sectionId: string) => void;
  className?: string;
}

export function SectionRail({
  sections,
  activeSection,
  onNavigate,
  className,
}: SectionRailProps) {
  const listRef = useRef<HTMLDivElement | null>(null);

  // 切换章节（含深链 / 键盘 / 研判条跳转）后把激活项滚进竖向列表视野。
  useEffect(() => {
    const target = listRef.current?.querySelector<HTMLElement>(
      `#report-tab-${CSS.escape(activeSection)}`,
    );
    target?.scrollIntoView?.({ block: 'nearest' });
  }, [activeSection]);

  /**
   * 竖向 tablist 的键盘契约：↑/↓ 循环、Home/End 首尾、焦点跟随选中。
   * `j`/`k` 不在这里处理 —— 它们是全局切标的 `HOTKEYS`。
   */
  const handleKeyDown = useCallback(
    (event: React.KeyboardEvent<HTMLDivElement>) => {
      const order = ['all', ...sections.map((section) => section.id)];
      const tabs = event.currentTarget.querySelectorAll<HTMLElement>('[role="tab"]');
      const index = Array.from(tabs).findIndex((tab) => tab === event.target);
      if (index < 0) return;
      let next = index;
      switch (event.key) {
        case 'ArrowDown':
          next = (index + 1) % order.length;
          break;
        case 'ArrowUp':
          next = (index - 1 + order.length) % order.length;
          break;
        case 'Home':
          next = 0;
          break;
        case 'End':
          next = order.length - 1;
          break;
        default:
          return;
      }
      event.preventDefault();
      const target = order[next];
      if (!target) return;
      onNavigate(target);
      listRef.current?.querySelector<HTMLElement>(
        `#report-tab-${CSS.escape(target)}`,
      )?.focus();
    },
    [sections, onNavigate],
  );

  const items = [
    { id: 'all', title: '全部' },
    ...sections.map((section) => ({ id: section.id, title: section.title })),
  ];

  return (
    <nav
      data-print="hide"
      aria-label={copy.report.tabs}
      className={cn('report-section-rail', className)}
    >
      <div
        ref={listRef}
        role="tablist"
        aria-orientation="vertical"
        aria-label={copy.report.tabs}
        onKeyDown={handleKeyDown}
        className="flex flex-col gap-px"
      >
        {items.map((item) => {
          const active = activeSection === item.id;
          return (
            <button
              key={item.id}
              type="button"
              role="tab"
              id={`report-tab-${item.id}`}
              aria-selected={active}
              // 只有激活项才输出 aria-controls：非激活章节的 panel 不在 DOM 里，
              // 指向它必然悬空（原横向页签条 9/9 全部悬空的根因）。
              aria-controls={active ? `report-section-${item.id}` : undefined}
              tabIndex={active ? 0 : -1}
              title={item.title}
              onClick={() => onNavigate(item.id)}
              className={cn(
                'w-full select-none break-words rounded-[var(--radius-sm)] px-2 py-1.5 text-left text-[11.5px] leading-snug transition-colors duration-[var(--dur-fast)]',
                active
                  ? 'bg-[var(--bg-surface-2)] font-medium text-[var(--text-primary)]'
                  : 'text-[var(--text-tertiary)] hover:bg-[var(--bg-hover)] hover:text-[var(--text-secondary)]',
              )}
            >
              {item.title}
            </button>
          );
        })}
      </div>
    </nav>
  );
}
