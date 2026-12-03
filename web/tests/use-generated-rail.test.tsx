import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { renderHook, waitFor } from '@testing-library/react';
import type { ReactElement, ReactNode } from 'react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import { useGeneratedRail } from '@/lib/useGeneratedRail';
import type { GeneratedRailInstrument } from '@/lib/library';
import type { LibraryResponse, ReportLibraryItem, ReportSummary } from '@/lib/types';

/**
 * `symbol-rail-report-history-not-persisted` 验收锚点 5 + 首屏取数次数的回归。
 *
 * 锚点 5（analysis.md §八 结论二）：`caps.features.reportLibrary !== true` 时必须
 * 「退化为现状且**不报错**」。这条锚点此前的测试只覆盖了「没有已生成来源时左栏
 * 只渲染 1 行」——那是渲染侧，钉不住「不发请求」这个行为。本文件钉的是取数侧。
 *
 * 第二组用例钉的是实现里补掉的一处静默空转：服务端首屏已经取过同一个接口，
 * 若客户端挂载后再发一次，RSC 那次的结果就被覆盖成了纯白跑（与 analysis 缺陷 1
 * 同型：钱花了、结论没用上）。
 */

const mocks = vi.hoisted(() => ({
  reportLibrary: vi.fn(),
}));

vi.mock('@/lib/api', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/lib/api')>();
  return { ...actual, api: { ...actual.api, reportLibrary: mocks.reportLibrary } };
});

function libraryItem(symbol: string, generatedAt: string): ReportLibraryItem {
  const instrument = {
    id: `CN:${symbol}`,
    symbol,
    name: symbol,
    market: 'CN',
    currency: 'CNY',
  } as ReportLibraryItem['instrument'];
  return {
    report: { generatedAt, instrumentId: instrument.id } as ReportSummary,
    instrument,
    integrity: 'ok',
  };
}

function libraryResponse(symbols: [string, string][]): LibraryResponse {
  return {
    items: symbols.map(([symbol, generatedAt]) => libraryItem(symbol, generatedAt)),
    nextCursor: null,
    counts: null,
  } as unknown as LibraryResponse;
}

function wrapper(client: QueryClient) {
  return function Wrapper({ children }: { children: ReactNode }): ReactElement {
    return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
  };
}

function makeClient() {
  return new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: 0 } } });
}

const SEEDED: GeneratedRailInstrument[] = [
  {
    instrument: { id: 'CN:600519.SH', symbol: '600519.SH', name: '贵州茅台' },
    generatedAt: '2026-03-01T00:00:00Z',
  },
];

beforeEach(() => {
  mocks.reportLibrary.mockReset();
});

describe('左栏「已生成」取数：能力降级（锚点 5）', () => {
  it('reportLibrary 能力为假时不发请求、不抛错，结果为空数组', async () => {
    const client = makeClient();
    const { result } = renderHook(() => useGeneratedRail(SEEDED, false), {
      wrapper: wrapper(client),
    });

    // 能力为假即"这个部署没有报告库"，取也是 404/500。不发请求是验收项本身。
    await Promise.resolve();
    expect(mocks.reportLibrary).not.toHaveBeenCalled();
    expect(result.current).toEqual([]);
    expect(client.getQueryState(['reports', 'library', 'rail'])?.status).toBe('pending');
  });

  it('能力为真但服务端首屏取失败（null）时，挂载后自己补一次', async () => {
    mocks.reportLibrary.mockResolvedValue(
      libraryResponse([['600519.SH', '2026-03-01T00:00:00Z']]),
    );
    const client = makeClient();
    const { result } = renderHook(() => useGeneratedRail(null, true), {
      wrapper: wrapper(client),
    });

    // `null` 是"服务端没取到"，不是"没有报告"：不能拿它当结论渲染。
    await waitFor(() => expect(result.current).toHaveLength(1));
    expect(mocks.reportLibrary).toHaveBeenCalledTimes(1);
    expect(result.current.map((row) => row.instrument.symbol)).toEqual(['600519.SH']);
  });
});

describe('左栏「已生成」取数：首屏那次不能被白跑', () => {
  it('服务端已给首屏数据时不再发第二次请求', async () => {
    const client = makeClient();
    const { result } = renderHook(() => useGeneratedRail(SEEDED, true), {
      wrapper: wrapper(client),
    });

    await waitFor(() => expect(result.current).toHaveLength(1));
    // 再给事件循环一个机会：若实现漏了 `initialData`，这里会变成 1 次。
    await Promise.resolve();
    expect(mocks.reportLibrary).not.toHaveBeenCalled();
    expect(result.current.map((row) => row.generatedAt)).toEqual(['2026-03-01T00:00:00Z']);
  });

  it('服务端给了空数组（确实没有报告）时也不发请求', async () => {
    const client = makeClient();
    const { result } = renderHook(() => useGeneratedRail([], true), {
      wrapper: wrapper(client),
    });

    await Promise.resolve();
    expect(mocks.reportLibrary).not.toHaveBeenCalled();
    expect(result.current).toEqual([]);
  });

  it('生成端失效前缀 `[reports, library]` 能命中这份缓存（同路由内新生成 ⇒ 左栏自己长出一行）', async () => {
    mocks.reportLibrary.mockResolvedValue(
      libraryResponse([
        ['600519.SH', '2026-03-01T00:00:00Z'],
        ['AAPL', '2026-02-01T00:00:00Z'],
      ]),
    );
    const client = makeClient();
    const { result } = renderHook(() => useGeneratedRail([], true), {
      wrapper: wrapper(client),
    });
    await Promise.resolve();
    expect(result.current).toEqual([]);

    // `useGenerationStream` 在 run.done 时做的就是这一句（前缀匹配，不是全等）。
    await client.invalidateQueries({ queryKey: ['reports', 'library'] });

    await waitFor(() => expect(result.current).toHaveLength(2));
    expect(result.current.map((row) => row.instrument.symbol)).toEqual(['600519.SH', 'AAPL']);
  });
});
