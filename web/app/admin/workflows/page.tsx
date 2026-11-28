import type { Metadata } from 'next';

import { WorkflowPermissionGate } from '@/components/admin/WorkflowGuard';
import { WorkflowListClient } from '@/components/workflow/WorkflowListClient';
import { copyAdmin } from '@/lib/copy.admin';

export const metadata: Metadata = { title: copyAdmin.nav.workflows };

/**
 * §11.3.4「入口分级而非消失」：没有 `admin.workflow.manage` 的人不再是“入口消失”，
 * 但也不能把页面白屏或 `redirect()` 出去——页面级拒绝态说明缺哪个权限（客户端守卫）。
 */
export default function AdminWorkflowsPage() {
  return (
    <WorkflowPermissionGate>
      <WorkflowListClient />
    </WorkflowPermissionGate>
  );
}
