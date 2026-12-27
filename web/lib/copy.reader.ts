/**
 * 阅读交互文案（WP reading：查找 / 排版偏好 / 位置记忆 / 选中追问）。
 *
 * 为什么不写进 `lib/copy.ts`：那份文件已经贴着 800 行上限
 * （`web/tests/trust-percent.test.ts` 的 AC-SH-9 守着），而且本组文案只被
 * `next/dynamic` 懒加载的新组件读取 —— 塞进首屏共享的 `copy` 对象等于白付
 * 一份首屏字节（AC-35 / `check-bundle` 250 kB）。
 *
 * 口径：
 * - 查找栏不叫「页面查找」，避免让读者以为浏览器 Ctrl/Cmd+F 被换掉了；
 *   浏览器自带查找照常可用（`ReadingControls` 从不 preventDefault 它）。
 * - 偏好档位用可读的档名（小 / 标准 / 大 / 特大），协议字面量
 *   （`sm` / `md` / …）只出现在 localStorage 里。
 * - 追问入口说的是「选中片段」，不承诺「已提问」——点击只是把片段预填进输入框。
 */
export const readerCopy = {
  controls: {
    barLabel: '阅读工具',
    find: '查找',
    findHint: '在报告正文中查找（Ctrl/⌘+Shift+F）',
    findLabel: '在报告中查找',
    findPlaceholder: '输入关键词…',
    findClose: '关闭查找',
    findPrev: '上一个命中',
    findNext: '下一个命中',
    findCount: '{current}/{total}',
    findCountCapped: '{total}+',
    findEmpty: '无匹配',
    findHintKeys: 'Enter 下一个 · Shift+Enter 上一个 · Esc 关闭',
    prefsLabel: '排版偏好',
    fontSize: '字号',
    lineHeight: '行距',
    width: '正文宽度',
    reset: '恢复默认排版',
  },
  fontSize: { sm: '小', md: '标准', lg: '大', xl: '特大' },
  lineHeight: { compact: '紧凑', normal: '标准', loose: '宽松' },
  width: { narrow: '窄', normal: '标准', wide: '宽' },
  selectionAsk: {
    ask: '追问选中片段',
    askHint: '把选中的正文片段预填到 AI 助手输入框',
    /** 预填草稿的模板：只预填，不代替读者发送。 */
    prefillTemplate: '请结合报告里这一段原文回答我的问题：\n「{snippet}」\n',
  },
  storage: {
    prefsCorrupt: '阅读偏好数据不可用，已回落到默认排版',
    scrollCorrupt: '阅读位置数据不可用，已忽略',
    prefsWriteFailed: '无法保存阅读偏好：',
    scrollWriteFailed: '无法保存阅读位置：',
  },
} as const;

export type ReaderCopy = typeof readerCopy;
