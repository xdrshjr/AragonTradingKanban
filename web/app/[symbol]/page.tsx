import type { Metadata } from 'next';
import { notFound } from 'next/navigation';

import { ReportMeta } from '@/components/shell/ReportMeta';

import { WorkspaceClient } from '@/components/shell/WorkspaceClient';
import { ApiError } from '@/lib/api';
import { serverApi } from '@/lib/serverApi';
import type {
  Capabilities,
  ChartView,
  Instrument,
  ReportDetail,
  ReportListResponse,
  WatchlistEntry,
} from '@/lib/types';

export const dynamic = 'force-dynamic';

/**
 * ★A1′：`/capabilities` 没取到时的**唯一**兜底值。
 *
 * 它只说"未知"：`agentMode:'unknown'`、`degradedReason:null`。旧版是 `'mock'` +
 * `'aragon_unavailable'`——那是在"根本没测到"上写一个**具体而虚假的原因**，于是横幅
 * 逐字显示「未安装 aragon CLI」，用户于是去装一个一直在工作的 CLI。
 *
 * 三个必填布尔（`available` / `versionOk` / `hasApiKey`）与 `errors` 仍然必须在场，
 * 因为 `AragonCapability` 要求它们；它们在这个状态里**没有消费者**：横幅在
 * `agentMode === 'unknown'` 那一支就短路，`EndpointBadge` 只看 `verified` /
 * `degradedReason` / `keyPresent` / `loopOk`。所以填 `false` / `[]` 不会变成一条
 * "实测结论"，而不填连这个对象都构造不出来。
 *
 * `features` 保持空 = fail-closed（"入口出现却点不动"是明令修掉的缺陷），恢复入口交给
 * 客户端挂载后的那次重取，而不是靠用户猜"刷新一下试试"。
 */
const UNKNOWN_CAPABILITIES: Capabilities = {
  aragon: {
    available: false,
    versionOk: false,
    hasApiKey: false,
    ajv: false,
    canStructured: false,
    hasSubmitResult: false,
    extraAllowTools: [],
    errors: [],
    degradedReason: null,
  },
  agentMode: 'unknown',
  dataProviders: [],
  features: {},
  limits: {},
};

/** D6：兜底日志里要能分清"超时"还是"连接失败"。 */
function fallbackReason(error: unknown): string {
  if (error instanceof ApiError) return `${error.code} (HTTP ${error.status})`;
  return error instanceof Error ? error.message : String(error);
}

async function loadWorkspace(symbol: string) {
  const instrumentId = decodeURIComponent(symbol);
  // ★X6：服务端实例转发 `aragon_sid` 且一律 `no-store`——`Capabilities` 随主体而异（脱敏），
  // 绝不能进 Next Data Cache 被别的访客复用（RV-6）。
  const api = await serverApi();

  let instrument: Instrument | null = null;
  try {
    const response = await api.instrument(instrumentId);
    instrument = response.items[0] ?? null;
  } catch (error) {
    if (error instanceof ApiError && error.isNotFound) return null;
    // A cold API must not turn into a 500 page: fall back to the client refetch.
    instrument = null;
  }
  if (!instrument) return null;

  const [reportsResult, capabilitiesResult, watchlistResult, latestResult] = await Promise.all([
    api.reports(instrument.id).catch(() => ({ items: [], total: 0 }) as ReportListResponse),
    api.capabilities().catch((error: unknown) => {
      // ★A1′：**不编造**。过去这里返回 `agentMode:'mock'` +
      // `degradedReason:'aragon_unavailable'`，于是"探测超时"被渲染成
      // 「示例模式 · 未安装 aragon CLI」——一个具体而虚假的原因（冷路径实测
      // 9.0–9.9s，稳定超过 `api.ts:107` 的 8s 上限，所以这条路径并不罕见）。
      // 现在如实返回"未确认"，横幅走中性态，客户端挂载后自己重取一次（A1′-a）。
      // ★D6：这条兜底过去一个字节都不留，同类事故只能靠用户肉眼发现。
      console.warn('[a1] capabilities 探测未完成，首屏按"未确认"渲染：', fallbackReason(error));
      return UNKNOWN_CAPABILITIES;
    }),
    api.watchlist().catch(() => ({ items: [] }) as { items: WatchlistEntry[] }),
    api.latestReport(instrument.id).catch(() => null as ReportDetail | null),
  ]);

  return {
    instrument,
    reports: reportsResult,
    capabilities: capabilitiesResult,
    watchlist: watchlistResult.items,
    detail: latestResult,
  };
}

export async function generateMetadata({ params }: { params: Promise<{ symbol: string }> }): Promise<Metadata> {
  const { symbol } = await params;
  try {
    const api = await serverApi();
    const response = await api.instrument(decodeURIComponent(symbol));
    const instrument = response.items[0];
    if (instrument) return { title: `${instrument.name} 投研报告` };
  } catch {
    /* fall through to the generic title */
  }
  return { title: '投研报告' };
}

/**
 * Deep-link parameters (§18.4.5, AC-39/AC-45).
 *
 * `?report=` opens a specific version, `?section=` / `?block=` land the reader on a
 * search hit or an ask citation. They are read here (server side) so the first paint
 * already shows the right version — no client round trip, no flash of the latest.
 */
type WorkspaceSearchParams = {
  report?: string | string[];
  section?: string | string[];
  block?: string | string[];
  /** ★v6 G2b: `?view=full` — 全文视图；缺省 `tabs`（既有行为一行不改）。 */
  view?: string | string[];
  /** ★PCD-3: `?tf=1w` / `?win=3y` / `?adj=hfq` — 图表口径。 */
  tf?: string | string[];
  win?: string | string[];
  adj?: string | string[];
};

function firstValue(value: string | string[] | undefined): string | null {
  if (Array.isArray(value)) return value[0] ?? null;
  return value ?? null;
}

/**
 * ★PCD-3：图表口径也是链接的一部分（`?tf=1w&win=3y&adj=hfq`）。
 * 不合法值使用默认口径。
 */
function parseChartView(query: WorkspaceSearchParams): ChartView {
  const timeframe = firstValue(query.tf);
  const range = firstValue(query.win);
  const adjust = firstValue(query.adj);
  return {
    timeframe: timeframe === '1w' || timeframe === '1m' ? timeframe : '1d',
    range: range === '1m' || range === '3m' || range === '6m' || range === '3y' ? range : '1y',
    adjust: adjust === 'none' || adjust === 'hfq' ? adjust : 'qfq',
  };
}

export default async function WorkspacePage({
  params,
  searchParams,
}: {
  params: Promise<{ symbol: string }>;
  searchParams: Promise<WorkspaceSearchParams>;
}) {
  const { symbol } = await params;
  const workspace = await loadWorkspace(symbol);
  if (!workspace) notFound();

  const query = await searchParams;
  const api = await serverApi();
  const reportId = firstValue(query.report);
  const section = firstValue(query.section);
  const block = firstValue(query.block);

  // A deep link may point at an older version; fetch it rather than trusting "latest".
  let detail = workspace.detail;
  if (reportId && reportId !== detail?.report.id) {
    detail = await api.report(reportId).catch(() => detail);
  }

  return (
    <>
      {/* A5: the only offline-time evidence. Without it no badge is shown. */}
      <ReportMeta />
      <WorkspaceClient
        initialInstrument={workspace.instrument}
        initialReports={workspace.reports.items}
        initialDetail={detail}
        initialWatchlist={workspace.watchlist}
        capabilities={workspace.capabilities}
        initialReportId={reportId}
        initialSection={section}
        initialBlockId={block}
        initialView={firstValue(query.view) === 'full' ? 'full' : 'tabs'}
        initialChartView={parseChartView(query)}
      />
    </>
  );
}
