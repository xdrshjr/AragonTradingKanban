/**
 * 管理后台客户端（★Y2(d) / F-23）——只被 `components/admin/*` 与 `app/admin/*` import。
 *
 * 从 `lib/api.ts` 拆出：20 余个 `admin*` 方法与它们的类型不再进入**首屏** chunk。请求骨架
 * （超时 / Cookie / 401·403 广播 / 错误归一）复用 `makeRequest`，凭据面与 `api.ts` 完全一致
 * （AC-206 的扫描同时覆盖这个文件）：这里没有任何服务凭据，身份只来自 Cookie 会话。
 */

import { apiBase, makeRequest, queryString, sseBase, type ApiContext } from './api';
import type { WorkflowHealth } from './workflow/effective';
import type {
  AdminBulkQuotaBody,
  AdminBulkQuotaResult,
  AdminCreateUserBody,
  AdminOverview,
  AdminPatchUserBody,
  AdminQuotaBody,
  AdminQuotaRequest,
  AdminSettings,
  AdminUser,
  AdminUserDetail,
  AdminUserListResponse,
  AdminUserQuery,
  AuditQuery,
  AuditRow,
  InviteCreateBody,
  InviteOut,
  QuotaRequestOut,
  QuotaStatus,
  WatchlistEntry,
} from './types';
import type {
  AssistBody,
  ChatMessage,
  CreateTemplateBody,
  DefaultSummary,
  FindingApplyResponse,
  OpsResponse,
  PlanPreview,
  PublishBody,
  RunKindFilter,
  RunBrief,
  RunTraceResponse,
  StartTrialBody,
  TrialDetail,
  TrialSummary,
  TemplateDetail,
  TemplateList,
  TemplateSummary,
  UsageResponse,
  ValidationReport,
  VersionDetail,
  VersionSummary,
  WorkflowDoc,
  WorkflowOp,
} from './workflow/types';
import type { RoutingChanges, RoutingView, StarterSummary } from './workflow/types.routing';

export function createAdminApi(ctx: ApiContext = {}) {
  const request = makeRequest(ctx);

  return {
        adminOverview: () => request<AdminOverview>('/admin/overview'),

    adminUsers: (params: AdminUserQuery = {}) =>
      request<AdminUserListResponse>(
        `/admin/users${queryString({
          q: params.q,
          role: params.role,
          status: params.status,
          locked: params.locked ? 1 : undefined,
          limit: params.limit ?? 50,
          before: params.before,
        })}`,
      ),

    adminCreateUser: (body: AdminCreateUserBody) =>
      request<{ user: AdminUser; temporaryPassword?: string }>('/admin/users', { method: 'POST', body }),

    adminUser: (userId: string) => request<AdminUserDetail>(`/admin/users/${encodeURIComponent(userId)}`),

    adminPatchUser: (userId: string, body: AdminPatchUserBody) =>
      request<AdminUser>(`/admin/users/${encodeURIComponent(userId)}`, { method: 'PATCH', body }),

    /** 临时密码**只在本响应出现一次**。 */
    adminResetPassword: (userId: string) =>
      request<{ temporaryPassword: string }>(`/admin/users/${encodeURIComponent(userId)}/reset-password`, {
        method: 'POST',
      }),

    adminRevokeSessions: (userId: string) =>
      request<{ revoked: number }>(`/admin/users/${encodeURIComponent(userId)}/revoke-sessions`, {
        method: 'POST',
      }),

    /** ★M52（F-16）：逐条吊销一个会话；§24.5.3 原只有“全部吊销”，后端已在 B-19 补此端点。 */
    adminRevokeSession: (userId: string, sessionId: string) =>
      request<void>(
        `/admin/users/${encodeURIComponent(userId)}/sessions/${encodeURIComponent(sessionId)}`,
        { method: 'DELETE' },
      ),

    adminUnlockUser: (userId: string) =>
      request<void>(`/admin/users/${encodeURIComponent(userId)}/unlock`, { method: 'POST' }),

    adminAdjustQuota: (userId: string, body: AdminQuotaBody) =>
      request<QuotaStatus>(`/admin/users/${encodeURIComponent(userId)}/quota`, { method: 'POST', body }),

    /** `confirm` 必须等于目标用户名（后端也校验，不只靠前端的 type-to-confirm）。 */
    adminDeleteUser: (userId: string, confirm: string) =>
      request<void>(`/admin/users/${encodeURIComponent(userId)}${queryString({ confirm })}`, {
        method: 'DELETE',
      }),

    /** ★Y5(b)：批量赠送/收回额度（两遍制，全成全败；−50..50）。 */
    adminBulkQuota: (body: AdminBulkQuotaBody) =>
      request<AdminBulkQuotaResult>('/admin/users/bulk-quota', { method: 'POST', body }),

    /**
     * ★Y5(a)：CSV 导出的**直链**（浏览器 `<a href download>` 带 Cookie 直取，不经 fetch / 不进内存）。
     * 过滤参数与对应列表接口完全相同；`limit/before` 不适用。
     */
    adminUsersExportUrl: (params: AdminUserQuery = {}) =>
      `${apiBase()}/api/v1/admin/users/export.csv${queryString({
        q: params.q,
        role: params.role,
        status: params.status,
        locked: params.locked ? 1 : undefined,
      })}`,

    adminAuditExportUrl: (params: AuditQuery = {}) =>
      `${apiBase()}/api/v1/admin/audit/export.csv${queryString({
        action: params.action,
        actor: params.actor,
        target: params.target,
        from: params.from,
        to: params.to,
      })}`,

    adminInvites: () => request<{ items: InviteOut[] }>('/admin/invites'),

    adminCreateInvite: (body: InviteCreateBody) => request<InviteOut>('/admin/invites', { method: 'POST', body }),

    adminRevokeInvite: (inviteId: string) =>
      request<void>(`/admin/invites/${encodeURIComponent(inviteId)}`, { method: 'DELETE' }),

    /**
     * 后端的 `status` 只有 `pending | approved | rejected`（M50）；“已处理 / 全部”是前端的并集：
     * 并行取各状态再按处理时间倒序合并（每个状态至多 50 条，足够一屏）。
     */
    adminQuotaRequests: async (
      status: 'pending' | 'approved' | 'rejected' | 'resolved' | 'all' = 'pending',
    ): Promise<{ items: AdminQuotaRequest[]; total: number }> => {
      const fetchOne = (one: 'pending' | 'approved' | 'rejected') =>
        request<{ items: AdminQuotaRequest[]; total: number }>(`/admin/quota-requests?status=${one}`);
      if (status !== 'resolved' && status !== 'all') return fetchOne(status);
      const parts = await Promise.all(
        (status === 'all' ? (['pending', 'approved', 'rejected'] as const) : (['approved', 'rejected'] as const)).map(
          fetchOne,
        ),
      );
      const items = parts
        .flatMap((part) => part.items)
        .sort((a, b) => (b.resolvedAt ?? b.createdAt).localeCompare(a.resolvedAt ?? a.createdAt));
      return { items, total: parts.reduce((sum, part) => sum + part.total, 0) };
    },

    adminResolveQuotaRequest: (
      requestId: string,
      body: { decision: 'approve' | 'reject'; grant?: number; note?: string },
    ) =>
      request<QuotaRequestOut>(`/admin/quota-requests/${encodeURIComponent(requestId)}/resolve`, {
        method: 'POST',
        body,
      }),

    adminAudit: (params: AuditQuery = {}) =>
      request<{ items: AuditRow[]; nextCursor?: string | null }>(
        `/admin/audit${queryString({
          action: params.action,
          actor: params.actor,
          target: params.target,
          from: params.from,
          to: params.to,
          limit: params.limit ?? 50,
          before: params.before,
        })}`,
      ),

    adminSettings: () => request<AdminSettings>('/admin/settings'),

    adminPatchSettings: (body: Partial<AdminSettings>) =>
      request<AdminSettings>('/admin/settings', { method: 'PATCH', body }),

    adminFeatured: () => request<{ items: WatchlistEntry[] }>('/admin/featured-watchlist'),

    adminAddFeatured: (instrumentId: string) =>
      request<{ items: WatchlistEntry[] }>('/admin/featured-watchlist', {
        method: 'POST',
        body: { instrumentId },
      }),

    adminRemoveFeatured: (instrumentId: string) =>
      request<void>(`/admin/featured-watchlist/${encodeURIComponent(instrumentId)}`, { method: 'DELETE' }),

    /** 研究流程（report-workflow-graph §5.1）：只有 `admin.workflow.manage` 能调用，服务端按策略表判定。 */
    workflows: {
      list: (status?: 'archived') =>
        request<TemplateList>(`/admin/workflows${queryString({ status })}`),
      create: (body: CreateTemplateBody) =>
        request<TemplateDetail>('/admin/workflows', { method: 'POST', body }),
      get: (id: string) => request<TemplateDetail>(`/admin/workflows/${encodeURIComponent(id)}`),
      patch: (id: string, body: { name?: string; description?: string }) =>
        request<TemplateSummary>(`/admin/workflows/${encodeURIComponent(id)}`, { method: 'PATCH', body }),
      archive: (id: string) =>
        request<{ status: 'archived' }>(`/admin/workflows/${encodeURIComponent(id)}`, { method: 'DELETE' }),
      ops: (id: string, baseRevision: number, ops: WorkflowOp[]) =>
        request<OpsResponse>(`/admin/workflows/${encodeURIComponent(id)}/ops`, {
          method: 'POST',
          body: { baseRevision, ops },
        }),
      /** 唯一用途：重置损坏的草稿（不是导入功能）。 */
      replaceDraft: (id: string, baseRevision: number, doc: WorkflowDoc) =>
        request<OpsResponse>(`/admin/workflows/${encodeURIComponent(id)}/draft`, {
          method: 'PUT',
          body: { baseRevision, doc },
        }),
      validate: (id: string, doc?: WorkflowDoc) =>
        request<ValidationReport>(`/admin/workflows/${encodeURIComponent(id)}/validate`, {
          method: 'POST',
          body: doc ? { doc } : {},
        }),
      preview: (id: string) => request<PlanPreview>(`/admin/workflows/${encodeURIComponent(id)}/preview`),
      publish: (id: string, body: PublishBody) =>
        request<VersionSummary>(`/admin/workflows/${encodeURIComponent(id)}/publish`, { method: 'POST', body }),
      setDefault: (id: string) =>
        request<{ defaultTemplateId: string; version: number }>(
          `/admin/workflows/${encodeURIComponent(id)}/set-default`,
          { method: 'POST' },
        ),
      versions: (id: string, params: { limit?: number; cursor?: string } = {}) =>
        request<{ items: VersionSummary[]; next: string | null }>(
          `/admin/workflows/${encodeURIComponent(id)}/versions${queryString({ limit: params.limit, cursor: params.cursor })}`,
        ),
      version: (id: string, version: number) =>
        request<VersionDetail>(`/admin/workflows/${encodeURIComponent(id)}/versions/${version}`),
      restore: (id: string, version: number) =>
        request<{ revision: number }>(
          `/admin/workflows/${encodeURIComponent(id)}/versions/${version}/restore`,
          { method: 'POST' },
        ),
      rollback: (id: string, version: number, changeNote?: string) =>
        request<VersionSummary>(`/admin/workflows/${encodeURIComponent(id)}/versions/${version}/rollback`, {
          method: 'POST',
          body: changeNote ? { changeNote } : {},
        }),
      usage: (id: string, days = 30) =>
        request<UsageResponse>(`/admin/workflows/${encodeURIComponent(id)}/usage${queryString({ days })}`),
      setEnabled: (enabled: boolean) =>
        request<{ enabled: boolean }>('/admin/workflows/enabled', { method: 'PUT', body: { enabled } }),
      defaultSummary: () => request<DefaultSummary>('/admin/workflows/default-summary'),
      /** 迭代 3（§11.3.7）：四问四答健康卡，服务端一次聚合（C-V10）。 */
      health: () => request<WorkflowHealth>('/admin/workflows/health'),
      // ── 迭代 2 · 模板库与市场路由（§10.5.1）──
      starters: () => request<{ items: StarterSummary[] }>('/admin/workflows/starters'),
      routing: () => request<RoutingView>('/admin/workflows/routing'),
      setRouting: (changes: RoutingChanges) =>
        request<RoutingView>('/admin/workflows/routing', { method: 'PUT', body: changes }),
      assist: (id: string, body: AssistBody) =>
        request<{ assistId: string }>(`/admin/workflows/${encodeURIComponent(id)}/assist`, {
          method: 'POST',
          body,
        }),
      assistToken: (assistId: string) =>
        request<{ token: string; expiresIn: number }>(
          `/admin/workflows/assists/${encodeURIComponent(assistId)}/events-token`,
          { method: 'POST' },
        ),
      /** SSE 直链：令牌即授权（`useAssistStream` 用它开 EventSource）。 */
      assistEventsUrl: (assistId: string, token: string, after?: number) =>
        `${sseBase()}/api/v1/admin/workflows/assists/${encodeURIComponent(assistId)}/events${queryString({
          token,
          after,
        })}`,
      assistCancel: (assistId: string) =>
        request<{ status: string }>(`/admin/workflows/assists/${encodeURIComponent(assistId)}/cancel`, {
          method: 'POST',
        }),
      chat: (id: string) =>
        request<{ items: ChatMessage[] }>(`/admin/workflows/${encodeURIComponent(id)}/chat`),
      clearChat: (id: string) =>
        request<void>(`/admin/workflows/${encodeURIComponent(id)}/chat`, { method: 'DELETE' }),
      // ── 迭代 2 · 试运行 / 运行记录 / 回放（§10.5.1）──
      startTrial: (id: string, body: StartTrialBody) =>
        request<{ trialId: string; runId: string }>(`/admin/workflows/${encodeURIComponent(id)}/trials`, {
          method: 'POST',
          body,
        }),
      trials: (id: string, limit = 20) =>
        request<{ items: TrialSummary[] }>(`/admin/workflows/${encodeURIComponent(id)}/trials${queryString({ limit })}`),
      trial: (trialId: string) => request<TrialDetail>(`/admin/workflows/trials/${encodeURIComponent(trialId)}`),
      runs: (id: string, params: { kind?: RunKindFilter; limit?: number; cursor?: string } = {}) =>
        request<{ items: RunBrief[]; next: string | null }>(
          `/admin/workflows/${encodeURIComponent(id)}/runs${queryString({ kind: params.kind, limit: params.limit, cursor: params.cursor })}`,
        ),
      runTrace: (runId: string) =>
        request<RunTraceResponse>(`/admin/workflows/runs/${encodeURIComponent(runId)}/trace`),
      /** 评审建议的采纳：服务端对**当前**草稿重放；响应带盖章后的 `ops`（RW2-7）。 */
      applyFinding: (id: string, messageId: number, findingId: string) =>
        request<FindingApplyResponse>(
          `/admin/workflows/${encodeURIComponent(id)}/findings/${messageId}/${encodeURIComponent(findingId)}/apply`,
          { method: 'POST' },
        ),
      dismissFinding: (id: string, messageId: number, findingId: string) =>
        request<{ state: 'dismissed' }>(
          `/admin/workflows/${encodeURIComponent(id)}/findings/${messageId}/${encodeURIComponent(findingId)}/dismiss`,
          { method: 'POST' },
        ),
    },
  };
}

export type AdminApi = ReturnType<typeof createAdminApi>;

export const adminApi: AdminApi = createAdminApi({});
