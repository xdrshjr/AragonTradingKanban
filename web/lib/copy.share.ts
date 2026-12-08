/**
 * 分享（复制链接）的**首屏**文案（缺陷 1 / spec §3.1.7）。
 *
 * 独立成域的理由和 `copy.authPages.ts` 一样：分享自带多条文案，
 * 而 `web/lib/copy.ts` 已 800/800 行，塞进去必然越线（`CLAUDE.md` §二）。
 *
 * 分层（评审 R-1：能延后的全都延后）：这里只放**按钮本身**要用的三句；
 * 退路对话框的三句在 `copy.share.dialog.ts`，随 `next/dynamic` 一起下载。
 */

export const copyShare = {
  /** 按钮的可访问名（**必须含「分享」二字**，线上验收与 AC-SH-6 都只认这个）。 */
  ariaLabel: '分享 {title} v{version}（复制链接）',
  /** 复制成功后的播报（`aria-live` + toast 同一句，不靠颜色）。 */
  copied: '已复制分享链接',
  /** 键盘路径（`L` 键）与报告库行没有浮层容器，退路就是这行 toast。 */
  failed: '复制失败：请在行内链接上长按，或用 Ctrl+C 手动复制',
} as const;
