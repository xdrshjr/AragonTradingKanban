/**
 * 用户侧计费客户端（spec §28.2.8 / §28.3.1）。
 *
 * 组件**不直接 fetch**（既有约束：`components/*` → `lib/*` → `lib/api.ts` 的 `request` 基座）。
 * 这个文件只被 `components/billing/*` 与 `app/pricing|billing/*` import，因此不会进工作台首屏 chunk。
 *
 * 请求骨架（超时 / Cookie / 401·403 广播 / 错误归一）全部复用 `makeRequest`：
 * 自己写一份 fetch 就会绕开这五件事，尤其是"会话失效"的广播。
 */

import { makeRequest, queryString, type ApiContext } from './api';
import type {
  BillingCreateOrderBody,
  BillingEntitlement,
  BillingOrder,
  BillingOrderCreated,
  BillingOrderList,
  BillingPlanList,
  BillingReceipt,
} from './types';

export function createBillingApi(ctx: ApiContext = {}) {
  const request = makeRequest(ctx);

  return {
    /** 在架套餐目录。**游客可读**（`billing.read` 授予 guest），定价页靠它首屏直出。 */
    plans: () => request<BillingPlanList>('/billing/plans'),

    /** 当前权益。服务端钉了 `Cache-Control: no-store`，买完立刻变。 */
    me: () => request<BillingEntitlement>('/billing/me'),

    orders: (params: { limit?: number; before?: string | null } = {}) =>
      request<BillingOrderList>(
        `/billing/orders${queryString({ limit: params.limit ?? 20, before: params.before })}`,
      ),

    order: (orderId: string) => request<BillingOrder>(`/billing/orders/${encodeURIComponent(orderId)}`),

    /**
     * 下单。请求体里**没有价格字段** —— 金额只从服务端套餐行取（AC-302 的结构性保证），
     * 所以签名里也不给价格留位置。
     */
    createOrder: (body: BillingCreateOrderBody) =>
      request<BillingOrderCreated>('/billing/orders', { method: 'POST', body }),

    /** 模拟支付。通道不是 mock 时服务端回 403 `mock_pay_forbidden`（P0 护栏）。 */
    mockPay: (orderId: string) =>
      request<BillingEntitlement>(`/billing/orders/${encodeURIComponent(orderId)}/mock-pay`, {
        method: 'POST',
      }),

    /** 「我已完成支付」：主动向网关查单，命中后走与 notify 相同的幂等应用路径。 */
    sync: (orderId: string) =>
      request<BillingOrder>(`/billing/orders/${encodeURIComponent(orderId)}/sync`, { method: 'POST' }),

    cancelOrder: (orderId: string) =>
      request<void>(`/billing/orders/${encodeURIComponent(orderId)}/cancel`, { method: 'POST' }),

    receipt: (orderId: string) =>
      request<BillingReceipt>(`/billing/orders/${encodeURIComponent(orderId)}/receipt`),

    cancelSubscription: (reason?: string) =>
      request<BillingEntitlement>('/billing/subscription/cancel', {
        method: 'POST',
        body: { reason: reason ?? null },
      }),

    /** 换套餐：服务端会把"同套餐"改判为续费单（P1-8 ①：避免丢掉整个剩余周期）。 */
    changePlan: (planId: string) =>
      request<BillingOrderCreated>('/billing/subscription/change', { method: 'POST', body: { planId } }),
  };
}

export type BillingApi = ReturnType<typeof createBillingApi>;

/**
 * 收银台支付参数的一次性暂存（评审 I-28-5）。
 *
 * **为什么需要**：`/billing/checkout/[outTradeNo]` 是独立页面，支付参数（`img` /
 * `qrCode` / `payUrl` / `submitFields`）只存在于 `POST /billing/orders` 的响应里。
 * 只靠 RSC 直出是拿不到的（RSC 在**下一次**请求里跑），于是真实支付下收银台会
 * 只剩一个「我已完成支付」按钮 —— 用户根本看不到二维码，也就无从付款。
 *
 * **为什么不用 URL 参数**：`submitFields` 含 `sign`，把它放进地址栏会被写进浏览器
 * 历史、代理日志与 Referer。`sessionStorage` 在标签页关闭后清空，正好匹配"一次性"。
 *
 * 只存这一个 `outTradeNo` 的参数，读完即删，避免旧参数被下一次打开复用。
 */
const CHECKOUT_STASH_PREFIX = 'aragon.billing.checkout:';

export function stashCheckoutParams(created: BillingOrderCreated): void {
  try {
    window.sessionStorage.setItem(
      `${CHECKOUT_STASH_PREFIX}${created.outTradeNo}`,
      JSON.stringify(created),
    );
  } catch {
    // 隐私模式 / 配额满：放弃暂存，收银台降级为"只有订单号 + 我已完成支付"。
  }
}

export function takeCheckoutParams(outTradeNo: string): BillingOrderCreated | null {
  try {
    const key = `${CHECKOUT_STASH_PREFIX}${outTradeNo}`;
    const raw = window.sessionStorage.getItem(key);
    if (!raw) return null;
    window.sessionStorage.removeItem(key);
    const parsed: unknown = JSON.parse(raw);
    return parsed && typeof parsed === 'object' ? (parsed as BillingOrderCreated) : null;
  } catch {
    return null;
  }
}

/** 浏览器实例（Cookie 由浏览器自带）。 */
export const billingApi: BillingApi = createBillingApi({});
