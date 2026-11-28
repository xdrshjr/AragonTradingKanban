import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { buildGroups, GroupedOutline } from '@/components/report/GroupedOutline';
import {
  PRO_SECTION_IDS,
  SECTION_GROUPS,
  SECTION_ORDER,
  sectionGroupOf,
  sectionTitle,
} from '@/lib/reportSections';
import type { ProfessionalCoverage, Section } from '@/lib/types';

/**
 * 5 组 12 章的分组导航（spec §15.1 / §16.5）。
 *
 * 四条断言，每条守一个会静默出错的点：
 * 1. **5 组 12 章**：顺序、分组、组内章节都必须与 `SECTION_ORDER` / `SECTION_GROUPS` 一致；
 * 2. **折叠记忆**：折叠写进 `localStorage['report.outline.groups']`，重挂载后还在；
 * 3. **深链展开**：`?report&section=` 指向折叠组里的章 ⇒ 那一组必须自动展开
 *    （否则读者会以为大纲里根本没有这一章）；
 * 4. **快捷键**：`⌘/Ctrl + [ ]` 组内切、加 `Shift` 跨组切。
 */

const CHINESE_TITLES: Record<string, string> = {
  thesis: '核心逻辑',
  macro: '宏观与市场背景',
  news: '资讯与舆情',
  fundamentals: '基本面',
  peers: '同业对比与相对估值',
  technicals: '技术面与回测',
  valuation: '估值',
  flows: '资金面与市场情绪',
  outlook: '综合研判与预测',
  risks: '风险',
  catalysts: '催化剂与跟踪项',
  disclosure: '数据口径与合规声明',
};

/** 12 章文档：每章一个段落块（块数用于"3 块"那类计数显示）。 */
function twelveSections(count = 1): Section[] {
  return SECTION_ORDER.map((id) => ({
    id,
    title: CHINESE_TITLES[id] ?? id,
    blocks: Array.from({ length: count }, (_, index) => ({
      type: 'paragraph' as const,
      text: `${id} 第 ${index + 1} 段`,
    })),
  }));
}

const COVERAGE: ProfessionalCoverage = {
  sectionsExpected: 12,
  sectionsPresent: 11,
  missing: ['flows'],
  blocksExpected: 24,
  blocksPresent: 23,
  score: 23 / 24,
};

function renderOutline(props: Partial<React.ComponentProps<typeof GroupedOutline>> = {}) {
  const onNavigate = vi.fn();
  const view = render(
    <GroupedOutline sections={twelveSections()} activeId="thesis" onNavigate={onNavigate} {...props} />,
  );
  return { ...view, onNavigate };
}

describe('reportSections 镜像', () => {
  it('5 组 12 章：分组覆盖且只覆盖 12 个规范章节，顺序一致', () => {
    expect(SECTION_GROUPS).toHaveLength(5);
    const flat = SECTION_GROUPS.flatMap((group) => [...group.sections]);
    expect(flat).toEqual([...SECTION_ORDER]);
    expect(flat).toHaveLength(12);
    // 每组都至少一章，标题非空（否则大纲会出现一个空组）。
    for (const group of SECTION_GROUPS) {
      expect(group.sections.length).toBeGreaterThan(0);
      expect(group.title.length).toBeGreaterThan(0);
    }
    // 分组 id 与契约 `proSections[*].group` 同字面量。
    expect(SECTION_GROUPS.map((group) => group.id)).toEqual([
      'conclusion', 'facts', 'evidence', 'inference', 'disclosure',
    ]);
    expect(sectionGroupOf('macro')).toBe('facts');
    expect(sectionGroupOf('flows')).toBe('evidence');
    expect(sectionGroupOf('disclosure')).toBe('disclosure');
    expect(sectionGroupOf('nope')).toBeNull();
  });

  it('PRO_SECTION_IDS 就是契约那四章', () => {
    expect([...PRO_SECTION_IDS].sort()).toEqual(['disclosure', 'flows', 'macro', 'peers']);
  });

  it('sectionTitle 从三处真源回退', () => {
    expect(sectionTitle('macro')).toBe('宏观与市场背景');
    expect(sectionTitle('news')).toBe('资讯与舆情');
    expect(sectionTitle('thesis')).toBe('核心逻辑');
    // 都不认识时原样返回 id（不抛、不显示 undefined）。
    expect(sectionTitle('mystery')).toBe('mystery');
  });
});

describe('buildGroups', () => {
  it('按规范顺序分组，组内顺序不随文档顺序漂移', () => {
    const reversed = [...twelveSections()].reverse();
    const groups = buildGroups(reversed);
    expect(groups.map((group) => group.id)).toEqual(['conclusion', 'facts', 'evidence', 'inference', 'disclosure']);
    expect(groups[1]!.sections.map((section) => section.id)).toEqual([
      'macro', 'news', 'fundamentals', 'peers',
    ]);
  });

  it('规范外的自由章节落进「其他」，不丢章', () => {
    const groups = buildGroups([
      ...twelveSections(),
      { id: 'extra_notes', title: '补充说明', blocks: [] },
    ]);
    const other = groups.at(-1)!;
    expect(other.id).toBe('other');
    expect(other.sections.map((section) => section.id)).toEqual(['extra_notes']);
  });
});

describe('GroupedOutline', () => {
  beforeEach(() => {
    window.localStorage.clear();
  });
  afterEach(() => {
    window.localStorage.clear();
  });

  it('渲染 5 组，12 章全部可见（默认全展开）', () => {
    renderOutline();
    expect(screen.getByTestId('grouped-outline')).toBeInTheDocument();
    const toggles = screen.getAllByRole('button', { expanded: true });
    expect(toggles.length).toBeGreaterThanOrEqual(5);
    // 12 个章节项（role="link"，`ReadingView` 靠 data-outline-item 找它们）。
    const items = document.querySelectorAll('[data-outline-item]');
    expect(items).toHaveLength(12);
    expect([...items].map((item) => item.getAttribute('data-outline-item'))).toEqual([...SECTION_ORDER]);
    // 组标题按 5 组的顺序出现（按 `data-outline-group-toggle` 定位，避免与
    // 章节短标签「合规」这类同文字眼撞车）。
    const groupTitles = [...document.querySelectorAll('[data-outline-group-toggle]')].map(
      (node) => node.textContent?.replace(/\d+$/, ''),
    );
    expect(groupTitles).toEqual(['结论', '事实', '证据', '推断', '合规']);
    // 块数仍然显示（`ReadingView` 的既有断言依赖它）。
    expect(screen.getAllByRole('link')[0]).toHaveTextContent('1 块');
  });

  it('折叠状态写进 localStorage，重挂载后仍然折叠', async () => {
    const user = userEvent.setup();
    const { unmount } = renderOutline();

    const factsToggle = document.querySelector<HTMLButtonElement>('[data-outline-group-toggle="facts"]')!;
    expect(factsToggle).toHaveAttribute('aria-expanded', 'true');
    await user.click(factsToggle);
    expect(factsToggle).toHaveAttribute('aria-expanded', 'false');
    expect(window.localStorage.getItem('report.outline.groups')).toBe(JSON.stringify({ facts: true }));
    // 折叠后该组的章节项仍在 DOM 里但被 hidden（`?section=` 深链仍能找到它）。
    expect(document.querySelector('[data-outline-item="macro"]')).not.toBeNull();

    unmount();
    renderOutline();
    await waitFor(() => {
      expect(document.querySelector('[data-outline-group-toggle="facts"]')).toHaveAttribute(
        'aria-expanded',
        'false',
      );
    });

    // 再点一次展开，键被删掉（默认展开 = 空集合，不是一堆 false）。
    const again = document.querySelector<HTMLButtonElement>('[data-outline-group-toggle="facts"]')!;
    await user.click(again);
    expect(window.localStorage.getItem('report.outline.groups')).toBe('{}');
  });

  it('坏掉的 localStorage 不会让大纲白屏', () => {
    window.localStorage.setItem('report.outline.groups', '{不是 JSON');
    renderOutline();
    expect(screen.getByTestId('grouped-outline')).toBeInTheDocument();
    // 解析失败 ⇒ 按默认全展开。
    expect(screen.getAllByRole('link')).toHaveLength(12);
  });

  it('深链：activeId 在折叠组里时自动展开该组，并滚进视野', async () => {
    window.localStorage.setItem('report.outline.groups', JSON.stringify({ evidence: true }));
    const scrollSpy = vi.spyOn(Element.prototype, 'scrollIntoView');
    try {
      renderOutline({ activeId: 'flows' });
      await waitFor(() => {
        expect(document.querySelector('[data-outline-group-toggle="evidence"]')).toHaveAttribute(
          'aria-expanded',
          'true',
        );
      });
      // 目标章被标成当前章。
      expect(document.querySelector('[data-outline-item="flows"]')).toHaveAttribute('aria-current', 'true');
      // 并且被滚进视野（`scrollIntoView` 至少对目标章调用过一次）。
      expect(scrollSpy).toHaveBeenCalled();
    } finally {
      scrollSpy.mockRestore();
    }
  });

  it('⌘/Ctrl + ] / [ 在组内切章，不跨组', async () => {
    const first = renderOutline({ activeId: 'macro' });
    // 键盘事件只在容器内生效（`onKeyDown` 挂在 nav 上），所以从组内一项上派发。
    const macroItem = document.querySelector<HTMLElement>('[data-outline-item="macro"]')!;

    // facts 组：macro → news → fundamentals → peers。
    fireEvent.keyDown(macroItem, { key: ']', ctrlKey: true });
    expect(first.onNavigate).toHaveBeenLastCalledWith('news');
    // `⌘` 与 `Ctrl` 等价（macOS / Windows 两套修饰键都要认）。
    fireEvent.keyDown(macroItem, { key: ']', metaKey: true });
    expect(first.onNavigate).toHaveBeenLastCalledWith('news');
    first.unmount();

    const back = renderOutline({ activeId: 'fundamentals' });
    const fundamentalsItem = document.querySelector<HTMLElement>('[data-outline-item="fundamentals"]')!;
    fireEvent.keyDown(fundamentalsItem, { key: '[', ctrlKey: true });
    expect(back.onNavigate).toHaveBeenLastCalledWith('news');
    back.unmount();

    // 到组尾就停（不绕到别组的第一章）。
    const tail = renderOutline({ activeId: 'peers' });
    const peersItem = document.querySelector<HTMLElement>('[data-outline-item="peers"]')!;
    fireEvent.keyDown(peersItem, { key: ']', ctrlKey: true });
    expect(tail.onNavigate).not.toHaveBeenCalled();
  });

  it('⌘/Ctrl + Shift + ] / [ 跨组切到相邻组的首章 / 末章', async () => {
    const next = renderOutline({ activeId: 'peers' });
    const peersItem = document.querySelector<HTMLElement>('[data-outline-item="peers"]')!;
    // facts → evidence 的首章是 technicals。
    fireEvent.keyDown(peersItem, { key: ']', ctrlKey: true, shiftKey: true });
    expect(next.onNavigate).toHaveBeenLastCalledWith('technicals');
    next.unmount();

    const prev = renderOutline({ activeId: 'technicals' });
    const technicalsItem = document.querySelector<HTMLElement>('[data-outline-item="technicals"]')!;
    fireEvent.keyDown(technicalsItem, { key: '[', ctrlKey: true, shiftKey: true });
    // 后退取该组最后一章（facts 的最后一章是 peers）。
    expect(prev.onNavigate).toHaveBeenLastCalledWith('peers');
  });

  it('不带修饰键时本组件不接管（方向键归 ReadingView）', () => {
    const { onNavigate } = renderOutline({ activeId: 'macro' });
    const item = document.querySelector<HTMLElement>('[data-outline-item="macro"]')!;
    fireEvent.keyDown(item, { key: ']' });
    fireEvent.keyDown(item, { key: 'ArrowDown' });
    expect(onNavigate).not.toHaveBeenCalled();
  });

  it('覆盖度状态点来自 professionalCoverage.missing', () => {
    renderOutline({ coverage: COVERAGE });
    // 每章一颗 + 每个组头一串（12 章 + 5 组 = 17 组点，组点内部仍是单章点）。
    const flowsDot = document.querySelector('[data-outline-item="flows"] [data-testid="section-status-dot"]');
    // flows 在 missing 里、但页面上有块 ⇒ 降级（黄），不是缺失（灰）。
    expect(flowsDot).toHaveAttribute('data-status', 'degraded');
    const newsDot = document.querySelector('[data-outline-item="news"] [data-testid="section-status-dot"]');
    expect(newsDot).toHaveAttribute('data-status', 'present');
    // 章节级 12 颗（大纲行内）。
    const rowDots = document.querySelectorAll('[data-outline-item] [data-testid="section-status-dot"]');
    expect(rowDots).toHaveLength(12);
    // 组头也有一份汇总（不展开也能看出这组有没有问题）。
    expect(screen.getAllByTestId('section-status-dots').length).toBe(5);
  });

  it('没有 coverage（老报告）时一个点都不画', () => {
    renderOutline({ coverage: null });
    expect(screen.queryAllByTestId('section-status-dot')).toHaveLength(0);
  });

  it('点击章节仍走 onNavigate，且保留 role="link" 与 aria-keyshortcuts', async () => {
    const user = userEvent.setup();
    const { onNavigate } = renderOutline();
    const nav = screen.getByRole('navigation', { name: '大纲' });
    expect(nav).toHaveAttribute('aria-keyshortcuts', 'ArrowUp ArrowDown Home End Enter Escape');
    await user.click(screen.getByRole('link', { name: /核心逻辑/ }));
    expect(onNavigate).toHaveBeenCalledWith('thesis');
  });
});
