/**
 * 分享链接的**唯一**计算实现（缺陷 1 / spec §3.1.1 / §3.1.2 / AC-SH-1~4）。
 *
 * 分享 = 「把当前这份可复现的 URL 交给用户」。全部正确性压在这个纯函数上，按钮只是外壳。
 * 三条硬规则：
 *
 * 1. **永远钉住版本**：即使读者正在看最新版（URL 里没有 `report=`，因为 `syncUrl` 在
 *    等于默认时会删掉它），分享链接也**必须**显式带上 `?report=<当前 id>`。否则
 *    「今天分享出去，明天对方看到的是新版」，落地页那句「分享不变」就是假的。
 * 2. **只合并白名单参数**：`section` / `block` / `view` / `tf` / `win` / `adj` 是报告阅读态
 *    的一部分；`range` 刻意丢掉（它是图表框选，既不是报告身份也不是章节定位）。
 *    未知参数一律不回声——顺带避免把 `?token=` 之类带出去。
 * 3. **路径唯一来源**是 `libraryHref()`。这里**不许**自己拼 `/${symbol}?report=`：
 *    二次编码就是第二个真源。
 *
 * 纯函数：不读 `window`、没有 React、可被 RSC 与单测直接调用。调用方在自己的
 * `onClick` 里把 `window.location` 交进来（水合纪律）。
 */

import { copyShare } from './copy.share';
import { fill } from './copy';
import { libraryHref } from './library';

/** 可从当前 URL 继承到分享链接的参数白名单（顺序即输出顺序）。 */
export const SHARE_PARAMS = ['section', 'block', 'view', 'tf', 'win', 'adj'] as const;

export interface ShareLocation {
  /** `window.location.origin`；拿不到（SSR / 单测）时留空 ⇒ 返回相对链接。 */
  origin?: string | null;
  /** `window.location.search`（含 `?`）。 */
  search?: string | null;
}

export interface ShareTarget {
  symbol: string;
  /** 当前**展示中**的那一版；分享链接永远带着它。 */
  reportId: string;
  /** 省略 ⇒ 纯 `libraryHref()` 相对链接（报告库行用）。 */
  location?: ShareLocation | null;
}

/**
 * 一份报告的可分享链接：`<origin>/{symbol}?report={id}&section=…`。
 *
 * Args:
 *   target: 标的、当前版本 id，以及可选的 `location`（浏览器里应总是给）。
 *
 * Returns:
 *   绝对链接（给了 `origin`）或相对链接（SSR / 单测）。
 */
export function shareHref(target: ShareTarget): string {
  const base = libraryHref(target.symbol, target.reportId);
  const split = base.indexOf('?');
  const path = split === -1 ? base : base.slice(0, split);
  // 以 `base` 为初始值，**不**从 `location.search` 取 —— 否则 location 里那个
  // 「最新版」的旧 `report` 会与本版打架。
  const params = new URLSearchParams(split === -1 ? '' : base.slice(split + 1));

  const search = target.location?.search ?? '';
  if (search) {
    const current = new URLSearchParams(search);
    for (const key of SHARE_PARAMS) {
      const value = current.get(key);
      if (value) params.set(key, value);
    }
  }
  // 无条件覆盖：这是本函数存在的主要理由（规则 1）。
  params.set('report', target.reportId);

  const query = params.toString();
  const href = query ? `${path}?${query}` : path;
  const origin = target.location?.origin;
  return origin ? `${origin}${href}` : href;
}

/** 按钮的可访问名：`分享 <标题> v<版本>（复制链接）` —— 文案来自 `copy.share`。 */
export function shareTitle(title: string, version: number): string {
  return fill(copyShare.ariaLabel, { title, version });
}
