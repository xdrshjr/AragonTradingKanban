'use client';

import Link from 'next/link';

import { useCan } from '@/lib/auth';
import { fill } from '@/lib/copy';
import { copyAdmin } from '@/lib/copy.admin';

/** 研究流程域的唯一权限键（导航项与页面守卫共用）。 */
export const WORKFLOW_PERMISSION = 'admin.workflow.manage';

/**
 * 页面级拒绝态（§11.3.4「入口分级而非消失」）。
 *
 * 不用 `redirect()`、不留白屏：说明缺哪个权限，并给一个回 `/admin` 的出口。
 * 这里只做体验层——真正的控制点是服务端策略表（`admin.workflow.manage`）。
 */
export function AdminWorkflowDenied() {
  return (
    <div role="alert" data-testid="admin-workflows-denied" className="mx-auto max-w-[520px] py-8">
      <h1 className="text-[18px] font-semibold tracking-tight text-[var(--text-primary)]">{copyAdmin.nav.workflows}</h1>
      <p className="mt-2 text-[13px] leading-relaxed text-[var(--text-secondary)]">
        {fill(copyAdmin.nav.needsPermission, { permission: WORKFLOW_PERMISSION })}
      </p>
      <Link
        href="/admin"
        className="mt-4 inline-flex h-8 items-center rounded-[var(--radius-sm)] border border-[var(--border-strong)] bg-[var(--bg-surface-2)] px-3 text-[13px] font-medium text-[var(--text-primary)] transition-colors hover:bg-[var(--bg-surface-3)]"
      >
        {copyAdmin.nav.backToAdmin}
      </Link>
    </div>
  );
}

/**
 * 研究流程路由的客户端守卫。
 *
 * 列表页与编辑器页的数据全在客户端组件里取，服务端 `redirect()` 会把没有该权限的
 * `admin` 直接甩出去（入口分级要的是“留在原地、说清原因”），所以门放在客户端：
 * 有权限渲染 `children`，没有权限渲染拒绝态。
 */
export function WorkflowPermissionGate({ children }: { children: React.ReactNode }) {
  if (!useCan(WORKFLOW_PERMISSION)) return <AdminWorkflowDenied />;
  return <>{children}</>;
}
