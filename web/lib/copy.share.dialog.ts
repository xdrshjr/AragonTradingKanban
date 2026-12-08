/**
 * 退路对话框的文案（缺陷 1 / spec §3.1.3 / 评审 R-1）。
 *
 * 为什么单独一个文件：这三句话只有**剪贴板不可用、用户真的看到对话框**时才需要。
 * `ShareFromUrlDialog` 是 `next/dynamic` 的，所以把长句放在这里就等于把它们
 * 从首屏 chunk 里挪出去（干净基线实测 255/250，预算本来就已经超了）。
 */

export const copyShareDialog = {
  title: '分享链接',
  /** 剪贴板不可用时的退路说明。 */
  manualHint: '长按或用 Ctrl+C 复制',
  /** 分享出去的是"一份可复现的链接"，不是"一份永久快照"——必须说清边界（R-4）。 */
  persistHint: '对方需要能访问本站；报告被删除后链接会失效',
  close: '关闭',
} as const;
