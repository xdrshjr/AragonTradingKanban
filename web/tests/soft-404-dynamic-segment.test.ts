import { existsSync, readFileSync } from 'node:fs';

import { beforeEach, describe, expect, it, vi } from 'vitest';

/**
 * 软 404 · 方案 B′ 的回归护栏（`docs/diagnoses/soft-404-dynamic-segment/analysis.md` §评审结论）。
 *
 * 这个 bug 的形状是「两个各自正确的东西组合出错」：`[symbol]/loading.tsx` 让路由可流式渲染，
 * 而页面在流开始**之后**才通过网络往返得知标的不存在。所以护栏必须同时钉住三件事：
 *
 * 1. 判定前移后仍然**三分**（存在 / 不存在 / 故障），不许把故障一律当 404；
 * 2. `notFound()` 不能被 `try/catch` 吞掉（吞掉后状态码仍是 200，且不报错）；
 * 3. `cache()` 在模块顶层包裹，页面不再自己发 `api.instrument`（否则一次渲染两次往返）。
 */

const instrument = vi.fn();

vi.mock('@/lib/serverApi', () => ({
  serverApi: async () => ({ instrument }),
}));

vi.mock('next/navigation', () => ({
  notFound: () => {
    // Next 的真实实现：抛一个带 digest 的特殊错误，靠它把状态码改成 404。
    const error = new Error('NEXT_NOT_FOUND');
    (error as Error & { digest?: string }).digest = 'NEXT_HTTP_ERROR_FALLBACK;404';
    throw error;
  },
}));

const { ApiError } = await import('@/lib/api');
const { resolveInstrument } = await import('@/lib/instrumentResolution');
const { generateMetadata } = await import('@/app/[symbol]/page');

const INSTRUMENT = {
  id: 'AAPL.US',
  name: '苹果',
  market: 'US',
  currency: 'USD',
} as never;

function params(symbol: string) {
  return { params: Promise.resolve({ symbol }) };
}

beforeEach(() => {
  instrument.mockReset();
  vi.spyOn(console, 'warn').mockImplementation(() => {});
});

describe('resolveInstrument：三分判定', () => {
  it('404 是「不存在」，不是故障', async () => {
    instrument.mockRejectedValue(
      new ApiError(404, { error: { code: 'not_found', message: '未找到', requestId: '-', detail: {} } }),
    );
    expect(await resolveInstrument('ZZZZZZ')).toEqual({ kind: 'missing' });
  });

  it('200 + 空 items 也是「不存在」（后端给出的确定语义）', async () => {
    instrument.mockResolvedValue({ items: [] });
    expect(await resolveInstrument('ZZZZZZ')).toEqual({ kind: 'missing' });
  });

  it('超时是「故障」——真实标的不得被判成不存在', async () => {
    // api.ts:108 TIMEOUT_MS=8000，而 API 冷路径实测 6208–9918 ms：这条分支必然被走到。
    instrument.mockRejectedValue(
      new ApiError(408, { error: { code: 'timeout', message: '请求超时', requestId: '-', detail: {} } }),
    );
    const resolution = await resolveInstrument('AAPL.US');
    expect(resolution.kind).toBe('failed');
  });

  it('5xx 与网络错误同样是「故障」', async () => {
    instrument.mockRejectedValue(
      new ApiError(503, { error: { code: 'unavailable', message: '上游不可用', requestId: '-', detail: {} } }),
    );
    expect((await resolveInstrument('AAPL.US')).kind).toBe('failed');

    instrument.mockRejectedValue(
      new ApiError(0, { error: { code: 'network_error', message: '网络不可达', requestId: '-', detail: {} } }),
    );
    expect((await resolveInstrument('AAPL.US')).kind).toBe('failed');
  });

  it('畸形百分号编码按「不存在」处理，不当作故障', async () => {
    // 边界 4：decodeURIComponent 抛 URIError；生产 `/100%ZZ` 已被上游挡成 400。
    const resolution = await resolveInstrument('100%ZZ');
    expect(resolution).toEqual({ kind: 'missing' });
    expect(instrument).not.toHaveBeenCalled();
  });

  it('命中时带回标的本身', async () => {
    instrument.mockResolvedValue({ items: [INSTRUMENT] });
    const resolution = await resolveInstrument('AAPL.US');
    expect(resolution).toMatchObject({ kind: 'found' });
  });
});

describe('generateMetadata：notFound() 必须真的生效', () => {
  it('未知标的 → 抛 404 fallback（状态行还没提交，所以能拿到真 404）', async () => {
    instrument.mockResolvedValue({ items: [] });
    await expect(generateMetadata(params('ZZZZZZ'))).rejects.toMatchObject({
      digest: 'NEXT_HTTP_ERROR_FALLBACK;404',
    });
  });

  it('真实标的 → 标题取自标的，不是兜底标题', async () => {
    instrument.mockResolvedValue({ items: [INSTRUMENT] });
    // share-seo：generateMetadata 现在还带 openGraph 分享字段（见 share-metadata.test.ts）。
    // 这里仍然钉住「标题取自标的而非兜底」，所以只断言 title，不锁死整个返回对象的形状。
    await expect(generateMetadata(params('AAPL.US'))).resolves.toMatchObject({
      title: '苹果 投研报告',
    });
  });

  it('API 故障 → 抛给 error.tsx，绝不 404', async () => {
    instrument.mockRejectedValue(
      new ApiError(408, { error: { code: 'timeout', message: '请求超时', requestId: '-', detail: {} } }),
    );
    const failure = generateMetadata(params('AAPL.US'));
    await expect(failure).rejects.toBeInstanceOf(ApiError);
    await expect(failure).rejects.not.toMatchObject({ digest: 'NEXT_HTTP_ERROR_FALLBACK;404' });
  });
});

describe('结构护栏：时序与缓存写法', () => {
  const page = readFileSync('app/[symbol]/page.tsx', 'utf8');
  const resolution = readFileSync('lib/instrumentResolution.ts', 'utf8');

  /** 去掉注释再断言：注释里讨论 `cache()` / `notFound()` 是正常的，不该被当成代码。 */
  function stripComments(source: string): string {
    return source.replace(/\/\*[\s\S]*?\*\//g, '').replace(/(^|[^:])\/\/.*$/gm, '$1');
  }

  /** 只取一个 `export` 块的源码，避免把后面页面的 `.catch()` 也算进来。 */
  function exportBlock(source: string, marker: string): string {
    const start = source.indexOf(marker);
    expect(start).toBeGreaterThanOrEqual(0);
    const next = source.indexOf('\nexport ', start + marker.length);
    return next === -1 ? source.slice(start) : source.slice(start, next);
  }

  it('cache() 在模块顶层包裹一次（写在函数体里等于没缓存）', () => {
    const code = stripComments(resolution);
    expect(code).toMatch(/^export const resolveInstrument = cache\(/m);
    expect(code.match(/\bcache\(/g)).toHaveLength(1);
  });

  it('页面不再自己发 instrument 请求（一次渲染只一次往返）', () => {
    const code = stripComments(page);
    expect(code).not.toMatch(/api\.instrument\(/);
    expect(code).toMatch(/from '@\/lib\/instrumentResolution'/);
  });

  it('generateMetadata 里没有 try/catch 包住 notFound()', () => {
    const code = stripComments(exportBlock(page, 'export async function generateMetadata'));
    expect(code).not.toMatch(/\btry\s*\{/);
    expect(code).not.toMatch(/\bcatch\s*\(/);
    // 前置条件：确实调用了 notFound()，否则"没有 try/catch"毫无意义。
    expect(code).toMatch(/notFound\(\)/);
  });

  it('路由级 loading.tsx 不存在——它是状态码被提前锁成 200 的唯一原因', () => {
    // 实测反证：保留 loading.tsx 时，即使 generateMetadata 里已抛 notFound()，响应仍是 200
    // 且骨架照旧刷出；删掉它之后同一份代码立即返回 404。骨架改为页面内 Suspense fallback，
    // 所以这条断言不是"丢掉不抖动"，而是"不抖动不许再靠路由级流式边界实现"。
    expect(existsSync('app/[symbol]/loading.tsx')).toBe(false);
    expect(existsSync('app/[symbol]/WorkspaceSkeleton.tsx')).toBe(true);
    // 判定必须在 Suspense 之前：页面里 notFound() 的调用点要早于 <Suspense。
    const code = stripComments(page);
    expect(code.indexOf('notFound()')).toBeLessThan(code.indexOf('<Suspense'));
  });
});
