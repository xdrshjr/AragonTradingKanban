import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { resetSiteGuardCache, siteGuard } from '@/lib/siteGuard';

/**
 * §27.3.5 开关读取（AC-WX-13）：5 秒进程内缓存 + fail-closed + **失败值也入缓存**。
 *
 * 最后这一条是 v2 修的 P1-1：v1 的 `catch` 只 `return` 不写回 `cached`，于是
 * `FAILURE_TTL_SEC = 30` 是死代码——API 抖动期间每一次微信页面渲染都要再吃一次 1.5 s 超时。
 */

const GUARD_PATH = '/api/v1/site/guard';

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'content-type': 'application/json' },
  });
}

let fetchMock: ReturnType<typeof vi.fn>;

beforeEach(() => {
  resetSiteGuardCache();
  fetchMock = vi.fn();
  vi.stubGlobal('fetch', fetchMock);
});

afterEach(() => {
  resetSiteGuardCache();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe('正常路径', () => {
  it('把端点给的值原样返回（请求 no-store + 1.5 s 超时）', async () => {
    fetchMock.mockResolvedValueOnce(jsonResponse({ wechatBlockEnabled: false, ttlSec: 5, forcedAllow: false }));

    const guard = await siteGuard();

    expect(guard).toEqual({ wechatBlockEnabled: false, ttlSec: 5, forcedAllow: false });
    expect(fetchMock).toHaveBeenCalledTimes(1);
    const [url, init] = fetchMock.mock.calls[0] as [string, RequestInit];
    // 主机名由既有 `apiBase()` 决定（jsdom 里是 localhost，回环别名会对齐），这里只钉路径。
    expect(url.endsWith(GUARD_PATH)).toBe(true);
    expect(init.cache).toBe('no-store');
    expect(init.signal).toBeInstanceOf(AbortSignal);
  });

  it('5 秒内命中缓存，不再 fetch', async () => {
    fetchMock.mockResolvedValue(jsonResponse({ wechatBlockEnabled: true, ttlSec: 5, forcedAllow: false }));
    await siteGuard();
    await siteGuard();
    await siteGuard();
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });

  it('缓存过期后重新取一次（ttlSec 决定窗口）', async () => {
    const now = vi.spyOn(Date, 'now');
    try {
      now.mockReturnValue(1_000_000);
      fetchMock.mockResolvedValueOnce(jsonResponse({ wechatBlockEnabled: true, ttlSec: 5, forcedAllow: false }));
      await siteGuard();
      expect(fetchMock).toHaveBeenCalledTimes(1);

      now.mockReturnValue(1_000_000 + 4_000); // 4 秒：仍在窗口内
      await siteGuard();
      expect(fetchMock).toHaveBeenCalledTimes(1);

      now.mockReturnValue(1_000_000 + 6_000); // 6 秒：过期
      fetchMock.mockResolvedValueOnce(jsonResponse({ wechatBlockEnabled: false, ttlSec: 5, forcedAllow: false }));
      expect((await siteGuard()).wechatBlockEnabled).toBe(false);
      expect(fetchMock).toHaveBeenCalledTimes(2);
    } finally {
      now.mockRestore();
    }
  });

  it('ttlSec 在 [1, 60] 内夹紧：端点给 0 或 9999 都不会变成永久缓存', async () => {
    fetchMock.mockResolvedValueOnce(jsonResponse({ wechatBlockEnabled: true, ttlSec: 0, forcedAllow: false }));
    expect((await siteGuard()).ttlSec).toBe(5); // 0 = 不可用，用 FALLBACK_TTL_SEC

    resetSiteGuardCache();
    fetchMock.mockResolvedValueOnce(jsonResponse({ wechatBlockEnabled: true, ttlSec: 9999, forcedAllow: false }));
    expect((await siteGuard()).ttlSec).toBe(60);
  });

  it('forcedAllow 非 true 一律为 false（端点少字段也不抛）', async () => {
    fetchMock.mockResolvedValueOnce(jsonResponse({ wechatBlockEnabled: true, ttlSec: 5 }));
    expect((await siteGuard()).forcedAllow).toBe(false);
  });
});

describe('AC-WX-13：读不到开关时 fail-closed', () => {
  it('fetch 抛错且缓存为空 ⇒ 按「开启」处理（宁拦不放）', async () => {
    fetchMock.mockRejectedValue(new Error('ECONNREFUSED'));
    const warn = vi.spyOn(console, 'warn').mockImplementation(() => {});
    expect(await siteGuard()).toEqual({ wechatBlockEnabled: true, ttlSec: 30, forcedAllow: false });
    expect(warn).toHaveBeenCalledTimes(1);
  });

  it.each([
    ['500', () => jsonResponse({ error: 'boom' }, 500)],
    ['缺字段', () => jsonResponse({ ttlSec: 5 })],
    ['类型不对', () => jsonResponse({ wechatBlockEnabled: 'yes', ttlSec: 5 })],
    ['不是对象', () => jsonResponse(null)],
  ])('%s ⇒ 同样 fail-closed', async (_label, make) => {
    vi.spyOn(console, 'warn').mockImplementation(() => {});
    fetchMock.mockResolvedValueOnce(make());
    expect((await siteGuard()).wechatBlockEnabled).toBe(true);
  });

  it('★P1-1：无旧值的失败值也入缓存 —— 30 秒内的第二次调用不再 fetch', async () => {
    vi.spyOn(console, 'warn').mockImplementation(() => {});
    fetchMock.mockRejectedValue(new Error('down'));

    await siteGuard();
    expect(fetchMock).toHaveBeenCalledTimes(1);

    // 缓存为空时的失败也是"一个答案"：抖动期不该每次渲染再吃 1.5 s 超时。
    await siteGuard();
    await siteGuard();
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });

  it('失败缓存 30 秒后到期，会再试一次', async () => {
    const now = vi.spyOn(Date, 'now');
    const warn = vi.spyOn(console, 'warn').mockImplementation(() => {});
    try {
      now.mockReturnValue(2_000_000);
      fetchMock.mockRejectedValueOnce(new Error('down'));
      await siteGuard();
      expect(fetchMock).toHaveBeenCalledTimes(1);

      now.mockReturnValue(2_000_000 + 31_000);
      fetchMock.mockResolvedValueOnce(jsonResponse({ wechatBlockEnabled: false, ttlSec: 5, forcedAllow: false }));
      expect((await siteGuard()).wechatBlockEnabled).toBe(false);
      expect(fetchMock).toHaveBeenCalledTimes(2);
      // 60 秒节流：31 秒后的第二次 warn 不该发生。
      expect(warn).toHaveBeenCalledTimes(1);
    } finally {
      now.mockRestore();
    }
  });

  it('已有旧值时用旧值（哪怕已过期：最后一次知道的答案比"猜"好）', async () => {
    const now = vi.spyOn(Date, 'now');
    try {
      now.mockReturnValue(3_000_000);
      fetchMock.mockResolvedValueOnce(jsonResponse({ wechatBlockEnabled: false, ttlSec: 5, forcedAllow: false }));
      expect((await siteGuard()).wechatBlockEnabled).toBe(false);

      now.mockReturnValue(3_000_000 + 10_000); // 缓存过期
      fetchMock.mockRejectedValueOnce(new Error('down'));
      // 端点挂了，但"上一次是关闭"依然是最可靠的信息 ⇒ 继续放行，而不是突然改成拦。
      expect((await siteGuard()).wechatBlockEnabled).toBe(false);
    } finally {
      now.mockRestore();
    }
  });

  it('warn 每个进程只打一条：失败值入缓存之后，后续失败走旧值且不再刷日志', async () => {
    // 实现口径（§27.3.5 的 `catch` 分支）：`if (cached) return cached.value;` 排在 warn 之前，
    // 所以 warn 只在"完全没有缓存"时发生一次；此后（失败值已被 P1-1 写回缓存）都走旧值。
    // 这正是"日志不被微信流量刷满"的目标状态。
    const now = vi.spyOn(Date, 'now');
    const warn = vi.spyOn(console, 'warn').mockImplementation(() => {});
    try {
      now.mockReturnValue(4_000_000);
      fetchMock.mockRejectedValueOnce(new Error('down'));
      await siteGuard();
      expect(warn).toHaveBeenCalledTimes(1);

      for (const offset of [31_000, 61_000, 121_000]) {
        now.mockReturnValue(4_000_000 + offset); // 失败缓存早已过期，但旧值仍在
        fetchMock.mockRejectedValueOnce(new Error('down'));
        expect((await siteGuard()).wechatBlockEnabled).toBe(true);
      }
      expect(warn).toHaveBeenCalledTimes(1);

      // 只有把缓存（连同节流状态）清掉之后才会再警告一次。
      resetSiteGuardCache();
      now.mockReturnValue(4_000_000 + 200_000);
      fetchMock.mockRejectedValueOnce(new Error('down'));
      await siteGuard();
      expect(warn).toHaveBeenCalledTimes(2);
    } finally {
      now.mockRestore();
    }
  });
});

describe('resetSiteGuardCache', () => {
  it('清空缓存后下一次调用重新 fetch', async () => {
    // 每次调用都造一个新的 Response：Response 的 body 只能读一次。
    fetchMock.mockImplementation(async () =>
      jsonResponse({ wechatBlockEnabled: true, ttlSec: 5, forcedAllow: false }),
    );
    await siteGuard();
    expect(fetchMock).toHaveBeenCalledTimes(1);

    resetSiteGuardCache();
    await siteGuard();
    expect(fetchMock).toHaveBeenCalledTimes(2);
  });
});
