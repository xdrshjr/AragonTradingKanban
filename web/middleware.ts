import { NextResponse, type NextRequest } from 'next/server';

import { safeNext } from '@/lib/safeNext';
import {
  GUARD_HEADER,
  GUARD_PASS_COOKIE,
  GUARD_WECHAT,
  WECHAT_BLOCK_PATH,
  isGuardPassFresh,
  isWeChatWebView,
} from '@/lib/wechat';

/**
 * 边缘中间件（spec §24.3.12 / §24.4.2 / §27.3.3）——只做**无需网络**的事：
 *
 * 1. 给每个页面响应打 `X-Aragon-Viewer: guest|user`，并声明 `Vary: Cookie`。
 *    依据**仅仅是 `aragon_sid` Cookie 是否存在**，不校验有效性（校验要回源，边缘不该做）。
 *    离线 Service Worker 据此决定"这份导航响应能不能落缓存"：只有 `guest` 才缓存，登录态的页面
 *    渲染着用户名与额度，缓存它等于把上一个人的页面交给下一个人（E-11 / AC-204）。
 *    Cookie 存在但已失效时标成 `user`——宁可少缓存，不可错缓存。
 * 2. `/admin`、`/account` 在**没有** Cookie 时直接 307 到 `/login?next=`，省一次服务端渲染。
 *    有 Cookie 但无效的情形由页面自己的服务端校验处理（guest → 重定向 / user → 403 视图）。
 *    **`/arena` 刻意不在这一列**：游客在顶栏看得到「竞技台」，若边缘直接 307 到登录页，
 *    登录页此前对竞技台一字未提（见 `app/arena/page.tsx` 的未登录空态）。现在由页面
 *    自己渲染说明 + 登录引导，登录页再按 `?next=` 给出竞技台专用副标题。
 * 3. ★§27：微信内置浏览器 → **rewrite** 到 `/blocked/wechat`（不是 307、不是 403）。
 *    rewrite 保留一次请求、不制造重定向链、也不会触发微信 webview 自家的"违规内容"错误插页。
 *
 * 授权**不在这里**：中间件看不到会话是否有效，更不知道角色。
 *
 * ★§27 / D-1：**禁止在这个文件里发起任何网络请求。** 开关的读取一律留在 RSC
 * （`web/lib/siteGuard.ts`）；中间件只允许读 `user-agent` 与 Cookie 这两个**免费**的量。
 * 这条自我约束有测试盯着（`web/tests/middleware-wechat.test.ts` 的锚点注释）。
 */

const SESSION_COOKIE_NAME = 'aragon_sid';
const VIEWER_HEADER = 'X-Aragon-Viewer';

/**
 * 无 Cookie 时直接 307 的前缀。**不含 `/arena`**：竞技台对游客要给出可读说明与
 * 登录引导（`/arena` 页面自己的未登录空态），而不是把人丢到没有说明的登录页。
 * 安全边界不受影响：竞技台 API 全部要求 `arena.read`，游客拿不到任何数据。
 */
const PROTECTED_PREFIXES = ['/admin', '/account'];

function isProtected(pathname: string): boolean {
  return PROTECTED_PREFIXES.some((prefix) => pathname === prefix || pathname.startsWith(`${prefix}/`));
}

/**
 * 对外 origin（用于**发给浏览器**的绝对 URL）。
 *
 * ★为什么不能用 `request.nextUrl.clone()`：standalone 模式下 Next 用自身绑定地址
 * （`HOSTNAME=127.0.0.1 PORT=3000`）构造 `nextUrl`，于是 `redirect()` 会把用户送到
 * `https://localhost:3000/login` —— 浏览器解析到**用户自己的**本机端口，页面直接打不开。
 * 生产实测：`/account`、`/admin/*` 全部 307 到 localhost。
 *
 * 反过来 rewrite 不受影响：它是服务端内部跳转，不把 URL 交给浏览器。但**协议**仍必须
 * 纠正为 http（见 `blockWeChat()`），否则 Next 会对着明文端口做 TLS 握手。
 */
function publicOrigin(request: NextRequest): string {
  const forwardedHost = request.headers.get('x-forwarded-host');
  const host = forwardedHost?.split(',')[0]?.trim() || request.headers.get('host');
  if (!host) return request.nextUrl.origin;
  // nginx 的 `proxy_set_header X-Forwarded-Proto $scheme` 给的是 https；
  // 直连本机调试时没有这个头，回落 nextUrl 的协议（http）。
  const proto = request.headers.get('x-forwarded-proto')?.split(',')[0]?.trim();
  return `${proto || request.nextUrl.protocol.replace(':', '')}://${host}`;
}

/** 微信内置浏览器 → rewrite 到拦截页；保留 pathname 作为关掉开关后的落点（query 一律丢掉，D-7）。 */
function blockWeChat(request: NextRequest): NextResponse {
  const target = request.nextUrl.clone();
  target.pathname = WECHAT_BLOCK_PATH;
  target.search = '';
  target.searchParams.set('from', request.nextUrl.pathname);
  // ★必须把协议改回 http：standalone 绑定的是明文 127.0.0.1:3000，而 `nextUrl` 继承
  //   了 nginx 传进来的 https，于是 rewrite 目标变成 `https://localhost:3000/...`。
  //   Next 判定为跨源、改用自代理，对着明文端口做 TLS 握手 ⇒
  //   `EPROTO ... wrong version number` ⇒ 微信用户看到 500 而不是拦截页。
  //   实测（2026-11-27）：wechatBlockEnabled=true 时微信 UA 打开首页返回 500。
  target.protocol = 'http:';

  const response = NextResponse.rewrite(target);
  response.headers.set(GUARD_HEADER, GUARD_WECHAT);
  // 拦截页与"当前是谁"无关，但也不该被任何缓存留住（微信里缓存一屏拦截页是最坏的结果，D-8）。
  response.headers.set(VIEWER_HEADER, 'guest');
  response.headers.set('Cache-Control', 'no-store');
  response.headers.append('Vary', 'Cookie');
  response.headers.append('Vary', 'User-Agent');
  return response;
}

/** 拦截页与放行路由自身：**绝不**递归 rewrite，且同样不入缓存。 */
function passThroughAsGuest(): NextResponse {
  const response = NextResponse.next();
  response.headers.set(VIEWER_HEADER, 'guest');
  response.headers.set('Cache-Control', 'no-store');
  return response;
}

export function middleware(request: NextRequest) {
  const hasSession = request.cookies.has(SESSION_COOKIE_NAME);
  const { pathname, search } = request.nextUrl;

  // ① 拦截页与放行路由自身直接放行。判定用**前缀**而不是相等：`/blocked/wechat/release`
  //    必须能在微信里被访问，否则放行机制自己会被拦。放在最前也是纵深防御——即便某个
  //    Next 版本会重跑中间件，这里也不会递归（`/blocked/wechat?from=/blocked/wechat`）。
  if (pathname === WECHAT_BLOCK_PATH || pathname.startsWith(`${WECHAT_BLOCK_PATH}/`)) {
    return passThroughAsGuest();
  }

  // ② 微信判定**先于**登录重定向：微信里的 `/admin` 应该看到"请在浏览器打开"，而不是被
  //    307 送到一个同样打不开的 `/login`。
  //    手持**新鲜**通行 Cookie 时走正常路径 —— 这是终止"开关关闭态重定向环"的唯一机制
  //    （D-11）。它不削弱拦截：Cookie 只在服务端确认开关为关闭之后才签发，且 60 秒过期。
  const passValue = request.cookies.get(GUARD_PASS_COOKIE)?.value;
  if (isWeChatWebView(request.headers.get('user-agent')) && !isGuardPassFresh(passValue)) {
    return blockWeChat(request);
  }

  // ③ 以下保持既有逻辑不变（E-6）：无 Cookie 的 /admin、/account → 307 /login?next=
  if (!hasSession && isProtected(pathname)) {
    // ★必须用 publicOrigin 拼绝对 URL：`nextUrl.clone()` 会把 standalone 的绑定地址
    //   （127.0.0.1:3000）泄漏给浏览器，用户被送去自己的 localhost。
    const target = new URL('/login', publicOrigin(request));
    target.searchParams.set('next', safeNext(`${pathname}${search}`, '/'));
    const redirect = NextResponse.redirect(target);
    redirect.headers.set(VIEWER_HEADER, 'guest');
    redirect.headers.set('Cache-Control', 'no-store');
    return redirect;
  }

  const response = NextResponse.next();
  response.headers.set(VIEWER_HEADER, hasSession ? 'user' : 'guest');
  response.headers.append('Vary', 'Cookie');
  return response;
}

export const config = {
  // 页面请求；静态资源、SW、公开图片与 `/py/`（`ENABLE_PY_REWRITE=1` 时的 API 流量，
  // `web/next.config.ts`）不经过——它们不渲染"当前用户"，也不是页面文档。
  matcher: ['/((?!_next/static|_next/image|favicon.ico|sw.js|logo/|py/).*)'],
};
