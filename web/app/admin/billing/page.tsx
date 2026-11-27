import type { Metadata } from 'next';

import { AdminBillingShell } from '@/components/billing/AdminBillingShell';
import { copyBillingAdmin } from '@/lib/copy.billing';

/**
 * `/admin/billing` 后台计费页（`spec §28.2.9`，五个页签）。
 *
 * 与其它 `/admin/*` 页面一样只做装配：服务端守卫在 `app/admin/layout.tsx`
 * （`admin.overview.read`），逐路由授权在策略表（`admin.billing.manage` /
 * 网关设置那条是 `billing.gateway.manage`，仅 root）。
 *
 * 页签的裁剪在客户端（`useCan`）只是体验层：`admin` 看不到「网关设置」，
 * 但就算他手工打 URL，服务端也会 403 —— 那才是控制点。
 */
export const metadata: Metadata = { title: copyBillingAdmin.title };

export default function AdminBillingPage() {
  return <AdminBillingShell />;
}
