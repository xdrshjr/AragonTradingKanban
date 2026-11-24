/**
 * 微信内置浏览器访问拦截的**纯函数与常量**（spec §27.3.3 / §27.5.3）。
 *
 * 这个文件刻意零依赖（只依赖 `safeNext`），因为它被三处同时引用：
 *   1. `web/middleware.ts`（边缘运行时：只允许零网络的判定）；
 *   2. `web/app/blocked/wechat/page.tsx` 与 `.../release/route.ts`（RSC 与 Route Handler）；
 *   3. node 侧单测（`web/tests/wechat-guard.test.ts`）。
 *
 * 头名与 Cookie 名放这里而**不是** `web/middleware.ts`：`web/public/sw.js` 是被静态托管的
 * 纯 JS，永远不可能 import 一个 TS 常量，所以"共用一个头名"只能靠测试断言
 * （`sw-isolation.test.ts` 比对两边）；把常量留在中间件入口里既不能让 SW 共享，
 * 又多出一个不必要的导出面（评审 P2-1）。
 */

import { safeNext } from './safeNext';

/** 微信内置浏览器的 UA 令牌（小写比较）。 */
const WECHAT_UA_TOKEN = 'micromessenger';
/** 企业微信的 UA 令牌：同时含 MicroMessenger，必须先排除（§27.3.3 D-6）。 */
const ENTERPRISE_WECHAT_UA_TOKEN = 'wxwork';

/** 被拦下之后统一落到这一条路由；中间件、拦截页、放行路由共用一个常量，禁止各写一份字面量。 */
export const WECHAT_BLOCK_PATH = '/blocked/wechat';
/** ★v2 修订（P0-1）：开关关闭时的放行入口（Route Handler，见 §27.3.4b / D-11）。 */
export const WECHAT_RELEASE_PATH = '/blocked/wechat/release';
/** 被拦下的响应打这个头，SW 见到就不入缓存（D-8）。 */
export const GUARD_HEADER = 'X-Aragon-Guard';
export const GUARD_WECHAT = 'wechat';
/** ★v2 修订（P0-1）：放行 Cookie 的名与有效期（D-11）。值 = 签发时刻的 epoch 秒。 */
export const GUARD_PASS_COOKIE = 'wxguard_pass';
export const GUARD_PASS_TTL_SEC = 60;

/** 通行 Cookie 只接受 1–12 位十进制数字：足够放下 epoch 秒，又排除负号/小数点/科学计数法。 */
const GUARD_PASS_PATTERN = /^\d{1,12}$/;
/** 允许的时钟漂移：未来 30 秒之内仍算新鲜，再远就是伪造（`999999999999` 是永久通行证）。 */
const GUARD_PASS_FUTURE_SKEW_SEC = 30;

/**
 * 这个 UA 是不是"微信内置浏览器"？
 *
 * 只做小写子串判定，故意不解析版本号：微信 6.x / 7.x / 8.x 都带 `MicroMessenger`，
 * 而任何"版本区间"都只会在下一次微信升级后变成 bug。企业微信（`wxwork`）同时含
 * `MicroMessenger`，必须先排除——那是办公场景，误伤代价高（D-6 / Q-1）。
 *
 * 空 UA 一律 false：不可判定不等于"是微信"，否则监控、预检与 `curl` 全被自己的拦截打死。
 *
 * @param userAgent 请求的 `user-agent` 头（可能缺失）。
 * @returns 是否应把这次页面访问拦下来。
 */
export function isWeChatWebView(userAgent: string | null | undefined): boolean {
  if (!userAgent) return false;
  const ua = userAgent.toLowerCase();
  if (!ua.includes(WECHAT_UA_TOKEN)) return false;
  return !ua.includes(ENTERPRISE_WECHAT_UA_TOKEN);
}

/**
 * 只取路径部分（`?` 之后是查询串）。自环判定只看路径：`/blocked/wechat?from=/x`
 * 与 `/blocked/wechat` 是**同一个页面**，只比较整串会漏掉前者。
 */
function pathnameOf(path: string): string {
  const cut = path.indexOf('?');
  return cut === -1 ? path : path.slice(0, cut);
}

/**
 * 拦截页要跳回哪里：`?from=` 只带 pathname（D-7），且必须挡住"跳回自己"的死循环。
 *
 * 复用 `safeNext()`（`web/lib/safeNext.ts`）而不是另写一套校验：开放重定向的口径只能有一份。
 * `from` 落到"拦截页自己"或"放行页自己"都等于跳回自己，一律收敛到首页——否则开关关闭后
 * 就是 `ERR_TOO_MANY_REDIRECTS`（AC-WX-8 / AC-WX-21）。这只是**第二道**保险；
 * 真正的终止机制是中间件的通行 Cookie。
 *
 * 自环判定按**路径**而不是整串：`from=/blocked/wechat?from=/x`（手拼的 URL 就能造出来）
 * 与 `/blocked/wechat` 是同一个页面，只比整串会漏掉它 —— 开关关闭时那条 URL 会走进
 * `拦截页 → release → 拦截页` 的永久环（终评 RV-2）。
 *
 * @param from 请求里的 `?from=`（可能缺失、可能是数组）。
 * @returns 站内相对路径，永不指向拦截页自身。
 */
export function blockedReturnPath(from: string | string[] | null | undefined): string {
  const next = safeNext(from, '/');
  // 与 `middleware.ts::isProtected` 同一个写法：精确匹配或"前缀 + 边界"，避免
  // `/blocked/wechat-notes` 这类无关路径被误判成自环。
  const pathname = pathnameOf(next);
  const isSelfLoop =
    pathname === WECHAT_BLOCK_PATH ||
    pathname === WECHAT_RELEASE_PATH ||
    pathname.startsWith(`${WECHAT_RELEASE_PATH}/`);
  return isSelfLoop ? '/' : next;
}

/**
 * ★v2 修订（P0-1 / D-11）：这份通行 Cookie 还新鲜吗？
 *
 * 值是签发时刻的 **epoch 秒**（十进制字符串）。四类输入一律判"不新鲜"，宁可多拦一次：
 * 空值 / 非纯数字（含负号、小数点、科学计数法）/ 超过 60 秒 / 未来时间超过 30 秒。
 * 纯算术、零网络，因此可以在中间件里用。
 *
 * @param value `wxguard_pass` 的原始值。
 * @param nowMs 当前时间毫秒（默认 `Date.now()`，测试可注入）。
 * @returns 是否放行这一次请求。
 */
export function isGuardPassFresh(value: string | null | undefined, nowMs: number = Date.now()): boolean {
  if (!value || !GUARD_PASS_PATTERN.test(value)) return false;
  const ageSec = nowMs / 1000 - Number(value);
  return ageSec >= -GUARD_PASS_FUTURE_SKEW_SEC && ageSec < GUARD_PASS_TTL_SEC;
}

/**
 * ★v2 修订（P0-1）：签发值。抽成纯函数是为了让单测不必构造 Response / CookieJar。
 *
 * @param nowMs 当前时间毫秒（默认 `Date.now()`）。
 * @returns epoch 秒的十进制字符串。
 */
export function guardPassValue(nowMs: number = Date.now()): string {
  return String(Math.floor(nowMs / 1000));
}
