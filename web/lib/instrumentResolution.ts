import 'server-only';

import { cache } from 'react';

import { ApiError } from './api';
import { serverApi } from './serverApi';
import type { Instrument } from './types';

/**
 * ★软 404 · 方案 B″（`docs/diagnoses/soft-404-dynamic-segment/analysis.md`
 * §评审结论 与 §实施过程发现的方案缺陷）。
 *
 * 病根是**判定时刻**而不是判定结果：`web/app/[symbol]/page.tsx` 过去要等一次
 * `api.instrument()` 网络往返才知道标的不存在，而 `[symbol]/loading.tsx` 的骨架早就把
 * HTTP 200 刷出去了，之后再 `notFound()` 只能替换子树、改不了状态码。
 *
 * ⚠️ 必须纠正一个曾经的推断。评审原以为「metadata 结算早于骨架刷出 ⇒ 在
 * `generateMetadata` 里 `notFound()` 就能拿到真 404」，依据是字节偏移
 * `<title>`@1797 < 骨架@3913。修复轮实测反证了它：保留 `[symbol]/loading.tsx` 时，
 * 同一份判定代码仍然返回 200、骨架照旧刷出 —— 判定确实发生了，状态码却没变。
 * 字节偏移只能证明 metadata 产物出现在首字节**之后**，证明不了状态行此刻未提交。
 * **路由级流式边界的有无，才是状态码的必要条件。**
 *
 * 所以 B″ 是三件事的合取，本模块只负责第 1 件：
 * 1. 判定前移，`generateMetadata` 与页面共享同一次往返（本模块，模块顶层 `cache()`）；
 * 2. 删掉 `web/app/[symbol]/loading.tsx`（状态码能变 404 的唯一前提）；
 * 3. 骨架搬成页面内 `<Suspense>` fallback，挂在判定通过之后（首屏不抖动仍保住）。
 *
 * 三分是硬要求（§9.3 反例 2）：把「拿不到 instrument」一律当 404，会让 API 冷启动
 * （实测 6208–9918 ms，超过 `api.ts` 的 8000 ms 上限）里的**真实标的**变成硬 404，
 * 比原来的软 404 更严重。因此只有确定语义的「不存在」才是 `missing`。
 */
export type SymbolResolution =
  | { kind: 'found'; instrument: Instrument }
  | { kind: 'missing' }
  | { kind: 'failed'; error: unknown };

async function resolveInstrumentUncached(symbol: string): Promise<SymbolResolution> {
  let instrumentId: string;
  try {
    instrumentId = decodeURIComponent(symbol);
  } catch {
    // 边界 4：畸形 `%` 序列（URIError）不可能指向真实标的，生产实测 `/100%ZZ` 已被上游
    // 挡成 400；这里按「不存在」处理，而不是按「故障」——它与网络错误没有共同处置方式。
    return { kind: 'missing' };
  }

  // ★X6：服务端实例转发 `aragon_sid` 且一律 `no-store`——`Capabilities` 随主体而异（脱敏），
  // 绝不能进 Next Data Cache 被别的访客复用（RV-6）。
  const api = await serverApi();

  try {
    const response = await api.instrument(instrumentId);
    // 「200 + 空 items」是后端给出的确定语义：该 id 解析不到标的。
    const instrument = response.items[0] ?? null;
    return instrument ? { kind: 'found', instrument } : { kind: 'missing' };
  } catch (error) {
    if (error instanceof ApiError && error.isNotFound) return { kind: 'missing' };
    // 超时 / 5xx / 网络错误：交给调用方抛给 `app/error.tsx`，绝不 404。
    return { kind: 'failed', error };
  }
}

/**
 * `generateMetadata` 与页面渲染共享同一次 `api.instrument()`。
 *
 * `cache()` 必须在模块顶层包裹一次：写在函数体里每次新建，等于没缓存。作用域只限单次
 * 请求，不跨请求复用 —— `serverApi()` 逐请求读 `cookies()`，跨请求复用会把 A 用户的
 * 身份交给 B 用户。
 */
export const resolveInstrument = cache(resolveInstrumentUncached);
