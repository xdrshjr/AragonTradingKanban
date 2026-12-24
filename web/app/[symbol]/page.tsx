import type { Metadata } from 'next';
import { notFound } from 'next/navigation';
import { Suspense } from 'react';

import { ReportMeta } from '@/components/shell/ReportMeta';

import { WorkspaceClient } from '@/components/shell/WorkspaceClient';
import { ApiError } from '@/lib/api';
import { copy } from '@/lib/copy';
import { resolveInstrument } from '@/lib/instrumentResolution';
import { toGeneratedRailInstruments } from '@/lib/library';
import { serverApi } from '@/lib/serverApi';
import { WorkspaceSkeleton } from './WorkspaceSkeleton';
import type {
  Capabilities,
  ChartView,
  Instrument,
  LibraryResponse,
  ReportDetail,
  ReportListResponse,
  WatchlistEntry,
} from '@/lib/types';

export const dynamic = 'force-dynamic';

/**
 * 工作台页（`/{symbol}`）分享卡片的站点级字段。工作台是最常被转发的落地页。
 *
 * 为什么这里要重复一份根 layout 已有的站点字段：Next 的 `mergeMetadata` 对 `openGraph`
 * 是**整段替换**（不是逐字段合并）——子段一旦给出 openGraph，根布局的 siteName / locale /
 * 分享图就全部不再继承。缺了它们，`/AAPL.US` 的分享卡片只剩一行标题。
 *
 * 品牌名仍只有 `lib/copy.ts` 一处真源；这些常量刻意放在 `generateMetadata` 函数体
 * **之外**：`metadata-title-template.test.ts` 的静态守卫禁止 metadata 区域出现
 * `copy.brand` 引用与品牌字面量，品牌名在首屏标题里只由根布局的 `title.template` 追加。
 */
const SHARE_SITE_NAME = `${copy.brand} ${copy.brandSuffix}`;
const SHARE_LOCALE = 'zh_CN';
const SHARE_IMAGE = {
  url: '/brand/aragon-icon-192.png',
  width: 192,
  height: 192,
  type: 'image/png',
  alt: `${SHARE_SITE_NAME} 投研报告分享图`,
};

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

/**
 * ★方案 B″：标的解析已在页面顶部完成（见 `lib/instrumentResolution.ts`），这里只消费解析结果。
 * 之所以不能再把「解析」留在这里：只要路由级 `loading.tsx` 在，骨架就会先把 200 写进状态行。
 */
async function loadWorkspace(instrument: Instrument) {
  // ★X6：服务端实例转发 `aragon_sid` 且一律 `no-store`——`Capabilities` 随主体而异（脱敏），
  // 绝不能进 Next Data Cache 被别的访客复用（RV-6）。
  const api = await serverApi();

  const [reportsResult, capabilitiesResult, watchlistResult, latestResult, libraryResult] = await Promise.all([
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
    /**
     * ★左栏 R1（`symbol-rail-report-history-not-persisted`）：左栏的成员来源必须包含
     * "这个标的有过报告"，而不只是"当前标的 + 自选"。`scope=latest` 每个标的回最新一版，
     * 首页「最近生成的研报」走的就是这一条（`app/page.tsx:35`），所以口径一致。
     *
     * **代价如实记在这里**：工作台首屏从此多 1 次 RSC fetch。`report_library.py:5-6`
     * 记着 ★E-126 的请求数预算（最多 14 次串行 fetch），本次是 +1，不破线；但它确实是
     * 首屏路径上新增的一次网络往返，所以与另外四个请求**并发**发出而不是串行追加。
     *
     * 失败保留 `null`、**不折算成空数组**：这是读路径，取不到不能拖垮整个工作台
     * （绝不能让"左栏少一组"变成 500），但"取失败"与"确实没有报告"必须是两个
     * 不同的信号 —— 折成 `[]` 就等于向客户端断言"一份报告都没有"，左栏会拿着一个
     * 静默错误的结论渲染，且 `useGeneratedRail` 也就没有理由再补取一次。
     */
    api
      .reportLibrary({ scope: 'latest', limit: 50, withCounts: false })
      .catch(() => null as LibraryResponse | null),
  ]);

  return {
    instrument,
    reports: reportsResult,
    capabilities: capabilitiesResult,
    watchlist: watchlistResult.items,
    detail: latestResult,
    generatedInstruments: libraryResult === null ? null : toGeneratedRailInstruments(libraryResult),
  };
}

export async function generateMetadata({ params }: { params: Promise<{ symbol: string }> }): Promise<Metadata> {
  const { symbol } = await params;
  const resolution = await resolveInstrument(symbol);
  // ★反例 3（§9.3）：`notFound()` 是**抛特殊错误**实现的，绝不能放进 `try/catch`——被吞掉后
  // 状态码仍是 200、标题仍走兜底，看起来改过了却完全没生效，而且不报任何错。所以这里没有 try。
  if (resolution.kind === 'missing') notFound();
  // ★反例 2：超时 / 5xx / 网络错误不是「标的不存在」。这里必须抛给 `app/error.tsx`，
  // 否则真实标的在 API 冷启动窗口（实测 6208–9918 ms > 8000 ms 上限）内会被硬 404。
  if (resolution.kind === 'failed') throw resolution.error;
  const name = resolution.instrument.name;
  const title = `${name} 投研报告`;
  const description =
    `${name} 投研报告：结构化结论、量化图表、证据溯源与版本对比，一次生成、反复查看。`;
  /**
   * ★分享卡片（OG / Twitter）：工作台是最常被转发的页面，而 Next 的 `mergeMetadata`
   * 对 `openGraph` / `twitter` 都是**整段替换**（不是逐字段合并）——子段一旦给了
   * `openGraph`，根 layout 的 siteName / locale / 分享图就全部不再继承；`twitter`
   * 同理，父级的 `twitter:title` 不会因为子页改了 `og:title` 而自动更新。只写
   * `openGraph` 的后果是：微信 / Telegram 拿到标的名，X 的卡片却还是站点通用标题。
   * 所以两段都要写齐，且都取自同一份 `title` / `description`。
   *
   * `title` 沿用既有形态、不拼品牌名：品牌只由根布局的 `title.template` 追加
   * （`metadata-title-template.test.ts` 静态守卫），这里的 openGraph.title 也不会再套模板。
   */
  return {
    title,
    openGraph: {
      type: 'website',
      siteName: SHARE_SITE_NAME,
      locale: SHARE_LOCALE,
      title,
      description,
      images: [SHARE_IMAGE],
    },
    twitter: {
      card: 'summary',
      title,
      description,
      images: [SHARE_IMAGE],
    },
  };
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
  // ★方案 B″：判定必须在**任何 Suspense 边界之前**完成。删掉路由级 `loading.tsx` 之后这里
  // 的 `notFound()` 才真的能写 404（实测反证见 analysis.md §实施过程发现的方案缺陷）。
  const resolution = await resolveInstrument(symbol);
  if (resolution.kind === 'missing') notFound();
  if (resolution.kind === 'failed') throw resolution.error;

  return (
    <>
      {/* A5: the only offline-time evidence. Without it no badge is shown. */}
      <ReportMeta />
      {/*
       * 骨架没有消失，只是从「路由级 loading.tsx」搬进页面内：判定已经通过（标的存在），
       * 所以这里流式刷出骨架不会影响状态码，而首屏依旧不抖动（见 WorkspaceSkeleton 注释）。
       */}
      <Suspense fallback={<WorkspaceSkeleton />}>
        <WorkspaceBody instrument={resolution.instrument} searchParams={searchParams} />
      </Suspense>
    </>
  );
}

/** 慢的这一半：四个并发上游调用 + 深链版本，全部落在 Suspense 边界内部。 */
async function WorkspaceBody({
  instrument,
  searchParams,
}: {
  instrument: Instrument;
  searchParams: Promise<WorkspaceSearchParams>;
}) {
  const workspace = await loadWorkspace(instrument);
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
    <WorkspaceClient
      initialInstrument={workspace.instrument}
      initialReports={workspace.reports.items}
      initialDetail={detail}
      initialWatchlist={workspace.watchlist}
      initialGeneratedInstruments={workspace.generatedInstruments}
      capabilities={workspace.capabilities}
      initialReportId={reportId}
      initialSection={section}
      initialBlockId={block}
      initialView={firstValue(query.view) === 'full' ? 'full' : 'tabs'}
      initialChartView={parseChartView(query)}
    />
  );
}
