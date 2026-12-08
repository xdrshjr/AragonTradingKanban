import { useQuery } from '@tanstack/react-query';
import { useMemo } from 'react';

import { api } from '@/lib/api';
import { chartBarsQuery } from '@/lib/chartQuery';
import { getLatestChartChange } from '@/lib/chartDataset';
import type { RailItem } from '@/components/shell/SymbolRail';
import type { BarsResponse, ChartView, Quote } from '@/lib/types';

/** Upper bound on parallel quote requests when the rail is long. */
const MAX_QUOTE_TARGETS = 12;

/** §6.1 #11: same clock as `PricePanel`, so the two panels cannot drift apart. */
const STALE_TIME = 60_000;

const DEFAULT_CHART: ChartView = { timeframe: '1d', range: '1y', adjust: 'qfq' };

export interface RailQuotesOptions {
  /** The instrument whose chart is open — its rail row follows the chart's series. */
  selectedId?: string | null;
  /** The chart's current window. Defaults to 日线 / 1年 / 前复权. */
  chart?: ChartView;
}

async function loadRailQuotes(ids: string[]) {
  const entries = await Promise.all(ids.map(async id => {
    try {
      return [id, await api.quote(id)] as const;
    } catch {
      // Missing one quote must not blank every other instrument.
      return [id, null] as const;
    }
  }));
  return Object.fromEntries(entries);
}

function selectedRow(
  item: RailItem,
  series: BarsResponse | undefined,
  quote: Quote | null | undefined,
  chart: ChartView,
  requested = true,
): RailItem {
  const last = series?.bars.at(-1);
  if (last) {
    return {
      ...item,
      last: last.c,
      changePct: getLatestChartChange(series),
      source: series?.meta.source ?? null,
      adjust: chart.adjust,
      quoteState: 'live',
    };
  }
  // 选中行始终以图表/报价为准：取不到就**清空旧值**（既有的"不展示陈旧价格"语义），
  // 三态只额外说明"是还没回来"还是"回来了但失败"。
  // 批外的选中行没有被请求过（见 `requestedIds`），此时不标三态，回落旧行为。
  return {
    ...item,
    last: quote?.last ?? null,
    changePct: quote?.last == null ? null : quote.changePct ?? null,
    source: quote?.source ?? null,
    adjust: null,
    quoteState: !requested
      ? undefined
      : quote === undefined ? 'loading' : quote === null ? 'failed' : 'live',
  };
}

/** Share the chart's validated response only for the selected instrument. */
export function useRailQuotes(
  items: RailItem[],
  options: RailQuotesOptions = {},
): RailItem[] {
  const { selectedId = null, chart = DEFAULT_CHART } = options;
  const ids = useMemo(
    () => items.slice(0, MAX_QUOTE_TARGETS).map((item) => item.instrument.id),
    [items],
  );

  /**
   * 本批**真正发过请求**的 id 集合。
   *
   * 三态必须只覆盖它们：`loadRailQuotes` 只查 `ids`，批外的行在 `data` 里永远是
   * `undefined`。不设这道闸，第 13 行起会先渲染一个永不落地的骨架、请求回来后再被
   * 打成 `failed`（附带"行情暂时取不到"的说明）—— **而它根本没有被请求过**，
   * 比修复前的 `—` 更糟（旧行为至少没有撒谎）。
   */
  const requestedIds = useMemo(() => new Set(ids), [ids]);

  const quotes = useQuery({
    queryKey: ['rail-quotes', ids.join(',')],
    enabled: ids.length > 0,
    staleTime: STALE_TIME,
    retry: 1,
    queryFn: () => loadRailQuotes(ids),
  });

  const seriesQuery = useQuery(chartBarsQuery(selectedId ?? '', chart));

  return useMemo(() => {
    const data = quotes.data;
    return items.map((item) => {
      // 批外的行走旧行为：它们没有被请求，既不该转圈也不该被说成"取不到"。
      const requested = requestedIds.has(item.instrument.id);
      if (selectedId && item.instrument.id === selectedId) {
        return selectedRow(item, seriesQuery.data,
          data?.[item.instrument.id], chart, requested);
      }
      const quote = data?.[item.instrument.id];
      // ★缺陷 4-A：**非选中行**（审计里「平台精选」三项就在这里）也必须带三态。
      // `quotes.data` 尚未返回时整体是 `undefined` ⇒ 每行 loading；回来了但这一只
      // 失败时 `loadRailQuotes` 给的是 `null` ⇒ failed。只给选中行打标，等于把
      // "这栏一半有价格、一半是横线，看不出要不要等"的困惑原样留下。
      if (!requested) return item;
      if (!quote) {
        return { ...item, quoteState: data === undefined ? 'loading' : 'failed' };
      }
      return {
        ...item,
        last: quote.last ?? item.last,
        changePct: quote.changePct ?? item.changePct,
        source: quote.source ?? item.source ?? null,
        quoteState: 'live',
      };
    });
  }, [chart, items, quotes.data, requestedIds, selectedId, seriesQuery.data]);
}
