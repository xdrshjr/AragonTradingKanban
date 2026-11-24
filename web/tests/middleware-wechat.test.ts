import { readFileSync } from 'node:fs';
import { join } from 'node:path';

import { NextRequest } from 'next/server';
import { describe, expect, it } from 'vitest';

import { config, middleware } from '@/middleware';
import { GUARD_HEADER, GUARD_PASS_COOKIE, WECHAT_BLOCK_PATH, guardPassValue } from '@/lib/wechat';

/**
 * §27.3.3 中间件改造（AC-WX-5 / AC-WX-6 / AC-WX-9 / AC-WX-11 / AC-WX-21 / AC-WX-22 / R-13）。
 *
 * 锚点（R-5）：中间件顶部那条「**禁止在这个文件里发起任何网络请求**」的自我约束有测试盯着——
 * 见文件末尾的 `middleware 仍然零网络` 一例。
 */

const WECHAT_IOS =
  'Mozilla/5.0 (iPhone; CPU iPhone OS 17_1 like Mac OS X) AppleWebKit/605.1.15 Mobile/15E148 MicroMessenger/8.0.44 NetType/WIFI';
const WECHAT_ANDROID =
  'Mozilla/5.0 (Linux; Android 13) AppleWebKit/537.36 Chrome/107 Mobile Safari/537.36 MicroMessenger/8.0.44.2500';
const WECHAT_DESKTOP = 'Mozilla/5.0 (Windows NT 10.0; WOW64) Chrome/81 MicroMessenger/7.0.20 WindowsWechat';
const WXWORK = 'Mozilla/5.0 (Linux; Android 13) wxwork/4.1.6 MicroMessenger/7.0.1';
const SAFARI =
  'Mozilla/5.0 (iPhone; CPU iPhone OS 17_1 like Mac OS X) AppleWebKit/605.1.15 Version/17.1 Mobile/15E148 Safari/604.1';
const CHROME = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/141.0 Safari/537.36';

function req(path: string, options: { ua?: string; cookie?: string } = {}): NextRequest {
  const headers: Record<string, string> = {};
  if (options.ua !== undefined) headers['user-agent'] = options.ua;
  if (options.cookie) headers.cookie = options.cookie;
  return new NextRequest(`https://aragontrading.online${path}`, { headers });
}

/** 一次 rewrite 的目标（Next 把 JSON 塞进这个头；非 rewrite 时为 null）。 */
function rewriteTarget(response: ReturnType<typeof middleware>): URL | null {
  const raw = response.headers.get('x-middleware-rewrite');
  return raw ? new URL(raw) : null;
}

describe('AC-WX-6 / AC-WX-11：微信 UA 被 rewrite 到拦截页，头齐全', () => {
  it.each([
    ['微信 iOS', WECHAT_IOS],
    ['微信 Android', WECHAT_ANDROID],
    ['桌面微信内置浏览器', WECHAT_DESKTOP],
  ])('%s ⇒ rewrite 到 /blocked/wechat', (_label, ua) => {
    const response = middleware(req('/600519.SH', { ua }));
    const target = rewriteTarget(response);
    expect(target).not.toBeNull();
    expect(target!.pathname).toBe(WECHAT_BLOCK_PATH);
    // rewrite 保留一次请求：状态码是 200（不是 403，也不是 307），微信才不会替换成自家错误页。
    expect(response.status).toBe(200);
    expect(response.headers.get('location')).toBeNull();
  });

  it('AC-WX-11：X-Aragon-Guard / no-store / Vary 同时含 User-Agent 与 Cookie', () => {
    const response = middleware(req('/reports', { ua: WECHAT_IOS }));
    expect(response.headers.get(GUARD_HEADER)).toBe('wechat');
    // ★P1-6：断言"包含"而不是逐字相等——Next 也可能自己写一份等价的 Cache-Control。
    expect((response.headers.get('cache-control') ?? '').toLowerCase()).toContain('no-store');
    const vary = (response.headers.get('vary') ?? '').toLowerCase();
    expect(vary).toContain('user-agent');
    expect(vary).toContain('cookie');
    expect(response.headers.get('X-Aragon-Viewer')).toBe('guest');
  });

  it('AC-WX-7：from 只带 pathname（?token= 绝不跟着走）', () => {
    const target = rewriteTarget(middleware(req('/a?token=SECRET&x=1', { ua: WECHAT_IOS })))!;
    expect(target.searchParams.get('from')).toBe('/a');
    expect(target.toString()).not.toContain('SECRET');
  });

  it('AC-WX-9：微信里的 /admin 被拦，而不是被 307 送到同样打不开的 /login', () => {
    const response = middleware(req('/admin/users', { ua: WECHAT_IOS }));
    expect(response.status).not.toBe(307);
    const target = rewriteTarget(response)!;
    expect(target.pathname).toBe(WECHAT_BLOCK_PATH);
    expect(target.searchParams.get('from')).toBe('/admin/users');
  });
});

describe('AC-WX-5 / AC-WX-10：非微信 UA 完全不受影响', () => {
  it.each([
    ['Safari', SAFARI],
    ['Chrome', CHROME],
    ['企业微信（Q-1）', WXWORK],
    ['curl', 'curl/8.5.0'],
    ['空 UA', ''],
  ])('%s ⇒ 无 rewrite，Viewer 与 Vary 保持既有形态', (_label, ua) => {
    const response = middleware(req('/600519.SH', { ua }));
    expect(rewriteTarget(response)).toBeNull();
    expect(response.status).toBe(200);
    expect(response.headers.get(GUARD_HEADER)).toBeNull();
    expect(response.headers.get('X-Aragon-Viewer')).toBe('guest');
    expect(response.headers.get('Vary')).toBe('Cookie');
  });

  it('非微信 UA 的 /admin 仍然 307 到 /login?next=（既有断言不变）', () => {
    const response = middleware(req('/admin/users', { ua: CHROME }));
    expect(response.status).toBe(307);
    expect(new URL(response.headers.get('location')!).pathname).toBe('/login');
  });

  it('带会话的非微信页面仍然是 user + Vary: Cookie', () => {
    const response = middleware(req('/600519.SH', { ua: SAFARI, cookie: 'aragon_sid=x' }));
    expect(response.headers.get('X-Aragon-Viewer')).toBe('user');
  });
});

describe('AC-WX-8 / AC-WX-21：拦截页与放行路由自身直通，绝不递归', () => {
  it.each([WECHAT_BLOCK_PATH, `${WECHAT_BLOCK_PATH}?from=/a`, `${WECHAT_BLOCK_PATH}/release?to=%2Fa`])(
    '%s 在微信里也直通（前缀判定）',
    (path) => {
      const response = middleware(req(path, { ua: WECHAT_IOS }));
      expect(rewriteTarget(response)).toBeNull();
      expect(response.status).toBe(200);
      expect(response.headers.get('X-Aragon-Viewer')).toBe('guest');
      // 拦截页无论开关状态都不该被任何一层缓存留住。
      expect((response.headers.get('cache-control') ?? '').toLowerCase()).toContain('no-store');
    },
  );
});

describe('AC-WX-21 / AC-WX-22：通行 Cookie 是终止重定向环的唯一机制', () => {
  it('新鲜的通行 Cookie ⇒ 微信 UA 直通（不再 rewrite）', () => {
    const cookie = `${GUARD_PASS_COOKIE}=${guardPassValue()}`;
    const response = middleware(req('/600519.SH', { ua: WECHAT_IOS, cookie }));
    expect(rewriteTarget(response)).toBeNull();
    expect(response.status).toBe(200);
  });

  it('过期的通行 Cookie ⇒ 仍被拦（60 秒窗口之外）', () => {
    const stale = String(Math.floor(Date.now() / 1000) - 120);
    const response = middleware(req('/600519.SH', { ua: WECHAT_IOS, cookie: `${GUARD_PASS_COOKIE}=${stale}` }));
    expect(rewriteTarget(response)?.pathname).toBe(WECHAT_BLOCK_PATH);
  });

  it.each(['abc', '-1', '1.5', '999999999999'])('伪造的 Cookie %s ⇒ 仍被拦', (value) => {
    const response = middleware(req('/600519.SH', { ua: WECHAT_IOS, cookie: `${GUARD_PASS_COOKIE}=${value}` }));
    expect(rewriteTarget(response)?.pathname).toBe(WECHAT_BLOCK_PATH);
  });

  it('通行 Cookie 只对微信 UA 有意义：非微信请求本来就不拦', () => {
    const cookie = `${GUARD_PASS_COOKIE}=${guardPassValue()}`;
    const response = middleware(req('/600519.SH', { ua: CHROME, cookie }));
    expect(rewriteTarget(response)).toBeNull();
    expect(response.headers.get('X-Aragon-Viewer')).toBe('guest');
  });
});

describe('AC-WX-17（R-13）：matcher 排除静态资源、SW 与 /py/', () => {
  const pattern = new RegExp(`^${config.matcher[0]}$`);

  it.each([
    ['/600519.SH', true],
    ['/blocked/wechat', true],
    ['/_next/static/chunks/a.js', false],
    ['/sw.js', false],
    ['/logo/a.png', false],
    // `ENABLE_PY_REWRITE=1` 时 `/py/:path*` 是 API 流量，不能 rewrite 成拦截页。
    ['/py/v1/health', false],
    ['/py/v1/reports', false],
  ])('matcher 对 %s 的命中为 %s', (path, expected) => {
    expect(pattern.test(path)).toBe(expected);
  });
});

describe('R-5：middleware 仍然零网络（锚点）', () => {
  const source = readFileSync(join(process.cwd(), 'middleware.ts'), 'utf8');

  it('顶部那条自我约束还在（注释是纪律的一部分，不能被"顺手清理")', () => {
    // 这条约束是 D-1 的全部内容：中间件只允许读 user-agent 与 Cookie 这两个**免费**的量。
    expect(source).toContain('禁止在这个文件里发起任何网络请求');
  });

  it('没有网络调用：fetch / XMLHttpRequest', () => {
    expect(source).not.toMatch(/\bfetch\s*\(/);
    expect(source).not.toMatch(/XMLHttpRequest/);
  });

  it('没有 import 任何"要联网或要读库"的模块', () => {
    // 只断言 import 语句本身：注释里提到 `siteGuard`（解释为什么不用它）是正确写法。
    const imports = source.match(/^import[\s\S]*?from\s+'[^']+';$/gm) ?? [];
    expect(imports.length).toBeGreaterThan(0);
    for (const line of imports) {
      expect(line).not.toMatch(/siteGuard|serverApi|@\/lib\/api'|prisma|sqlite|pg'/);
    }
  });
});
