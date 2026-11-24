import { NextRequest } from 'next/server';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { GUARD_PASS_COOKIE, GUARD_PASS_TTL_SEC, WECHAT_BLOCK_PATH, isGuardPassFresh } from '@/lib/wechat';

/**
 * §27.3.4b 放行路由（AC-WX-21 / AC-WX-23）—— 整条修复的核心。
 *
 * 中间件只读 UA（零网络），所以它对微信请求是**无条件** rewrite 的。若开关关闭时拦截页
 * 直接跳回原路径，那次新请求仍带微信 UA ⇒ 又被 rewrite ⇒ `ERR_TOO_MANY_REDIRECTS`。
 * 放行必须由请求自己携带（60 秒 Cookie），而签发它的只能是这条 Route Handler。
 *
 * 这里直接 `await GET(new NextRequest(...))`：Route Handler 不需要 DOM，也不需要 mock
 * `next/navigation`（那是页面测试的事）。
 */

const guardState = vi.hoisted(() => ({
  value: { wechatBlockEnabled: true, ttlSec: 5, forcedAllow: false },
}));

vi.mock('@/lib/siteGuard', () => ({
  siteGuard: async () => guardState.value,
  resetSiteGuardCache: () => {},
}));

const { GET } = await import('@/app/blocked/wechat/release/route');

function call(query = ''): NextRequest {
  return new NextRequest(`https://aragontrading.online/blocked/wechat/release${query}`, {
    headers: { 'user-agent': 'MicroMessenger/8.0.44' },
  });
}

beforeEach(() => {
  guardState.value = { wechatBlockEnabled: true, ttlSec: 5, forcedAllow: false };
});

afterEach(() => {
  vi.restoreAllMocks();
});

describe('AC-WX-23：开关**开启**时它不是绕过入口', () => {
  it('307 回拦截页，且**不带**通行 Cookie', async () => {
    const response = await GET(call('?to=%2F600519.SH'));

    expect(response.status).toBe(307);
    const location = new URL(response.headers.get('location')!);
    expect(location.pathname).toBe(WECHAT_BLOCK_PATH);
    expect(location.searchParams.get('from')).toBe('/600519.SH');
    // 关键：开关开着就不发 Cookie——否则任何人都能靠访问 release 拿到放行。
    expect(response.headers.get('set-cookie')).toBeNull();
  });

  it('响应恒带 no-store（这条 URL 的语义随开关变化，不能被缓存）', async () => {
    const on = await GET(call('?to=%2Fa'));
    expect((on.headers.get('cache-control') ?? '').toLowerCase()).toContain('no-store');

    guardState.value = { wechatBlockEnabled: false, ttlSec: 5, forcedAllow: false };
    const off = await GET(call('?to=%2Fa'));
    expect((off.headers.get('cache-control') ?? '').toLowerCase()).toContain('no-store');
  });
});

describe('AC-WX-21：开关**关闭**时发放 60 秒通行 Cookie 并 307 到目标', () => {
  beforeEach(() => {
    guardState.value = { wechatBlockEnabled: false, ttlSec: 5, forcedAllow: false };
  });

  it('307 到目标路径，并 Set-Cookie: wxguard_pass=<epoch>; Max-Age=60; Path=/', async () => {
    const response = await GET(call('?to=%2F600519.SH'));

    expect(response.status).toBe(307);
    expect(new URL(response.headers.get('location')!).pathname).toBe('/600519.SH');

    const cookie = response.headers.get('set-cookie')!;
    expect(cookie).toContain(`${GUARD_PASS_COOKIE}=`);
    expect(cookie).toContain(`Max-Age=${GUARD_PASS_TTL_SEC}`);
    expect(cookie).toContain('Path=/');
    expect(cookie.toLowerCase()).toContain('samesite=lax');
    // 刻意不是会话凭据：不加 HttpOnly（它只给中间件读）。
    expect(cookie.toLowerCase()).not.toContain('httponly');
  });

  it('签发的值本身是「新鲜」的 —— 中间件下一步就会据此放行', async () => {
    const response = await GET(call('?to=%2F600519.SH'));
    const raw = /wxguard_pass=([^;]+)/.exec(response.headers.get('set-cookie')!)![1];
    expect(isGuardPassFresh(raw)).toBe(true);
  });

  it('60 秒之外同一个值不再放行（残留窗口有界）', async () => {
    const response = await GET(call('?to=%2Fa'));
    const raw = /wxguard_pass=([^;]+)/.exec(response.headers.get('set-cookie')!)![1];
    const issuedMs = Number(raw) * 1000;
    expect(isGuardPassFresh(raw, issuedMs + 59_000)).toBe(true);
    expect(isGuardPassFresh(raw, issuedMs + 61_000)).toBe(false);
  });

  it('若存在运维兜底（forcedAllow），同样按"关闭"处理并放行', async () => {
    guardState.value = { wechatBlockEnabled: false, ttlSec: 5, forcedAllow: true };
    const response = await GET(call('?to=%2F600519.SH'));
    expect(response.status).toBe(307);
    expect(response.headers.get('set-cookie')).toContain(GUARD_PASS_COOKIE);
  });
});

describe('AC-WX-23：to 的校验（复用 safeNext 的唯一口径）', () => {
  beforeEach(() => {
    guardState.value = { wechatBlockEnabled: false, ttlSec: 5, forcedAllow: false };
  });

  it.each([
    ['协议相对的 //evil.com', '?to=%2F%2Fevil.com', '/'],
    ['绝对 URL', '?to=https%3A%2F%2Fevil.com', '/'],
    ['指向拦截页自己', `?to=${encodeURIComponent(WECHAT_BLOCK_PATH)}`, '/'],
    ['指向放行页自己', `?to=${encodeURIComponent('/blocked/wechat/release')}`, '/'],
    ['/login（登录后回登录页是死循环）', '?to=%2Flogin', '/'],
    ['缺 to', '', '/'],
  ])('%s ⇒ 307 到 /', (_label, query, expected) => {
    return GET(call(query)).then((response) => {
      expect(response.status).toBe(307);
      expect(new URL(response.headers.get('location')!).pathname).toBe(expected);
    });
  });

  it('合法站内路径原样通过（含查询串）', async () => {
    const response = await GET(call(`?to=${encodeURIComponent('/reports?scope=all')}`));
    const location = new URL(response.headers.get('location')!);
    expect(location.pathname).toBe('/reports');
    expect(location.search).toBe('?scope=all');
  });
});

describe('Route Handler 的运行时标记', () => {
  it('force-dynamic：这条路由绝不能进静态化（否则构建期的开关会被烧进产物）', async () => {
    const mod = await import('@/app/blocked/wechat/release/route');
    expect(mod.dynamic).toBe('force-dynamic');
  });
});
