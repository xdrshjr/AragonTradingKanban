/**
 * 后台计费客户端（spec §28.3.3）。
 *
 * 与 `api.admin.ts` 同样的拆分理由：
 * 只被 `components/admin/*` 与 `app/admin/*` import，所以这 14 个后台方法
 * 不会进工作台首屏 chunk（`check-bundle.mjs` 的 `/[symbol]` 预算只认首屏）。
 *
 * 请求骨架复用 `makeRequest`：超时、Cookie、401/403 广播、错误归一与凭据面完全一致
 * ——这个文件里没有任何服务凭据，身份只来自 Cookie 会话。
 */

import { makeRequest, queryString, type ApiContext } from './api';
import type {
  AdminBillingOrderList,
  AdminBillingOverview,
  AdminBillingPlan,
  AdminBillingPlanBody,
  AdminBillingPlanList,
  AdminBillingPlanPatch,
  AdminBillingSettings,
  AdminBillingSettingsPatch,
  AdminBillingSubscription,
  AdminBillingSubscriptionBody,
  AdminBillingSubscriptionList,
  AdminBillingSubscriptionPatch,
  BillingOrderStatus,
  BillingSubscriptionStatus,
} from './types';

const BASE = '/admin/billing';

export interface AdminBillingListQuery {
  status?: string | null;
  planId?: string | null;
  q?: string | null;
  limit?: number;
  before?: string | null;
}

export function createBillingAdminApi(ctx: ApiContext = {}) {
  const request = makeRequest(ctx);

  return {
    overview: () => request<AdminBillingOverview>(`${BASE}/overview`),

    /* ── 套餐 ───────────────────────────────────────────────────────────── */

    plans: () => request<AdminBillingPlanList>(`${BASE}/plans`),

    createPlan: (body: AdminBillingPlanBody) =>
      request<AdminBillingPlan>(`${BASE}/plans`, { method: 'POST', body }),

    patchPlan: (planId: string, body: AdminBillingPlanPatch) =>
      request<AdminBillingPlan>(`${BASE}/plans/${encodeURIComponent(planId)}`, {
        method: 'PATCH',
        body,
      }),

    /** 恒为**软下架**（`is_active=0`）：历史订单与凭证的快照一字不变（AC-300）。 */
    deletePlan: (planId: string) =>
      request<void>(`${BASE}/plans/${encodeURIComponent(planId)}`, { method: 'DELETE' }),

    /* ── 订阅 ───────────────────────────────────────────────────────────── */

    subscriptions: (params: AdminBillingListQuery = {}) =>
      request<AdminBillingSubscriptionList>(
        `${BASE}/subscriptions${queryString({
          status: params.status,
          planId: params.planId,
          q: params.q,
          limit: params.limit ?? 20,
          before: params.before,
        })}`,
      ),

    createSubscription: (body: AdminBillingSubscriptionBody) =>
      request<AdminBillingSubscription>(`${BASE}/subscriptions`, { method: 'POST', body }),

    patchSubscription: (subscriptionId: string, body: AdminBillingSubscriptionPatch) =>
      request<AdminBillingSubscription>(
        `${BASE}/subscriptions/${encodeURIComponent(subscriptionId)}`,
        { method: 'PATCH', body },
      ),

    cancelSubscription: (subscriptionId: string) =>
      request<void>(`${BASE}/subscriptions/${encodeURIComponent(subscriptionId)}`, {
        method: 'DELETE',
      }),

    /* ── 订单 ───────────────────────────────────────────────────────────── */

    orders: (params: AdminBillingListQuery = {}) =>
      request<AdminBillingOrderList>(
        `${BASE}/orders${queryString({
          status: params.status,
          q: params.q,
          limit: params.limit ?? 20,
          before: params.before,
        })}`,
      ),

    /** 对账兜底：与 `notify`/`sync`/`sweep` 走**同一个** `apply_payment`（P1-12）。 */
    markPaid: (orderId: string) =>
      request(`${BASE}/orders/${encodeURIComponent(orderId)}/mark-paid`, { method: 'POST' }),

    /** 只标记退款 + 撤销权益，**不打款**（§28.9-1）。 */
    refund: (orderId: string, reason?: string) =>
      request(`${BASE}/orders/${encodeURIComponent(orderId)}/refund`, {
        method: 'POST',
        body: { reason: reason ?? null },
      }),

    /* ── 网关设置（root 专属）───────────────────────────────────────────── */

    /** 密钥只回 `zpayKeySet` / `zpayKeyMasked`，**永不回显明文**（D-28-9）。 */
    settings: () => request<AdminBillingSettings>(`${BASE}/settings`),

    /** `zpayKey` 留空 = 保持不变（不是清空）。切真支付缺配置时服务端回 503。 */
    patchSettings: (body: AdminBillingSettingsPatch) =>
      request<AdminBillingSettings>(`${BASE}/settings`, { method: 'PATCH', body }),
  };
}

export type BillingAdminApi = ReturnType<typeof createBillingAdminApi>;

export const billingAdminApi: BillingAdminApi = createBillingAdminApi({});

/* ── 订单/订阅状态的中文与色板（列表与筛选器共用一处）────────────────────── */

export const ORDER_STATUS_TONES: Record<BillingOrderStatus, 'neutral' | 'accent' | 'warn' | 'danger' | 'info'> = {
  created: 'warn',
  pending: 'warn',
  paid: 'accent',
  failed: 'danger',
  expired: 'neutral',
  refunded: 'info',
  closed: 'neutral',
};

export const SUBSCRIPTION_STATUS_TONES: Record<
  BillingSubscriptionStatus,
  'neutral' | 'accent' | 'warn' | 'danger' | 'info'
> = {
  pending: 'warn',
  active: 'accent',
  expired: 'neutral',
  cancelled: 'danger',
  superseded: 'info',
};
