import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { act, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { WorkspaceClient } from '@/components/shell/WorkspaceClient';
import { useUiStore } from '@/lib/store';
import { copy } from '@/lib/copy';
import { INDICATOR_KEYS } from '@/lib/chartDataset';
import type {
  BarsResponse,
  BlockRangeResponse,
  Capabilities,
  DiffResult,
  Instrument,
  ReportDetail,
  ReportSummary,
} from '@/lib/types';

/**
 * ★AC-142 / R-74 / §23.3.3 —— **URL 是"当前在读哪一版"的唯一真源**。
 *
 * 断言三件事：
 *  1. 选一个旧版本 ⇒ `router.replace` **恰好一次**，URL 带 `report=<旧 id>`，
 *     且既有的 `view / range / tf / win / adj` 一个都没丢、一个都没变。
 *  2. 选最新版 ⇒ `report` 参数被**删除**（"URL 只记录与默认不同"），其余照旧。
 *  3. 第二个参数恒为 `{ scroll: false }` —— 视图状态不进后退栈。
 *
 * 走的是**真实 UI 路径**：`ReportPanel` 头部的 `VersionSwitcher` → `onSelectVersion`
 * → `WorkspaceClient.selectVersion`，没有绕过组件直接调 handler。三块面板都不需要
 * 图表数据（jsdom 视口 1024 < `BP_KLINE_COLLAPSE`，K 线面板本就不挂载），所以这
 * 条路径在单测里跑得起来；`fetch` 用一个通用 JSON 应答兜住所有接口。
 *
 * 注意 `syncUrl` 读的是 `window.location.search`，所以"既有参数"是从 **jsdom 的
 * location** 种进去的（等于"刷新/分享链接进来时 URL 里就有的那几个键"），而不是
 * 通过 props 传进去的。清除区间后直接核对浏览器中的 URL。
 */

/* ── 夹具 ──────────────────────────────────────────────────────────────── */

const INSTRUMENT: Instrument = {
  id: 'CN:600519.SH',
  symbol: '600519.SH',
  name: '贵州茅台',
  market: 'CN',
  currency: 'CNY',
  exchange: 'SSE',
  sector: '食品饮料',
  tz: 'Asia/Shanghai',
  createdAt: '2026-01-01T00:00:00Z',
  updatedAt: '2026-01-01T00:00:00Z',
};

const LATEST_ID = 'rp_latest_3';
const OLD_ID = 'rp_old_2';

/** 起始 URL。五个既有参数都**不是**默认值，否则"被丢弃"与"被规范化删除"分不开。 */
const INITIAL_SEARCH =
  '?view=full&range=2025-03-01..2025-04-15&tf=1w&win=6m&adj=none';

function makeSummary(
  overrides: Partial<ReportSummary> & Pick<ReportSummary, 'id' | 'version' | 'isLatest'>,
): ReportSummary {
  return {
    instrumentId: INSTRUMENT.id,
    status: 'ready',
    title: `贵州茅台 投研报告 v${overrides.version}`,
    headline: '趋势偏强，估值处于中性区间',
    stance: 'buy',
    asOf: '2026-02-10T00:00:00Z',
    generatedAt: '2026-02-10T00:00:00Z',
    pinned: false,
    archived: false,
    provisional: false,
    groundedRatio: 0.94,
    quality: {
      groundedRatio: 0.94,
      missingSections: [],
      prunedBlocks: 0,
      ungroundedCount: 0,
      source: 'aragon',
    },
    provider: 'openai',
    model: 'deepseek-chat',
    costUsd: null,
    costKnown: false,
    tokensIn: 100,
    tokensOut: 200,
    durationMs: 42_000,
    docBytes: 4096,
    ...overrides,
  };
}

const LATEST_SUMMARY = makeSummary({ id: LATEST_ID, version: 3, isLatest: true });
const OLD_SUMMARY = makeSummary({ id: OLD_ID, version: 2, isLatest: false });

const REPORTS: ReportSummary[] = [LATEST_SUMMARY, OLD_SUMMARY];

function makeDetail(summary: ReportSummary): ReportDetail {
  return {
    report: summary,
    doc: {
      schema: 'aragon.research.report/v1',
      instrument: {
        symbol: INSTRUMENT.symbol,
        name: INSTRUMENT.name,
        market: 'CN',
        currency: 'CNY',
      },
      asOf: '2026-02-10T00:00:00Z',
      headline: summary.headline,
      rating: { stance: 'buy', conviction: 3, horizon: '6-12m' },
      summary: '示例摘要',
      keyMetrics: [],
      sections: [{ id: 'thesis', title: '核心逻辑', blocks: [{ type: 'paragraph', text: '核心段落' }] }],
      risks: [],
      sources: [],
      disclaimer: '仅供研究参考。',
    },
  };
}

const LATEST_DETAIL = makeDetail(LATEST_SUMMARY);
const OLD_DETAIL = makeDetail(OLD_SUMMARY);

const CAPABILITIES: Capabilities = {
  aragon: {
    available: true,
    version: '1.0.0',
    versionOk: true,
    provider: 'openai',
    model: 'deepseek-chat',
    hasApiKey: true,
    ajv: true,
    canStructured: true,
    hasSubmitResult: true,
    extraAllowTools: [],
    errors: [],
  },
  agentMode: 'real',
  dataProviders: [],
  features: {},
  limits: {},
};

/* ── `next/navigation` 替身 ─────────────────────────────────────────────── */

const mocks = vi.hoisted(() => ({
  replace: vi.fn(),
  push: vi.fn(),
  prefetch: vi.fn(),
  back: vi.fn(),
  refresh: vi.fn(),
  /** 本案的"初始 query string" —— `useSearchParams()` 从它构造。 */
  search: '',
}));

vi.mock('next/navigation', () => ({
  useRouter: () => ({
    replace: mocks.replace,
    push: mocks.push,
    prefetch: mocks.prefetch,
    back: mocks.back,
    refresh: mocks.refresh,
  }),
  useSearchParams: () => new URLSearchParams(mocks.search),
  usePathname: () => '/600519.SH',
  useParams: () => ({ symbol: '600519.SH' }),
}));

/**
 * `AppShell` 头部有一个 `<Link href="/reports">`（`features.reportLibrary`）。换成
 * 裸标签，免得单测依赖 Next 的 router context —— 它没有 URL 语义要验证。
 */
vi.mock('next/link', () => ({
  __esModule: true,
  default: ({ href, children }: { href: string; children?: React.ReactNode }) => (
    <a href={href}>{children}</a>
  ),
}));

// URL tests need an enabled workbench; native canvas is covered separately.
vi.mock('@/components/chart/CandleChart', () => ({
  CandleChart: () => <div data-testid="workspace-chart" />,
}));

/* ── 通用 JSON 应答（一个 handler 兜住所有接口）────────────────────────── */

function jsonResponse(payload: unknown): Response {
  return {
    ok: true,
    status: 200,
    json: async () => payload,
    text: async () => JSON.stringify(payload),
  } as unknown as Response;
}

function barsPayload(url: string): BarsResponse {
  const query = new URL(url, 'http://localhost').searchParams;
  return {
    instrument: INSTRUMENT,
    bars: [],
    indicators: {},
    meta: {
      source: 'fixture',
      barsCount: 0,
      adjust: query.get('adjust') ?? 'qfq',
      timeframe: query.get('timeframe') ?? '1d',
      cached: false,
      stale: false,
      warnings: [],
    },
  };
}

function chartBarsPayload(url: string): BarsResponse {
  const ts = Date.UTC(2026, 10, 16, 7) / 1000;
  const response = barsPayload(url);
  return {
    ...response,
    bars: [{ ts, o: 100, h: 102, l: 99, c: 101, v: 1000, amount: null }],
    indicators: Object.fromEntries(INDICATOR_KEYS.map(key => [key, [null]])),
    meta: { ...response.meta, barsCount: 1, fromTs: ts, toTs: ts },
    chart: {
      version: 'chart/v1', calculationBarsCount: 1, warmupBarsCount: 0,
      historyLimited: true, volumeUnit: 'unknown', volumeUnitSize: null,
      amountCurrency: 'CNY', effectiveAdjust: 'qfq',
      returnBasis: 'adjacent_close', indicatorConvention: 'aragon-chart-v1',
      stats: [{ ts, periodStart: '2026-11-16', periodEnd: '2026-11-16',
        leadingPartial: false, previousClose: null, change: null,
        changePct: null, amplitudePct: null }],
    },
  };
}

function diffPayload(): DiffResult {
  return {
    a: OLD_ID,
    b: LATEST_ID,
    statusChanged: null,
    ratingChanged: null,
    metricsDelta: [],
    sectionsAdded: [],
    sectionsRemoved: [],
    blocksChanged: [],
    summary: '',
  };
}

/** 按路径分派；`/reports/<id>` 永远回一份能渲染的详情。 */
function payloadFor(url: string): unknown {
  const path = url.split('/api/v1')[1] ?? url;
  if (path.startsWith('/capabilities')) return CAPABILITIES;
  if (path.startsWith('/schedules')) return { items: [], total: 0 };
  if (path.startsWith('/watchlist')) return { items: [] };
  if (path.includes('/bars')) return barsPayload(url);
  if (path.includes('/quote')) {
    return { instrumentId: INSTRUMENT.id, updatedAt: '2026-02-10T00:00:00Z' };
  }
  if (path.includes('/diff/')) return diffPayload();
  if (/^\/reports\/[^/]+\/blocks\?/.test(path)) {
    const query = new URL(url, 'http://localhost').searchParams;
    return {
      reportId: path.split('/')[2]!,
      range: { from: query.get('from')!, to: query.get('to')! },
      items: [], total: 0, truncated: false,
      asOf: '2026-02-10T00:00:00Z', reason: null,
    } satisfies BlockRangeResponse;
  }
  if (path.includes('/reports/latest')) return LATEST_DETAIL;
  if (path.startsWith('/instruments/') && path.includes('/reports')) {
    return { items: REPORTS, total: REPORTS.length };
  }
  if (path.startsWith('/reports/')) {
    const id = path.slice('/reports/'.length);
    const summary = REPORTS.find((report) => report.id === id);
    return summary ? makeDetail(summary) : LATEST_DETAIL;
  }
  return {};
}

/* ── 渲染与读取 ─────────────────────────────────────────────────────────── */

function renderWorkspace(props: Partial<Parameters<typeof WorkspaceClient>[0]> = {}) {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false, gcTime: 0 } },
  });
  const element = (next: typeof props) => (
    <QueryClientProvider client={queryClient}>
      <WorkspaceClient
        initialInstrument={INSTRUMENT}
        initialReports={REPORTS}
        initialDetail={LATEST_DETAIL}
        initialWatchlist={[]}
        capabilities={CAPABILITIES}
        {...next}
      />
    </QueryClientProvider>
  );
  const result = render(element(props));
  return {
    ...result,
    rerenderWorkspace: (next: typeof props) => result.rerender(
      element({ ...props, ...next }),
    ),
  };
}

/** `syncUrl` 写的是 `?a=b` 这种相对 query；也容忍带路径的写法。 */
function queryOf(url: string): URLSearchParams {
  const index = url.indexOf('?');
  return new URLSearchParams(index >= 0 ? url.slice(index + 1) : '');
}

function replaceCall(index = 0): { url: string; query: URLSearchParams; options: unknown } {
  const call = mocks.replace.mock.calls[index] as unknown[] | undefined;
  if (!call) throw new Error(`router.replace 没有被调用第 ${index + 1} 次`);
  const url = String(call[0]);
  return { url, query: queryOf(url), options: call[1] };
}

/**
 * `VersionSwitcher` 是 `ReportHeader` 用 `next/dynamic` 懒加载的
 * （`ReportHeader.tsx`：首屏预算 250 kB 的代价就是它晚一拍挂载）。
 * 在 `npm run ci` 的全量并行跑里，加载 chunk 的等待受 CPU 抢占影响，
 * 默认 1 s 的 `waitFor` 上限偶发不够 —— 这里统一给 10 s，与
 * `auth-flow.test.tsx` 对懒加载对话框的口径一致。只影响等待上限，
 * 不断言任何业务语义。
 */
const LAZY_UI_TIMEOUT = { timeout: 10_000 } as const;

/**
 * 真实 UI 路径：打开 `VersionSwitcher`，点一行版本。
 *
 * 版本选择与管理操作共享一个非模态对话框。
 */
async function pickVersion(user: ReturnType<typeof userEvent.setup>, label: 'v2' | 'v3') {
  // 先等版本切换器自己挂出来（`next/dynamic` 的 `loading: () => null` 意味着
  // 挂载之前 DOM 里没有它的任何占位，只能按可访问名找）。
  const trigger = await screen.findByRole(
    'button',
    { name: /^报告版本/ },
    LAZY_UI_TIMEOUT,
  );
  await user.click(trigger);

  const dialog = await screen.findByRole('dialog', { name: '报告版本' }, LAZY_UI_TIMEOUT);
  const option = within(dialog)
    .getAllByRole('button')
    .find((candidate) => (candidate.textContent ?? '').trim().startsWith(label));
  if (!option) throw new Error(`版本列表里没有 ${label}`);
  await user.click(option);
}

/** 既有五个参数一个都没丢、一个都没变（AC-142 的"现值"）。 */
function expectPreserved(query: URLSearchParams) {
  expect(query.get('view')).toBe('full');
  expect(query.get('range')).toBe('2025-03-01..2025-04-15');
  expect(query.get('tf')).toBe('1w');
  expect(query.get('win')).toBe('6m');
  expect(query.get('adj')).toBe('none');
}

beforeEach(() => {
  mocks.replace.mockReset();
  mocks.push.mockClear();
  mocks.prefetch.mockClear();
  mocks.back.mockClear();
  mocks.refresh.mockClear();
  mocks.search = INITIAL_SEARCH;

  // `syncUrl` 读 `window.location.search`：这就是"刷新/分享进来时 URL 里已有的东西"。
  window.history.replaceState({}, '', `/600519.SH${INITIAL_SEARCH}`);
  window.localStorage.clear();

  // zustand store 是模块级的：`activeReportId` 优先级高于 `initialReportId`，
  // 不清就会让下一个用例跑在上一轮选中的版本上（R-74 点名的"两个真源"）。
  useUiStore.setState({
    activeReportId: null,
    selectedInstrumentId: null,
    commandPaletteOpen: false,
    klineDrawerOpen: false,
    overlayCollapsed: false,
    railCollapsedByUser: false,
    sourceDrawer: { open: false, activeSourceId: null },
    chartFocus: null,
  });

  vi.stubGlobal(
    'fetch',
    vi.fn(async (input: unknown) => jsonResponse(payloadFor(String(input)))),
  );
});

afterEach(() => {
  vi.unstubAllGlobals();
});

/* ── 用例 ──────────────────────────────────────────────────────────────── */

describe('工作区 URL · 版本选择是唯一真源（AC-142 / R-74）', () => {
  it('选旧版本 → router.replace 恰好一次，带 report=<旧 id>，其余参数一个不丢', async () => {
    const user = userEvent.setup();
    renderWorkspace();

    await pickVersion(user, 'v2');

    expect(mocks.replace).toHaveBeenCalledTimes(1);
    const { query } = replaceCall();
    expect(query.get('report')).toBe(OLD_ID);
    expectPreserved(query);
    // 写进去的是"旧版"而不是最新版 —— 否则这条断言在两个 id 互换了也照样绿。
    expect(query.get('report')).not.toBe(LATEST_ID);
  });

  it('深链在旧版时选最新版 → report 参数被删除，其余参数照旧', async () => {
    const user = userEvent.setup();
    // 从 `?report=<旧 id>` 进来（刷新/分享的真实形态）。
    const deepLink = `${INITIAL_SEARCH}&report=${OLD_ID}`;
    mocks.search = deepLink;
    window.history.replaceState({}, '', `/600519.SH${deepLink}`);

    renderWorkspace({ initialReportId: OLD_ID, initialDetail: OLD_DETAIL });

    await pickVersion(user, 'v3');

    expect(mocks.replace).toHaveBeenCalledTimes(1);
    const { query } = replaceCall();
    // "URL 只记录与默认不同" —— 最新版就是默认，所以这个键必须消失，而不是被写成 id。
    expect(query.has('report')).toBe(false);
    expectPreserved(query);
  });

  it('第二个参数恒为 { scroll: false } —— 视图状态不进后退栈', async () => {
    const user = userEvent.setup();
    renderWorkspace();

    await pickVersion(user, 'v2');

    expect(mocks.replace).toHaveBeenCalledTimes(1);
    expect(replaceCall().options).toEqual({ scroll: false });
    // 也不能偷偷 push 一条历史条目。
    expect(mocks.push).not.toHaveBeenCalled();
  });

  /**
   * ★v14（U2 / 实施发现 D-8）：**URL 改了不等于界面改了**。
   *
   * `detailQuery` 的 `initialData` 是"数据"而不是"函数"，而 key 里含 `selectedReportId`
   * ⇒ 修复前，从首屏（最新版）切到 v2 时新 key 直接继承了 `initialDetail`（最新版），
   * 叠加 `staleTime: Infinity` 之后**永远不会去取 v2**：URL 写着 v2，面板还是 v3。
   * 这条用例盯的是"真的发了一次 `/reports/<v2>`、并且面板换成了 v2 的那句 headline"。
   */
  it('选旧版本后面板真的去取那一版（不是继承首屏数据）', async () => {
    const user = userEvent.setup();
    const oldHeadline = '旧版结论：增速回落，等待旺季验证';
    const oldDetail: ReportDetail = {
      ...OLD_DETAIL,
      doc: { ...OLD_DETAIL.doc, headline: oldHeadline },
    };
    // `payloadFor` 按 id 回详情；这里让"旧版"的正文与最新版**可区分**。
    vi.stubGlobal(
      'fetch',
      vi.fn(async (input: unknown) => {
        const url = String(input);
        if (url.includes(`/reports/${OLD_ID}`) && !url.includes('/diff/')) return jsonResponse(oldDetail);
        return jsonResponse(payloadFor(url));
      }),
    );

    renderWorkspace();

    await pickVersion(user, 'v2');

    // 1) 真的发了一次 `/reports/<旧 id>`（修复前这一步永远不发生）。
    const calls = (globalThis.fetch as unknown as { mock: { calls: unknown[][] } }).mock.calls.map(
      (call) => String(call[0]),
    );
    expect(calls.some((url) => url.includes(`/reports/${OLD_ID}`))).toBe(true);

    // 2) 面板显示的是旧版的那句话，而且历史版本横幅出现了（U2 的可见证据）。
    expect(await screen.findByText(oldHeadline)).toBeInTheDocument();
    expect(await screen.findByText(/正在查看历史版本 v2/)).toBeInTheDocument();
  });
});

describe('专业图表与报告 URL 状态隔离', () => {
  it('抽屉内日期输入 Escape 留给输入控件，不关闭行情抽屉', async () => {
    const user = userEvent.setup();
    vi.stubGlobal('fetch', vi.fn(async (input: unknown) => {
      const url = String(input);
      return jsonResponse(url.includes('/bars')
        ? chartBarsPayload(url) : payloadFor(url));
    }));
    renderWorkspace();
    await user.click(await screen.findByRole('button', {
      name: copy.chart.openDrawer,
    }));
    const panel = within(await screen.findByRole('region', {
      name: 'K 线面板',
    }));
    await user.click(panel.getByText('更多'));
    const dateInput = panel.getByLabelText('定位日期');
    await waitFor(() => expect(dateInput).toBeEnabled());
    await user.click(dateInput);
    expect(dateInput).toHaveFocus();
    await user.keyboard('{Escape}');
    expect(useUiStore.getState().klineDrawerOpen).toBe(true);
    expect(screen.getByRole('region', { name: 'K 线面板' }))
      .toBeInTheDocument();
  });

  it('月 K、1 月窗口、后复权分别写参数并保留报告深链及区间', async () => {
    const user = userEvent.setup();
    const deepLink = `${INITIAL_SEARCH}&report=${OLD_ID}`
      + '&section=thesis&block=paragraph-0';
    mocks.search = deepLink;
    window.history.replaceState({}, '', `/600519.SH${deepLink}`);
    mocks.replace.mockImplementation((url: string) => {
      window.history.replaceState({}, '', url);
    });
    renderWorkspace({
      initialReportId: OLD_ID, initialDetail: OLD_DETAIL,
      initialChartView: { timeframe: '1w', range: '6m', adjust: 'none' },
    });
    await user.click(await screen.findByRole('button', {
      name: copy.chart.openDrawer,
    }));
    const panel = within(await screen.findByRole('region', {
      name: 'K 线面板',
    }));
    await user.click(panel.getByRole('button', { name: '月' }));
    expect(replaceCall().query.get('tf')).toBe('1m');
    expect(replaceCall().query.get('win')).toBe('6m');
    await user.click(panel.getByText('更多'));
    await user.click(panel.getByRole('button', { name: '1月' }));
    expect(replaceCall(1).query.get('win')).toBe('1m');
    expect(replaceCall(1).query.get('tf')).toBe('1m');
    await user.click(panel.getByRole('button', { name: '后复权' }));
    const { query, options } = replaceCall(2);
    expect(query.get('adj')).toBe('hfq');
    expect(query.get('tf')).toBe('1m');
    expect(query.get('win')).toBe('1m');
    expect(query.get('report')).toBe(OLD_ID);
    expect(query.get('section')).toBe('thesis');
    expect(query.get('block')).toBe('paragraph-0');
    expect(query.get('view')).toBe('full');
    expect(query.get('range')).toBe('2025-03-01..2025-04-15');
    expect(options).toEqual({ scroll: false });
    expect(mocks.push).not.toHaveBeenCalled();
  });

  it('清除报告区间只删除 range，保留图表周期、窗口及复权', async () => {
    const user = userEvent.setup();
    renderWorkspace({
      initialChartView: { timeframe: '1w', range: '6m', adjust: 'none' },
    });
    await user.click(await screen.findByRole('button', {
      name: copy.chart.openDrawer,
    }));
    const panel = within(await screen.findByRole('region', {
      name: 'K 线面板',
    }));
    await user.click(panel.getByRole('button', { name: '清除报告区间' }));
    expect(mocks.replace).not.toHaveBeenCalled();
    const query = new URLSearchParams(window.location.search);
    expect(query.has('range')).toBe(false);
    expect(query.get('tf')).toBe('1w');
    expect(query.get('win')).toBe('6m');
    expect(query.get('adj')).toBe('none');
    expect(query.get('view')).toBe('full');
  });

  it('切标的清除待消费 chartFocus，旧日期不进入新图表', async () => {
    const { rerenderWorkspace } = renderWorkspace();
    act(() => useUiStore.getState().focusChartRange(
      '2025-03-01', '2025-04-15',
    ));
    expect(useUiStore.getState().chartFocus).not.toBeNull();
    const next: Instrument = {
      ...INSTRUMENT, id: 'CN:000001.SZ', symbol: '000001.SZ',
      name: '平安银行', exchange: 'SZSE',
    };
    rerenderWorkspace({
      initialInstrument: next, initialReports: [], initialDetail: null,
    });
    await waitFor(() => expect(useUiStore.getState().chartFocus).toBeNull());
  });
});

describe('工作区能力快照 · 未知态自愈（A1′ / A1′-a）', () => {
  /** 每次渲染前重置过的那个 fetch 桩（`beforeEach` 里 stub 的就是它）。 */
  function capabilityFetches(): number {
    const stub = globalThis.fetch as unknown as { mock: { calls: unknown[][] } };
    return stub.mock.calls.filter(([url]) => String(url).includes('/capabilities')).length;
  }

  /**
   * 病史：SSR 拉 `/capabilities` 撞上 8 秒上限时，兜底把"没测到"伪造成
   * `agentMode:'mock'` + `degradedReason:'aragon_unavailable'`，横幅于是逐字显示
   * 「示例模式 · 未安装 aragon CLI」，而它整个页面生命周期里只有这一份 props（D3）——
   * 用户只能靠手动刷新自救。这条用例钉住"自己救回来"。
   */
  it('入参是 unknown 时，挂载后自己重取一次，并且横幅从不说"示例模式"', async () => {
    renderWorkspace({
      capabilities: { ...CAPABILITIES, agentMode: 'unknown' },
    });

    // 先确认它确实是"未确认"态（否则这条用例证明不了自愈）。
    expect(screen.getByTestId('engine-status-unknown')).toBeInTheDocument();

    await waitFor(() => expect(capabilityFetches()).toBeGreaterThan(0));
    // 重取拿到真值之后，中性态必须**自己**消失（不需要任何手动刷新）。
    await waitFor(() =>
      expect(screen.queryByTestId('engine-status-unknown')).toBeNull(),
    );
    // 全程不出现那条假话（健康标签是"引擎已就绪"还是端点徽标，取决于 `engine.probe`）。
    expect(document.body.textContent).not.toContain('示例模式');
    expect(document.body.textContent).not.toContain('未安装 aragon CLI');
  });

  it('健康路径（agentMode=real）一个多余的 /capabilities 请求都不发', async () => {
    renderWorkspace();
    // 等到页面确实渲染完（版本切换器是首屏之后才挂的）。
    await waitFor(() =>
      expect(
        document.querySelector('button[aria-haspopup="dialog"][aria-label^="报告版本"]'),
      ).not.toBeNull(),
    );
    expect(capabilityFetches()).toBe(0);
  });
});
