import 'server-only';

import { apiBase } from './api';
// ★v2 修订（P1-5）：出参类型是 HTTP 契约，唯一真源在 `web/lib/types.ts`
// （镜像 `api/app/schemas/site.py`），这里只做 `import type`。
import type { SiteGuard } from './types';

/**
 * 微信拦截开关的服务端读取（spec §27.3.5 / D-5）。
 *
 * 为什么不在中间件里读：中间件的既有自我约束是「只做两件**无需网络**的事」
 * （`web/middleware.ts` 顶部注释），在那里查库/查 API 会让每个页面请求多一跳，
 * 且 API 抖动会同时拖慢微信与非微信访客（D-1 / R-5）。
 *
 * 为什么是**进程内**缓存而不是 `unstable_cache` / Next Data Cache：Data Cache 以 URL 为键、
 * 跨进程共享，而这里要的是"最多 5 秒陈旧"的粗粒度，一个模块级字段就够，且测试里不必打桩。
 * Next standalone 由单个 `node server.js` 承载，所以进程内缓存即全站缓存（R-6）。
 */

/** 拦截页是微信用户看到的那一屏，绝不能挂在网络等待上（根布局的 `/me` 已经要 2.5 s）。 */
const REQUEST_TIMEOUT_MS = 1500;
/** 端点没给可用的 `ttlSec` 时的兜底缓存秒数。 */
const FALLBACK_TTL_SEC = 5;
/** 读不到开关时的缓存时长：避免 API 抖动期间每个请求都去撞一个挂掉的端点。 */
const FAILURE_TTL_SEC = 30;
/** 端点给的 `ttlSec` 在这个区间内夹紧，防止服务端一个错值变成"永久缓存"。 */
const MIN_TTL_SEC = 1;
const MAX_TTL_SEC = 60;
/** 同一条 warn 最多 60 秒打一次（否则日志会被微信流量刷满）。 */
const WARN_INTERVAL_MS = 60_000;

let cached: { value: SiteGuard; expiresAt: number } | null = null;
let lastWarnAt = 0;

/** 读一次开关（`cache:'no-store'`，不经 Next Data Cache）。失败抛错，由调用方决定兜底。 */
async function fetchSiteGuard(): Promise<SiteGuard> {
  const response = await fetch(`${apiBase()}/api/v1/site/guard`, {
    cache: 'no-store',
    headers: { accept: 'application/json' },
    signal: AbortSignal.timeout(REQUEST_TIMEOUT_MS),
  });
  if (!response.ok) throw new Error(`site guard ${response.status}`);
  const data: unknown = await response.json();
  const record = data as Partial<SiteGuard> | null;
  if (!record || typeof record.wechatBlockEnabled !== 'boolean') {
    // 形状不对 = 读不到（fail-closed），与网络失败同一条路。
    throw new Error('site guard: unexpected payload');
  }
  const rawTtl = record.ttlSec;
  const ttlSec =
    typeof rawTtl === 'number' && Number.isFinite(rawTtl) && rawTtl > 0
      ? Math.min(Math.max(Math.round(rawTtl), MIN_TTL_SEC), MAX_TTL_SEC)
      : FALLBACK_TTL_SEC;
  return {
    wechatBlockEnabled: record.wechatBlockEnabled,
    ttlSec,
    forcedAllow: record.forcedAllow === true,
  };
}

/**
 * 微信拦截开关的**有效值**（D-5）。
 *
 * 失败策略：有旧值就用旧值（哪怕已过期——"最后一次知道的答案"比"猜"好），没有旧值则返回
 * `wechatBlockEnabled: true`。**fail-closed 是刻意的**：这个开关的存在意义就是拦住，API 抖动
 * 时放行等于承诺失效；而"读不到开关"并不构成可用性事故——API 挂了微信用户本来也看不到内容。
 *
 * ★v2 修订（P1-1）：**失败值同样进缓存**（`FAILURE_TTL_SEC` = 30 秒）。否则 API 挂掉期间
 * 每次渲染都要再吃一次 1.5 s 超时；缓存失败值之后，抖动期的行为是「30 秒内一次超时 +
 * 其余瞬间返回」。
 *
 * @returns 叠加运维兜底（`forcedAllow`）之后的有效值。
 */
export async function siteGuard(): Promise<SiteGuard> {
  const now = Date.now();
  if (cached && cached.expiresAt > now) return cached.value;
  try {
    const value = await fetchSiteGuard();
    cached = { value, expiresAt: now + value.ttlSec * 1000 };
    return value;
  } catch (error) {
    if (cached) return cached.value;
    const fallback: SiteGuard = {
      wechatBlockEnabled: true,
      ttlSec: FAILURE_TTL_SEC,
      forcedAllow: false,
    };
    cached = { value: fallback, expiresAt: now + FAILURE_TTL_SEC * 1000 };
    if (now - lastWarnAt > WARN_INTERVAL_MS) {
      lastWarnAt = now;
      console.warn('[aragon] site guard 不可达，按「开启」处理（30 秒内不再重试）', error);
    }
    return fallback;
  }
}

/** 仅供测试：清空进程内缓存与 warn 节流状态。 */
export function resetSiteGuardCache(): void {
  cached = null;
  lastWarnAt = 0;
}
