'use client';

import { useQuery, useQueryClient } from '@tanstack/react-query';
import { useRouter, useSearchParams } from 'next/navigation';
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';

import { api, ApiError } from '@/lib/api';
import { isGuest, useAuthActions, useAuthUi, useCan, useGenerationGate, useMe } from '@/lib/auth';
import { copy } from '@/lib/copy';
import { downloadExport, exportFilenameHint, type ExportDenied } from '@/lib/download';
import { modifierLabel, useHotkeys } from '@/lib/keyboard';
import {
  instrumentHref,
  libraryHref,
  orderRailEntries,
  type GeneratedRailInstrument,
} from '@/lib/library';
import {
  REPORT_GENERATED_AT_META,
  isOffline,
  offlineBadgeText,
  subscribeOnlineStatus,
} from '@/lib/offline';
import { useUiStore } from '@/lib/store';
import { useGeneratedRail } from '@/lib/useGeneratedRail';
import { useRailQuotes } from '@/lib/useRailQuotes';
import type {
  Capabilities,
  DiffResult,
  Instrument,
  ReportDetail,
  ReportSummary,
  ScheduleListResponse,
  WatchlistEntry,
  ChartView,
} from '@/lib/types';

import { useGenerationStream } from '../generation/useGenerationStream';
import { notify } from '../ui/Toast';
import { AppShell } from './AppShell';
import type { RailItem } from './SymbolRail';

import type { ReadingMode } from '../report/ReportPanel';
import dynamic from 'next/dynamic';

/**
 * ★v6 G3：成本面板与预算闸门弹窗都只在需要时下载（AC-35 预算不变）。
 */
const CostPanel = dynamic(() => import('../cost/CostPanel').then((module) => module.CostPanel), {
  ssr: false,
  loading: () => null,
});
const BudgetGateDialog = dynamic(
  () => import('../cost/CostPanel').then((module) => module.BudgetGateDialog),
  { ssr: false, loading: () => null },
);
/**
 * ★§28.10.3.5 (c) / P2-6：导出被套餐拦下时的升级引导，同样只在需要时下载。
 *
 * **必须 `dynamic`**：`WorkspaceClient` 是首屏 chunk 的一部分，而计费域的对话框
 * 整组只有"导出被拒"这一种情形会用到。静态 import 实测让首屏从 239.7 涨到
 * 246.8 kB，顶破 `check-bundle.mjs` 的 245 kB 预算（AC-35）。
 */
const FeatureUpsellDialog = dynamic(
  () => import('../billing/FeatureUpsellDialog').then((module) => module.FeatureUpsellDialog),
  { ssr: false, loading: () => null },
);

/** ★v6 G3：402 带回来的字段 —— 够弹窗说清"花了多少 / 还剩多少 / 这次预估多少"。 */
export interface BudgetGateState {
  spentUsd: number;
  budgetUsd: number;
  estimateUsd: number | null;
  /** ★v7（H-7）：402 detail 里的 `note`——"其中 $x 是估算，不是引擎回执"。 */
  note: string | null;
}

/** 写图表口径参数：值为 null 就删除。 */
function setOrDelete(params: URLSearchParams, key: string, value: string | null): void {
  if (value === null) params.delete(key);
  else params.set(key, value);
}

/** 区间由当前 URL 决定，刷新、分享和返回均使用同一解析规则。 */
function parseReportRange(value: string | null) {
  const match = /^(\d{4}-\d{2}-\d{2})\.\.(\d{4}-\d{2}-\d{2})$/.exec(value ?? '');
  if (!match || match[1]! > match[2]!) return null;
  return { from: match[1]!, to: match[2]! };
}

export interface WorkspaceClientProps {
  initialInstrument: Instrument;
  initialReports: ReportSummary[];
  initialDetail: ReportDetail | null;
  initialWatchlist: WatchlistEntry[];
  capabilities: Capabilities;
  /**
   * ★左栏 R1：`GET /reports?scope=latest` 派生出来的「已生成」组（服务端首屏那一份）。
   *
   * 它是**首屏数据**，不是唯一来源：同一个列表在下面还有一个
   * `['reports','library','rail']` 的 query 承接生成端已有的前缀失效，这样同路由内新生成
   * 一份报告后左栏会自己长出一行（见 `useGeneratedRail` 的注释）。
   *
   * 三种取值的区别是刻意的：数组（含空数组）= 服务端取到了；`null` = 服务端取失败，
   * 客户端挂载后自己补一次（**不伪造**"没有报告"）；`undefined` = 调用点没给，交给客户端。
   */
  initialGeneratedInstruments?: GeneratedRailInstrument[] | null;
  /** `?report=` — open this version instead of the latest one. */
  initialReportId?: string | null;
  /** `?section=` / `?block=` — deep-link target inside the report. */
  initialSection?: string | null;
  initialBlockId?: string | null;
  /** ★v6 G2b：`?view=`（`tabs` 为既有行为）。 */
  initialView?: ReadingMode;
  /** ★PCD-3：`?tf=` / `?win=` / `?adj=` —— 图表口径要活过刷新与分享。 */
  initialChartView?: ChartView;
}

/**
 * Client half of the workspace. The server component already fetched the
 * instrument + latest report for a no-network first paint (§3.1 step 4); this
 * component owns switching, generation and mutation against the query cache.
 */
export function WorkspaceClient({
  initialInstrument,
  initialReports,
  initialDetail,
  initialWatchlist,
  capabilities,
  initialGeneratedInstruments,
  initialReportId,
  initialSection,
  initialBlockId,
  initialView = 'tabs',
  initialChartView,
}: WorkspaceClientProps) {
  const router = useRouter();
  const skipLink = useRef<HTMLAnchorElement>(null);
  const versionFocus = useRef<HTMLButtonElement | null>(null);
  const queryClient = useQueryClient();
  const activeReportId = useUiStore((state) => state.activeReportId);
  const setActiveReport = useUiStore((state) => state.setActiveReport);
  const toggleCommandPalette = useUiStore((state) => state.toggleCommandPalette);
  const toggleChartDrawer = useUiStore((state) => state.setKlineDrawer);
  const openSourceDrawer = useUiStore((state) => state.openSourceDrawer);
  const [compareOpen, setCompareOpen] = useState(false);
  const [compareError, setCompareError] = useState<string | null>(null);
  const [focusTarget, setFocusTarget] = useState<{ section: string | null; block: string | null }>({
    section: initialSection ?? null,
    block: initialBlockId ?? null,
  });
  const [online, setOnline] = useState(true);
  const [offlineBadge, setOfflineBadge] = useState<string | null>(null);
  const [instrument, setInstrument] = useState<Instrument>(initialInstrument);
  useEffect(() => {
    useUiStore.getState().clearChartFocus();
  }, [instrument.id]);
  const [reports, setReports] = useState<ReportSummary[]>(initialReports);
  /** ★v6 G3：成本面板 + 预算闸门弹窗。 */
  const [costOpen, setCostOpen] = useState(false);
  const [budgetGate, setBudgetGate] = useState<BudgetGateState | null>(null);
  /**
   * ★§28.10.3.5 (c) / P2-6：导出被套餐闸门拦下时的升级引导状态。
   *
   * 导出是**浏览器下载**语义，403 不会触发任何失败提示 —— 所以这里的 `null` 与
   * 非 `null` 之间必须有一条可见的路径，否则用户点了导出什么都不会发生。
   */
  const [exportDenied, setExportDenied] = useState<ExportDenied | null>(null);
  /**
   * ★v6 G2b / AC-64：`view` 与 `range` **各自独立**，互不改变对方。
   * 切换阅读模式与框选区间均替换当前历史项。
   */
  const [view, setViewState] = useState<ReadingMode>(initialView);
  const rangeParam = useSearchParams().get('range');
  const range = useMemo(() => parseReportRange(rangeParam), [rangeParam]);
  /**
   * ★PCD-3：图表口径上升到这里，因为它有两个消费者：K 线面板（渲染）与左栏的选中行（必须与图表同一条序列，否则后复权下左栏与头部相差 514%）。写回 URL 才能活过刷新。
   */
  const [chartView, setChartView] = useState<ChartView>(
    initialChartView ?? { timeframe: '1d', range: '1y', adjust: 'qfq' },
  );

  const selectedReportId = activeReportId ?? initialReportId ?? initialDetail?.report.id ?? null;

  // ★X6（§24.3.9 / §24.4.2）：入口按权限裁剪。服务端才是授权依据——这里只是不把“必然 401/403”的入口摆出来。
  const me = useMe();
  const openAuth = useAuthUi((state) => state.openAuth);
  const { signOut } = useAuthActions(() => router.refresh());
  const gate = useGenerationGate();
  const canSchedule = useCan('schedule.manage');
  const canCost = useCan('cost.read');
  const canAdmin = useCan('admin.overview.read');
  const canDeepAsk = useCan('ask.deep');

  /**
   * ★A1′-a（原方案的 A4 并入 A1）：首屏那份 `capabilities` 可能只是"未确认"——SSR 拉
   * `/capabilities` 撞上 8 秒上限时，`page.tsx` 会如实返回 `agentMode:'unknown'`。而它在
   * 整个页面生命周期里只有这一份 props，过去只能靠用户手动刷新自救（D3）。
   *
   * 这里只在**确实没测到**时自己再取一次（健康路径一个额外请求都不发），同一个 tick 也接
   * 中性横幅上的"重新检测"——恢复路径是确定的，不靠用户猜。
   * `retry: false`：这是一次补测，失败就继续显示中性态，绝不制造新的假值。
   * `refetchOnWindowFocus: false`：只补一次就够——把"回到标签页就再探一遍"打开只会让一条
   * 诊断请求变成常驻流量，而它的结论本来就要靠"重新检测"或下一次整页加载才更新。
   */
  const [reprobeTick, setReprobeTick] = useState(0);
  const capabilitiesQuery = useQuery<Capabilities>({
    queryKey: ['capabilities', reprobeTick],
    queryFn: () => api.capabilities(),
    enabled: capabilities.agentMode === 'unknown' || reprobeTick > 0,
    initialData: capabilities,
    staleTime: 0,
    retry: false,
    refetchOnWindowFocus: false,
  });
  const caps = capabilitiesQuery.data ?? capabilities;
  /**
   * ★左栏 R1：报告库能力是否可用。**必须在 `generatedRailQuery` 之前求值** —— 那个 query 的
   * `enabled` 直接读它；放到下面（命令面板那一处）会命中 `const` 的暂时性死区，组件首次渲染
   * 就抛 `ReferenceError`。所以这里是它唯一的定义点，下游两处共用。
   */
  const libraryEnabled = caps.features.reportLibrary === true;

  const detailQuery = useQuery<ReportDetail | null>({
    queryKey: ['report', selectedReportId],
    queryFn: () => (selectedReportId ? api.report(selectedReportId) : Promise.resolve(null)),
    enabled: Boolean(selectedReportId),
    // ★v14（U2 / AC-141 的连带修正，见 spec「实施过程发现的方案缺陷」D-8）：
    // `initialData` 的**值是数据、不是函数**，而 `queryKey` 里含 `selectedReportId`
    // ⇒ 每一个新 key 首次挂载都会拿到同一份 RSC 首屏 detail。配合 `staleTime: Infinity`，
    // 从深链切到别的版本时新 key 既"有数据"又"永不陈旧"，界面就停在旧版，而 URL 已经
    // 指向新版 —— 这正是 U-0c 说的"切版本之后看到的还是同一份"。
    // 所以只在那份 detail 真的属于当前 id 时才把它当首屏数据。
    initialData:
      initialDetail && initialDetail.report.id === selectedReportId ? initialDetail : undefined,
    // Keep the displayed version and its assistant together until the next
    // version arrives; never borrow a different instrument's document.
    placeholderData: (previous) => previous?.report.instrumentId === instrument.id
      ? previous : undefined,
    staleTime: Infinity,
  });

  const reportsQuery = useQuery({
    queryKey: ['reports', instrument.id],
    queryFn: () => api.reports(instrument.id),
    initialData: { items: initialReports, total: initialReports.length },
    staleTime: 15_000,
  });

  const watchlistQuery = useQuery({
    queryKey: ['watchlist'],
    queryFn: () => api.watchlist(),
    initialData: { items: initialWatchlist },
    staleTime: 30_000,
  });

  // A5: the badge must follow the network, not a one-shot server render.
  useEffect(() => {
    const sync = () => {
      setOnline(!isOffline());
      setOfflineBadge(offlineBadgeText());
    };
    sync();
    return subscribeOnlineStatus(sync);
  }, []);

  // A5 / ★V4-P1-9: the badge must prove the age of the version that is actually
  // open. The tag is written here — not in the RSC tree — because switching versions
  // happens without a page load, so a server-rendered tag would keep advertising the
  // previously loaded version. `REPORT_GENERATED_AT_META` is the only source for the
  // attribute name.
  const generatedAt = detailQuery.data?.report.generatedAt ?? null;
  useEffect(() => {
    const existing = document.querySelector<HTMLMetaElement>(
      `meta[name="${REPORT_GENERATED_AT_META}"]`,
    );
    if (!generatedAt) {
      existing?.remove();
    } else {
      const element = existing ?? document.createElement('meta');
      element.setAttribute('name', REPORT_GENERATED_AT_META);
      element.setAttribute('content', generatedAt);
      if (!existing) document.head.appendChild(element);
    }
    // The badge text is derived from that tag, so refresh it in the same tick.
    setOfflineBadge(offlineBadgeText());
  }, [generatedAt, selectedReportId]);

  const items = useMemo(() => watchlistQuery.data?.items ?? [], [watchlistQuery.data]);
  const railInstrumentIds = useMemo(() => new Set(items.map((item) => item.instrument.id)), [items]);
  const reportsForRail = useMemo(() => reportsQuery.data?.items ?? reports, [reportsQuery.data, reports]);

  useEffect(() => {
    if (reportsQuery.data?.items) setReports(reportsQuery.data.items);
  }, [reportsQuery.data]);

  /**
   * ★左栏 R1（`symbol-rail-report-history-not-persisted`）：**"已生成"这一组成员来源**。
   *
   * 为什么不能只用 RSC prop（这是原方案会在实现阶段撞上的硬问题）：生成发生在**同路由内**
   * ——用户在左栏对另一个标的点 ✨，`selectInstrument` 之前没有任何 `router.push`，RSC 树不会
   * 重新渲染，于是"刚生成完的标的"要等整页刷新才出现。那只是把 R1 从"跨会话丢失"缩小成
   * "跨刷新丢失"，同一个 bug 换个时间尺度。
   *
   * 而 `useGenerationStream.ts:412-415` 在 `run.done` 时已经
   * `invalidateQueries({ queryKey: ['reports','library'] })`，TanStack 的失效是**前缀匹配**：
   * 只要这个 query 的 key 用 `['reports','library', ...]` 前缀，**生成端一行都不用改**，
   * 左栏就会自己刷新。这正是"最小改动"与"正确"重合的那一点。
   *
   * `enabled: libraryEnabled`：`caps.features.reportLibrary !== true` 时不发请求、不报错，
   * `data` 恒为 `undefined` ⇒ 退化成 `initialGeneratedInstruments`（缺省 `[]` = 现状）。
   * `staleTime` 与命令面板那份对齐（30s），避免两处缓存对同一接口各说一套时效。
   */
  const generatedInstruments = useGeneratedRail(initialGeneratedInstruments, libraryEnabled);

  // A4 / §18.4.5：定时刷新是**后台**行为，读者在标列表上就应该看见哪些标的会自动刷新。
  // 自己的 query 而不是复用对话框里的那份：对话框只在打开时挂载（AC-35）。
  const schedulesQuery = useQuery<ScheduleListResponse>({
    queryKey: ['schedules'],
    queryFn: () => api.schedules(),
    // `/schedules` 只给 `schedule.manage`（管理员）：游客 / 普通用户发这个请求只会换来 401/403。
    enabled: caps.features.schedule !== false && canSchedule,
    staleTime: 60_000,
  });

  const scheduledInstrumentIds = useMemo(() => {
    const ids = new Set<string>();
    for (const schedule of schedulesQuery.data?.items ?? []) {
      if (schedule.enabled) ids.add(schedule.instrumentId);
    }
    return ids;
  }, [schedulesQuery.data]);

  /**
   * ★左栏 R1 / R2：`RailItem[]` 的**唯一产出点**。
   *
   * 顺序就是渲染顺序，三段各自有序，每行带一个 `origin`：
   *
   * 1. `starred` —— 在自选里（方案 B′ 裁定"标星 = 自选"），按 `addedAt` **倒序**：
   *    刚点 ★ 的那一行因此排到组内**第一**。旧行为是 `sort_order asc` 且
   *    `reorder` 端点在 前端零调用者 ⇒ 新标星项必然沉底（analysis §三 C′）。
   * 2. `generated` —— 有报告的标的（`GET /reports?scope=latest`，已按 `generatedAt`
   *    倒序），去掉已在自选里的；这正是 R1 缺的那一组成员来源。
   * 3. `current` —— 当前打开的标的，**排在最后**。放在第一位会让"标星始终最上方"
   *    直接失效，而用户已经通过 URL、页面标题和右侧报告面板知道自己在看哪个标的。
   *
   * 去重按 `instrument.id` 且**先到先得**：同一标的只会落在它最先命中的那一段，
   * 所以 `origin` 与数组位置永远一致，`SymbolRail` 的分组不会出现空组。
   */
  const baseRailItems = useMemo<RailItem[]>(() => {
    const ordered = orderRailEntries({
      starred: items.map((entry) => ({
        instrument: entry.instrument,
        addedAt: entry.addedAt,
      })),
      generated: generatedInstruments,
      current: instrument,
    });
    return ordered.map((entry) => ({
      ...entry,
      hasReport: reportsForRail.some((report) => report.instrumentId === entry.instrument.id),
      scheduled: scheduledInstrumentIds.has(entry.instrument.id),
    }));
  }, [instrument, items, generatedInstruments, reportsForRail, scheduledInstrumentIds]);

  // §6.3 wants 现价 + 涨跌 on every rail row; the quotes are fetched here rather
  // than plumbed through the page, so the rail stays self-sufficient.
  const railItems = useRailQuotes(baseRailItems, { selectedId: instrument.id, chart: chartView });

  /**
   * 将阅读模式、版本与图表参数写回当前 URL。
   *
   * 规则只有一条：**只改自己那一个参数，其余原样保留**。所以切模式不会丢掉
   * `range`，清 brush 也不会把 `view` 打回 `tabs`（AC-64 的两条独立性）。
   */
  const syncUrl = useCallback(
    (next: {
      view?: ReadingMode;
      chart?: ChartView;
      /** ★v14：`null` = 删掉该参数（选中的是最新版时）。 */
      report?: string | null;
    }) => {
      const params = new URLSearchParams(window.location.search);
      if (next.view !== undefined) {
        if (next.view === 'tabs') params.delete('view');
        else params.set('view', next.view);
      }
      if (next.report !== undefined) {
        // ★v14（U2 / §23.3.3）：`report` 与其他参数同一套纪律——只改自己那一个键，
        // 且等于默认（= 最新版）时删掉。于是 F5 / 分享链接看到的还是同一版（U-0c）。
        setOrDelete(params, 'report', next.report);
      }
      if (next.chart !== undefined) {
        // ★PCD-3：三个参数各自独立，且等于默认值时删掉——URL 只记录“与默认不同”的那一部分。
        setOrDelete(params, 'tf', next.chart.timeframe === '1d' ? null : next.chart.timeframe);
        setOrDelete(params, 'win', next.chart.range === '1y' ? null : next.chart.range);
        setOrDelete(params, 'adj', next.chart.adjust === 'qfq' ? null : next.chart.adjust);
      }
      const query = params.toString();
      router.replace(query ? `?${query}` : '?', { scroll: false });
    },
    [router],
  );

  const changeView = useCallback(
    (next: ReadingMode) => {
      setViewState(next);
      syncUrl({ view: next });
    },
    [syncUrl],
  );

  const changeRange = useCallback(
    (next: { from: string; to: string } | null) => {
      // 区间由报告联动条和图表直接消费；无需等待整页的服务端导航。
      const url = new URL(window.location.href);
      setOrDelete(url.searchParams, 'range', next && `${next.from}..${next.to}`);
      window.history.replaceState(null, '', url);
    },
    [],
  );

  const changeChartView = useCallback(
    (next: ChartView) => {
      setChartView(next);
      syncUrl({ chart: next });
    },
    [syncUrl],
  );

  /**
   * ★缺陷 2：`id → symbol` 的就地换形表。
   *
   * `SymbolRail.onSelect` / `CommandPalette` 回的是内部主键（`CN:600519.SH`），而规范 URL
   * 用 symbol。改 `SymbolRail` 的属性契约会牵动 5 个测试文件；`baseRailItems` 里本来就带着
   * 每个标的的 `symbol`，建一张表查一次即可 —— 风险面从 6 个文件降到 1 个。
   */
  const symbolById = useMemo(() => {
    const table = new Map<string, string>();
    for (const item of baseRailItems) table.set(item.instrument.id, item.instrument.symbol);
    return table;
  }, [baseRailItems]);

  const selectInstrument = useCallback(
    (instrumentId: string) => {
      if (instrumentId === instrument.id) return;
      const symbol = symbolById.get(instrumentId);
      router.push(instrumentHref(symbol ? { id: instrumentId, symbol } : { id: instrumentId }));
    },
    [instrument.id, router, symbolById],
  );

  /**
   * ★v14（U2 / ★P1-7）：**最新版 id 的权威来源**。
   *
   * 深链时 `initialDetail` 已经被 `?report=` 那一份**替换**（`app/[symbol]/page.tsx`），
   * 所以 `initialDetail.report.id` 不是最新版；`initialReports` 又默认 `includeArchived=false`。
   * 取值顺序写死，且与 `report_service.latest_of()` 同序，不允许在组件里另发明一套：
   * ① `initialReports` 里 `isLatest === true` 的那一行 →
   * ② 否则 `version` 最大且 `provisional === false` 的那一行 →
   * ③ 否则 `version` 最大的那一行 → ④ 都没有则 `null`（不出横幅）。
   */
  const latestReport = useMemo<ReportSummary | null>(() => {
    const rows = reportsQuery.data?.items ?? reports;
    if (rows.length === 0) return null;
    const flagged = rows.find((row) => row.isLatest);
    if (flagged) return flagged;
    const solid = rows.filter((row) => !row.provisional);
    const pool = solid.length > 0 ? solid : rows;
    const head = pool[0];
    if (!head) return null;
    return pool.reduce((best, row) => (row.version > best.version ? row : best), head);
  }, [reports, reportsQuery.data]);
  const latestReportId = latestReport?.id ?? null;

  /**
   * ★v14（U1 / 评审 R-2）：命令面板里的「最近 5 份报告」。
   *
   * **只在面板打开时取**（`enabled`）：面板是低频入口，让它常驻查询等于给每次进工作台
   * 都加一次 `/reports`，而工作台首屏的请求数是有预算的（★E-126 的另一面）。
   * `reportLibrary.available()` 为假时也不取——那说明后端没有这个能力，取也是 404/500。
   */
  const commandPaletteOpen = useUiStore((state) => state.commandPaletteOpen);
  const recentReportsQuery = useQuery({
    queryKey: ['reports', 'library', 'palette', 5],
    queryFn: () => api.reportLibrary({ scope: 'latest', limit: 5, withCounts: false }),
    enabled: libraryEnabled && commandPaletteOpen,
    staleTime: 30_000,
    select: (data) =>
      data.items.map((item) => ({
        id: item.report.id,
        symbol: item.instrument.symbol,
        name: item.instrument.name,
        headline: item.report.headline || item.report.title,
        version: item.report.version,
      })),
  });

  const selectVersion = useCallback(
    (reportId: string) => {
      const focused = document.activeElement;
      versionFocus.current = focused instanceof HTMLButtonElement
        && focused.hasAttribute('data-version-trigger') ? focused : null;
      setActiveReport(reportId);
      // ★v14（U2）：URL 是"当前哪一版"的**唯一**真源（它能被刷新、收藏、分享）。
      // 选中的是最新版时把参数删掉 —— "URL 只记录与默认不同"这条既有纪律。
      syncUrl({ report: latestReportId && reportId === latestReportId ? null : reportId });
      void queryClient.invalidateQueries({ queryKey: ['report', reportId] });
    },
    [latestReportId, queryClient, setActiveReport, syncUrl],
  );

  const toggleWatchlist = useCallback(
    async (instrumentId: string, inWatchlist: boolean) => {
      try {
        if (inWatchlist) {
          await api.removeWatchlist(instrumentId);
          queryClient.setQueryData<{ items: WatchlistEntry[] }>(['watchlist'], (previous) => ({
            items: (previous?.items ?? []).filter((entry) => entry.instrument.id !== instrumentId),
          }));
        } else {
          const response = await api.addWatchlist(instrumentId);
          queryClient.setQueryData(['watchlist'], response);
        }
      } catch {
        notify.error('自选列表更新失败');
      }
    },
    [queryClient],
  );

  const handleExport = useCallback(
    (format: 'html' | 'md', reportId?: string) => {
      // An explicit id (a row in the version switcher) must win over "whatever is
      // open" — otherwise the button downloads a different version than it names.
      const target = reportId
        ? (reportsForRail.find((report) => report.id === reportId) ??
          (detailQuery.data?.report.id === reportId ? detailQuery.data.report : undefined))
        : (detailQuery.data?.report ?? reportsForRail.find((report) => report.id === selectedReportId));
      if (!target) {
        notify.warn('还没有可导出的报告');
        return;
      }
      void (async () => {
        // ★P2-6：**不接受让 403 静默**。先取一次 blob 再看状态码，
        // 这样"套餐不含导出"能变成一条可见的升级引导，而不是一次无声的点击。
        const outcome = await downloadExport(
          api.exportUrl(target.id, format),
          exportFilenameHint(target.title, target.version, format),
        );
        if (outcome.denied) {
          setExportDenied(outcome.denied);
          return;
        }
        if (outcome.error) {
          notify.error(outcome.error);
          return;
        }
        notify.success(format === 'html' ? '正在下载 HTML' : '正在下载 Markdown');
      })();
    },
    [detailQuery.data, reportsForRail, selectedReportId],
  );

  const togglePin = useCallback(
    async (reportId: string, pinned: boolean) => {
      try {
        await api.patchReport(reportId, { pinned });
        await queryClient.invalidateQueries({ queryKey: ['reports', instrument.id] });
      } catch {
        notify.error('置顶失败');
      }
    },
    [instrument.id, queryClient],
  );

  const toggleArchive = useCallback(
    async (reportId: string, archived: boolean) => {
      try {
        await api.patchReport(reportId, { archived });
        await queryClient.invalidateQueries({ queryKey: ['reports', instrument.id] });
        notify.success(archived ? '已归档' : '已取消归档');
      } catch (error) {
        if (error instanceof ApiError && error.code === 'forbidden' && error.detail.reason === 'only_version') {
          notify.info(copy.errors.archiveOnlyVersion);
          return;
        }
        notify.error('归档失败');
      }
    },
    [instrument.id, queryClient],
  );

  const deleteVersion = useCallback(
    async (reportId: string) => {
      try {
        await api.deleteReport(reportId);
        await queryClient.invalidateQueries({ queryKey: ['reports', instrument.id] });
        notify.success('已删除该版本');
      } catch {
        notify.error('删除失败');
      }
    },
    [instrument.id, queryClient],
  );

  /**
   * A3: which version to compare against.
   *
   * "Previous" means the next-older version that still exists — a pinned v3 next to
   * a v1 is a legitimate pair, so this must not assume `version - 1`.
   */
  const previousReport = useMemo(() => {
    const ordered = [...reportsForRail].sort((left, right) => right.version - left.version);
    const index = ordered.findIndex((report) => report.id === selectedReportId);
    return index >= 0 ? (ordered[index + 1] ?? null) : (ordered[1] ?? null);
  }, [reportsForRail, selectedReportId]);

  const currentReport = useMemo(
    () => reportsForRail.find((report) => report.id === selectedReportId) ?? null,
    [reportsForRail, selectedReportId],
  );

  const compareRequest = useQuery<DiffResult | null>({
    // The pair is the cache key: switching versions must not show the old diff.
    queryKey: ['diff', previousReport?.id, currentReport?.id],
    queryFn: async () => {
      if (!previousReport || !currentReport) return null;
      return api.diff(previousReport.id, currentReport.id);
    },
    // NOT gated on `compareOpen`: the badge count is what *offers* the compare
    // view, so requiring the panel to be open before fetching made the whole
    // feature unreachable (open -> fetch -> count -> badge -> open ...).
    enabled: Boolean(previousReport && currentReport),
    staleTime: Infinity,
    retry: 0,
  });

  const diffCount = useMemo(() => {
    const diff = compareRequest.data;
    if (!diff) return undefined;
    return (
      diff.metricsDelta.length +
      diff.blocksChanged.length +
      diff.sectionsAdded.length +
      diff.sectionsRemoved.length +
      (diff.ratingChanged ? 1 : 0)
    );
  }, [compareRequest.data]);

  useEffect(() => {
    if (!compareRequest.isError) return;
    const error = compareRequest.error;
    setCompareError(
      error instanceof ApiError ? `${error.message}（${error.code}）` : '版本比较加载失败',
    );
  }, [compareRequest.error, compareRequest.isError]);

  const openCompare = useCallback(() => {
    if (!previousReport || !currentReport) {
      notify.info('这是第一个版本，没有可比对象');
      return;
    }
    setCompareError(null);
    setCompareOpen(true);
  }, [currentReport, previousReport]);

  const cycleTheme = useUiStore((state) => state.toggleTheme);

  // The generation stream lives here, not in `AppShell`: the hotkeys, the rail
  // and the report header all trigger the same run, so there is one owner.
  const generation = useGenerationStream({
    onDone: (reportId) => selectVersion(reportId),
    // ★v14（U3 / §23.3.4a）：内容与最新版完全一致 ⇒ 没有新增版本。仍然打开那一版
    // （"什么都不发生"是最坏的一种反馈），并说清为什么。
    onDeduped: (reportId, version) => {
      selectVersion(reportId);
      notify.info(
        version !== null
          ? copy.history.deduped.replace('{version}', String(version))
          : copy.history.deduped.replace('{version}', '—'),
      );
    },
    onError: (code, message) => notify.error(`${message}（${code}）`),
    // ★v9（K6 / §21.3.7）：接管不再是静默的 —— 用 `copy.errors.runConflict`
    // （这条文案写了两年，一直没有被任何代码用过）。
    onTakeover: () => notify.info(copy.errors.runConflict),
    // ★v6 G3 / R-25：402 走弹窗而不是红条 —— 主按钮就是「仍然生成」。
    onBudgetBlocked: (detail) => {
      const asNumber = (value: unknown): number => (typeof value === 'number' ? value : 0);
      setBudgetGate({
        spentUsd: asNumber(detail.spentUsd),
        budgetUsd: asNumber(detail.budgetUsd),
        estimateUsd: typeof detail.estimateUsd === 'number' ? detail.estimateUsd : null,
        // ★v7：服务端已经算好了"其中多少是估算"，前端只转述（不自己拼这句话）。
        note: typeof detail.note === 'string' ? detail.note : null,
      });
    },
  });

  const requestGeneration = useCallback(
    (options: { force?: boolean; override?: boolean; baseReportId?: string | null } = {}) => {
      if (generation.isActive) {
        notify.info('已有一次生成在进行中');
        return;
      }
      // ★X6：热键 / 历史横幅的“基于此版本更新”也走同一道前置闸（游客 → 登录框；额度 0 → 额度对话框）。
      gate(() => void generation.start(instrument.id, options), instrument.symbol);
    },
    [gate, generation, instrument.id, instrument.symbol],
  );

  const account = useMemo(() => {
    if (me.authMode === 'open') return undefined;
    if (isGuest(me)) return { onSignIn: () => openAuth('login', { type: 'generic' }) };
    return {
      onOpenAccount: () => router.push('/account'),
      onOpenAdmin: canAdmin ? () => router.push('/admin') : undefined,
      onSignOut: () => void signOut().then(() => notify.info(copy.auth.signedOut)),
    };
  }, [canAdmin, me, openAuth, router, signOut]);

  /** `Esc`: close the topmost layer, never more than one per press. */
  const closeTopLayer = useCallback(() => {
    if (compareOpen) {
      setCompareOpen(false);
      return;
    }
    const state = useUiStore.getState();
    if (state.sourceDrawer.open) {
      state.closeSourceDrawer();
      return;
    }
    if (state.commandPaletteOpen) {
      state.toggleCommandPalette(false);
      return;
    }
    if (state.assistantOpen) {
      state.setAssistantOpen(false);
      return;
    }
    if (state.klineDrawerOpen) {
      state.setKlineDrawer(false);
      return;
    }
    if (!generation.isActive) generation.reset();
  }, [compareOpen, generation]);

  useEffect(() => {
    return () => useUiStore.getState().setAssistantOpen(false);
  }, []);

  useHotkeys({
    onCommandPalette: () => toggleCommandPalette(true),
    onCycleTheme: cycleTheme,
    onToggleChart: () => toggleChartDrawer(true),
    onNextSymbol: () => {
      const index = railItems.findIndex((item) => item.instrument.id === instrument.id);
      const next = railItems[Math.min(index + 1, railItems.length - 1)];
      if (next) selectInstrument(next.instrument.id);
    },
    onPrevSymbol: () => {
      const index = railItems.findIndex((item) => item.instrument.id === instrument.id);
      const previous = railItems[Math.max(index - 1, 0)];
      if (previous) selectInstrument(previous.instrument.id);
    },
    // The remaining advertised shortcuts must actually do something (§11.1 /
    // AC-16): generating, opening the sources drawer and closing a layer.
    onGenerate: () => requestGeneration(),
    onRegenerate: () => requestGeneration({ force: true }),
    onOpenSources: () => openSourceDrawer(),
    onCloseOverlay: closeTopLayer,
    onToggleHelp: () => toggleCommandPalette(true),
  });

  useEffect(() => {
    setInstrument(initialInstrument);
    setReports(initialReports);
    setActiveReport(initialDetail?.report.id ?? null);
  }, [initialDetail?.report.id, initialInstrument, initialReports, setActiveReport]);

  // 路由提交查询参数时可能把焦点移到跳过链接。只归还这次版本选择的焦点。
  useEffect(() => {
    if (versionFocus.current?.isConnected && document.activeElement === skipLink.current) {
      versionFocus.current.focus({ preventScroll: true });
    }
    versionFocus.current = null;
  }, [initialReportId]);

  return (
    <>
      <a
        ref={skipLink}
        href="#report-body"
        className="sr-only focus:not-sr-only focus:absolute focus:left-3 focus:top-3 focus:z-50 focus:rounded focus:bg-[var(--accent)] focus:px-2 focus:py-1 focus:text-[var(--accent-text)]"
      >
        跳到报告正文
      </a>
      <AppShell
        instruments={railItems}
        watchlist={items}
        activeInstrument={instrument}
        reports={reportsForRail}
        reportDetail={detailQuery.data ?? null}
        agentMode={caps.agentMode}
        degradedReason={caps.aragon.degradedReason ?? null}
        aragon={caps.aragon}
        onReprobeCapabilities={() => setReprobeTick((tick) => tick + 1)}
        reprobingCapabilities={capabilitiesQuery.isFetching}
        onSelectInstrument={selectInstrument}
        onSelectVersion={selectVersion}
        onTogglePin={togglePin}
        onToggleArchive={toggleArchive}
        onDelete={deleteVersion}
        onExport={handleExport}
        generation={generation}
        onToggleWatchlist={(instrumentId, inWatchlist) =>
          void toggleWatchlist(instrumentId, railInstrumentIds.has(instrumentId) || inWatchlist)
        }
        features={{
          // 深度追问要登录并走额度（`ask.deep`）；游客只剩零成本的引用式检索。
          askDeep: caps.features.askDeep === true && canDeepAsk,
          // 不可用的**真实原因**：引擎没就绪 → 'engine'；只是账号没有 `ask.deep` → 'account'。
          // 两者不能共用「生成引擎未就绪」，否则与顶栏「引擎已就绪」同页互斥。
          askDeepBlockedReason: caps.features.askDeep !== true ? 'engine'
            : canDeepAsk ? undefined : 'account',
          askConversation: caps.features.askConversation === true,
          schedule: caps.features.schedule !== false && canSchedule,
          search: caps.features.fullTextSearch !== false,
          // ★v14（U1 / §23.5.4）：`false` 时**不渲染**「报告库」入口（不留死链）。
          reportLibrary: caps.features.reportLibrary === true,
          rangeQuery: caps.features.rangeQuery === true,
        }}
        history={{
          // ★P1-7：最新版 id 只有一个权威来源（上面那段 `latestReport`），组件不猜。
          latestReportId,
          latestVersion: latestReport?.version ?? null,
          latestGeneratedAt: latestReport?.generatedAt ?? null,
          onBackToLatest: () => {
            if (latestReportId) selectVersion(latestReportId);
          },
          onBaseThisVersion: (reportId: string) => requestGeneration({ baseReportId: reportId }),
        }}
        askDailyLimit={
          typeof caps.limits.askDailyLimit === 'number' ? caps.limits.askDailyLimit : 30
        }
        askMaxQuestionChars={typeof caps.limits.askMaxQuestionChars === 'number'
          ? caps.limits.askMaxQuestionChars : 500}
        compare={{
          diff: compareRequest.data ?? null,
          loading: compareRequest.isLoading,
          error: compareError,
          aVersion: previousReport?.version,
          bVersion: currentReport?.version,
          open: compareOpen,
          onOpen: openCompare,
          onClose: () => setCompareOpen(false),
          diffCount,
        }}
        reading={{
          view,
          onViewChange: changeView,
          range,
          onClearRange: () => changeRange(null),
          onBrushRange: changeRange,
        }}
        groundingEnabled={caps.features.grounding === true}
        chart={chartView}
        onChartViewChange={changeChartView}
        onOpenCost={() => setCostOpen(true)}
        costEnabled={caps.features.costLedger === true && canCost}
        account={account}
        // ★v14（U1 / 评审 R-2）：命令面板的「报告库」入口与「最近 5 份报告」。
        onOpenLibrary={() => router.push('/reports')}
        recentReports={recentReportsQuery.data}
        onOpenReport={(symbol, reportId) => {
          // ★U-0b：打开的是**那一版**（`libraryHref` 100% 带 `?report=`），不是这个标的的最新版。
          setActiveReport(reportId);
          router.push(libraryHref(symbol, reportId));
        }}
        focusSection={focusTarget.section}
        focusBlockId={focusTarget.block}
        onReportJump={(blockId, sectionId) => {
          // A3: jumping from `CompareView` reuses the one focus path the report
          // already owns, so "click a changed block" cannot silently do nothing.
          setFocusTarget({ section: sectionId, block: blockId });
        }}
        onOpenSearchResult={(target) => {
          // A2 deep link: switch symbol, open the version, then land on the block.
          setFocusTarget({ section: target.sectionId, block: target.blockId });
          setActiveReport(target.reportId);
          router.push(
            `/${encodeURIComponent(target.symbol)}?report=${encodeURIComponent(
              target.reportId,
            )}&section=${encodeURIComponent(target.sectionId)}&block=${encodeURIComponent(target.blockId)}`,
          );
        }}
      />

      {costOpen ? <CostPanel open={costOpen} onOpenChange={setCostOpen} /> : null}
      {budgetGate ? (
        <BudgetGateDialog
          open
          spentUsd={budgetGate.spentUsd}
          budgetUsd={budgetGate.budgetUsd}
          estimateUsd={budgetGate.estimateUsd}
          note={budgetGate.note}
          onCancel={() => setBudgetGate(null)}
          onOverride={() => {
            setBudgetGate(null);
            notify.info(copy.cost.overridden);
            requestGeneration({ override: true });
          }}
        />
      ) : null}

      {/* ★P2-6：导出被套餐闸门拦下时的升级引导。**必须渲染**，否则 403 会静默。*/}
      <FeatureUpsellDialog
        open={exportDenied !== null}
        onOpenChange={(open) => {
          if (!open) setExportDenied(null);
        }}
        feature={exportDenied?.feature ?? 'export'}
        planId={exportDenied?.planId ?? 'free'}
        requiredPlanId={exportDenied?.requiredPlanId ?? null}
        guest={isGuest(me)}
      />

      {offlineBadge ? (
        <div
          role="status"
          className="pointer-events-none fixed bottom-3 left-1/2 z-40 -translate-x-1/2 rounded-[var(--radius-md)] border border-[var(--warn)]/40 bg-[var(--warn-weak)] px-3 py-1.5 text-[11.5px] text-[var(--warn)] shadow-[var(--shadow-card)]"
        >
          {offlineBadge}
        </div>
      ) : null}
      {!online ? (
        <p className="sr-only" aria-live="polite">
          当前离线，已读报告仍可查看，生成与检索需要联网。
        </p>
      ) : null}
      <p className="sr-only" aria-live="polite">
        快捷键提示：{modifierLabel()}K 打开命令面板
      </p>
    </>
  );
}
