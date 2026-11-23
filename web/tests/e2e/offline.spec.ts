import { expect, test } from '@playwright/test';

import { SKIP_REASON, browserAvailable, failIfBrowserRequired } from './fixtures/browser';

/**
 * 离线只读（A5 / AC-37 / AC-45 / §18.3.7），端到端。
 *
 * ⚠️ 这条用例**必须**跑在生产构建上：`lib/offline.ts` 在任何非生产环境里都是
 * 彻底的 no-op（开发期注册 service worker 会干扰 HMR，是设计决定，不是缺陷）。
 * 默认的 `playwright.config.ts` 起的是 `next dev`（3010），因此这里显式跳过，并给出
 * 一条能跑的命令：
 *
 *     npm --prefix web run build
 *     E2E_PRODUCTION=1 E2E_BASE_URL=http://127.0.0.1:3010 npx playwright test offline
 *
 * ★v6（§19.3.7 / AC-59）：`E2E_PRODUCTION=1` 同时把 webServer 换成 `next start`；
 * 后端仍是 fake API，所以这条用例也不需要 Python。
 *
 * 单元层对同一批语义的覆盖不依赖环境，见 `web/tests/offline.test.ts`。
 */

failIfBrowserRequired();
// 顺序有意：先按环境跳过（没有生产构建时，浏览器在不在都无意义），再按浏览器状态跳过。
test.skip(!(process.env.E2E_PRODUCTION === '1'), '需要生产构建（service worker 只在 production 注册）');
test.skip(!browserAvailable, SKIP_REASON);

const SYMBOL = '/CN:600519.SH';

test('读过的报告在离线状态下仍能打开，并标注"离线副本"', async ({ page, context }) => {
  // 第一次访问：SW 注册 + 预缓存壳与报告文档。
  await page.goto(SYMBOL);
  await expect(page.getByRole('region', { name: '投研报告' })).toBeVisible();
  await page.evaluate(async () => {
    await navigator.serviceWorker.ready;
  });
  await expect.poll(() => page.evaluate(() =>
    Boolean(navigator.serviceWorker.controller))).toBe(true);

  // 再访问一次，让导航请求真的由 SW 接管（第一次只完成了安装）。
  await page.reload();
  await expect(page.getByRole('region', { name: '投研报告' })).toBeVisible();
  await expect.poll(() => page.evaluate(async () =>
    Boolean(await caches.match(location.href)))).toBe(true);

  await context.setOffline(true);
  try {
    await page.reload();

    // 断言一：不是白屏——报告正文还在。
    await expect(page.getByRole('region', { name: '投研报告' })).toBeVisible();
    // 断言二：离线副本必须自证过期（★V4-P1-9），不能冒充新报告。
    await expect(page.getByRole('status').filter({ hasText: '离线副本' })).toBeVisible();
    const sameReport = await page.goto(SYMBOL + '?section=valuation');
    expect(sameReport?.status()).toBe(200);
    await expect(page.getByRole('region', { name: '投研报告' })).toBeVisible();
  } finally {
    await context.setOffline(false);
  }
});

test('断网时可读旧游客副本，联网访问后缓存替换为新版', async ({ page, context }) => {
  await page.goto(SYMBOL);
  await expect(page.getByRole('region', { name: '投研报告' })).toBeVisible();
  await page.evaluate(() => navigator.serviceWorker.ready.then(() => true));
  await expect.poll(() => page.evaluate(() =>
    Boolean(navigator.serviceWorker.controller))).toBe(true);
  await page.reload();
  await expect.poll(() => page.evaluate(async () =>
    Boolean(await caches.match(location.href)))).toBe(true);
  await page.evaluate(async () => {
    const cache = await caches.open('aragon-offline-v2');
    await cache.put(location.href, new Response(
      '<!doctype html><html lang="zh"><meta charset="utf-8"><h1>旧版游客报告</h1></html>',
      { headers: { 'content-type': 'text/html; charset=utf-8', 'X-Aragon-Viewer': 'guest' } },
    ));
    localStorage.setItem('aragon.theme.v1', 'light');
  });
  await context.setOffline(true);
  await page.reload();
  await expect(page.getByRole('heading', { name: '旧版游客报告' })).toBeVisible();
  await context.setOffline(false);
  await page.reload();
  await expect(page.getByRole('region', { name: '投研报告' })).toBeVisible();
  await expect.poll(() => page.evaluate(async () => {
    const cached = await caches.match(location.href);
    return (await cached?.text())?.includes('aragon.theme.v1');
  })).toBe(true);
  await context.setOffline(true);
  await page.reload();
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'light');
  await expect(page.getByRole('region', { name: '投研报告' })).toBeVisible();
});

for (const mode of ['light', 'dark', 'system'] as const) {
  test(`离线访问未缓存的路径时，503 说明采用 ${mode} 配色`, async ({
    page, context,
  }) => {
    await page.emulateMedia({ colorScheme: 'light' });
    await page.goto('/');
    await page.getByRole('combobox', { name: '外观' }).selectOption(mode);
    await page.evaluate(() => navigator.serviceWorker.ready.then(() => true));
    await expect.poll(() => page.evaluate(() =>
      Boolean(navigator.serviceWorker.controller))).toBe(true);
    await context.setOffline(true);
    const response = await page.goto('/offline-appearance-miss');
    expect(response?.status()).toBe(503);
    await expect(page.getByRole('heading', { name: '离线副本不可用' }))
      .toBeVisible();
    const light = mode !== 'dark';
    await expect(page.locator('body')).toHaveCSS('background-color',
      light ? 'rgb(251, 250, 247)' : 'rgb(11, 12, 14)');
    await expect(page.locator('p').first()).toHaveCSS('color',
      light ? 'rgb(72, 83, 77)' : 'rgb(160, 165, 173)');
  });
}
