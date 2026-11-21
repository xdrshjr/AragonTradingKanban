/** 画布节点的 `data` 载荷：把文档节点与派生展示信息一起交给 xyflow（只读，写入走 store）。 */

import type { HeatEntry } from '@/lib/workflow/store';
import type { GhostKind } from '@/lib/workflow/previewModel';
import type { NodeDecoration } from '@/lib/workflow/replayModel';
import type { WorkflowNode } from '@/lib/workflow/types';

export interface FlowNodeData extends Record<string, unknown> {
  node: WorkflowNode;
  /** `S1` / `G1`；start/end/note 无键。 */
  planKey: string | null;
  errors: number;
  warnings: number;
  /** AI 变更高亮（脉冲在 reduced-motion 下关闭）。 */
  highlighted: boolean;
  readOnly: boolean;
  /** 效果看板的步骤热力（未开启时缺省）。 */
  heat?: HeatEntry;
  /** 评审建议预览的幽灵态（未预览时缺省）。 */
  ghost?: GhostKind;
  /** 回放：该节点在这次运行里的最终状态（未回放时缺省）。 */
  replay?: NodeDecoration;
}

export const ROLE_TONE: Record<string, string> = {
  data: 'var(--info)',
  analysis: 'var(--accent)',
  synthesis: 'var(--warn)',
  review: 'var(--danger)',
  custom: 'var(--text-tertiary)',
};
