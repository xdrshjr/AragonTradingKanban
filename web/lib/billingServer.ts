import 'server-only';

import { cookies } from 'next/headers';

import { makeRequest, queryString } from './api';
import type { BillingOrderList, BillingPlanKind, BillingPlanList } from './types';

/** 会话 Cookie 的名字（与后端 `aragon_sid` 一致）。 */
const SESSION_COOKIE = 'aragon_sid';

/**
 * 服务端（RSC）用的**计费**客户端。
 *
 * 为什么不在 `lib/api.ts` 里加 `plans()` / `orders()`：那个文件是 `[symbol]` 工作台的
 * 首屏依赖（`check-bundle.mjs` 的 245 kB 预算只认它），而定价页与收银台是**另一条**路由。
 * 把计费方法塞进 `createApi` 会把它们带进首屏 chunk，顶破预算（P1-5 / R-9 的原始风险）。
 *
 * 因此这里另起一个 `server-only` 模块，只在 `app/pricing/page.tsx` 与
 * `app/billing/checkout/.../page.tsx` 里被 import —— 两条都在自己的路由 chunk 里。
 *
 * 与 `serverApi()` 同样的两件事：
 *
 * * **显式转发会话 Cookie**（RSC 的 fetch 不会自动带浏览器 Cookie）；
 * * 一律 `no-store`（`makeRequest` 在服务端就是这么做的，RV-6：随主体变化的响应不得进 Data Cache）。
 */
export interface BillingServerApi {
  /** `kind` 默认 `plan`：定价页与既有调用点的行为不变；充值页传 `credit`。 */
  plans: (kind?: BillingPlanKind) => Promise<BillingPlanList>;
  orders: (params?: { limit?: number; before?: string | null }) => Promise<BillingOrderList>;
}

export async function billingServerApi(): Promise<BillingServerApi> {
  const jar = await cookies();
  const sid = jar.get(SESSION_COOKIE)?.value;
  const request = makeRequest({ cookie: sid ? `${SESSION_COOKIE}=${sid}` : undefined });
  return {
    plans: (kind: BillingPlanKind = 'plan') =>
      request<BillingPlanList>(`/billing/plans${queryString({ kind })}`),
    orders: (params = {}) =>
      request<BillingOrderList>(
        `/billing/orders${queryString({ limit: params.limit ?? 20, before: params.before })}`,
      ),
  };
}
