'use client';

import { Clock, Download, ListTree, MessageCircleQuestion, RefreshCw } from 'lucide-react';
import dynamic from 'next/dynamic';
import { useState, type RefObject } from 'react';

import { cn } from '@/lib/cn';
import { copy } from '@/lib/copy';
import { costLabel, relativeTime } from '@/lib/format';
import { sectionTitle } from '@/lib/reportSections';
import type { ReportDetail } from '@/lib/types';
import { GenerateButton } from '../generation/GenerateButton';
import { Badge, Tag } from '../ui/Badge';
import { IconButton } from '../ui/Button';
import type { ReadingMode, ReportPanelProps } from './ReportPanel';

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

/**
 * ★首屏预算：报告头里的低频控件同样按需加载。
 *
 * `VersionSwitcher` / `WorkflowMeta` / `ShareButton` / `DiffBadge` / `DegradeBadge` /
 * `HistoricalBanner` **都不在每份报告的必经渲染路径上**：
 * 版本切换器与分享按钮是交互控件、工作流胶囊只在报告带 `quality.workflow` 时出现、
 * 差异徽标只在有 `diffCount` 时出现、降级徽标只在 `status === 'degraded'` 时出现、
 * 历史横幅只在看旧版本时出现。
 *
 * 静态 import 会让 `/[symbol]` 首屏为「读者可能不会点的控件」付字节；
 * 与 `TrustBadge` / `SalvageNotice` 同一条判据（`check-bundle.mjs` 250 kB 门禁）。
 * `loading: () => null`：不新增占位骨架，避免控件「先出现再消失」。
 */
const VersionSwitcher = dynamic(
  () => import('./VersionSwitcher').then((module) => module.VersionSwitcher),
  { ssr: false, loading: () => null },
);
const WorkflowMeta = dynamic(
  () => import('./WorkflowMeta').then((module) => module.WorkflowMeta),
  { ssr: false, loading: () => null },
);
const ShareButton = dynamic(
  () => import('./ShareButton').then((module) => module.ShareButton),
  { ssr: false, loading: () => null },
);
const DiffBadge = dynamic(
  () => import('./DiffBadge').then((module) => module.DiffBadge),
  { ssr: false, loading: () => null },
);
const DegradeBadge = dynamic(
  () => import('./DegradeBadge').then((module) => module.DegradeBadge),
  { ssr: false, loading: () => null },
);
const HistoricalBanner = dynamic(
  () => import('./HistoricalBanner').then((module) => module.HistoricalBanner),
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
      <ReportToc {...props} />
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
 * 可见文本用**章节口径**（`sectionsPresent/sectionsExpected`），与 `missing` 同源：
 * 缺章时绝不显示「覆盖 100%」。`title` 再给出块覆盖（`blocksPresent/blocksExpected`）
 * 与缺章列表——`score` 的定义由后端给，前端**不重算**，重算就等于放假消息。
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
  const chapters = `覆盖 ${coverage.sectionsPresent}/${coverage.sectionsExpected} 章`;
  const blocks = `块覆盖 ${percent}%（${coverage.blocksPresent}/${coverage.blocksExpected}）`;
  const title = missing.length > 0
    ? `${chapters} · ${blocks} · 缺：${missingTitles}`
    : `${chapters} · ${blocks}`;
  return (
    <Badge
      tone={missing.length > 0 ? 'warn' : 'neutral'}
      title={title}
    >
      {chapters}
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

/**
 * 页头仅保留「目录」入口（报告栏 <720px 的章节导航退化分支）。
 *
 * 为什么不能随横向页签条一起删：`ReadingView.tsx:213-215` 在面板 <900px 时把
 * 焦点落在这个按钮上，`workspace.spec.ts:181-200` 在 320/844/720 三档都断言它；
 * 宽容器下竖向菜单已承担导航，由 CSS 容器查询 `.report-toc-button` 隐藏它。
 */
function ReportToc({
  detail, onNavigate, tocButtonRef,
}: ReportHeaderProps) {
  const sections = detail.doc.sections;
  const [showToc, setShowToc] = useState(false);

  return (
    <>
      <div data-print="hide" className="report-toc-button flex items-center px-2 pt-1">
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
        <nav data-print="hide" aria-label={copy.report.toc} className="report-toc-panel border-t border-[var(--border-subtle)] px-3 py-1.5">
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
