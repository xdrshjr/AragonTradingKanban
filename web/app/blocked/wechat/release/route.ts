import { NextResponse, type NextRequest } from 'next/server';

import { siteGuard } from '@/lib/siteGuard';
import {
  GUARD_PASS_COOKIE,
  GUARD_PASS_TTL_SEC,
  WECHAT_BLOCK_PATH,
  blockedReturnPath,
  guardPassValue,
} from '@/lib/wechat';

/**
 * 开关**关闭**时的放行一步（spec §27.3.4b / P0-1 / D-11）。
 *
 * 为什么需要它：中间件只读 UA（零网络，D-1），所以它对微信请求是**无条件** rewrite 的。
 * 若拦截页在开关关闭时直接 `redirect(from)` 回原 pathname，那次新请求依然带微信 UA
 * ⇒ 又被 rewrite ⇒ 又 redirect ⇒ `ERR_TOO_MANY_REDIRECTS`。放行状态必须由**请求自己**
 * 携带（Cookie），而不能由服务端"记住"某个跳转。
 *
 * 为什么是 Route Handler 而不是页面：只有它能给同一个响应既 `Set-Cookie` 又 307
 * （RSC 渲染期 `cookies().set()` 是禁止的；客户端 `document.cookie` 方案会先闪一帧拦截页）。
 *
 * 安全口径：本路由**不是**绕过入口。它每次都用 `siteGuard()` 复核开关，开关为开启时
 * 不发 Cookie 并 307 回拦截页；`to` 一律过 `safeNext`（`web/lib/safeNext.ts`）。
 */

/** 开关是运行时读的：这条路由也绝不能进静态化（R-9）。 */
export const dynamic = 'force-dynamic';

const NO_STORE = 'no-store';

/**
 * @param request 微信客户端发来的请求，`?to=` 是想回去的站内路径。
 * @returns 恒为 307，且恒带 `Cache-Control: no-store`。
 */
export async function GET(request: NextRequest): Promise<NextResponse> {
  const to = blockedReturnPath(request.nextUrl.searchParams.get('to'));
  const guard = await siteGuard();

  const destination = guard.wechatBlockEnabled
    ? `${WECHAT_BLOCK_PATH}?from=${encodeURIComponent(to)}`
    : to;
  const response = NextResponse.redirect(new URL(destination, request.nextUrl.origin), 307);
  response.headers.set('Cache-Control', NO_STORE);

  if (!guard.wechatBlockEnabled) {
    response.cookies.set(GUARD_PASS_COOKIE, guardPassValue(), {
      path: '/',
      maxAge: GUARD_PASS_TTL_SEC,
      sameSite: 'lax',
      // 只用于中间件读取；刻意**不是**会话凭据，所以不加 HttpOnly。
      httpOnly: false,
      secure: process.env.NODE_ENV === 'production',
    });
  }
  return response;
}
