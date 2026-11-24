import { describe, expect, it } from 'vitest';

import {
  GUARD_PASS_COOKIE,
  GUARD_PASS_TTL_SEC,
  GUARD_HEADER,
  GUARD_WECHAT,
  WECHAT_BLOCK_PATH,
  WECHAT_RELEASE_PATH,
  blockedReturnPath,
  guardPassValue,
  isGuardPassFresh,
  isWeChatWebView,
} from '@/lib/wechat';

/**
 * §27.3.3 的三个纯函数（AC-WX-7 / AC-WX-8 / AC-WX-10 / AC-WX-21 / AC-WX-22）。
 *
 * 这些判定是整条拦截链路的地基：中间件只读 UA，拦截页只读开关，放行路由只读 Cookie。
 * 三者都是**纯算术/子串**，所以能在这里穷举边界，不必起浏览器。
 */

const NOW = 1_765_000_000_000; // 固定时刻，避免测试随真实时间漂移

describe('isWeChatWebView（附录 A 全表）', () => {
  it.each([
    [
      'A1 微信 iOS',
      'Mozilla/5.0 (iPhone; CPU iPhone OS 17_1 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Mobile/15E148 MicroMessenger/8.0.44(0x18002c2b) NetType/WIFI Language/zh_CN',
      true,
    ],
    [
      'A2 微信 Android',
      'Mozilla/5.0 (Linux; Android 13; 2211133C Build/TKQ1.221114.001; wv) AppleWebKit/537.36 (KHTML, like Gecko) Version/4.0 Chrome/107.0.5304.141 Mobile Safari/537.36 MQQBrowser/6.2 TBS/046205 MicroMessenger/8.0.44.2500(0x28002C3B) WeChat/arm64 Weixin NetType/WIFI Language/zh_CN ABI/arm64',
      true,
    ],
    ['A3 微信小程序 webview', 'Mozilla/5.0 (iPhone; CPU iPhone OS 17_1 like Mac OS X) MicroMessenger/8.0.44 miniProgram', true],
    ['A4 桌面微信内置浏览器', 'Mozilla/5.0 (Windows NT 10.0; WOW64) AppleWebKit/537.36 Chrome/81 MicroMessenger/7.0.20 WindowsWechat', true],
    ['A11 大写变体（小写化后判定）', 'Mozilla/5.0 (iPhone) MICROMESSENGER/8.0.44', true],
    ['A12 老版本微信 6.x', 'Mozilla/5.0 (iPhone) MicroMessenger/6.7.3', true],
    ['A5 企业微信（Q-1：不拦）', 'Mozilla/5.0 (Linux; Android 13) wxwork/4.1.6 MicroMessenger/7.0.1', false],
    ['A6 系统 Safari', 'Mozilla/5.0 (iPhone; CPU iPhone OS 17_1 like Mac OS X) AppleWebKit/605.1.15 Version/17.1 Mobile/15E148 Safari/604.1', false],
    ['A7 桌面 Chrome', 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 Chrome/141.0 Safari/537.36', false],
    ['A8 支付宝 webview', 'Mozilla/5.0 (Linux; Android 13) AppleWebKit/537.36 AlipayClient/10.5.36', false],
    ['A9 curl', 'curl/8.5.0', false],
  ])('%s ⇒ %s', (_label, ua, expected) => {
    expect(isWeChatWebView(ua)).toBe(expected);
  });

  it('A10 空 / 缺失 UA 一律 false（不可判定 ≠ 是微信，否则监控与预检会被自己打死）', () => {
    expect(isWeChatWebView('')).toBe(false);
    expect(isWeChatWebView(null)).toBe(false);
    expect(isWeChatWebView(undefined)).toBe(false);
  });

  it('企业微信同时含 MicroMessenger，但仍然放行（排除优先于命中）', () => {
    expect(isWeChatWebView('wxwork/4.1.6 MicroMessenger/7.0.1')).toBe(false);
    expect(isWeChatWebView('WXWORK/4.1.6 MICROMESSENGER/7.0.1')).toBe(false);
  });
});

describe('blockedReturnPath：from 只带 pathname，且永不指向自己', () => {
  it('合法站内路径原样返回（含 query 的部分在中间件就已丢弃，这里只兜底）', () => {
    expect(blockedReturnPath('/600519.SH')).toBe('/600519.SH');
    expect(blockedReturnPath('/reports?scope=all')).toBe('/reports?scope=all');
  });

  it('AC-WX-7：开放重定向一律退回首页（复用 safeNext 的唯一口径）', () => {
    expect(blockedReturnPath('//evil.com')).toBe('/');
    expect(blockedReturnPath('/%2f/evil')).toBe('/');
    expect(blockedReturnPath(String.raw`/\evil.com`)).toBe('/');
    expect(blockedReturnPath('https://evil.com')).toBe('/');
    expect(blockedReturnPath('/login')).toBe('/');
    expect(blockedReturnPath('/register?next=/x')).toBe('/');
  });

  it('空 / 数组 / 缺失 ⇒ 首页', () => {
    expect(blockedReturnPath(null)).toBe('/');
    expect(blockedReturnPath(undefined)).toBe('/');
    expect(blockedReturnPath('')).toBe('/');
    expect(blockedReturnPath([])).toBe('/');
    expect(blockedReturnPath(['/a', '/b'])).toBe('/a');
  });

  it('AC-WX-8：跳回拦截页 / 放行页自己都收敛到首页（否则开关关闭后死循环）', () => {
    expect(blockedReturnPath(WECHAT_BLOCK_PATH)).toBe('/');
    expect(blockedReturnPath(WECHAT_RELEASE_PATH)).toBe('/');
    expect(blockedReturnPath(`${WECHAT_RELEASE_PATH}?to=%2Fx`)).toBe('/');
    expect(blockedReturnPath(`${WECHAT_RELEASE_PATH}/nested`)).toBe('/');
  });

  it('AC-WX-8（终评 RV-2）：带查询串的拦截页 URL 是同一个页面，同样是自环', () => {
    // `?from=` 是整串比较的漏网之鱼：`/blocked/wechat?from=/x` 渲染的还是拦截页，
    // 开关关闭时会走进 `拦截页 → release → 拦截页` 的永久环。
    expect(blockedReturnPath(`${WECHAT_BLOCK_PATH}?from=/x`)).toBe('/');
    expect(blockedReturnPath(`${WECHAT_BLOCK_PATH}?from=${WECHAT_BLOCK_PATH}`)).toBe('/');
  });

  it('前缀相似但不同的路径不被误伤', () => {
    expect(blockedReturnPath('/blocked/wechat-notes')).toBe('/blocked/wechat-notes');
  });
});

describe('isGuardPassFresh：60 秒通行 Cookie 的边界（AC-WX-22）', () => {
  const at = (secondsFromNow: number): string => String(Math.floor(NOW / 1000) + secondsFromNow);

  it.each([
    ['空值', ''],
    ['undefined', undefined],
    ['null', null],
    ['非数字', 'abc'],
    ['负数', '-1'],
    ['小数', '1.5'],
    ['科学计数法', '1e9'],
    ['带空格', ' 1765000000 '],
    ['太长（> 12 位）', '9999999999999'],
  ])('%s ⇒ 不新鲜', (_label, value) => {
    expect(isGuardPassFresh(value as string | null | undefined, NOW)).toBe(false);
  });

  it('61 秒前 ⇒ 不新鲜；59 秒前 ⇒ 仍新鲜', () => {
    expect(isGuardPassFresh(at(-61), NOW)).toBe(false);
    expect(isGuardPassFresh(at(-60), NOW)).toBe(false);
    expect(isGuardPassFresh(at(-59), NOW)).toBe(true);
  });

  it('未来时间：29 秒内算新鲜（容忍时钟漂移），31 秒外判伪造', () => {
    expect(isGuardPassFresh(at(29), NOW)).toBe(true);
    expect(isGuardPassFresh(at(31), NOW)).toBe(false);
  });

  it('把 "999999999999" 当永久通行证的尝试被挡住', () => {
    expect(isGuardPassFresh('999999999999', NOW)).toBe(false);
  });

  it('刚签发的值自身判定为新鲜（往返一致）', () => {
    const value = guardPassValue(NOW);
    expect(value).toBe('1765000000');
    expect(isGuardPassFresh(value, NOW)).toBe(true);
    expect(isGuardPassFresh(value, NOW + 59_000)).toBe(true);
    expect(isGuardPassFresh(value, NOW + 61_000)).toBe(false);
  });
});

describe('常量：只有一份真源', () => {
  it('路径、头名与 Cookie 名与 spec §27.5.3 逐字一致', () => {
    expect(WECHAT_BLOCK_PATH).toBe('/blocked/wechat');
    expect(WECHAT_RELEASE_PATH).toBe('/blocked/wechat/release');
    expect(GUARD_HEADER).toBe('X-Aragon-Guard');
    expect(GUARD_WECHAT).toBe('wechat');
    expect(GUARD_PASS_COOKIE).toBe('wxguard_pass');
    expect(GUARD_PASS_TTL_SEC).toBe(60);
  });

  it('放行路由是拦截页的子路径（中间件用前缀判定一次放行两者）', () => {
    expect(WECHAT_RELEASE_PATH.startsWith(`${WECHAT_BLOCK_PATH}/`)).toBe(true);
  });
});
