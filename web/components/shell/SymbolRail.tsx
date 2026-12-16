'use client';

import { Clock, Search, Sparkles, Star } from 'lucide-react';
import { useCallback, useMemo, useState } from 'react';

import { cn } from '@/lib/cn';
import { copy } from '@/lib/copy';
import { deltaArrow, num, shortSymbol } from '@/lib/format';
import type { ChartAdjust, Instrument, WatchlistEntry } from '@/lib/types';
import type { RailInstrument, RailOrigin } from '@/lib/library';

import { Badge } from '../ui/Badge';
import { Input } from '../ui/Input';
import { Skeleton } from '../ui/Skeleton';
import { SymbolSearchInput } from './SymbolSearchInput';

/**
 * `RailInstrument` / `RailOrigin` 的真源在 `@/lib/library`：排序（`orderRailEntries`）
 * 要判 `origin`，渲染（本文件）只按 `origin` 分组。**不能两处各定义一份** —— 同名
 * 不同义正是本 bug（`pinned` 在三个地方指三件事）得以长期藏身的机制。
 */
export interface RailItem {
  instrument: RailInstrument;
  /**
   * 见 `RailOrigin`。**缺省不是 `'starred'`**：不设 `origin` 的行（既有测试夹具、
   * 以及"只有当前标的 + 自选"的旧调用点）落进最后一组，与 `'current'` 同组渲染。
   * 标星的判定因此仍以 `watchlist` 为准（`isStarred`），不依赖本字段是否给出。
   */
  origin?: RailOrigin;
  last?: number | null;
  changePct?: number | null;
  hasReport?: boolean;
  /** A4 / §18.4.5：这个标的有启用中的定时刷新（`schedules` 里 `enabled=1`）。 */
  scheduled?: boolean;
  /**
   * ★PCD-5：这一行的价格是谁给的。以前只有图表 footer 会标「合成数据」，左栏把
   * AAPL 的 100% 合成价格当真实价格展示。徽标复用同一个 `copy.chart.synthetic`。
   */
  source?: string | null;
  /**
   * ★PCD-3：这一行价格的口径。选中行跟随图表的复权口径，所以非前复权时要明说，
   * 否则"左栏 1,439.78 / 图表 8,840.24"看起来像 bug 而不是复权。
   */
  adjust?: ChartAdjust | null;
  /**
   * ★缺陷 4-A：这一行行情的**三态**，用来消灭「`—` 同时表示加载中与无数据」。
   *
   * - `'loading'` —— 请求还没回来（`useRailQuotes` 里 `data[id] === undefined`）
   * - `'failed'` —— 请求回来了但这一只失败/超时（`data[id] === null`）
   * - `'live'` —— 拿到了行情
   *
   * 缺省 `undefined` 表示"调用方不管三态"，此时渲染与旧行为逐像素相同 —— 既有的四个
   * 测试文件直接渲染 `SymbolRail`，不给这个字段，因此不受影响。
   *
   * 为什么不做成 `useRailQuotes` 的第二个返回值：它的契约是 `RailItem[]`
   * （`rail-quotes.test.tsx` 直接 `.map`），改签名会牵动 5 个测试文件；而三种状态在
   * 既有数据里本来就已可分辨，落在 `RailItem` 上零新增请求、零签名变更。
   */
  quoteState?: 'loading' | 'failed' | 'live';
}

export interface SymbolRailProps {
  instruments: RailItem[];
  watchlist: WatchlistEntry[];
  selectedId: string | null;
  loading?: boolean;
  collapsed?: boolean;
  onSelect: (instrumentId: string) => void;
  onResolved: (instrument: Instrument) => void;
  onToggleWatchlist?: (instrumentId: string, inWatchlist: boolean) => void;
  onGenerate?: (instrumentId: string) => void;
  onToggleCollapsed?: () => void;
  /**
   * ★X6（§24.3.9(d)）：游客看到的是“平台精选”（只读）。为真时隐藏“加入/移出自选”，
   * 分组名改为“平台精选”，并给一行细提示“登录后可自定义自选”。缺省 `false` = 既有行为。
   */
  readOnlyWatchlist?: boolean;
}

/**
 * 15% left rail (spec §6.3). Search on top, then 自选 and 最近. Hover reveals the
 * generate / watchlist actions, and they are reachable by keyboard because they
 * are always in the DOM (§5.5).
 */
export function SymbolRail({
  instruments,
  watchlist,
  selectedId,
  loading,
  collapsed,
  onSelect,
  onResolved,
  onToggleWatchlist,
  onGenerate,
  onToggleCollapsed,
  readOnlyWatchlist = false,
}: SymbolRailProps) {
  const [query, setQuery] = useState('');
  const watchlistIds = useMemo(() => new Set(watchlist.map((entry) => entry.instrument.id)), [watchlist]);

  const filtered = useMemo(() => {
    const needle = query.trim().toLowerCase();
    if (!needle) return instruments;
    return instruments.filter(
      (item) =>
        item.instrument.symbol.toLowerCase().includes(needle) ||
        item.instrument.name.toLowerCase().includes(needle),
    );
  }, [instruments, query]);

  /**
   * ★R2：三个组，互斥且穷尽 —— 标星 → 已生成 → 其它（当前标的）。
   *
   * "标星"的权威判据是**在不在自选里**（方案 B′ 的裁定：标星 = 自选，后端不动），
   * 所以这里读 `watchlistIds`；`origin === 'starred'` 是产出端
   * （`WorkspaceClient.baseRailItems`）的显式标记，两者取并集。这样即使某个调用点
   * 只给 `instruments` + `watchlist`、不设 `origin`，分组也不会错。
   *
   * 组内顺序**不在这里决定**：`filtered` 保持 `instruments` 的传入顺序，而该顺序
   * 已由 `baseRailItems` 按"最近加入 / 最近生成倒序"排好。渲染层只分组，不重排
   * —— 这正是旧代码缺的那一层职责划分。
   */
  const isStarred = (item: RailItem) =>
    item.origin === 'starred' || watchlistIds.has(item.instrument.id);
  const pinned = filtered.filter(isStarred);
  const generated = filtered.filter((item) => !isStarred(item) && item.origin === 'generated');
  const others = filtered.filter((item) => !isStarred(item) && item.origin !== 'generated');

  /**
   * ★§三 D：折叠态**必须先分组再取前 12**。
   *
   * 旧代码对未分组的 `instruments` 直接 `slice(0, 12)`，而 `baseRailItems` 的第一项
   * 恒为"当前标的" ⇒ 折叠态第一位永远是当前标的，标星项可能被挤出可见范围，
   * R2 的"始终显示在最上方"在窄屏下直接失效。这里的顺序与展开态完全一致，
   * 所以"第一位"在两个形态下是同一行。
   */
  const collapsedRows = [...pinned, ...generated, ...others].slice(0, 12);

  const handleKeyDown = useCallback(
    (event: React.KeyboardEvent<HTMLDivElement>) => {
      if (event.key !== 'ArrowDown' && event.key !== 'ArrowUp') return;
      const list = Array.from(
        (event.currentTarget as HTMLElement).querySelectorAll<HTMLElement>('[data-rail-item]'),
      );
      const index = list.findIndex((element) => element === document.activeElement);
      if (index < 0) return;
      event.preventDefault();
      const next = list[event.key === 'ArrowDown' ? Math.min(index + 1, list.length - 1) : Math.max(index - 1, 0)];
      next?.focus();
    },
    [],
  );

  if (collapsed) {
    return (
      <nav
        aria-label={copy.a11y.railNav}
        className="flex h-full w-14 flex-col items-center gap-1 border-r border-[var(--border-subtle)] bg-[var(--bg-surface-1)] py-2"
      >
        <button
          type="button"
          aria-label={copy.rail.expand}
          onClick={onToggleCollapsed}
          className="mb-1 rounded-[var(--radius-sm)] p-1.5 text-[var(--text-tertiary)] hover:bg-[var(--bg-hover)]"
        >
          <Search className="size-4" />
        </button>
        {collapsedRows.map((item) => (
          <button
            key={item.instrument.id}
            type="button"
            title={`${item.instrument.name} ${item.instrument.symbol}`}
            onClick={() => onSelect(item.instrument.id)}
            className={cn(
              // 6 位 A 股代码在 32px 宽里放不下（6×9px mono ≈ 32px），
              // 改成 48×32：栏宽 56px，左右各留 4px，代码不再被截断。
              'mono h-8 w-12 rounded-[var(--radius-sm)] text-[9px] transition-colors',
              item.instrument.id === selectedId
                ? 'bg-[var(--accent-weak)] text-[var(--accent)]'
                : 'text-[var(--text-tertiary)] hover:bg-[var(--bg-hover)]',
            )}
          >
            {/* 这里曾 `.slice(0, 5)` —— 把 600519.SH 截成「60051」这种无意义残码。
                `shortSymbol` 已经去掉市场后缀得到可辨认的完整代码（600519 / AAPL），
                再截一次只会毁掉它。 */}
            {shortSymbol(item.instrument.symbol)}
          </button>
        ))}
      </nav>
    );
  }

  return (
    <nav
      aria-label={copy.a11y.railNav}
      className="flex h-full min-w-0 flex-col border-r border-[var(--border-subtle)] bg-[var(--bg-surface-1)]"
    >
      <div className="shrink-0 space-y-1.5 border-b border-[var(--border-subtle)] px-2 py-2">
        <SymbolSearchInput
          onResolved={(instrument) => {
            onResolved(instrument);
            setQuery('');
          }}
        />
        {readOnlyWatchlist ? (
          <p className="px-0.5 text-[10.5px] leading-snug text-[var(--text-tertiary)]">{copy.auth.watchlistGuest}</p>
        ) : null}
        <div className="flex items-center justify-between px-0.5">
          <span className="text-[10px] uppercase tracking-wider text-[var(--text-tertiary)]">
            {instruments.length} 个标的
          </span>
          <Input
            value={query}
            onChange={(event) => setQuery(event.target.value)}
            onClear={() => setQuery('')}
            placeholder={copy.rail.searchPlaceholder}
            aria-label={copy.rail.search}
            inputSize="sm"
            className="h-6 w-[52%] border-transparent bg-transparent px-1"
            leadingIcon={<Search className="size-3" />}
          />
        </div>
      </div>

      <div className="min-h-0 flex-1 overflow-y-auto py-1" onKeyDown={handleKeyDown}>
        {loading ? (
          <div className="space-y-1 px-2 py-1">
            {Array.from({ length: 6 }).map((_, index) => (
              <Skeleton key={index} className="h-9 w-full" />
            ))}
          </div>
        ) : filtered.length === 0 ? (
          <p className="px-3 py-6 text-center text-[11px] text-[var(--text-tertiary)]">{copy.rail.noResults}</p>
        ) : (
          <>
            {pinned.length > 0 ? (
              <RailGroup label={readOnlyWatchlist ? copy.auth.watchlistFeatured : copy.rail.watchlist}>
                {pinned.map((item) => (
                  <RailRow
                    key={item.instrument.id}
                    item={item}
                    selected={item.instrument.id === selectedId}
                    inWatchlist
                    onSelect={onSelect}
                    onToggleWatchlist={readOnlyWatchlist ? undefined : onToggleWatchlist}
                    onGenerate={onGenerate}
                  />
                ))}
              </RailGroup>
            ) : null}
            {/* ★R1：「已生成」有了自己的标题。旧代码这里是
                `pinned.length > 0 ? copy.rail.recent : copy.rail.recent` ——
                三元两个分支一模一样，正是「最近」这个分组从未被实现过的化石。 */}
            {generated.length > 0 ? (
              <RailGroup label={copy.rail.generated}>
                {generated.map((item) => (
                  <RailRow
                    key={item.instrument.id}
                    item={item}
                    selected={item.instrument.id === selectedId}
                    inWatchlist={false}
                    onSelect={onSelect}
                    onToggleWatchlist={readOnlyWatchlist ? undefined : onToggleWatchlist}
                    onGenerate={onGenerate}
                  />
                ))}
              </RailGroup>
            ) : null}
            {others.length > 0 ? (
              <RailGroup label={copy.rail.current}>
                {others.map((item) => (
                  <RailRow
                    key={item.instrument.id}
                    item={item}
                    selected={item.instrument.id === selectedId}
                    inWatchlist={false}
                    onSelect={onSelect}
                    onToggleWatchlist={readOnlyWatchlist ? undefined : onToggleWatchlist}
                    onGenerate={onGenerate}
                  />
                ))}
              </RailGroup>
            ) : null}
          </>
        )}
      </div>
    </nav>
  );
}

function RailGroup({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="mb-1">
      <p className="px-3 py-1 text-[10px] font-medium uppercase tracking-wider text-[var(--text-tertiary)]">{label}</p>
      <ul>{children}</ul>
    </div>
  );
}

function RailRow({
  item,
  selected,
  inWatchlist,
  onSelect,
  onToggleWatchlist,
  onGenerate,
}: {
  item: RailItem;
  selected: boolean;
  inWatchlist: boolean;
  onSelect: (id: string) => void;
  onToggleWatchlist?: (id: string, inWatchlist: boolean) => void;
  onGenerate?: (id: string) => void;
}) {
  const change = item.changePct ?? null;
  const tone = change === null ? 'text-[var(--text-tertiary)]' : change >= 0 ? 'text-[var(--chart-up)]' : 'text-[var(--chart-down)]';

  return (
    <li className="group relative">
      <button
        type="button"
        data-rail-item
        onClick={() => onSelect(item.instrument.id)}
        aria-current={selected ? 'true' : undefined}
        className={cn(
          'flex w-full items-center gap-2 px-3 py-1.5 text-left transition-colors',
          selected ? 'bg-[var(--accent-weak)]' : 'hover:bg-[var(--bg-hover)]',
        )}
      >
        <span className="min-w-0 flex-1">
          <span className="flex items-center gap-1">
            <span
              className={cn(
                'truncate text-[12.5px] font-medium',
                selected ? 'text-[var(--text-primary)]' : 'text-[var(--text-secondary)]',
              )}
            >
              {item.instrument.name}
            </span>
            {item.hasReport ? (
              <span aria-label="已有报告" className="size-1 rounded-full bg-[var(--accent)]/70" />
            ) : null}
            {item.scheduled ? (
              <Clock aria-label={copy.schedule.railBadge} className="size-2.5 shrink-0 text-[var(--accent)]/80" />
            ) : null}
          </span>
          <span className="mono block truncate text-[10px] text-[var(--text-tertiary)]">
            {item.instrument.symbol}
          </span>
        </span>
        <span className="shrink-0 text-right">
          {/*
            ★缺陷 4-A：`—` 以前既表示"加载中"也表示"无数据"，界面无从区分，用户不知道
            要不要等。现在按 `quoteState` 逐行分派：
            · loading → 骨架占位（说明"正在取"，与"取不到"不同）
            · failed  → `—` + `title` 说明（不冒充格式化结果，也不清空全栏）
            · 其它     → 与旧行为逐像素相同（缺省 `undefined` 的调用方不受影响）
          */}
          {item.quoteState === 'loading' ? (
            <Skeleton className="ml-auto h-[13px] w-12" />
          ) : (
            <span
              className="num block text-[11.5px] text-[var(--text-primary)]"
              title={item.quoteState === 'failed' ? copy.rail.quoteFailed : undefined}
            >
              {item.last === null || item.last === undefined ? '—' : num(item.last, 2)}
            </span>
          )}
          <span className="flex items-center justify-end gap-1">
            {item.adjust && item.adjust !== 'qfq' ? (
              <span className="text-[9px] text-[var(--text-tertiary)]">{copy.chart.adjustApplied[item.adjust]}</span>
            ) : null}
            {item.source === 'synthetic' ? (
              <Badge tone="warn" className="px-1 py-0 text-[9px] leading-[13px]">
                {copy.chart.synthetic}
              </Badge>
            ) : null}
            {item.quoteState === 'loading' ? (
              <Skeleton className="h-[11px] w-9" />
            ) : (
              <span
                className={cn('num block text-[10px]', tone)}
                title={item.quoteState === 'failed' ? copy.rail.quoteFailed : undefined}
              >
                {deltaArrow(change)}
              </span>
            )}
          </span>
        </span>
      </button>

      <div className="absolute right-1 top-1/2 flex -translate-y-1/2 items-center gap-0.5 opacity-0 transition-opacity group-hover:opacity-100 group-focus-within:opacity-100">
        {onGenerate ? (
          <button
            type="button"
            aria-label={copy.rail.generate}
            title={copy.rail.generate}
            onClick={(event) => {
              event.stopPropagation();
              onGenerate(item.instrument.id);
            }}
            className="rounded bg-[var(--bg-surface-2)]/90 p-1 text-[var(--text-tertiary)] backdrop-blur transition-colors hover:text-[var(--accent)]"
          >
            <Sparkles className="size-3" />
          </button>
        ) : null}
        {onToggleWatchlist ? (
          <button
            type="button"
            aria-label={inWatchlist ? copy.rail.remove : copy.rail.add}
            title={inWatchlist ? copy.rail.remove : copy.rail.add}
            onClick={(event) => {
              event.stopPropagation();
              onToggleWatchlist(item.instrument.id, inWatchlist);
            }}
            className={cn(
              'rounded bg-[var(--bg-surface-2)]/90 p-1 backdrop-blur transition-colors',
              inWatchlist ? 'text-[var(--accent)]' : 'text-[var(--text-tertiary)] hover:text-[var(--text-primary)]',
            )}
          >
            <Star className="size-3" fill={inWatchlist ? 'currentColor' : 'none'} />
          </button>
        ) : null}
      </div>
    </li>
  );
}
