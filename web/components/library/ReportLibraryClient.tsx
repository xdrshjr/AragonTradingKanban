'use client';

/**
 * `/reports` 的客户端列表（spec §23.3.8 / U1 + U7）。
 *
 * 五个行为，每条都对着一个"看起来能用但其实是坑"的实现：
 *
 * 1. **scope / q 走 URL**（`?scope=&q=`）：可收藏、可分享；`router.replace` 不新增历史条目。
 * 2. **键盘注册在页面级**（不是 `useHotkeys` 的全局表）：离开库页之后 `P` 不该还是"星标"。
 *    命中 `isEditableTarget()` 时**全部让路**——`Delete` 尤其不能吃掉输入框里的退格。
 * 3. **`aria-live` 播报"已加载 N 份"**：列表刷新对读屏用户不是"什么都没发生"。
 * 4. **三个状态的文案各不相同**：没有报告 / 搜不到 / 回收站空——一句"暂无数据"是敷衍。
 * 5. **减少动画偏好**：`motion-reduce:` 关掉 pulse / 平移动画（既有 `theme.ts` 的偏好）。
 */

import { useRouter, useSearchParams } from 'next/navigation';
import { useQueryClient } from '@tanstack/react-query';
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';

import { ApiError, api } from '@/lib/api';
import { isGuest, useMe } from '@/lib/auth';
import { cn } from '@/lib/cn';
import { copy } from '@/lib/copy';
import { copyLibraryRecovery } from '@/lib/copy.libraryRecovery';
import { copyLibraryStates } from '@/lib/copy.libraryStates';
import { copyShare } from '@/lib/copy.share';
import { downloadExport, exportFilenameHint } from '@/lib/download';
import { isEditableTarget } from '@/lib/keyboard';
import { DEFAULT_LIBRARY_SCOPE, groupByDay, isScopeTab, libraryHref, type ScopeTab } from '@/lib/library';
import { shareHref } from '@/lib/share';
import type { LibraryResponse, ReportLibraryItem } from '@/lib/types';

import { FeatureUpsellDialog } from '../billing/FeatureUpsellDialog';
import { Button } from '../ui/Button';
import { ConfirmDialog } from '../ui/ConfirmDialog';
import { Skeleton } from '../ui/Skeleton';
import { notify } from '../ui/Toast';
import { ActiveRunsStrip } from './ActiveRunsStrip';
import { LibraryFilters } from './LibraryFilters';
import { ReportLibraryRow } from './ReportLibraryRow';
import { flattenPages, libraryQueryKey, useReportLibrary } from './useReportLibrary';

export interface ReportLibraryClientProps {
  initialData: LibraryResponse;
  initialDataUpdatedAt: number;
  initialScope: ScopeTab;
  initialQuery?: string;
  /** `features.reportLibrary` — false 时不该有这一页（导航入口也不渲染）。 */
  enabled: boolean;
  trashRetentionDays?: number;
}

/**
 * 空态文案的**唯一**决定点（★缺陷 2）。
 *
 * 四分支，缺一不可：`trash` / `q` / `starred` / `archived`。
 * `q` 与 `scope` 正交，先判 `q`，这样「星标 + 搜索无命中」说的是「没有匹配」
 * 而不是「还没有星标的报告」；只有无关键词的 `starred` / `archived` 才落到
 * 「这一项是空的」——它们**都不许**复用 `copy.library.empty`（那是「从未生成过」）。
 */
export function resolveEmptyCopy(
  scope: ScopeTab,
  q: string,
): { title: string; body: string } {
  if (scope === 'trash') {
    return { title: copy.library.emptyTrash, body: copy.library.emptyTrashBody };
  }
  if (q) {
    return { title: copy.library.emptySearch, body: copy.library.emptySearchBody };
  }
  if (scope === 'starred') {
    return { title: copyLibraryStates.emptyStarred, body: copyLibraryStates.emptyStarredBody };
  }
  if (scope === 'archived') {
    return { title: copyLibraryStates.emptyArchived, body: copyLibraryStates.emptyArchivedBody };
  }
  return { title: copy.library.empty, body: copy.library.emptyBody };
}

/**
 * 页脚快捷键宣传语的**唯一**拼装点（★缺陷 4）。
 *
 * 基线文案仍是 `copy.library.keys`（**不**在这里抄第二份键位清单），本函数只做
 * 「按能力加注」这一步：
 *
 * - 无 `canCurate` ⇒ 给 `P 星标` 加注「需管理员」；
 * - 无 `canManage` ⇒ 给 `Delete 归档` 加注「仅本人可归档」。
 *
 * 为什么是加注而不是删掉：删掉会让管理员看不到自己真实的键位（治标），
 * 而且用户仍会撞上「按了没反应」——加注让读的人**当场**就知道自己能不能用。
 */
export function buildFooterKeys(caps: {
  canCurate: boolean;
  canManage: boolean;
}): string {
  let keys: string = copy.library.keys;
  if (!caps.canCurate) {
    keys = keys.replace('P 星标', `P 星标（${copyLibraryStates.keysNeedsCurator}）`);
  }
  if (!caps.canManage) {
    keys = keys.replace('Delete 归档', `Delete 归档（${copyLibraryStates.keysNeedsManage}）`);
  }
  return keys;
}

export function ReportLibraryClient({
  initialData,
  initialDataUpdatedAt,
  initialScope,
  initialQuery = '',
  enabled,
  trashRetentionDays = 30,
}: ReportLibraryClientProps) {
  const router = useRouter();
  const searchParams = useSearchParams();
  const queryClient = useQueryClient();

  // ★X6（§24.3.9(c)）：回收站是“我的”——游客没有。URL 里手敲 `?scope=trash` 也退回默认视图，
  // 而不是对服务端发一个必然 401 的请求。
  const guest = isGuest(useMe());
  const scopeParam = searchParams.get('scope');
  const rawScope: ScopeTab = isScopeTab(scopeParam) ? scopeParam : initialScope ?? DEFAULT_LIBRARY_SCOPE;
  const scope: ScopeTab = guest && rawScope === 'trash' ? DEFAULT_LIBRARY_SCOPE : rawScope;
  const q = searchParams.get('q') ?? initialQuery;

  const [focusIndex, setFocusIndex] = useState(0);
  const searchRef = useRef<HTMLInputElement>(null);
  const listRef = useRef<HTMLDivElement>(null);

  const library = useReportLibrary({
    scope,
    q,
    limit: 20,
    withCounts: true,
    initialData: scope === initialScope && q === initialQuery ? initialData : undefined,
    initialDataUpdatedAt,
    enabled,
  });

  const items = useMemo(() => flattenPages(library.data), [library.data]);
  const groups = useMemo(() => groupByDay(items), [items]);
  const counts = library.data?.pages[0]?.counts ?? initialData.counts;
  const total = library.data?.pages[0]?.total ?? initialData.total;
  const active = library.data?.pages[0]?.active ?? initialData.active ?? [];

  /** 只改自己那两个参数，其余原样保留（与 `WorkspaceClient.syncUrl` 同一条纪律）。 */
  const writeUrl = useCallback(
    (next: { scope?: ScopeTab; q?: string }) => {
      const params = new URLSearchParams(window.location.search);
      const nextScope = next.scope ?? scope;
      const nextQ = next.q ?? q;
      if (nextScope === DEFAULT_LIBRARY_SCOPE) params.delete('scope');
      else params.set('scope', nextScope);
      if (!nextQ) params.delete('q');
      else params.set('q', nextQ);
      const query = params.toString();
      router.replace(query ? `/reports?${query}` : '/reports', { scroll: false });
    },
    [q, router, scope],
  );

  const invalidate = useCallback(() => {
    void queryClient.invalidateQueries({ queryKey: ['reports', 'library'] });
  }, [queryClient]);

  const toggleStar = useCallback(
    async (item: ReportLibraryItem) => {
      try {
        await api.patchReport(item.report.id, { pinned: !item.report.pinned });
        invalidate();
      } catch {
        notify.error(copy.errors.generic);
      }
    },
    [invalidate],
  );

  const archive = useCallback(
    async (item: ReportLibraryItem) => {
      try {
        await api.patchReport(item.report.id, { archived: true });
        notify.success(copy.library.actions.archive);
        invalidate();
      } catch (error) {
        // ★Y2(a)：普通用户归档自己唯一的版本 → 403 forbidden{reason:'only_version'}（不新增错误码）。
        if (error instanceof ApiError && error.code === 'forbidden' && error.detail.reason === 'only_version') {
          notify.info(copy.errors.archiveOnlyVersion);
          return;
        }
        notify.error(copy.errors.generic);
      }
    },
    [invalidate],
  );

  const restore = useCallback(
    async (item: ReportLibraryItem) => {
      try {
        await api.restoreReport(item.report.id);
        notify.success(copy.library.actions.restore);
        invalidate();
      } catch (error) {
        if (error instanceof ApiError && error.code === 'report_not_deleted') {
          notify.info(copy.errors.reportNotDeleted);
          invalidate();
          return;
        }
        notify.error(copy.errors.generic);
      }
    },
    [invalidate],
  );

  const [exportDenied, setExportDenied] = useState<{
    feature: string;
    planId: string;
    requiredPlanId: string | null;
  } | null>(null);

  /**
   * ★审计缺陷 3（B′-1）：临时版行的两个恢复动作都要**二次确认**。
   *
   * 重试会真的花掉一次额度（`_finalize_failure` 照记成本），所以不能一点就走；
   * 删除是软删（30 天回收站），但也得说清"删的是哪一版"。
   */
  const [retryTarget, setRetryTarget] = useState<ReportLibraryItem | null>(null);
  const [deleteTarget, setDeleteTarget] = useState<ReportLibraryItem | null>(null);

  const retryGeneration = useCallback(
    async (item: ReportLibraryItem) => {
      try {
        // 重试只要 `instrumentId`（`api.createReport`）—— 不需要 runId，也不需要 errorCode。
        await api.createReport(item.instrument.id);
        notify.success(copyLibraryRecovery.retryConsumed);
        invalidate();
      } catch (error) {
        if (error instanceof ApiError && error.code === 'run_conflict') {
          notify.info(copy.errors.runConflict);
          invalidate();
          return;
        }
        notify.error(copy.errors.generic);
      }
    },
    [invalidate],
  );

  const deleteProvisional = useCallback(
    async (item: ReportLibraryItem) => {
      try {
        await api.deleteReport(item.report.id);
        notify.success(copyLibraryRecovery.deleteProvisionalDone);
        invalidate();
      } catch {
        // 删除走 `soft_delete`（`routers/reports.py::delete_report`），它**不**做
        // "唯一版本"判定 —— `only_version` 只属于归档（PATCH `archived`）。所以这里
        // 没有可分流的具体错误码：任何失败都只可能是"没权限 / 网络"，说通用那句。
        notify.error(copy.errors.generic);
      }
    },
    [invalidate],
  );

  const exportHtml = useCallback(async (item: ReportLibraryItem) => {
    // ★§28.10.3.5 (c) / P2-6：导出是**浏览器下载**语义，403 不会触发任何提示。
    // 先取一次 blob 再看状态码，把"套餐不含导出"变成一条可见的升级引导。
    const outcome = await downloadExport(
      api.exportUrl(item.report.id, 'html'),
      exportFilenameHint(item.report.title, item.report.version, 'html'),
    );
    if (outcome.denied) {
      setExportDenied(outcome.denied);
      return;
    }
    if (outcome.error) {
      notify.error(outcome.error);
      return;
    }
    notify.success(copy.report.exportHtml);
  }, []);

  const open = useCallback((item: ReportLibraryItem) => {
    window.location.href = libraryHref(item.instrument.symbol, item.report.id);
  }, []);

  /**
   * `L` 键分享（★本轮缺陷 1 / §3.1.5）：与按钮**同源**，链接同样由 `shareHref()` 算出。
   *
   * 键盘路径没有浮层容器，所以当剪贴板不可用时，退路就是这条 toast 文本本身 ——
   * 与「有按钮但点了没反应」相比，说出来至少不会让人以为功能坏了（R-3）。
   */
  const share = useCallback(async (item: ReportLibraryItem) => {
    const href = shareHref({
      symbol: item.instrument.symbol,
      reportId: item.report.id,
      location: { origin: window.location.origin, search: window.location.search },
    });
    try {
      if (!navigator.clipboard?.writeText) throw new Error('clipboard unavailable');
      await navigator.clipboard.writeText(href);
      notify.success(copyShare.copied);
    } catch {
      notify.error(copyShare.failed);
    }
  }, []);

  // 页面级键盘（★P2-5）：键位与既有 `matchHotkey` 不冲突，且输入框聚焦时全部让路。
  useEffect(() => {
    const handler = (event: KeyboardEvent) => {
      if (event.metaKey || event.ctrlKey || event.altKey) return;

      if (event.key === '/' && !isEditableTarget(event.target)) {
        event.preventDefault();
        searchRef.current?.focus();
        return;
      }
      if (event.key === 'Escape' && isEditableTarget(event.target)) {
        // `Escape` 在输入框里 = 清空搜索（不是"关闭浮层"）。
        (event.target as HTMLInputElement).blur();
        writeUrl({ q: '' });
        return;
      }
      if (isEditableTarget(event.target)) return;
      if (items.length === 0) return;

      const current = items[Math.min(focusIndex, items.length - 1)];
      switch (event.key) {
        case 'ArrowDown':
          event.preventDefault();
          setFocusIndex((index) => Math.min(index + 1, items.length - 1));
          break;
        case 'ArrowUp':
          event.preventDefault();
          setFocusIndex((index) => Math.max(index - 1, 0));
          break;
        case 'Enter':
          if (current) {
            event.preventDefault();
            open(current);
          }
          break;
        case 'p':
        case 'P':
          /*
           * 置顶是全站可见旗标（RV-10）：只有 `canCurate` 的主体才响应；未知（旧后端）不收窄。
           *
           * ★缺陷 4：无权限时**必须说话**。旧实现在这里静默 `break`，于是「按了没反应」
           * 无法与「我没选中」区分——同页相邻的 `E` 有 403 升级对话框，`P` 却什么都不给。
           */
          if (current) {
            event.preventDefault();
            if (current.report.canCurate === false) {
              notify.info(copyLibraryStates.starRequiresCurator);
            } else {
              void toggleStar(current);
            }
          }
          break;
        case 'e':
        case 'E':
          if (current) {
            event.preventDefault();
            exportHtml(current);
          }
          break;
        case 'l':
        case 'L':
          // ★本轮（缺陷 1）：分享（复制链接）—— 小写 L，不与 P / E / Delete / 方向键冲突。
          if (current) {
            event.preventDefault();
            void share(current);
          }
          break;
        case 'Delete':
          // **归档**，不是删除：删除必须走二次确认（既有 `report.deleteVersion` 的弹窗）。
          if (current && scope !== 'trash') {
            event.preventDefault();
            if (current.report.canManage === false) {
              notify.info(copyLibraryStates.archiveRequiresManage);
            } else {
              void archive(current);
            }
          }
          break;
        default:
          break;
      }
    };
    window.addEventListener('keydown', handler);
    return () => window.removeEventListener('keydown', handler);
  }, [archive, exportHtml, focusIndex, items, open, scope, share, toggleStar, writeUrl]);

  // 键盘移动焦点时把它滚进视野（`listbox` 的焦点是虚拟的，所以手动 scrollIntoView）。
  useEffect(() => {
    const node = listRef.current?.querySelector<HTMLElement>(`[data-index="${focusIndex}"]`);
    node?.scrollIntoView({ block: 'nearest' });
  }, [focusIndex]);

  if (!enabled) {
    return (
      <p className="rounded-[var(--radius-md)] border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-4 text-[12px] text-[var(--text-secondary)]">
        {copy.library.needsNewerBackend}
      </p>
    );
  }

  const error = library.error instanceof ApiError ? library.error : null;
  /**
   * ★缺陷 2：空态文案按 **scope** 参数化（四分支）。
   *
   * 旧实现只做 `trash` / `q` 二分，于是 `?scope=archived`（无关键词）必然落到
   * `copy.library.empty` —— 「还没有生成的报告」。对一位有 22 份报告的用户来说，
   * 这句话与事实相反：他筛的是一个空集合，不是从没生成过。
   * 分支优先级：`trash` → `q` → `starred` / `archived`（`q` 与 `scope` 正交，先判 `q`
   * 才能让「筛选 + 搜索」无命中时说「没有匹配」而不是「归档是空的」）。
   */
  const emptyCopy = resolveEmptyCopy(scope, q);
  /**
   * ★缺陷 4：页脚宣传语按**能力**拼装，而不是一句静态字符串覆盖三种权限。
   *
   * `P`（星标/置顶）需 `canCurate`，`Delete`（归档）需 `canManage`，`L`/`E` 无门。
   * 旧实现用同一句 `copy.library.keys` 宣传全部四个快捷键，于是无权的主体
   * 读到的「功能清单」里有两项自己做不到——这正是「按了没反应」的前半段。
   */
  const footerKeys = buildFooterKeys({
    canCurate: items[0] ? items[0].report.canCurate !== false : true,
    canManage: items[0] ? items[0].report.canManage !== false : true,
  });
  const canClearFilter = scope !== DEFAULT_LIBRARY_SCOPE || q !== '';

  return (
    <div className="flex min-h-0 flex-col">
      <ActiveRunsStrip active={active} />

      <LibraryFilters
        scope={scope}
        counts={counts}
        q={q}
        total={total}
        showTrash={!guest}
        searchRef={searchRef}
        onScopeChange={(next) => {
          setFocusIndex(0);
          writeUrl({ scope: next });
        }}
        onQueryChange={(next) => {
          setFocusIndex(0);
          writeUrl({ q: next });
        }}
      />

      <p aria-live="polite" className="sr-only">
        {copy.library.loaded.replace('{count}', String(items.length))}
      </p>

      {library.isPending ? (
        <div className="mt-2 space-y-1">
          {Array.from({ length: 6 }).map((_, index) => (
            <Skeleton key={index} className="h-[52px] w-full motion-reduce:animate-none" />
          ))}
        </div>
      ) : error ? (
        <div className="mt-6 rounded-[var(--radius-md)] border border-[var(--danger)]/40 bg-[var(--danger-weak)] p-4">
          <p className="text-[12.5px] font-medium text-[var(--danger)]">{error.message}</p>
          <p className="mt-1 text-[10.5px] text-[var(--text-tertiary)]">
            {copy.errors.requestId}：{error.requestId}
          </p>
          <Button size="sm" className="mt-2" onClick={() => void library.refetch()}>
            {copy.library.retry}
          </Button>
        </div>
      ) : items.length === 0 ? (
        <div className="mt-10 text-center">
          <p className="text-[13px] text-[var(--text-secondary)]">{emptyCopy.title}</p>
          <p className="mt-1 text-[11.5px] text-[var(--text-tertiary)]">{emptyCopy.body}</p>
          {/* ★缺陷 2：空态必须有**恢复出口**，否则用户只能自己回去点 chip。 */}
          {canClearFilter ? (
            <Button
              size="sm"
              variant="secondary"
              className="mt-3"
              onClick={() => {
                setFocusIndex(0);
                writeUrl({ scope: DEFAULT_LIBRARY_SCOPE, q: '' });
              }}
            >
              {copyLibraryStates.clearFilter.replace('{total}', String(counts.all ?? total))}
            </Button>
          ) : null}
        </div>
      ) : (
        <div
          ref={listRef}
          role="listbox"
          aria-label={copy.library.title}
          className="mt-1 min-h-0 flex-1 overflow-y-auto"
        >
          {groups.map((group) => (
            <section key={group.key} aria-label={group.label}>
              <h2 className="sticky top-0 z-[1] bg-[var(--bg-base)]/95 px-1 py-1 text-[10.5px] font-medium uppercase tracking-wider text-[var(--text-tertiary)] backdrop-blur">
                {group.label}
              </h2>
              {group.items.map((item) => {
                const index = items.indexOf(item);
                return (
                  <div key={item.report.id} data-index={index}>
                    <ReportLibraryRow
                      item={item}
                      selected={index === focusIndex}
                      trash={scope === 'trash'}
                      trashRetentionDays={trashRetentionDays}
                      onOpen={open}
                      onToggleStar={toggleStar}
                      onRestore={restore}
                      onRetry={setRetryTarget}
                      onDeleteProvisional={setDeleteTarget}
                      canCurate={item.report.canCurate !== false}
                      canManage={item.report.canManage !== false}
                    />
                  </div>
                );
              })}
            </section>
          ))}

          <div className={cn('flex items-center justify-center gap-3 py-3')}>
            {library.hasNextPage ? (
              <Button
                size="sm"
                loading={library.isFetchingNextPage}
                onClick={() => void library.fetchNextPage()}
              >
                {copy.library.loadMore}
              </Button>
            ) : (
              <span className="text-[10.5px] text-[var(--text-tertiary)]">{copy.library.allLoaded}</span>
            )}
            <span className="text-[10.5px] text-[var(--text-tertiary)]">
              {copy.library.count.replace('{total}', String(total))}
            </span>
          </div>
        </div>
      )}

      {/* ★P2-6：报告库的导出同样必须"不静默"——403 不会触发任何下载失败提示。*/}
      <FeatureUpsellDialog
        open={exportDenied !== null}
        onOpenChange={(open) => {
          if (!open) setExportDenied(null);
        }}
        feature={exportDenied?.feature ?? 'export'}
        planId={exportDenied?.planId ?? 'free'}
        requiredPlanId={exportDenied?.requiredPlanId ?? null}
        guest={guest}
      />

      {/*
        ★审计缺陷 3（B′-1）：临时版的两个恢复动作都要二次确认。
        重试会真的花一次额度（失败生成照记成本），删除是软删（30 天回收站）。
      */}
      <ConfirmDialog
        open={retryTarget !== null}
        onOpenChange={(open) => {
          if (!open) setRetryTarget(null);
        }}
        title={copyLibraryRecovery.retryConfirmTitle}
        description={`${retryTarget?.instrument.name || retryTarget?.instrument.symbol || ''}：${copyLibraryRecovery.retryConfirmBody}`}
        confirmLabel={copyLibraryRecovery.actions.retry}
        tone="primary"
        onConfirm={async () => {
          const target = retryTarget;
          setRetryTarget(null);
          if (target) await retryGeneration(target);
        }}
      />
      <ConfirmDialog
        open={deleteTarget !== null}
        onOpenChange={(open) => {
          if (!open) setDeleteTarget(null);
        }}
        title={copyLibraryRecovery.deleteProvisionalConfirmTitle}
        description={`${deleteTarget?.instrument.name || deleteTarget?.instrument.symbol || ''}：${copyLibraryRecovery.deleteProvisionalConfirmBody}`}
        confirmLabel={copyLibraryRecovery.actions.deleteProvisional}
        onConfirm={async () => {
          const target = deleteTarget;
          setDeleteTarget(null);
          if (target) await deleteProvisional(target);
        }}
      />

      {scope === 'trash' ? (
        <p className="mt-2 rounded-[var(--radius-sm)] border border-[var(--warn)]/30 bg-[var(--warn-weak)] px-2 py-1.5 text-[10.5px] leading-relaxed text-[var(--warn)]">
          {copy.library.trashNotice}。{copy.library.trashNoticePurge}。
        </p>
      ) : (
        <p className="mt-2 text-[10.5px] text-[var(--text-tertiary)]">{footerKeys}</p>
      )}
    </div>
  );
}

/**
 * 供 RSC 壳与命令面板共用的查询键（避免第三处硬编码 `['reports','library',…]`）。
 */
export const REPORT_LIBRARY_KEY = libraryQueryKey({ scope: 'all' });
