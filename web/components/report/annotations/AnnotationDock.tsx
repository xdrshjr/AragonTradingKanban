'use client';

import { Bookmark, MessageSquarePlus, Pencil, Trash2 } from 'lucide-react';
import { useCallback, useEffect, useState } from 'react';

import { ApiError, makeRequest } from '@/lib/api';

/**
 * 批注坞（`annotation-dock` 契约）—— WP annotations 的真实实现。
 *
 * 跨工作包契约（props 名称与类型**不得改动**，WP reading 建桩、WP annotations 填实现）：
 *
 * ```ts
 * interface AnnotationDockProps {
 *   reportId: string;
 *   activeBlockId?: string | null;
 *   onJumpToBlock?: (blockId: string) => void;
 * }
 * ```
 *
 * 后端契约（`annotations-api`，四条路由，权限复用 `report.manage_own`）：
 *
 * - `GET    /api/v1/reports/{reportId}/annotations` → `{items:[...]}`（**只返回本人的**）
 * - `POST   /api/v1/reports/{reportId}/annotations` → 201
 * - `PATCH  /api/v1/annotations/{id}` → 200；`DELETE /api/v1/annotations/{id}` → 204
 * - guest → 401；别人的批注 / 报告 → 404（不泄露存在性）
 *
 * ## 为什么"看不见就等于没有"
 *
 * 这是**仅本人可见**的私人笔记。三种失败态一律**不渲染任何东西**（返回 `null`）：
 * 未登录（401）、越权或不存在（404）、网络/服务错误。把错误面板贴在正文上也只会
 * 打断阅读，而且"这里有东西但不让你看"本身就是一种存在性泄露。因此组件只有在
 * 拿到一份成功的列表之后才渲染；`status !== 'ready'` 时 `return null`。
 *
 * ## 为什么新建批注挂在 `activeBlockId` 上
 *
 * 批注是**块级**的（`blockId = sectionId#index`）。props 是契约、不含"选中块"之外的
 * 信息，所以只有当前有活跃块时（读者跳到某个段落）才出现"添加批注 / 书签"入口；
 * 书签点一下调用 `onJumpToBlock(blockId)` 跳回它锚定的段落。
 *
 * ## 为什么懒加载
 *
 * 它由 `ReportPanel` 用 `next/dynamic`（`ssr: false`）加载，不进入 `/[symbol]`
 * 首屏 chunk（`scripts/check-bundle.mjs` 的 250 kB 预算）。本文件只依赖 `lib/api`
 * 的请求骨架与图标，不引入任何图表/编辑器依赖。
 *
 * ## 文案
 *
 * 文案就近放在本文件：本工作包不改动共享的 `lib/copy.reader.ts`（reading 包拥有），
 * 且这些字符串只被这个懒加载 chunk 读取，不会进入首屏字节。
 */

/** API 请求骨架：复用 `lib/api` 的超时、Cookie、错误信封与 401 广播。 */
const request = makeRequest({});

/** `note` 是带正文的段落批注；`bookmark` 只是锚定到块（正文是可选标签）。 */
export type AnnotationKind = 'note' | 'bookmark';

/** `annotations-api` 契约的响应项。 */
export interface AnnotationItem {
  id: string;
  reportId: string;
  blockId: string;
  kind: AnnotationKind;
  quote: string | null;
  body: string | null;
  createdAt: string;
}

/** 组件内文案（见文件头"文案"一节：只被懒加载 chunk 读取）。 */
const COPY = {
  label: '批注与书签',
  countUnit: '条',
  addNote: '添加批注',
  addBookmark: '添加书签',
  notePlaceholder: '写下你对这一段的批注…',
  save: '保存',
  cancel: '取消',
  edit: '编辑批注',
  remove: '删除批注',
  jump: '跳到该段落',
  noteBadge: '批注',
  bookmarkBadge: '书签',
  denied: '无法访问该批注',
  error: '批注操作失败，请稍后重试',
  bookmarkBody: '书签',
} as const;

type DockStatus = 'loading' | 'ready' | 'hidden';

function isAnnotationKind(value: unknown): value is AnnotationKind {
  return value === 'note' || value === 'bookmark';
}

/** 只保留形状合法的行：服务端多给一个字段不该让整块 UI 崩掉。 */
function normalizeItems(payload: unknown): AnnotationItem[] {
  if (!payload || typeof payload !== 'object') return [];
  const raw = (payload as { items?: unknown }).items;
  if (!Array.isArray(raw)) return [];
  return raw.filter(
    (item): item is AnnotationItem =>
      Boolean(item) &&
      typeof (item as AnnotationItem).id === 'string' &&
      typeof (item as AnnotationItem).blockId === 'string' &&
      isAnnotationKind((item as AnnotationItem).kind),
  );
}

/** 失败信息：401/403/404 都说"无法访问"，其余用服务端消息，绝不泄露存在性差异。 */
function messageOf(error: unknown): string {
  if (error instanceof ApiError) {
    if (error.status === 401 || error.status === 403 || error.status === 404) {
      return COPY.denied;
    }
    if (error.status === 400 || error.status === 422) return error.message;
  }
  return COPY.error;
}

export interface AnnotationDockProps {
  reportId: string;
  activeBlockId?: string | null;
  onJumpToBlock?: (blockId: string) => void;
}

export function AnnotationDock(props: AnnotationDockProps) {
  const { reportId, activeBlockId = null, onJumpToBlock } = props;
  const [items, setItems] = useState<AnnotationItem[]>([]);
  const [status, setStatus] = useState<DockStatus>('loading');
  const [composing, setComposing] = useState(false);
  const [draft, setDraft] = useState('');
  const [editingId, setEditingId] = useState<string | null>(null);
  const [editDraft, setEditDraft] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    setStatus('loading');
    setItems([]);
    setError(null);
    setComposing(false);
    setEditingId(null);
    request<{ items: AnnotationItem[] }>(
      `/reports/${encodeURIComponent(reportId)}/annotations`,
    )
      .then((payload) => {
        if (cancelled) return;
        setItems(normalizeItems(payload));
        setStatus('ready');
      })
      .catch(() => {
        // 401 / 404 / 网络错误：看不见就是没有（见文件头"看不见就等于没有"）。
        if (!cancelled) setStatus('hidden');
      });
    return () => {
      cancelled = true;
    };
  }, [reportId]);

  const createAnnotation = useCallback(
    async (kind: AnnotationKind, body: string | undefined) => {
      if (!activeBlockId) return;
      setBusy(true);
      setError(null);
      try {
        const created = await request<AnnotationItem>(
          `/reports/${encodeURIComponent(reportId)}/annotations`,
          { method: 'POST', body: { blockId: activeBlockId, kind, body } },
        );
        setItems((previous) => [...previous, created]);
        setDraft('');
        setComposing(false);
      } catch (failure) {
        setError(messageOf(failure));
      } finally {
        setBusy(false);
      }
    },
    [activeBlockId, reportId],
  );

  const submitNote = useCallback(() => {
    const text = draft.trim();
    if (!text) return;
    void createAnnotation('note', text);
  }, [createAnnotation, draft]);

  const submitBookmark = useCallback(() => {
    void createAnnotation('bookmark', undefined);
  }, [createAnnotation]);

  const startEdit = useCallback((item: AnnotationItem) => {
    setEditingId(item.id);
    setEditDraft(item.body ?? '');
    setError(null);
  }, []);

  const saveEdit = useCallback(
    async (item: AnnotationItem) => {
      const text = editDraft.trim();
      if (item.kind === 'note' && !text) return;
      setBusy(true);
      setError(null);
      try {
        const updated = await request<AnnotationItem>(
          `/annotations/${encodeURIComponent(item.id)}`,
          { method: 'PATCH', body: { body: text } },
        );
        setItems((previous) => previous.map((row) => (row.id === item.id ? updated : row)));
        setEditingId(null);
      } catch (failure) {
        setError(messageOf(failure));
      } finally {
        setBusy(false);
      }
    },
    [editDraft],
  );

  const removeItem = useCallback(async (item: AnnotationItem) => {
    setBusy(true);
    setError(null);
    try {
      await request<void>(`/annotations/${encodeURIComponent(item.id)}`, {
        method: 'DELETE',
      });
      setItems((previous) => previous.filter((row) => row.id !== item.id));
    } catch (failure) {
      setError(messageOf(failure));
    } finally {
      setBusy(false);
    }
  }, []);

  if (status !== 'ready') return null;
  if (items.length === 0 && !activeBlockId) return null;

  return (
    <aside
      data-testid="annotation-dock"
      data-print="hide"
      aria-label={COPY.label}
      className="mx-auto mt-4 max-w-[var(--report-max-width,820px)] rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/60 px-4 py-3 text-sm"
    >
      <header className="flex items-center justify-between gap-2">
        <span className="font-medium text-[var(--fg-primary)]">{COPY.label}</span>
        <span
          data-testid="annotation-count"
          className="text-xs text-[var(--fg-muted)]"
        >
          {`${items.length} ${COPY.countUnit}`}
        </span>
      </header>

      {activeBlockId ? (
        <div data-testid="annotation-composer" className="mt-3 flex flex-wrap gap-2">
          <button
            type="button"
            data-testid="annotation-add-note"
            disabled={busy}
            onClick={() => setComposing((open) => !open)}
            className="inline-flex items-center gap-1 rounded-full border border-[var(--border-subtle)] px-3 py-1 text-xs text-[var(--fg-primary)]"
          >
            <MessageSquarePlus className="size-3.5" aria-hidden="true" />
            {COPY.addNote}
          </button>
          <button
            type="button"
            data-testid="annotation-add-bookmark"
            disabled={busy}
            onClick={submitBookmark}
            className="inline-flex items-center gap-1 rounded-full border border-[var(--border-subtle)] px-3 py-1 text-xs text-[var(--fg-primary)]"
          >
            <Bookmark className="size-3.5" aria-hidden="true" />
            {COPY.addBookmark}
          </button>
          {composing ? (
            <div className="mt-2 flex w-full flex-col gap-2">
              <textarea
                data-testid="annotation-draft"
                aria-label={COPY.addNote}
                value={draft}
                onChange={(event) => setDraft(event.target.value)}
                rows={2}
                maxLength={4000}
                placeholder={COPY.notePlaceholder}
                className="w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] px-2 py-1 text-sm"
              />
              <div className="flex gap-2">
                <button
                  type="button"
                  data-testid="annotation-save"
                  disabled={busy || !draft.trim()}
                  onClick={submitNote}
                  className="rounded-full bg-[var(--accent)] px-3 py-1 text-xs font-medium text-[var(--bg-surface-1)] disabled:opacity-50"
                >
                  {COPY.save}
                </button>
                <button
                  type="button"
                  data-testid="annotation-cancel"
                  disabled={busy}
                  onClick={() => setComposing(false)}
                  className="rounded-full border border-[var(--border-subtle)] px-3 py-1 text-xs"
                >
                  {COPY.cancel}
                </button>
              </div>
            </div>
          ) : null}
        </div>
      ) : null}

      {error ? (
        <p data-testid="annotation-error" role="alert" className="mt-2 text-xs text-[var(--fg-danger,#e5534b)]">
          {error}
        </p>
      ) : null}

      <ul data-testid="annotation-list" className="mt-3 space-y-2">
        {items.map((item) => (
          <li
            key={item.id}
            data-testid={`annotation-item-${item.kind}`}
            data-annotation-id={item.id}
            className="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] px-3 py-2"
          >
            <div className="flex items-center justify-between gap-2">
              <button
                type="button"
                data-testid={`annotation-jump-${item.id}`}
                aria-label={`${COPY.jump} ${item.blockId}`}
                onClick={() => onJumpToBlock?.(item.blockId)}
                className="inline-flex items-center gap-1 text-xs text-[var(--accent)]"
              >
                {item.kind === 'bookmark' ? (
                  <Bookmark className="size-3.5" aria-hidden="true" />
                ) : (
                  <MessageSquarePlus className="size-3.5" aria-hidden="true" />
                )}
                <span>{item.kind === 'bookmark' ? COPY.bookmarkBadge : COPY.noteBadge}</span>
                <span className="text-[var(--fg-muted)]">{item.blockId}</span>
              </button>
              <div className="flex items-center gap-1">
                <button
                  type="button"
                  data-testid={`annotation-edit-${item.id}`}
                  aria-label={COPY.edit}
                  disabled={busy}
                  onClick={() => startEdit(item)}
                  className="rounded p-1 text-[var(--fg-muted)]"
                >
                  <Pencil className="size-3.5" aria-hidden="true" />
                </button>
                <button
                  type="button"
                  data-testid={`annotation-delete-${item.id}`}
                  aria-label={COPY.remove}
                  disabled={busy}
                  onClick={() => void removeItem(item)}
                  className="rounded p-1 text-[var(--fg-muted)]"
                >
                  <Trash2 className="size-3.5" aria-hidden="true" />
                </button>
              </div>
            </div>

            {editingId === item.id ? (
              <div className="mt-2 flex flex-col gap-2">
                <textarea
                  data-testid={`annotation-edit-draft-${item.id}`}
                  aria-label={COPY.edit}
                  value={editDraft}
                  onChange={(event) => setEditDraft(event.target.value)}
                  rows={2}
                  maxLength={4000}
                  className="w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] px-2 py-1 text-sm"
                />
                <div className="flex gap-2">
                  <button
                    type="button"
                    data-testid={`annotation-edit-save-${item.id}`}
                    disabled={busy || (item.kind === 'note' && !editDraft.trim())}
                    onClick={() => void saveEdit(item)}
                    className="rounded-full bg-[var(--accent)] px-3 py-1 text-xs font-medium text-[var(--bg-surface-1)] disabled:opacity-50"
                  >
                    {COPY.save}
                  </button>
                  <button
                    type="button"
                    data-testid={`annotation-edit-cancel-${item.id}`}
                    disabled={busy}
                    onClick={() => setEditingId(null)}
                    className="rounded-full border border-[var(--border-subtle)] px-3 py-1 text-xs"
                  >
                    {COPY.cancel}
                  </button>
                </div>
              </div>
            ) : (
              <p data-testid={`annotation-body-${item.id}`} className="mt-1 whitespace-pre-wrap text-[var(--fg-primary)]">
                {item.body ?? (item.kind === 'bookmark' ? COPY.bookmarkBody : '')}
              </p>
            )}
          </li>
        ))}
      </ul>
    </aside>
  );
}

export default AnnotationDock;
