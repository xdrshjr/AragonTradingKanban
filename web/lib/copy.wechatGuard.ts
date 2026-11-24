/**
 * 微信内置浏览器拦截页的文案（spec §27.3.4 第 5 条）。
 *
 * 为什么单独一个模块而不放进 `lib/copy.ts`：`copy` 整份进首屏 chunk
 * （`web/lib/copy.ts` 里的注释原文说明了这条预算纪律），拦截页文案放进去会白白抬高
 * 首屏预算。这里只被 `/blocked/wechat` 引用，因此只进那一条路由的 chunk（AC-WX-16）。
 */
export const copyWechatGuard = {
  title: '请在浏览器中打开',
  lead: '本站不支持在微信内访问。请用手机或电脑的浏览器打开这个链接。',
  steps: [
    '点击右上角的「···」',
    '选择「在浏览器打开」（iOS 上为「在 Safari 中打开」）',
    '如果仍然打不开，请联系管理员确认访问限制',
  ],
  copy: '复制链接',
  copied: '已复制',
  failed: '复制失败，请长按手动复制',
  note: '此限制由管理员在「系统设置」中开启，用于保证微信内的阅读与操作体验。',
} as const;

export type CopyWechatGuard = typeof copyWechatGuard;
