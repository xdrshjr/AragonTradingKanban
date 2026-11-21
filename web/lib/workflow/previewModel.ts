/**
 * 评审建议的"幽灵预览"（spec §10.3.6.2，AC-W64）：把一条 proposal 的 op **只在客户端内存**里
 * 应用到草稿副本上，画布以叠加态展示——新增节点虚线、删除节点划线、修改节点高亮。
 *
 * 预览绝不写库、也不进撤销栈；`ops.ts` 与 Python 同源 golden 守护，所以预览结果与服务端
 * 最终应用的结构一致。点【应用】才会调用 `applyFinding`。
 */

import { applyOps } from './ops';
import type { WorkflowDoc, WorkflowNode, WorkflowOp } from './types';

export type GhostKind = 'added' | 'removed' | 'changed';

export interface GhostView {
  /** 要显示的文档：预览结果 + 被删除的原节点 / 连线（划线保留，便于看清"删了什么"）。 */
  doc: WorkflowDoc;
  ghosts: Record<string, GhostKind>;
  /** 预览后的文档（不含被删除的原节点）：测试与 AC-W64 的结构相等断言用。 */
  result: WorkflowDoc;
}

function sameContent(a: WorkflowNode, b: WorkflowNode): boolean {
  return a.kind === b.kind && a.title === b.title && JSON.stringify(a.config) === JSON.stringify(b.config);
}

/** 应用失败（预览与草稿已漂移）返回 `null`：UI 据此提示"预览已过期"。 */
export function buildGhostView(doc: WorkflowDoc, ops: readonly WorkflowOp[]): GhostView | null {
  const applied = applyOps(doc, ops);
  if (!applied.ok) return null;
  const result = applied.doc;
  const before = new Map(doc.nodes.map((node) => [node.id, node]));
  const after = new Map(result.nodes.map((node) => [node.id, node]));
  const ghosts: Record<string, GhostKind> = {};
  for (const [id, node] of after) {
    const original = before.get(id);
    if (!original) ghosts[id] = 'added';
    else if (!sameContent(original, node)) ghosts[id] = 'changed';
  }
  const removed = doc.nodes.filter((node) => !after.has(node.id));
  for (const node of removed) ghosts[node.id] = 'removed';
  const shown = new Set([...after.keys(), ...removed.map((node) => node.id)]);
  const keptEdges = new Set(result.edges.map((edge) => edge.id));
  const removedEdges = doc.edges.filter(
    (edge) => !keptEdges.has(edge.id) && shown.has(edge.source) && shown.has(edge.target),
  );
  return {
    doc: { ...result, nodes: [...result.nodes, ...removed], edges: [...result.edges, ...removedEdges] },
    ghosts,
    result,
  };
}
