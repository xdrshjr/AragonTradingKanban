'use client';

import { Clock, Download, ListTree, MessageCircleQuestion, RefreshCw } from 'lucide-react';
import dynamic from 'next/dynamic';
import { useCallback, useEffect, useState, type RefObject } from 'react';

import { cn } from '@/lib/cn';
import { copy } from '@/lib/copy';
import { sectionShortLabel } from '@/lib/evidence';
import { costLabel, relativeTime } from '@/lib/format';
import { sectionTitle } from '@/lib/reportSections';
import type { ReportDetail } from '@/lib/types';
import { useScrollEdges } from '@/lib/useScrollEdges';
import { GenerateButton } from '../generation/GenerateButton';
import { Badge, Tag } from '../ui/Badge';
import { IconButton } from '../ui/Button';
import { DegradeBadge } from './DegradeBadge';
import { DiffBadge } from './DiffBadge';
import { HistoricalBanner } from './HistoricalBanner';
import type { ReadingMode, ReportPanelProps } from './ReportPanel';
import { ShareButton } from './ShareButton';
import { VersionSwitcher } from './VersionSwitcher';
import { WorkflowMeta } from './WorkflowMeta';

/**
 * ★v6 G1：可信度徽标只在**这份报告真的有 `quality.grounding`** 时才需要，
 * 所以它是一个 async chunk —— 没有核验记录的报告（早期版本、临时版、mock）
 * 连这几 KB 都不下载。AC-35 的首屏预算因此不变（AC-52 同理）。
 */
const SalvageNotice = dynamic(() => import('./SalvageNotice').then((module) => module.SalvageNotice), {
  ssr: false,
});
const TrustBadge = dynamic(() => import('./TrustBadge').then((module) => module.TrustBadge), {
  ssr: false,
  loading: () => null,
});

/**
 * ★本轮（缺陷 1 / 评审 R-10）：剪贴板不可用时的退路。**动态导入是刻意的** ——
 * 只有用户真的复制失败时才需要它，首屏不该为它付预算（R-1 只剩几 KB）。
 */
const ShareFromUrlDialog = dynamic(
  () => import('./ShareFromUrlDialog').then((module) => module.ShareFromUrlDialog),
  { ssr: false, loading: () => null },
);

interface ReportHeaderProps extends ReportPanelProps {
  detail: ReportDetail;
  activeSection: string;
  onNavigate: (sectionId: string) => void;
  onJump: (blockId: string) => void;
  isHistorical: boolean;
  askOpen: boolean;
  onToggleAsk: () => void;
  modeButtonRef: RefObject<HTMLButtonElement | null>;
  tocButtonRef: RefObject<HTMLButtonElement | null>;
  lastAskTriggerRef: RefObject<HTMLButtonElement | null>;
}

export function ReportHeader(props: ReportHeaderProps) {
  const { detail, history, isHistorical, generating, onCompare } = props;
  const summary = detail.report;
  return (
    <header className="border-b border-[var(--border-subtle)]">
      <div className="report-toolbar">
        <ReportMetadata {...props} />
        <ReportActions {...props} />
      </div>
      {/* ★v9（K5）：抢救可见。`used === false` 或老报告没有这个键 ⇒ 什么都不渲染。 */}
      <SalvageNotice salvage={summary.quality.salvage ?? null} />

      {/* ★v14（U2 / AC-141）：历史版本横幅。常驻（不是 toast）——否则读者会忘了自己在看历史。 */}
      {isHistorical && history ? (
        <HistoricalBanner
          version={summary.version}
          generatedAt={summary.generatedAt}
          latestVersion={history.latestVersion ?? summary.version}
          latestGeneratedAt={history.latestGeneratedAt}
          onBackToLatest={history.onBackToLatest}
          onBaseThisVersion={() => history.onBaseThisVersion(summary.id)}
          onCompare={onCompare}
          busy={generating}
        />
      ) : null}
      {detail.integrity === 'corrupt' ? (
        <p className="border-b border-[var(--warn)]/30 bg-[var(--warn-weak)] px-3 py-1.5 text-[11px] text-[var(--warn)]">
          {copy.library.integrityCorruptHint}
        </p>
      ) : null}
      <SectionNavigation {...props} />
    </header>
  );
}

function ReportMetadata({
  detail, onJump, groundingEnabled = true, isAdmin = false,
}: ReportHeaderProps) {
  const { doc, report: summary } = detail;
  const stance = doc.rating.stance;
  const stanceTone = stance === 'buy' ? 'up'
    : stance === 'sell' ? 'down' : 'neutral';
  return (
    <div className="report-meta">
      <Badge tone={stanceTone}>
        {copy.report.stance[stance]}
      </Badge>
      {doc.rating.conviction ? <Tag title="信心">信心 {doc.rating.conviction}/5</Tag> : null}
      {doc.rating.targetPrice ? <Tag title="目标价">目标 {doc.rating.targetPrice.toFixed(2)}</Tag> : null}
      {doc.rating.upsidePct !== null && doc.rating.upsidePct !== undefined ? (
        <Tag title="上行空间">{doc.rating.upsidePct > 0 ? '+' : ''}{doc.rating.upsidePct.toFixed(1)}%</Tag>
      ) : null}
      {doc.provisional ? <Badge tone="warn">{copy.report.provisional}</Badge> : null}
      {/* ★机构级（§15.1 / §13.2）：深度档位与 12 章覆盖度一览。
          两个都**只在后端真的下发了才渲染** —— 老报告没有这两个键，界面不回填。 */}
      <DepthBadge depthLevel={summary.quality.depthLevel} />
      <CoverageBadge coverage={summary.quality.professionalCoverage} />
      {/* ★本轮（缺陷 3 / §3.3.3）：降级徽标只谈**成因**，绝不再重复接地率。
          「降级」是报告状态，「接地率」是数字溯源比率——两个判据，不该并排比。 */}
      {summary.status === 'degraded' ? (
        <DegradeBadge
          reasons={summary.quality.degradeReasons ?? null}
          grounding={summary.quality.grounding ?? null}
          interactive
          testId="report-degrade"
        />
      ) : null}
      {summary.quality.source === 'mock' ? <Badge tone="info">{copy.report.mock}</Badge> : null}
      {/* ★v6 G1：`grounding == null`（无数据 / 早期报告 / 能力关闭）时组件自己返回 null。 */}
      {groundingEnabled ? (
        <TrustBadge
          key={summary.id}
          quality={summary.quality.grounding ?? null}
          // ★v12（S3/S4）：格式收敛与"从正文还原"与接地率同处一个抽屉（见 TrustBadge 注释）。
          clamp={summary.quality.clamp ?? null}
          salvage={summary.quality.salvage ?? null}
          quant={summary.quality.quant ?? null}
          reportId={summary.id}
          onJump={onJump}
        />
      ) : null}
      {/* ★v16：按哪个研究流程生成的；旧报告无 `quality.workflow` ⇒ 不渲染。 */}
      <WorkflowMeta
        workflow={summary.quality.workflow ?? null}
        reportId={summary.id}
        isAdmin={isAdmin ?? false}
      />

      <span className="report-time text-[10.5px] text-[var(--text-tertiary)]" suppressHydrationWarning>
        <span>{copy.report.generatedAt} {relativeTime(summary.generatedAt)}</span>
        {' · '}<span>{costLabel(summary.costUsd, summary.costKnown, summary.quality.cost)}</span>
      </span>
    </div>
  );
}

/**
 * 深度档位徽标（★机构级 §15.1）。
 *
 * `null` = 老报告（v1–v12 都没有这个键，按纪律**不回填**）⇒ 什么都不渲染。
 * `depthLevel < 2` 时给出弱化的「v1 深度」提示：读者需要知道"这份报告没做
 * 资金面/同业/宏观"，而不是以为十二章本来就该长这样（§15.4 的横幅变体是另一个
 * 入口，这里是常驻标记）。
 */
function DepthBadge({ depthLevel }: { depthLevel: number | null | undefined }) {
  if (depthLevel === null || depthLevel === undefined) return null;
  const institutional = depthLevel >= 2;
  return (
    <Tag title={`研报深度档位 ${depthLevel}（2 = 机构级十二章）`}>
      深度 L{depthLevel}
      {institutional ? '' : ' · 未含机构级章节'}
    </Tag>
  );
}

/**
 * 覆盖度徽标（★机构级 §13.2 / AC-PR-41）。
 *
 * 只显示 `score` 与"实际/应有"两个数：读者能据此判断要不要往下读。
 * `score` 的定义是 `blocksPresent / blocksExpected`（后端），前端**不重算** ——
 * 重算就等于放假消息。缺章列表放进 `title`，悬停可查具体缺哪几章。
 *
 * 章级状态点（绿/黄/灰）画在**大纲里每一章右侧**（§15.1），不在这里重复：
 * 报告头是"这份报告多完整"的一句话结论，三态点属于"哪一章有问题"的定位信息。
 */
function CoverageBadge({
  coverage,
}: {
  coverage: ReportDetail['report']['quality']['professionalCoverage'];
}) {
  if (!coverage) return null;
  const percent = Math.round((coverage.score ?? 0) * 100);
  const missing = coverage.missing ?? [];
  const missingTitles = missing.map((id) => sectionTitle(id)).join('、');
  return (
    <Badge
      tone={percent >= 90 ? 'neutral' : 'warn'}
      title={
        missing.length > 0
          ? `覆盖 ${coverage.sectionsPresent}/${coverage.sectionsExpected} 章 · 缺：${missingTitles}`
          : `覆盖 ${coverage.sectionsPresent}/${coverage.sectionsExpected} 章`
      }
    >
      覆盖 {percent}%
    </Badge>
  );
}

function ReportActions({
  detail, askOpen, onToggleAsk, modeButtonRef, lastAskTriggerRef,
  reports, generating, generateDisabled, onGenerate, onExport,
  onSelectVersion, onTogglePin, onToggleArchive, onDelete,
  diffCount, onCompare, scheduleEnabled, onOpenSchedule, compareTriggerRef,
  instrumentSymbol, isAdmin = false,
  view = 'tabs', onViewChange,
}: ReportHeaderProps) {
  /**
   * ★本轮（缺陷 1 / 评审 R-10）：剪贴板不可用时的退路只在这里持有一份状态。
   * `ShareButton` 本身无状态，失败时通过 `onManual` 把已算好的链接交上来。
   */
  const [manualHref, setManualHref] = useState<string | null>(null);

  return (
    <div className="report-actions" data-print="hide">
      {/* ★v6 G2b：模式切换。`router.replace` 只改 `view`，不动 `range`（AC-64）。 */}
      <ReadingModeSwitch
        value={view}
        onChange={onViewChange}
        disabled={generating}
        buttonRef={modeButtonRef}
      />
      <VersionSwitcher
        reports={reports}
        activeId={detail.report.id}
        onSelect={onSelectVersion}
        onPin={onTogglePin}
        onArchive={onToggleArchive}
        onDelete={onDelete}
        onExport={onExport}
        disabled={generating}
      />
      {scheduleEnabled && onOpenSchedule ? (
        <IconButton label={copy.schedule.open} onClick={onOpenSchedule}>
          <Clock className="size-3.5" />
        </IconButton>
      ) : null}
      {diffCount !== undefined && diffCount > 0 && onCompare ? (
        <DiffBadge count={diffCount} onClick={onCompare} triggerRef={compareTriggerRef} />
      ) : null}
      <IconButton label={copy.report.exportHtml} onClick={() => onExport('html', detail.report.id)}>
        <Download className="size-3.5" />
      </IconButton>
      {/* ★本轮（缺陷 1 / §3.1.4）：落地页承诺的「分享」在这里兑现。
          只用两个**已经存在**的值（symbol 与当前版本 id），不新增 props 传递链。 */}
      <ShareButton
        symbol={instrumentSymbol ?? ''}
        reportId={detail.report.id}
        title={detail.report.title}
        version={detail.report.version}
        testId="report-share"
        onManual={setManualHref}
      />
      {/* A1: the ask entry. Lazy panel; this button is its focus-return target. */}
      <IconButton
        ref={lastAskTriggerRef}
        label={copy.ask.open}
        aria-expanded={askOpen}
        aria-controls="aragon-ai-assistant"
        onClick={(event) => {
          lastAskTriggerRef.current = event.currentTarget;
          onToggleAsk();
        }}
      >
        <MessageCircleQuestion className="size-3.5" />
      </IconButton>
      <GenerateButton
        onGenerate={onGenerate}
        generating={generating}
        disabled={generateDisabled}
        size="sm"
        variant="secondary"
        symbol={instrumentSymbol ?? undefined}
        isAdmin={isAdmin}
      >
        <RefreshCw className="size-3" aria-hidden="true" />
        {generating ? copy.report.generating : copy.report.regenerate}
      </GenerateButton>
      {/* 复制失败时的退路：整片操作区共用一份，按需加载（R-10）。 */}
      {manualHref ? (
        <ShareFromUrlDialog href={manualHref} onClose={() => setManualHref(null)} />
      ) : null}
    </div>
  );
}

function SectionNavigation({
  detail, activeSection, onNavigate, tocButtonRef,
}: ReportHeaderProps) {
  const sections = detail.doc.sections;
  const [showToc, setShowToc] = useState(false);
  const { ref: tabsRef, edges } = useScrollEdges<HTMLDivElement>(sections.length);

  // 八章在窄栏里放不下：切换章节（含深链 / 键盘 / 目录跳转）后把激活项滚进视野，
  // 否则第 7、8 个 Tab 会被切到视口外而读者不自知。
  useEffect(() => {
    const target = tabsRef.current?.querySelector<HTMLElement>(`#report-tab-${CSS.escape(activeSection)}`);
    target?.scrollIntoView?.({ inline: 'center', block: 'nearest' });
  }, [activeSection, tabsRef]);

  /**
   * §11.1 / AC-16: the section tabs are reachable and switchable with the
   * keyboard alone — ←/→ cycle, Home/End jump, and focus follows the selection.
   */
  const handleTabKeyDown = useCallback(
    (event: React.KeyboardEvent<HTMLDivElement>) => {
      const order = ['all', ...sections.map((section) => section.id)];
      // 全文滚动会更新选中章，方向键仍从键盘焦点所在的标签起算。
      const tabs = event.currentTarget.querySelectorAll('[role="tab"]');
      const index = Array.from(tabs).findIndex(tab => tab === event.target);
      if (index < 0) return;
      let next = index;
      switch (event.key) {
        case 'ArrowRight':
          next = (index + 1) % order.length;
          break;
        case 'ArrowLeft':
          next = (index - 1 + order.length) % order.length;
          break;
        case 'Home':
          next = 0;
          break;
        case 'End':
          next = order.length - 1;
          break;
        default:
          return;
      }
      event.preventDefault();
      const target = order[next];
      if (!target) return;
      onNavigate(target);
      tabsRef.current?.querySelector<HTMLElement>(`#report-tab-${CSS.escape(target)}`)?.focus();
    },
    [sections, onNavigate, tabsRef],
  );

  return (
    <>
      <div data-print="hide" className="report-tabs flex items-center gap-2 pb-1.5">
        <div className="relative min-w-0 flex-1">
        <div
          role="tablist"
          ref={tabsRef}
          aria-label={copy.report.tabs}
          onKeyDown={handleTabKeyDown}
          className="flex min-w-0 items-center gap-0.5 overflow-x-auto"
        >
          <SectionTab
            id="all"
            active={activeSection === 'all'}
            onSelect={onNavigate}
            controls="report-section-all"
          >
            全部
          </SectionTab>
          {sections.map((section) => (
            <SectionTab
              key={section.id}
              id={section.id}
              active={activeSection === section.id}
              onSelect={onNavigate}
              controls={`report-section-${section.id}`}
              short={sectionShortLabel(section.id)}
            >
              {section.title}
            </SectionTab>
          ))}
        </div>
        {edges.left ? <span aria-hidden="true" data-testid="tabs-fade-left" className="table-fade table-fade-left" /> : null}
        {edges.right ? <span aria-hidden="true" data-testid="tabs-fade-right" className="table-fade table-fade-right" /> : null}
        </div>
        <IconButton
          label={copy.report.toc}
          ref={tocButtonRef}
          className="ml-auto shrink-0"
          onClick={() => setShowToc((value) => !value)}
          aria-expanded={showToc}
        >
          <ListTree className="size-3.5" />
        </IconButton>
      </div>

      {showToc ? (
        <nav data-print="hide" aria-label={copy.report.toc} className="border-t border-[var(--border-subtle)] px-3 py-1.5">
          <ol className="flex flex-wrap gap-x-3 gap-y-1 text-[11px]">
            {sections.map((section) => (
              <li key={section.id} className="max-w-full">
                <button
                  type="button"
                  onClick={() => {
                    onNavigate(section.id);
                    tocButtonRef.current?.focus({ preventScroll: true });
                    setShowToc(false);
                  }}
                  className="max-w-full text-left [overflow-wrap:anywhere] text-[var(--text-tertiary)] hover:text-[var(--accent)]"
                >
                  {section.title}
                </button>
              </li>
            ))}
          </ol>
        </nav>
      ) : null}
    </>
  );
}
/**
 * ★v6 G2b：`章节 | 全文` 分段控件（与 `VersionSwitcher` 同行）。
 *
 * 用 `role="tablist"` 是因为它就是"同一内容的两种视图"，而 `?view=` 的写入由上层用
 * `router.replace` 完成 —— 来回切模式不该污染浏览器后退栈（§19.3.4 的裁决）。
 */
function ReadingModeSwitch({
  value,
  onChange,
  disabled,
  buttonRef,
}: {
  value: ReadingMode;
  onChange?: (view: ReadingMode) => void;
  disabled?: boolean;
  buttonRef?: React.RefObject<HTMLButtonElement | null>;
}) {
  if (!onChange) return null;
  return (
    <div
      role="tablist"
      aria-label={copy.reading.mode}
      className="flex items-center gap-0.5 rounded-[var(--radius-sm)] bg-[var(--bg-surface-2)] p-0.5"
    >
      {(['tabs', 'full'] as const).map((mode) => {
        const active = value === mode;
        return (
          <button
            key={mode}
            ref={mode === 'full' ? buttonRef : undefined}
            type="button"
            role="tab"
            aria-selected={active}
            disabled={disabled}
            onClick={() => onChange(mode)}
            className={cn(
              'rounded-[calc(var(--radius-sm)-2px)] px-1.5 py-0.5 text-[10.5px] font-medium transition-colors disabled:opacity-50',
              active
                ? 'bg-[var(--bg-canvas)] text-[var(--text-primary)] shadow-[var(--shadow-sm)]'
                : 'text-[var(--text-tertiary)] hover:text-[var(--text-secondary)]',
            )}
          >
            {mode === 'tabs' ? copy.reading.tabs : copy.reading.full}
          </button>
        );
      })}
    </div>
  );
}

function SectionTab({
  id,
  active,
  onSelect,
  controls,
  short,
  children,
}: {
  id: string;
  active: boolean;
  onSelect: (id: string) => void;
  controls?: string;
  /** 窄容器下的短标签（契约 `sections.*.short`）；完整标题始终是可访问名称。 */
  short?: string | null;
  children: React.ReactNode;
}) {
  return (
    <button
      type="button"
      role="tab"
      id={`report-tab-${id}`}
      aria-selected={active}
      aria-controls={controls}
      aria-label={short && typeof children === 'string' ? children : undefined}
      tabIndex={active ? 0 : -1}
      onClick={() => onSelect(id)}
      className={cn(
        'relative shrink-0 select-none rounded-[var(--radius-sm)] px-2 py-1 text-[11.5px] font-medium transition-colors',
        active
          ? 'bg-[var(--bg-surface-2)] text-[var(--text-primary)]'
          : 'text-[var(--text-tertiary)] hover:bg-[var(--bg-hover)] hover:text-[var(--text-secondary)]',
      )}
    >
      {short ? (
        <>
          <span aria-hidden="true" className="tab-full">{children}</span>
          <span aria-hidden="true" className="tab-short">{short}</span>
        </>
      ) : (
        children
      )}
      {active ? (
        <span
          aria-hidden="true"
          className="absolute inset-x-1.5 -bottom-px h-[2px] rounded-full bg-[var(--accent)]"
        />
      ) : null}
    </button>
  );
}
