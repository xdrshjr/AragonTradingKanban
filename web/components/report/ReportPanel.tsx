'use client';

import { ArrowUpRight } from 'lucide-react';
import dynamic from 'next/dynamic';
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';

import { KEY_METRICS_BLOCK_ID, blockIdOf, parseBlockId, sectionIdOf } from '@/lib/blocks';
import { copy } from '@/lib/copy';
import { resolveDimensionTarget } from '@/lib/evidence';
import { asOfText } from '@/lib/format';
import { useUiStore } from '@/lib/store';
import type { QuantDigestDim, ReportDetail, ReportSummary, SourceRef } from '@/lib/types';

import { Badge } from '../ui/Badge';
import { EmptyReportState } from './EmptyReportState';
import { ReportHeader } from './ReportHeader';
import { ReportRenderer } from './ReportRenderer';
import { SectionRail } from './SectionRail';
import { SourceDrawer } from './SourceDrawer';
import { MetricGrid } from './blocks/MetricsBlock';
import { ReportAssistant } from '../ask/ReportAssistant';

/** ★A5：顶层容器 id —— 与后端 `numeric_claims.extract_claims()` 里的 block_id 逐字一致。 */
const HEADLINE_BLOCK_ID = 'headline';
const SUMMARY_BLOCK_ID = 'summary';
const RISK_LIST_BLOCK_ID = 'riskList';

/**
 * ★v6 G2b / AC-52: the full-text container is a **separate async chunk** too. It
 * carries the outline and the progress line, none of which a Tab reader needs —
 * so `/[symbol]` first load stays inside the 240 kB budget.
 */
const ReadingView = dynamic(() => import('./ReadingView').then((module) => module.ReadingView), {
  ssr: false,
  loading: () => null,
});

/**
 * ★v6 G2a: the range link bar only exists when the URL carries `?range=`.
 * Lazy for the same reason as everything else here: an unused entry is weight.
 */
const RangeHint = dynamic(() => import('./RangeHint').then((module) => module.RangeHint), {
  ssr: false,
  loading: () => null,
});

/**
 * 研报深度化：研判一览条只在报告带 `quality.quant.digest` 时才需要，
 * 所以它是一个 async chunk —— 老报告（五章）不下载这几 KB（AC-RD-39）。
 */
const ReportDigest = dynamic(() => import('./ReportDigest').then((module) => module.ReportDigest), {
  ssr: false,
  loading: () => null,
});

/**
 * WP reading：阅读工具条（查找 + 排版偏好 + 位置记忆）、选中追问入口、批注坞桩。
 *
 * 三个都是 `next/dynamic` 懒加载 —— `/[symbol]` 首屏 JS 只剩几 kB 余量
 * （`scripts/check-bundle.mjs` 250 kB 门禁），而它们只有正在读长文的人才用得到。
 * 外层 `loading: () => null`：不给首屏加占位骨架，避免「先出现再消失」。
 */
const ReadingControls = dynamic(
  () => import('./ReadingControls').then((module) => module.ReadingControls),
  { ssr: false, loading: () => null },
);

const SelectionAsk = dynamic(
  () => import('./SelectionAsk').then((module) => module.SelectionAsk),
  { ssr: false, loading: () => null },
);

const AnnotationDock = dynamic(
  () => import('./annotations/AnnotationDock').then((module) => module.AnnotationDock),
  { ssr: false, loading: () => null },
);

/** `?view=` — `tabs` is the pre-v5 behaviour and stays the default (no regression). */
export type ReadingMode = 'tabs' | 'full';

export interface ReportPanelProps {
  instrumentName: string;
  instrumentSymbol?: string;
  conversationAvailable?: boolean;
  askMaxQuestionChars?: number;
  timezone?: string;
  reports: ReportSummary[];
  detail: ReportDetail | null;
  generating?: boolean;
  generateDisabled?: boolean;
  onGenerate: () => void;
  onSelectVersion: (reportId: string) => void;
  onTogglePin?: (reportId: string, pinned: boolean) => void;
  onToggleArchive?: (reportId: string, archived: boolean) => void;
  onDelete?: (reportId: string) => void;
  onExport: (format: 'html' | 'md', reportId?: string) => void;
  /** `capabilities.features.askDeep` — false in mock mode, so `deep` is hidden. */
  deepAvailable?: boolean;
  /** 深度分析不可用的原因（'engine' / 'account'）；缺省按 'engine' 处理（向后兼容）。 */
  deepBlockedReason?: 'engine' | 'account';
  /** `capabilities.limits.askDailyLimit` */
  askDailyLimit?: number;
  /** structural changes vs the previous version; undefined hides the badge */
  diffCount?: number;
  onCompare?: () => void;
  /** `capabilities.features.schedule` — false hides the 定时刷新 entry entirely. */
  scheduleEnabled?: boolean;
  onOpenSchedule?: () => void;
  /** deep link: open on this section and scroll to this block */
  initialSection?: string | null;
  initialBlockId?: string | null;
  /** AC-36: `CompareView` returns focus here when it closes. */
  compareTriggerRef?: React.RefObject<HTMLButtonElement | null>;
  /**
   * ★v6 G2b：`?view=` 的当前值。默认 `tabs` —— 既有行为一行不改（不回归）。
   * 由 `WorkspaceClient` 从 URL 读，并用 `router.replace` 写回（不污染历史）。
   */
  view?: ReadingMode;
  onViewChange?: (view: ReadingMode) => void;
  /** ★v6 G2a：`?range=2025-03-01..2025-04-15`；与 `view` **正交**（AC-64）。 */
  range?: { from: string; to: string } | null;
  onClearRange?: () => void;
  /**
   * 迭代 3（`workflow-entry-visibility` §11.3.3.3）：管理员才看到报告头部的
   * 「管理此流程」深链；非管理员 DOM 里不存在该链接（AC-V4）。
   */
  isAdmin?: boolean;
  /**
   * ★v6 G1：`capabilities.features.grounding`。`false` 时**整个可信度层不渲染**
   * （徽标、点、脚注都不出现），而不是渲染一个空壳（§19.2 的"E 层无悬挂分支"）。
   */
  groundingEnabled?: boolean;
  /**
   * ★v14（U2 / §23.3.3 / AC-141）：历史版本横幅需要的三样东西。
   * `latestReportId` 由 `WorkspaceClient` 按权威取值顺序给出——组件自己**不猜**。
   */
  history?: {
    latestReportId: string | null;
    latestVersion: number | null;
    latestGeneratedAt: string | null;
    onBackToLatest: () => void;
    onBaseThisVersion: (reportId: string) => void;
  };
}

/**
 * The reading surface (spec §3.3 / §10). Everything a reader needs to move
 * between chapters, versions and sources lives in the sticky header; the body is
 * the document itself and nothing else.
 */
export function ReportPanel(props: ReportPanelProps) {
  const {
    instrumentName, instrumentSymbol = '', conversationAvailable = false,
    askMaxQuestionChars = 500, timezone, detail, generating, generateDisabled,
    onGenerate, deepAvailable = false, deepBlockedReason, askDailyLimit = 30, initialSection,
    initialBlockId, view = 'tabs', range = null, onClearRange,
    groundingEnabled = true, history,
  } = props;
  const scrollRef = useRef<HTMLDivElement | null>(null);
  const tocButtonRef = useRef<HTMLButtonElement>(null);
  const readingNavigation = useRef<((id: string) => void) | null>(null);
  const [activeSection, setActiveSection] = useState<string>('all');

  const askOpen = useUiStore((state) => state.assistantOpen);
  const setAskOpen = useUiStore((state) => state.setAssistantOpen);
  const lastAskTriggerRef = useRef<HTMLButtonElement | null>(null);
  const [highlightBlockId, setHighlightBlockId] = useState<string | null>(null);
  const modeButtonRef = useRef<HTMLButtonElement | null>(null);
  const openSourceDrawer = useUiStore((state) => state.openSourceDrawer);
  const sources = useMemo<SourceRef[]>(() => detail?.doc.sources ?? [], [detail]);
  const doc = detail?.doc ?? null;
  const summary = detail?.report ?? null;
  /**
   * ★v6 G1：可信度层的数据源**只**是当前版本的 `report.quality`。
   * 禁止读 `<meta>`（I-31：那是 RSC 快照，切换版本后会指向另一版）——
   * 所以"徽标说 48/51、页面却是另一个版本"这个坑在这里被结构性地堵住。
   */
  const grounding = groundingEnabled ? (summary?.quality.grounding ?? null) : null;
  /**
   * ★v14（U2 / ★P1-7）：**只有**当 `latestReportId` 存在且当前这一版不是它时才是历史版本。
   * 缺 `history`（或没有最新版）⇒ 不出横幅 —— 宁可不提示，也不要提示错。
   */
  const isHistorical =
    Boolean(history?.latestReportId) &&
    Boolean(summary) &&
    summary?.id !== history?.latestReportId;
  useEffect(() => {
    if (!detail?.doc) setAskOpen(false);
  }, [detail?.doc, setAskOpen]);

  const sections = useMemo(() => {
    if (!doc) return [];
    return doc.sections.map((section) => ({ id: section.id, title: section.title, blocks: section.blocks }));
  }, [doc]);


  /**
   * Block-level jump targets (★V4-P1-2, AC-41).
   *
   * `blockIds` must stay aligned with the **original** block list, so filtering a
   * redundant heading keeps the derived `sectionId#index` honest. The ids come from
   * `lib/blocks.ts`, which mirrors the backend's `block_ids()`; they are never
   * re-derived here.
   *
   * A heading whose text equals its section title is dropped: the panel already
   * prints that title as the section's own `<h2>`, so the block would render twice.
   */
  const sectionsWithBlocks = useMemo(
    () =>
      sections.map((section) => ({
        id: section.id,
        title: section.title,
        items: section.blocks
          .map((block, index) => ({ block, blockId: blockIdOf(section.id, index) }))
          .filter(({ block }) => !(block.type === 'heading' && block.text.trim() === section.title.trim())),
      })),
    [sections],
  );

  // Reset the section tab when the report changes.
  //
  // 滚动位置归零/恢复**不在这里做**：阅读位置记忆住 `lib/readingPrefs`，由
  // `ReadingControls`（tabs 视图）与 `ReadingView`（full 视图）各自按
  // `reportId + view` 恢复。这里若再 `scrollTo(0)`，父级 effect 跑在子级之后，
  // 会把刚恢复的位置清零 —— 这正是"刷新后位置丢了"的成因之一。
  useEffect(() => {
    setActiveSection('all');
  }, [detail?.report.id]);

  const visibleSections =
    activeSection === 'all'
      ? sectionsWithBlocks
      : sectionsWithBlocks.filter((section) => section.id === activeSection);

  const jumpToBlock = useCallback(
    (blockId: string | null, sectionId: string) => {
      // Section tabs collapse everything else, so open the matching tab first.
      if (sectionId && activeSection !== 'all' && activeSection !== sectionId) {
        setActiveSection(sectionId);
      }
      setHighlightBlockId(blockId);
      if (!blockId) return;
      // Wait for the tab switch to paint before scrolling.
      requestAnimationFrame(() => {
        const target = scrollRef.current?.querySelector<HTMLElement>(
          `[data-block-id="${CSS.escape(blockId)}"]`,
        );
        target?.scrollIntoView({ block: 'center', behavior: 'smooth' });
      });
    },
    [activeSection],
  );

  /**
   * ★v6 G1：徽标里点一条样本 → 跳到那个块。全文视图没有"章节 Tab"的概念，所以
   * 只设高亮 + 让容器滚；Tab 视图沿用既有 `jumpToBlock`（会先切 Tab）。
   */
  const jumpToBlockById = useCallback(
    (blockId: string) => {
      // ★v6 G1：`keyMetrics` 这类**不是** `<sectionId>#<index>` 的定位（后端给顶层
      // `doc.keyMetrics[]` 的未接地样本用的就是这个 blockId）不能走 `jumpToBlock`：
      // 它的 `sectionIdOf()` 会原样返回 'keyMetrics'，于是 `setActiveSection('keyMetrics')`
      // 把 `visibleSections` 过滤成空数组 —— 正文整篇消失，而且没有任何 Tab 是选中态。
      // 这类定位一律「在页头指标卡上高亮 + 滚到它」，Tab 状态一动不动。
      if (!parseBlockId(blockId)) {
        setHighlightBlockId(blockId);
        requestAnimationFrame(() => {
          const target = scrollRef.current?.querySelector<HTMLElement>(
            `[data-block-id="${CSS.escape(blockId)}"]`,
          );
          target?.scrollIntoView({ block: 'center', behavior: 'smooth' });
        });
        return;
      }
      const sectionId = sectionIdOf(blockId);
      jumpToBlock(blockId, sectionId);
    },
    [jumpToBlock],
  );

  // The highlight is a flash, not a state: clear it so a later jump is visible.
  useEffect(() => {
    if (!highlightBlockId) return;
    const node = scrollRef.current?.querySelector<HTMLElement>(
      `[data-block-id="${CSS.escape(highlightBlockId)}"]`,
    );
    node?.setAttribute('data-highlighted', 'true');
    const timer = setTimeout(() => node?.removeAttribute('data-highlighted'), 2400);
    return () => clearTimeout(timer);
  }, [highlightBlockId, activeSection]);

  // Deep link (`?section=&block=`): open the right tab and jump once, on arrival.
  //
  // 滚动所有权在这里：先**同步**归零（换报告 / 换深链不能把上一份的位置留下），
  // 再排 60ms 的 `scrollIntoView` 落到目标块。`ReadingControls` 是懒加载的、常常
  // 晚于这 60ms 挂载，所以它绝不能再碰 `scrollTop`（否则深链刚落到的位置被清回顶部）。
  useEffect(() => {
    if (!initialSection && !initialBlockId) return;
    if (initialSection) setActiveSection(initialSection);
    // 归零在这里同步做完：`?section=` 只换 tab，`?block=` 还要等 60ms 落点。
    if (scrollRef.current) scrollRef.current.scrollTop = 0;
    if (!initialBlockId) return;
    setHighlightBlockId(initialBlockId);
    const timer = setTimeout(() => {
      scrollRef.current
        ?.querySelector<HTMLElement>(`[data-block-id="${CSS.escape(initialBlockId)}"]`)
        ?.scrollIntoView({ block: 'center' });
    }, 60);
    return () => clearTimeout(timer);
  }, [initialBlockId, initialSection]);

  const navigateSection = useCallback((id: string) => {
    if (view === 'full' && readingNavigation.current) {
      readingNavigation.current(id);
      return;
    }
    setActiveSection(id);
  }, [view]);

  /** 研判条的维度 chip：优先定位到该维度所依据的系统表，找不到就只切到对应章节。 */
  const jumpToDimension = useCallback(
    (dimension: QuantDigestDim) => {
      const target = resolveDimensionTarget(dimension, sections);
      if (!target) return;
      if (target.blockId) {
        jumpToBlock(target.blockId, target.sectionId);
        return;
      }
      if (activeSection === 'all' && view === 'tabs') {
        scrollRef.current
          ?.querySelector<HTMLElement>(`#sec-${CSS.escape(target.sectionId)}`)
          ?.scrollIntoView({ block: 'start', behavior: 'smooth' });
        return;
      }
      navigateSection(target.sectionId);
    },
    [sections, jumpToBlock, activeSection, view, navigateSection],
  );

  /**
   * When every section is shown, the panel already prints `section.title` as an
   * `<h2>`. A model (and, before this fix, the mock generator) may also start the
   * section with a heading of the same text, which rendered the title twice.
   *
   * The filter now lives in `sectionsWithBlocks`, where the block ids are derived —
   * so the ids stay aligned with the **document**, not with the filtered list.
   */
  /** ★A′-1：空态也是**面板**，用与有报告时同一个一级面底色；否则首屏/生成中
   *  同屏会出现「左栏面板色 + 右栏画布色」两种底色（analysis.md §9.1.3 E-1）。
   */
  if (!doc || !detail) {
    return (
      <section aria-label="投研报告" className="flex h-full min-w-0 flex-col bg-[var(--bg-surface-1)]">
        <EmptyReportState
          instrumentName={instrumentName}
          instrumentSymbol={instrumentSymbol}
          onGenerate={onGenerate}
          generating={generating}
          disabled={generateDisabled}
        />
      </section>
    );
  }

  return (
    <section
      aria-label="投研报告"
      data-print="full"
      // `data-view` 供 CSS 在 tabs 视图 ≥720px 时隐藏页头重复的「目录」入口
      // （full 视图的焦点契约仍由 900px 断点决定，见 globals.css）。
      data-view={view}
      className="report-panel relative flex h-full min-w-0 flex-col overflow-hidden bg-[var(--bg-surface-1)]"
    >
      <div className="report-top">
        <ReportHeader
          {...props}
          detail={detail}
          activeSection={activeSection}
          onNavigate={navigateSection}
          onJump={jumpToBlockById}
          isHistorical={isHistorical}
          askOpen={askOpen}
          onToggleAsk={() => setAskOpen(!askOpen)}
          modeButtonRef={modeButtonRef}
          tocButtonRef={tocButtonRef}
          lastAskTriggerRef={lastAskTriggerRef}
        />

        {/* ★v6 G2a：联动条在**两种视图里位置相同** —— 报告头下方、章节内容之上。
            读者切换阅读模式时，"这段行情关联哪几段"不该跟着换位置（§19.5.7）。 */}
        {range && summary ? (
          <RangeHint
            reportId={summary.id}
            from={range.from}
            to={range.to}
            onClear={() => onClearRange?.()}
            onJumpToBlock={jumpToBlockById}
            className="shrink-0"
          />
        ) : null}
      </div>

      {/* WP reading：阅读工具条（查找 / 排版偏好 / tabs 阅读位置记忆）。
          懒加载，所以首屏不付它的字节；放在 `.report-top` 之外，页头高度预算
          （`workspace.spec.ts` 的 55% 断言）一行不变。 */}
      <ReadingControls
        targetRef={scrollRef}
        reportId={detail.report.id}
        view={view}
        deepLinkActive={Boolean(initialSection || initialBlockId)}
        className="border-b border-[var(--border-subtle)]"
      />

      <div data-print="full" data-report-scroll="" ref={scrollRef} className="min-h-0 flex-1 overflow-y-auto">
        {view === 'full' && summary ? (
          /* ★v6 G2b：换容器不换渲染器 —— 全文视图复用同一个 `ReportRenderer`（O-7）。 */
          <ReadingView
            reportId={summary.id}
            doc={doc}
            activeSectionId={initialSection ?? undefined}
            highlightBlockId={highlightBlockId}
            onSectionChange={setActiveSection}
            navigateRef={readingNavigation}
            tocButtonRef={tocButtonRef}
            onJumpToBlock={jumpToBlockById}
            onHighlightClear={() => setHighlightBlockId(null)}
            returnFocusRef={modeButtonRef}
            quality={grounding}
            timezone={timezone}
          />
        ) : (
        <div className="report-body-layout">
          <SectionRail
            sections={sections}
            activeSection={activeSection}
            onNavigate={navigateSection}
          />
          {/* WP reading ①：正文子树按报告身份整体重新挂载。切换版本时旧 DOM
              （含查找高亮的 `<mark>` 与拆分出来的文本分段）随旧版本一起卸载、新
              DOM 干净挂载 —— 不在 React 已就地改写的文本节点上拆/并文本，否则
              旧正文片段会被拼回新段落。换版本后 `ReadingControls` 的 resetKey
              effect 会在新 DOM 上重算命中。 */}
          <article
            key={detail.report.id}
            id="report-body"
            tabIndex={-1}
            className="report-measure min-w-0 flex-1 px-5 py-4 outline-none"
            data-print="full"
          >
          <div className="mb-4">
            {/* ★A5：`headline` / `summary` 是顶层字段，不是块。它们用**不含 `#`** 的容器 id
                接入「未接地样本可点」，由 `jumpToBlockById` 的安全分支处理（高亮 + 滚动，
                不切章节 Tab）—— 写成 `summary#0` 会让 `parseBlockId()` 把章节切成 `summary`，
                正文整篇消失（R-E7）。 */}
            <h1
              data-block-id={HEADLINE_BLOCK_ID}
              className="scroll-mt-4 text-[19px] font-semibold leading-snug tracking-tight text-[var(--text-primary)] transition-colors data-[highlighted]:bg-[var(--warn-weak)]"
            >
              {doc.headline}
            </h1>
            <p className="mt-1 text-[11px] text-[var(--text-tertiary)]">
              {copy.report.asOf} {asOfText(doc.asOf, timezone)}
              {summary?.model ? ` · ${summary.model}` : ''}
              {summary?.durationMs ? ` · ${(summary.durationMs / 1000).toFixed(0)}s` : ''}
            </p>
            <p
              data-block-id={SUMMARY_BLOCK_ID}
              className="mt-2 scroll-mt-4 text-[14px] leading-[1.75] text-[var(--text-secondary)] transition-colors data-[highlighted]:bg-[var(--warn-weak)]"
            >
              {doc.summary}
            </p>
            {/* `data-block-id` + `quality` + `blockId`：后端把顶层 `doc.keyMetrics[]`
                的数字挂在这个 blockId 下（`numeric_claims`），所以门面卡既能显示未接地圆点/脚注，
                也能被徽标里的样本点中。 */}
            {doc.keyMetrics.length > 0 ? (
              <div
                className="mt-3 scroll-mt-4 rounded-[var(--radius-sm)] transition-colors data-[highlighted]:bg-[var(--warn-weak)]"
                data-block-id={KEY_METRICS_BLOCK_ID}
              >
                <MetricGrid
                  items={doc.keyMetrics}
                  compact
                  quality={grounding}
                  blockId={KEY_METRICS_BLOCK_ID}
                />
              </div>
            ) : null}
            {summary?.quality.quant?.digest ? (
              <ReportDigest digest={summary.quality.quant.digest} onSelectDimension={jumpToDimension} />
            ) : null}
          </div>

          <div
            role={activeSection === 'all' ? undefined : 'tabpanel'}
            // 激活项的 `aria-controls` 恒有真实目标（含 `all`）：原实现 `all` 态没有 id，
            // 导致「全部」页签与所有非激活页签的 aria-controls 全部悬空。
            id={`report-section-${activeSection}`}
            aria-labelledby={activeSection === 'all' ? undefined : `report-tab-${activeSection}`}
            tabIndex={activeSection === 'all' ? undefined : 0}
            className="space-y-6 outline-none"
          >
            {visibleSections.map((section) => (
              <section key={section.id} id={`sec-${section.id}`} className="scroll-mt-4">
                {activeSection === 'all' ? (
                  <h2 className="mb-2 border-b border-[var(--border-subtle)] pb-1 text-[15px] font-semibold tracking-tight text-[var(--text-primary)]">
                    {section.title}
                  </h2>
                ) : null}
                                  <ReportRenderer
                    blocks={section.items.map((item) => item.block)}
                    blockIds={section.items.map((item) => item.blockId)}
                    sources={sources}
                    quality={grounding}
                    onJumpToBlock={jumpToBlockById}
                    timezone={timezone}
                  />
              </section>
            ))}
          </div>

          {doc.risks.length > 0 && (activeSection === 'all' || activeSection === 'risks') ? (
            <section className="mt-6" data-block-id={RISK_LIST_BLOCK_ID}>
              <h2 className="mb-2 border-b border-[var(--border-subtle)] pb-1 text-[15px] font-semibold tracking-tight text-[var(--text-primary)]">
                {copy.report.riskList}
              </h2>
              <ul className="space-y-1.5">
                {doc.risks.map((risk, index) => (
                  <li
                    key={index}
                    data-block-id={`${RISK_LIST_BLOCK_ID}[${index}]`}
                    className="flex scroll-mt-4 items-start gap-2 rounded-[var(--radius-sm)] border border-[var(--border-subtle)] px-2.5 py-1.5 transition-colors data-[highlighted]:bg-[var(--warn-weak)]"
                  >
                    <Badge
                      tone={risk.severity === 'high' ? 'danger' : risk.severity === 'medium' ? 'warn' : 'neutral'}
                    >
                      {copy.report.severity[risk.severity]}
                    </Badge>
                    <span className="min-w-0">
                      <span className="block text-[12.5px] font-medium text-[var(--text-primary)]">{risk.title}</span>
                      <span className="block text-[11.5px] leading-snug text-[var(--text-tertiary)]">
                        触发：{risk.trigger}
                        {risk.mitigant ? ` · 应对：${risk.mitigant}` : ''}
                      </span>
                    </span>
                  </li>
                ))}
              </ul>
            </section>
          ) : null}

          <footer className="mt-6 border-t border-[var(--border-subtle)] pt-3">
            <p className="text-[10.5px] leading-relaxed text-[var(--text-tertiary)]">{doc.disclaimer}</p>
            {sources.length > 0 ? (
              <button
                type="button"
                data-report-source-trigger=""
                onClick={() => openSourceDrawer(sources[0]!.id)}
                className="mt-1.5 inline-flex items-center gap-1 text-[11px] text-[var(--accent)] hover:underline"
              >
                {copy.report.sources}（{sources.length}）<ArrowUpRight className="size-3" />
              </button>
            ) : null}
          </footer>
          </article>
        </div>
        )}
      </div>

      {summary && doc ? (
        <ReportAssistant
          reportId={summary.id}
          conversationAvailable={conversationAvailable}
          questionMaxChars={askMaxQuestionChars}
          reportLabel={`${instrumentName} · ${instrumentSymbol} · 报告 v${summary.version}${isHistorical ? ' · 基于当前历史版本' : ''}`}
          deepAvailable={deepAvailable}
          deepBlockedReason={deepBlockedReason}
          dailyLimit={askDailyLimit}
          ungroundedCount={summary.quality.ungroundedCount ?? 0}
          onJumpToBlock={jumpToBlock}
          reportRootRef={scrollRef}
          onJumpToSource={openSourceDrawer}
          triggerRef={lastAskTriggerRef}
        />
      ) : null}

      <SourceDrawer sources={sources} />

      {/* WP reading ④：选中正文文字后浮出「追问选中片段」入口（portal 到 body）。 */}
      {summary ? (
        <SelectionAsk reportId={summary.id} containerRef={scrollRef} />
      ) : null}

      {/* `annotation-dock` 契约：WP reading 只挂桩（返回 null），真实实现由
          annotations 工作包填入；props 名称与类型是契约，不得改动。 */}
      {summary ? (
        <AnnotationDock
          reportId={summary.id}
          activeBlockId={highlightBlockId}
          onJumpToBlock={jumpToBlockById}
        />
      ) : null}
    </section>
  );
}
