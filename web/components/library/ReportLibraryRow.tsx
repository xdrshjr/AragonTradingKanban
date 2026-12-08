'use client';

/**
 * 报告库的一行（52px）：stance 条 + 标题 + 元信息 + 行内动作。
 *
 * 三条设计约束来自 spec §23.3.8：
 *
 * 1. **整行是一个链接**（`libraryHref` 100% 带 `?report=`）——点 v12 就必须打开 v12（U-0b）。
 * 2. **stance 不能只靠颜色**：色条旁边永远有文字徽章，`aria-label` 也把结论说出来。
 * 3. **行内动作不抢焦点**：`P` / `E` / `Delete` 由页面级 keydown 负责，按钮只做鼠标路径。
 */

import Link from 'next/link';
import { ArrowRight, RotateCcw, Star, Trash2 } from 'lucide-react';

import { cn } from '@/lib/cn';
import { copy } from '@/lib/copy';
import { copyLibraryRecovery } from '@/lib/copy.libraryRecovery';
import { relativeTime } from '@/lib/format';
import { groundingPercentLabel } from '@/lib/grounding';
import { daysLeftInTrash, libraryHref } from '@/lib/library';
import type { ReportLibraryItem, Stance } from '@/lib/types';

import { DegradeBadge } from '../report/DegradeBadge';
import { ShareButton } from '../report/ShareButton';
import { Badge, type BadgeTone } from '../ui/Badge';

const STANCE_TONE: Record<Stance, BadgeTone> = {
  buy: 'up',
  sell: 'down',
  hold: 'neutral',
  watch: 'info',
};

const STANCE_STRIPE: Record<Stance, string> = {
  buy: 'bg-[var(--chart-up)]',
  sell: 'bg-[var(--chart-down)]',
  hold: 'bg-[var(--text-tertiary)]',
  watch: 'bg-[var(--info)]',
};

export interface ReportLibraryRowProps {
  item: ReportLibraryItem;
  selected?: boolean;
  /** 回收站的行只给「恢复」；**没有**"永久删除"（避免"永久"按钮被误点）。 */
  trash?: boolean;
  trashRetentionDays?: number;
  onOpen?: (item: ReportLibraryItem) => void;
  onToggleStar?: (item: ReportLibraryItem) => void;
  onRestore?: (item: ReportLibraryItem) => void;
  /**
   * ★审计缺陷 3（B′-1）：临时版行的恢复出口。只有 `report.provisional` 的行才会渲染它们，
   * 且就地替换星标位 —— 临时版不是用户可以"整理"的东西，它只有两个出路：重来一次，或清掉。
   * 缺省不传 = 不渲染（与过去逐字相同）。
   */
  onRetry?: (item: ReportLibraryItem) => void;
  onDeleteProvisional?: (item: ReportLibraryItem) => void;
  /** ★X6（RV-10）：置顶是全站可见旗标，只有 `canCurate` 才给按钮；否则只读展示已置顶。缺省 `true`。 */
  canCurate?: boolean;
  /** ★X6：恢复 / 归档属于“管理”，只有 `canManage` 才给按钮。缺省 `true`。 */
  canManage?: boolean;
}

/**
 * 一行的可信度文字（★本轮：收敛到 `groundingPercentLabel()` 这**唯一**实现）。
 *
 * 过去这里是 `Math.round(ratio * 100)`，于是 601/602 被印成 `100%`，与同一行的
 * 「降级」徽标互相矛盾（缺陷 3）。现在把 `quality.grounding` 与列字段**都**交进去，
 * 让判据集中在函数里 —— 而不是三个组件各判一次。
 */
function trustLabel(item: ReportLibraryItem): string {
  return groundingPercentLabel(item.report.quality?.grounding, item.report.groundedRatio);
}

export function ReportLibraryRow({
  item,
  selected = false,
  trash = false,
  trashRetentionDays = 30,
  onOpen,
  onToggleStar,
  onRestore,
  onRetry,
  onDeleteProvisional,
  canCurate = true,
  canManage = true,
}: ReportLibraryRowProps) {
  const report = item.report;
  const stance = report.stance ?? 'watch';
  const when = relativeTime(report.generatedAt);
  const trust = trustLabel(item);
  // ★本轮（缺陷 3）：降级徽标不再是纯文本 —— 它要带成因（见下方 `DegradeBadge`）。
  const badges: string[] = [];
  if (report.provisional) badges.push(copy.report.provisional);
  if (item.integrity === 'corrupt') badges.push(copy.library.integrityCorrupt);
  if (report.quality?.source === 'mock') badges.push(copy.report.mock);
  const degraded = report.status === 'degraded';
  /**
   * ★审计缺陷 3（B′-1）：临时版**不显示 `v{n}`**。
   *
   * 失败生成仍然占着一个版本号（那是服务端语义，本次不动，见 analysis §7.3 的反例：
   * 改 `next_version` 会撞 `uq_reports_instrument_id_version`），但把这个号印在列表上
   * 等于宣称"有一版 v14"，而它是一份空报告 —— 版本序列读起来就出现了空洞。
   * 所以只在展示层换成「未完成」，与既有的「临时版」徽章一起说清它是什么。
   */
  const versionText = report.provisional ? copyLibraryRecovery.incompleteVersion : `v${report.version}`;

  /**
   * ★缺陷 1：行的可访问名**必须挂在唯一可聚焦元素（下方 `<Link>`）上**。
   *
   * 过去的实现把 `aria-label` 放在外层 `div[role=option]`，而那个 `div` 没有 `tabIndex`；
   * 键盘落到 `<a>` 上时，AT 只能取"内容名" = 内部 7 段裸文本的拼接（行内间隙来自 flex
   * `gap`，不产生任何字符），于是出现 `NVIDIA Corp.NVDA中性…v163 天前100%降级`。
   *
   * 三条约束：
   * 1. **每段带语义前缀并用句号分隔**，读屏不再把 `v16` + `3 天前` 读成 `v163`；
   * 2. **含评级**：`stance` 是视觉上最醒目的语义，旧标签数组漏了它（`A11y` 契约里
   *    模块注释已声明要说出结论，只是实现没做到）；
   * 3. **纯函数生成、不依赖视口**：旧代码的徽标容器是 `hidden sm:flex`，若按可见性拼名字，
   *    同一份代码在手机上会得到另一个名字，回归用例也会随视口飘。
   */
  function rowAccessibleName(): string {
    const name = item.instrument.name || item.instrument.symbol;
    const symbol = item.instrument.symbol;
    const parts = [
      name === symbol ? name : `${name}（${symbol}）`,
      `评级 ${copy.report.stance[stance]}`,
      `${versionText}，${when}`,
      `可信度 ${trust}`,
      ...(degraded ? [copy.report.degraded] : []),
      ...badges,
    ];
    return parts.join('。');
  }

  const label = rowAccessibleName();

  return (
    <div
      role="option"
      aria-selected={selected}
      data-report-id={report.id}
      className={cn(
        'group relative flex h-[52px] items-center gap-3 border-b border-[var(--border-subtle)] pl-3 pr-2',
        'transition-colors',
        selected ? 'bg-[var(--bg-hover)]' : 'hover:bg-[var(--bg-surface-2)]',
      )}
    >
      <span aria-hidden="true" className={cn('h-6 w-[2px] shrink-0 rounded-full', STANCE_STRIPE[stance])} />

      <Link
        href={libraryHref(item.instrument.symbol, report.id)}
        onClick={() => onOpen?.(item)}
        aria-label={label}
        className="flex min-w-0 flex-1 items-center gap-3 focus:outline-none focus-visible:ring-2 focus-visible:ring-[var(--accent)]"
      >
        <span className="min-w-0 flex-1">
          <span className="flex items-baseline gap-1.5">
            <span className="truncate text-[12.5px] font-medium text-[var(--text-primary)]">
              {item.instrument.name || item.instrument.symbol}
            </span>
            <span className="mono shrink-0 text-[10px] text-[var(--text-tertiary)]">
              {item.instrument.symbol}
            </span>
            <Badge tone={STANCE_TONE[stance]} className="shrink-0">
              {copy.report.stance[stance]}
            </Badge>
          </span>
          <span
            className="mt-0.5 block truncate text-[11.5px] text-[var(--text-secondary)]"
            title={report.headline || report.title}
          >
            {report.headline || report.title}
          </span>
        </span>

        <span className="flex shrink-0 items-center gap-2 text-[10.5px] text-[var(--text-tertiary)]">
          <span className={cn('mono', report.provisional && 'text-[var(--warn)]')}>{versionText}</span>
          <span suppressHydrationWarning>{when}</span>
          <span className={cn('mono', report.groundedRatio && report.groundedRatio < 0.9 && 'text-[var(--warn)]')}>
            {trust}
          </span>
          <span className="hidden items-center gap-1 sm:flex">
            {badges.map((badge) => (
              <Badge key={badge} tone={badge === copy.report.mock ? 'warn' : 'neutral'}>
                {badge}
              </Badge>
            ))}
          </span>
        </span>
      </Link>

      <span className="flex shrink-0 items-center gap-1">
        {/*
          ★本轮（缺陷 3 / §3.3.3）：降级徽标放在**链接之外**。
          `DegradeBadge` 的可展开形态是一个 `<button>`，而整行元信息被包在 `<Link>`（`<a>`）里
          —— 把 `<button>` 嵌进 `<a>` 既是非法 HTML，也会让"点降级看成因"顺带跳转到报告页。
          放在动作簇里既保持可展开面板，也不改变行高（与下面 24px 的分享按钮同排）。
        */}
        {degraded && !trash ? (
          <DegradeBadge
            reasons={report.quality?.degradeReasons ?? null}
            grounding={report.quality?.grounding ?? null}
            interactive
            testId={`library-degrade-${report.id}`}
          />
        ) : null}
        {/* ★本轮（缺陷 1 / §3.1.5）：与星标按钮同尺寸（24px），不改变行几何。
            行内没有浮层容器 ⇒ 不传 `onManual`，退路是 toast 文本本身。 */}
        {!trash ? (
          <ShareButton
            symbol={item.instrument.symbol}
            reportId={report.id}
            title={report.title}
            version={report.version}
            compact
            testId={`library-share-${report.id}`}
          />
        ) : null}
        {trash ? (
          <>
            <span className="hidden text-[10px] text-[var(--text-tertiary)] md:inline">
              {copy.library.trashDaysLeft.replace(
                '{days}',
                String(daysLeftInTrash(item.deletedAt, trashRetentionDays)),
              )}
            </span>
            {canManage ? (
            <button
              type="button"
              onClick={() => onRestore?.(item)}
              className="inline-flex h-6 items-center gap-1 rounded-[var(--radius-sm)] px-1.5 text-[11px] text-[var(--text-secondary)] hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)]"
            >
              <RotateCcw className="size-3" aria-hidden="true" />
              {copy.library.actions.restore}
            </button>
            ) : null}
          </>
          ) : report.provisional && canManage && (onRetry || onDeleteProvisional) ? (
            /*
             * ★审计缺陷 3（B′-1）：临时版的恢复出口**就地替换星标位**。
             *
             * 这是审计三条抱怨里唯一“用户花了钱却没有任何出路”的一条：
             * `runErrors.ts` 早就把 `result_schema_unsatisfied` 声明成 `action:'retry'`，
             * 但那个动作只活在生成浮层里，关掉就再也找不回来。
             * 重试只需 `instrumentId`（`api.createReport`），而这一行本来就握着
             * `item.instrument.id` ⇒ 零 schema 变更。二次确认由页面层弹
             * （它会明说消耗一次额度），这里只交出意图。
             */
            <>
              {onRetry ? (
                <button
                  type="button"
                  onClick={() => onRetry(item)}
                  className="inline-flex h-6 items-center gap-1 rounded-[var(--radius-sm)] px-1.5 text-[11px] text-[var(--text-secondary)] hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)]"
                >
                  <RotateCcw className="size-3" aria-hidden="true" />
                  {copyLibraryRecovery.actions.retry}
                </button>
              ) : null}
              {onDeleteProvisional ? (
                <button
                  type="button"
                  onClick={() => onDeleteProvisional(item)}
                  className="inline-flex h-6 items-center gap-1 rounded-[var(--radius-sm)] px-1.5 text-[11px] text-[var(--text-secondary)] hover:bg-[var(--bg-hover)] hover:text-[var(--danger)]"
                >
                  <Trash2 className="size-3" aria-hidden="true" />
                  {copyLibraryRecovery.actions.deleteProvisional}
                </button>
              ) : null}
            </>
          ) : canCurate ? (
          <button
            type="button"
            aria-pressed={report.pinned}
            aria-label={report.pinned ? copy.library.actions.unstar : copy.library.actions.star}
            onClick={() => onToggleStar?.(item)}
            className={cn(
              'inline-flex size-6 items-center justify-center rounded-[var(--radius-sm)] text-[var(--text-tertiary)]',
              'hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)]',
              report.pinned && 'text-[var(--accent)]',
            )}
          >
            <Star className={cn('size-3.5', report.pinned && 'fill-current')} aria-hidden="true" />
          </button>
        ) : report.pinned ? (
          <span
            role="img"
            aria-label={copy.auth.library.pinnedReadonly}
            className="inline-flex size-6 items-center justify-center text-[var(--accent)]"
          >
            <Star className="size-3.5 fill-current" aria-hidden="true" />
          </span>
        ) : null}
        <ArrowRight
          aria-hidden="true"
          className="size-3 text-[var(--text-tertiary)] transition-transform group-hover:translate-x-0.5"
        />
      </span>
    </div>
  );
}
