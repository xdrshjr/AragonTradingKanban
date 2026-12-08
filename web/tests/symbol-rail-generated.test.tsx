import { render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

import { SymbolRail, type RailItem } from '@/components/shell/SymbolRail';
import { copy } from '@/lib/copy';
import { orderRailEntries, toGeneratedRailInstruments } from '@/lib/library';
import type {
  Instrument,
  LibraryInstrument,
  ReportLibraryItem,
  ReportSummary,
  WatchlistEntry,
} from '@/lib/types';

/**
 * 回归测试：`symbol-rail-report-history-not-persisted`（analysis.md §八 验收锚点）。
 *
 * 这个 bug 的核心不是"持久化失败"，而是**左栏的成员来源里从来没有「生成历史」**
 * （§三 A），加上「标星」的三处前端逻辑缺失（§三 B / C′ / D）。所以下面的断言
 * 全部钉在"成员是谁"和"谁排第一"这两件事上，而不是渲染细节。
 *
 * 锚点编号与 analysis.md §八 结论二一一对应，缺一条即为未完成：
 *   1. 自选为空 + 3 个有报告的标的 ⇒ 4 行，「已生成」在「当前标的」之前；
 *   2. `WatchlistEntry.pinned === true` 的行必须进标星组；
 *   3. 标星行在折叠态下仍排第一；
 *   4. 点 ★ 之后该行排到标星组第一（§三 C′，原稿没有的锚点）；
 *   5. `reportLibrary` 能力为假时退化为现状且不报错。
 */

function instrument(symbol: string): Instrument {
  return {
    id: `CN:${symbol}`,
    symbol,
    name: symbol,
    market: 'CN',
    currency: 'CNY',
  } as Instrument;
}

function libraryItem(symbol: string, generatedAt: string): ReportLibraryItem {
  const libraryInstrument = {
    id: `CN:${symbol}`,
    symbol,
    name: symbol,
    market: 'CN',
    currency: 'CNY',
  } as LibraryInstrument;
  return {
    report: { generatedAt, instrumentId: libraryInstrument.id } as ReportSummary,
    instrument: libraryInstrument,
    integrity: 'ok',
  };
}

function watchlistEntry(symbol: string, addedAt: string, pinned = false): WatchlistEntry {
  return { instrument: instrument(symbol), sortOrder: 0, pinned, addedAt };
}

/** 左栏当前渲染出的行，按 DOM 顺序返回文本 —— 顺序就是用户看到的顺序。 */
function railRowTexts(container: HTMLElement): string[] {
  return Array.from(container.querySelectorAll('[data-rail-item]')).map(
    (row) => row.textContent ?? '',
  );
}

/** 某一标的在左栏里的行号（0 起）；不在列表里返回 -1。 */
function rowIndexOf(container: HTMLElement, symbol: string): number {
  return railRowTexts(container).findIndex((text) => text.includes(symbol));
}

/**
 * 折叠态的可见行 —— 与展开态结构不同：折叠条只渲染图标按钮，靠 `title` 带
 * `name + symbol`，没有 `data-rail-item`（那是展开态 `RailRow` 专属）。
 */
function collapsedTitles(container: HTMLElement): string[] {
  return Array.from(container.querySelectorAll('button[title]')).map(
    (button) => button.getAttribute('title') ?? '',
  );
}

function collapsedRowIndexOf(container: HTMLElement, symbol: string): number {
  return collapsedTitles(container).findIndex((title) => title.includes(symbol));
}

/**
 * 把三个来源按被测的**唯一排序实现**排好，再塞给 `SymbolRail`。
 *
 * 这样测试走的正是生产路径：`WorkspaceClient.baseRailItems` 也是先调
 * `orderRailEntries`、再把结果交给渲染层。绕过它去手工摆 `instruments`
 * 顺序，测的就不是这段代码了。
 */
function railItemsFor(sources: {
  starred: { symbol: string; addedAt: string }[];
  generated: { symbol: string; generatedAt: string }[];
  current: string | null;
}): RailItem[] {
  const ordered = orderRailEntries({
    starred: sources.starred.map((entry) => ({
      instrument: instrument(entry.symbol),
      addedAt: entry.addedAt,
    })),
    generated: sources.generated.map((entry) => ({
      instrument: instrument(entry.symbol),
      generatedAt: entry.generatedAt,
    })),
    current: sources.current ? instrument(sources.current) : null,
  });
  return ordered.map((entry) => ({ ...entry }));
}

const noop = vi.fn();

function renderRail(items: RailItem[], watchlist: WatchlistEntry[], collapsed = false) {
  return render(
    <SymbolRail
      instruments={items}
      watchlist={watchlist}
      selectedId={null}
      collapsed={collapsed}
      onSelect={noop}
      onResolved={noop}
      onToggleWatchlist={noop}
      onGenerate={noop}
    />,
  );
}

describe('左栏 R1：已生成的标的必须出现在列表里', () => {
  it('自选为空 + 3 个有报告的标的 ⇒ 4 行，且「已生成」在「当前标的」之前', () => {
    const generated = [
      { symbol: '600519.SH', generatedAt: '2026-03-01T00:00:00Z' },
      { symbol: '300750.SZ', generatedAt: '2026-02-01T00:00:00Z' },
      { symbol: 'AAPL', generatedAt: '2026-01-01T00:00:00Z' },
    ];
    const items = railItemsFor({ starred: [], generated, current: '000001.SZ' });

    const { container } = renderRail(items, []);

    // 4 行 = 3 个已生成 + 1 个当前标的。改动前这里只有 1 行 —— 这正是主诉。
    expect(railRowTexts(container)).toHaveLength(4);

    // 三个已生成的标的都在，且按最近生成倒序。
    expect(rowIndexOf(container, '600519.SH')).toBe(0);
    expect(rowIndexOf(container, '300750.SZ')).toBe(1);
    expect(rowIndexOf(container, 'AAPL')).toBe(2);
    // 当前标的排在最后，不是第一位（§三 C′ 的"当前标的被钉在第一"已修）。
    expect(rowIndexOf(container, '000001.SZ')).toBe(3);

    const groupLabels = screen
      .getAllByText(/已生成|当前标的/)
      .map((node) => node.textContent);
    expect(groupLabels).toEqual([copy.rail.generated, copy.rail.current]);
  });

  it('`toGeneratedRailInstruments` 按标的去重，且保持服务端倒序', () => {
    const rows = toGeneratedRailInstruments({
      items: [
        libraryItem('600519.SH', '2026-03-01T00:00:00Z'),
        libraryItem('600519.SH', '2026-02-01T00:00:00Z'),
        libraryItem('AAPL', '2026-01-01T00:00:00Z'),
      ],
    });
    expect(rows.map((row) => row.instrument.symbol)).toEqual(['600519.SH', 'AAPL']);
  });
});

describe('左栏 R2：标星（★）', () => {
  it('`WatchlistEntry.pinned === true` 的行必须进标星组', () => {
    const items = railItemsFor({
      starred: [{ symbol: '600519.SH', addedAt: '2026-03-01T00:00:00Z' }],
      generated: [{ symbol: 'AAPL', generatedAt: '2026-01-01T00:00:00Z' }],
      current: '000001.SZ',
    });
    const { container } = renderRail(items, [
      watchlistEntry('600519.SH', '2026-01-01T00:00:00Z', true),
    ]);

    // 标星行在第一位，且分组标题是「自选」。
    expect(rowIndexOf(container, '600519.SH')).toBe(0);
    expect(screen.getByText(copy.rail.watchlist)).toBeInTheDocument();
    // 它有「移出自选」（= 取消标星）按钮，即被真正识别为标星项。
    expect(screen.getByRole('button', { name: copy.rail.remove })).toBeInTheDocument();
  });

  it('刚点 ★ 的行排到标星组第一（§三 C′：旧实现必然沉底）', () => {
    // `addedAt` 最新的一行最先。旧实现按 `sort_order asc` 且永无重排入口，
    // 于是新加的行 `sort_order` 最大 ⇒ 用户点完 ★ 看到那行跳到组尾。
    const items = railItemsFor({
      starred: [{ symbol: '600519.SH', addedAt: '2026-03-01T00:00:00Z' }],
      generated: [],
      current: '000001.SZ',
    });
    const { container } = renderRail(
      // 传入顺序故意是"旧的在前"，因为 `items` 来自服务端 `sort_order asc`。
      items,
      [
        watchlistEntry('000001.SZ', '2026-01-01T00:00:00Z'),
        watchlistEntry('600519.SH', '2026-03-01T00:00:00Z'),
      ],
    );

    expect(rowIndexOf(container, '600519.SH')).toBe(0);
    // 两个标星的都在，当前标的（已在自选里）不会重复出现。
    expect(railRowTexts(container)).toHaveLength(2);
  });

  it('标星行在折叠态下仍排第一（§三 D：旧实现对未分组数组取前 12）', () => {
    // 12 个"已生成"标的 + 1 个最后才加进自选的标星标的。
    // 旧实现按未分组顺序 slice(0, 12)，标星项会被挤出可见范围。
    const generated = Array.from({ length: 12 }, (_, index) => ({
      symbol: `00000${index}.SZ`,
      generatedAt: '2026-01-01T00:00:00Z',
    }));
    const items = railItemsFor({
      starred: [{ symbol: '600519.SH', addedAt: '2026-03-01T00:00:00Z' }],
      generated,
      current: '000001.SZ',
    });

    const { container } = renderRail(
      items,
      [watchlistEntry('600519.SH', '2026-03-01T00:00:00Z')],
      true,
    );

    expect(collapsedRowIndexOf(container, '600519.SH')).toBe(0);
    // 折叠态仍然只显示 12 行。
    expect(collapsedTitles(container)).toHaveLength(12);
  });
});

describe('左栏降级：reportLibrary 能力缺失时退化为现状', () => {
  it('没有「已生成」来源时只渲染当前标的，且不抛错', () => {
    const items = railItemsFor({ starred: [], generated: [], current: '600519.SH' });
    const { container } = renderRail(items, []);

    expect(railRowTexts(container)).toHaveLength(1);
    expect(rowIndexOf(container, '600519.SH')).toBe(0);
    // 空组不渲染标题 —— 否则左栏会出现一个只有标题没有行的空壳。
    expect(screen.queryByText(copy.rail.generated)).toBeNull();
  });
});

/**
 * 缺陷 4-A：`—` 不再同时表示「加载中」与「无数据」。
 *
 * 审计里「平台精选」三项长期是 `— —`，而同栏「最近」有真实读数；用户无法判断要不要等。
 * 现在按 `quoteState` 逐行分派：加载中是骨架、失败是 `—`+说明、有值是价格。
 */
describe('缺陷 4-A：行情三态逐行可分', () => {
  function renderWithState(state: RailItem['quoteState'], extra: Partial<RailItem> = {}) {
    const items: RailItem[] = [{
      instrument: instrument('600519.SH'),
      origin: 'current',
      quoteState: state,
      ...extra,
    }];
    return renderRail(items, []);
  }

  it('loading 渲染骨架，不渲染破折号', () => {
    const { container } = renderWithState('loading');
    // 骨架是 aria-hidden 的装饰节点：有它在，"正在取"与"取不到"就不再是同一个像素。
    expect(container.querySelectorAll('[aria-hidden="true"].animate-pulse').length).toBeGreaterThan(0);
    expect(container.textContent).not.toContain('—');
  });

  it('failed 渲染破折号并带 title 说明，不与 loading 混为一谈', () => {
    const { container } = renderWithState('failed');
    expect(container.textContent).toContain('—');
    expect(container.querySelector(`[title="${copy.rail.quoteFailed}"]`)).not.toBeNull();
    expect(container.querySelectorAll('.animate-pulse')).toHaveLength(0);
  });

  it('live 渲染真实读数', () => {
    const { container } = renderWithState('live', { last: 1532.88, changePct: 1.3 });
    expect(container.textContent).toContain('1,532.88');
    expect(container.textContent).toContain('▲');
  });

  it('不给 quoteState 时与旧行为逐像素相同（既有调用方不受影响）', () => {
    const { container } = renderWithState(undefined, { last: null });
    expect(container.textContent).toContain('—');
    expect(container.querySelectorAll('.animate-pulse')).toHaveLength(0);
    expect(container.querySelector(`[title="${copy.rail.quoteFailed}"]`)).toBeNull();
  });
});
