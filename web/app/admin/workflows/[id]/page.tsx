import type { Metadata } from 'next';

import { WorkflowPermissionGate } from '@/components/admin/WorkflowGuard';
import { WorkflowEditorLoader } from '@/components/workflow/WorkflowEditorLoader';
import { copyAdmin } from '@/lib/copy.admin';

export const metadata: Metadata = { title: copyAdmin.nav.workflows };

/**
 * 编辑器页壳：`AdminShell` 按路径判定全出血；数据与交互全部在客户端组件里。
 *
 * §11.3.4：缺 `admin.workflow.manage` 时渲染拒绝态（说明权限键 + 回 `/admin` 的出口），
 * 不是 `redirect()`、也不是白屏。
 */
export default async function AdminWorkflowEditorPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  return (
    <WorkflowPermissionGate>
      <WorkflowEditorLoader templateId={id} />
    </WorkflowPermissionGate>
  );
}
