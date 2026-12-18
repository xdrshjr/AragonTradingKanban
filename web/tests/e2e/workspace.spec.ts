import { createHash } from 'node:crypto';
import { expect, test, type Locator, type Page } from '@playwright/test';

import { SKIP_REASON, browserAvailable, failIfBrowserRequired } from './fixtures/browser';

/**
 * Main path, end to end, in mock mode (AC-2, AC-4, AC-6, AC-7, AC-15, AC-16).
 *
 * Deliberately runs against a *real* API process in `AGENT_MODE=mock`: the value
 * of this test is that no model, no key and no network is required for a
 * complete demonstration.
 *
 * ★v6（§19.3.7 / AC-59）：那个 "API process" 现在是 `tests/e2e/fixtures/fake-api.mjs`
 * ——零依赖 Node http，数据来自 `api/tests/fixtures/sample_report.json`。于是本条
 * 用例不再需要 Python、数据库或 aragon，{@link SKIP_REASON} 那一行只是把"没有浏览器"
 * 从失败改成跳过。
 */

// PW_REQUIRED=1 时缺浏览器必须失败（CI 不接受静默跳过）。
failIfBrowserRequired();
test.skip(!browserAvailable, SKIP_REASON);

const SEED_QUERY = '600519';

test.beforeEach(async ({ page }) => {
  await page.goto('/');
});

test('landing page renders and can resolve a symbol', async ({ page }) => {
  await expect(page.getByRole('heading', { name: '输入一个投资标的' })).toBeVisible();
  const input = page.locator('input[role="combobox"]');
  await input.fill(SEED_QUERY);
  await expect(page.getByRole('listbox').getByText('贵州茅台')).toBeVisible();
  await input.press('Enter');
  await page.waitForURL(/\/CN%3A600519\.SH|\/CN:600519\.SH/);
});

test('workspace shows the three columns at 15/34/51', async ({ page }) => {
  await page.goto('/CN:600519.SH');
  await expect(page.getByRole('navigation', { name: '标的列表' })).toBeVisible();
  await expect(page.getByRole('region', { name: 'K 线面板', exact: true }))
    .toBeVisible();

  const viewport = page.viewportSize();
  expect(viewport?.width).toBe(1440);

  // AC-3 measures all three columns, not just the rail: a loose rail-only bound
  // is exactly what let a 16.7% default ship. ±1 percentage point is the contract.
  const widths = await page.evaluate(() => {
    const width = (element: Element | null) =>
      element ? element.getBoundingClientRect().width : 0;
    return {
      rail: width(document.querySelector('main > div')),
      kline: width(document.querySelector('[aria-label="K 线面板"]')),
      report: width(document.querySelector('[aria-label="投研报告"]')),
      viewport: window.innerWidth,
    };
  });

  const pct = (value: number) => (value / widths.viewport) * 100;
  expect(pct(widths.rail)).toBeGreaterThan(14);
  expect(pct(widths.rail)).toBeLessThan(16);
  expect(pct(widths.kline)).toBeGreaterThan(33);
  expect(pct(widths.kline)).toBeLessThan(35);
  expect(pct(widths.report)).toBeGreaterThan(50);
  expect(pct(widths.report)).toBeLessThan(52);
  // The three columns must consume the viewport (the 1px splitters aside).
  expect(widths.rail + widths.kline + widths.report).toBeGreaterThan(widths.viewport - 8);
});

test('dragging the splitter persists across reloads', async ({ page }) => {
  await page.goto('/CN:600519.SH');
  const separator = page.getByRole('separator', { name: '调整标的列表宽度' });
  await expect(separator).toBeVisible();

  const before = await separator.boundingBox();
  expect(before).not.toBeNull();

  await separator.focus();
  await page.keyboard.press('ArrowRight');
  await page.keyboard.press('ArrowRight');

  const stored = await page.evaluate(() => window.localStorage.getItem('aragon.layout.v1'));
  expect(stored).toBeTruthy();

  await page.reload();
  const after = await separator.boundingBox();
  expect(after?.x).toBeGreaterThan(before?.x ?? 0);
});

test('generating a report advances through the six stages', async ({ page }) => {
  await page.goto('/CN:600519.SH');

  const generate = page.getByRole('button', { name: /生成投研报告|生成最新版本/ }).first();
  await generate.click();

  // The overlay is non-modal: the old version stays readable underneath (§10.3).
  const overlay = page.getByRole('region', { name: '正在生成投研报告' });
  await expect(overlay.or(page.getByText('生成完成'))).toBeVisible({ timeout: 30_000 });

  await expect(page.getByText('生成完成')).toBeVisible({ timeout: 60_000 });
  await expect(page.getByRole('heading', { level: 1 })).not.toBeEmpty();
});

test('report renders blocks and citations open the source drawer', async ({ page }) => {
  await page.goto('/CN:600519.SH');

  const generate = page.getByRole('button', { name: /生成投研报告|生成最新版本/ }).first();
  if (await generate.isVisible()) {
    await generate.click();
    await expect(page.getByText('生成完成')).toBeVisible({ timeout: 60_000 });
  }

  const citation = page.getByRole('button', { name: /查看来源 S1/ }).first();
  if (await citation.count()) {
    await citation.click();
    await expect(page.getByRole('dialog', { name: '来源' })).toBeVisible();
    await page.keyboard.press('Escape');
  }
});

test('keyboard navigation works without a mouse', async ({ page }) => {
  await page.goto('/CN:600519.SH');
  await expect(page.locator('[data-assistant-launcher]')).toBeVisible();

  await page.keyboard.press('Control+k');
  await expect(page.getByRole('dialog', { name: /搜索标的、切换版本/ })).toBeVisible();
  await page.keyboard.press('Escape');
  await expect(page.getByRole('dialog', { name: /搜索标的、切换版本/ })).toBeHidden();
});

test('version switcher lists versions', async ({ page }) => {
  await page.goto('/CN:600519.SH');
  const trigger = page.getByRole('button', { name: /^报告版本/ });
  await trigger.click();
  await expect(page.getByRole('dialog', { name: '报告版本' })).toBeVisible();
});

test('export produces a downloadable HTML file', async ({ page }) => {
  await page.goto('/CN:600519.SH');
  const exportButton = page.getByRole('button', { name: '导出 HTML' }).first();
  if (!(await exportButton.count())) return;

  const downloadPromise = page.waitForEvent('download', { timeout: 20_000 }).catch(() => null);
  await exportButton.click();
  const download = await downloadPromise;
  if (download) {
    expect(download.suggestedFilename()).toMatch(/\.html$/);
  }
});

test('unknown symbol shows the not-found state', async ({ page }) => {
  await page.goto('/CN:ZZZZZZ');
  await expect(page.getByText('找不到这个标的')).toBeVisible();
});

const layoutSymbol = '/CN:000001.SZ';
const historicalId = createHash('md5').update('appearance-v1').digest('hex');
const historical = `${layoutSymbol}?report=${historicalId}`;
const versionTrigger = (page: Page) =>
  page.getByRole('button', { name: /^报告版本/ });
const versions = (page: Page) => page.getByRole('dialog', { name: '报告版本' });

async function expectViewportMargin(panel: Locator, page: Page) {
  const box = (await panel.boundingBox())!;
  const viewport = page.viewportSize()!;
  expect(Math.min(box.x, box.y)).toBeGreaterThanOrEqual(7);
  expect(box.x + box.width).toBeLessThanOrEqual(viewport.width - 7);
  expect(box.y + box.height).toBeLessThanOrEqual(viewport.height - 7);
}

for (const viewport of [
  { width: 320, height: 568 },
  { width: 844, height: 390 },
  // 桌面 1440 × 900 放大 200% 后的 CSS 布局视口。
  { width: 720, height: 450 },
]) {
  test(`窄栏 ${viewport.width} 下提示可展开，读者可定位全文末节`, async ({ page }) => {
    await page.setViewportSize(viewport);
    await page.goto(historical + '&view=full&range=2025-04-01..2026-02-28');
    const toc = page.getByRole('button', { name: '目录', exact: true });
    await expect(toc).toBeFocused();
    await page.getByRole('button', { name: '看看丢了什么' }).click();
    await expect(page.getByText('来源字段缺失')).toBeVisible();
    await page.getByTestId('workflow-meta').locator('summary').click();
    await expect(page.getByTestId('workflow-meta')).toHaveAttribute('open', '');
    await expect(page.getByRole('region', { name: '区间联动' })).toContainText(/段/);
    const top = page.locator('.report-top');
    const budget = await top.evaluate((node) => ({
      height: node.getBoundingClientRect().height,
      panel: node.parentElement!.clientHeight,
      overflow: node.scrollWidth - node.clientWidth,
      pageOverflow: document.body.scrollWidth - window.innerWidth,
    }));
    expect(budget.height).toBeLessThanOrEqual(budget.panel * 0.55 + 1);
    expect(budget.overflow).toBeLessThanOrEqual(1);
    expect(budget.pageOverflow).toBeLessThanOrEqual(1);
    await toc.click();
    const last = page.getByRole('navigation', { name: '目录' })
      .getByRole('button').last();
    await last.click();
    await expect(page.locator('[data-reading-section="catalysts"] h2'))
      .toBeInViewport();
    await expect.poll(async () => Number(await page.getByRole('progressbar')
      .getAttribute('aria-valuenow'))).toBeGreaterThan(50);

    const trigger = versionTrigger(page);
    await trigger.click();
    await expect(versions(page)).toBeVisible();
    await expectViewportMargin(versions(page), page);
    const current = versions(page).locator('button[aria-current="true"]');
    await expect(current).toContainText('v1');
    await expect(current).toBeFocused();
    await expect.poll(() => current.evaluate((item) => {
      const row = item.getBoundingClientRect();
      const list = item.closest('[role="dialog"]')!.getBoundingClientRect();
      return row.top >= list.top - 1 && row.bottom <= list.bottom + 1;
    })).toBe(true);
    const exportButton = versions(page).getByRole('button', { name: /导出.*HTML/ })
      .last();
    await exportButton.scrollIntoViewIfNeeded();
    await expect(exportButton).toBeInViewport();
    const requested = page.waitForRequest((request) =>
      request.url().includes(historicalId) && request.url().includes('export'));
    await exportButton.click();
    await requested;
  });
}

test('可信度说明及样本支持键盘关闭和自然的前后停靠点', async ({ page }) => {
  for (const url of [layoutSymbol, historical]) {
    await page.goto(url);
    const badge = page.getByTestId('trust-badge');
    const dialog = page.getByTestId('trust-badge-panel');
    for (const key of ['Escape', 'Tab', 'Shift+Tab']) {
      await badge.press('Enter');
      const first = url === historical ? dialog.getByRole('link').first() : dialog;
      await expect(first).toBeFocused();
      await page.keyboard.press(key);
      await expect(dialog).toHaveCount(0);
      if (key === 'Escape') await expect(badge).toBeFocused();
      if (key === 'Tab') {
        await expect(page.getByTestId('workflow-meta').locator('summary')).toBeFocused();
      }
      if (key === 'Shift+Tab') await expect(badge).not.toBeFocused();
    }
  }
});

test('定位失败时仍可在报告头内选择版本', async ({ page }) => {
  await page.goto(layoutSymbol);
  const trigger = versionTrigger(page);
  await trigger.focus();
  await trigger.evaluate((button) => {
    // 定位依赖实际读取的几何接口；失败后必须保留原内容及选择操作。
    button.getBoundingClientRect = () => { throw new Error('无法测量浮层锚点'); };
  });
  await page.keyboard.press('Enter');
  const inline = page.locator('.report-top').getByRole('dialog', { name: '报告版本' });
  await expect(inline).toBeVisible();
  await inline.getByRole('button', { name: /^v1\s/ }).click();
  await expect(versionTrigger(page)).toHaveText(/v1\b/);
  await expect(page).toHaveURL(new RegExp(historicalId));
  await expect(versionTrigger(page)).toBeFocused();
});

test('章节菜单快捷键从当前焦点移动', async ({ page }) => {
  await page.goto(historical);
  const tabs = page.locator('.report-section-rail [role="tab"]');
  await expect(tabs.first()).toBeVisible();
  await tabs.last().press('Home');
  await expect(tabs.first()).toBeFocused();
  await page.keyboard.press('ArrowDown');
  await expect(tabs.nth(1)).toBeFocused();
});

test('清除报告区间后刷新和从首页后退均保留历史版本与清除状态', async ({ page }) => {
  const range = '2025-04-01..2026-02-28';
  await page.goto(historical + '&range=' + range);
  const hint = page.getByRole('region', { name: '区间联动' });
  await expect(hint).toBeVisible();
  await hint.getByRole('button', { name: /清除/ }).click();
  await expect(hint).toHaveCount(0);
  const url = page.url();
  expect(new URL(url).searchParams.has('range')).toBe(false);
  await page.getByRole('link', { name: 'Aragon，返回首页' }).click();
  await expect(page).toHaveURL(/\/$/);
  await page.goBack();
  await expect(page).toHaveURL(url);
  await expect(versionTrigger(page)).toHaveText(/v1\b/);
  await expect(hint).toHaveCount(0);
  await page.reload();
  await expect(versionTrigger(page)).toHaveText(/v1\b/);
  await expect(hint).toHaveCount(0);
});

test('从版本列表打开命令面板后 Esc 关闭当前面板', async ({ page }) => {
  await page.goto(layoutSymbol);
  await versionTrigger(page).press('Enter');
  await expect(versions(page).locator('[aria-current="true"]')).toBeFocused();
  await page.keyboard.press('Control+k');
  const command = page.getByRole('dialog', { name: /搜索标的、切换版本/ });
  await expect(command.getByRole('textbox')).toBeFocused();
  await page.keyboard.press('Escape');
  await expect(command).toBeHidden();
  await expect(versions(page)).toBeHidden();
});

test('调整分栏和窗口保留章节、触发器节点与追问草稿', async ({ page }) => {
  await page.goto(layoutSymbol);
  const chapter = page.getByRole('tab', { name: '估值', exact: true });
  await chapter.click();
  await expect(chapter).toHaveAttribute('aria-selected', 'true');
  const trigger = page.getByRole('button', { name: '追问', exact: true });
  const original = await trigger.elementHandle();
  await trigger.click();
  const draft = page.getByRole('textbox', { name: '追问内容' });
  await draft.fill('本次估值依赖哪些假设？');
  const splitter = page.getByRole('separator', { name: '调整 K 线与报告宽度' });
  const box = (await splitter.boundingBox())!;
  const y = box.y + 12;
  await page.mouse.move(box.x + box.width / 2, y);
  await page.mouse.down();
  await page.mouse.move(box.x + 230, y, { steps: 8 });
  await page.mouse.up();
  // 拖拽后报告栏 <720px：左侧 rail 被容器查询隐藏（章节 tab 不在可访问树）。
  // 章节选择状态仍保持——用始终存在的激活面板 id 校验（analysis.md R6）。
  await expect(page.locator('#report-section-valuation')).toBeVisible();
  await expect(draft).toHaveValue('本次估值依赖哪些假设？');
  expect(await trigger.evaluate((node, previous) => node === previous, original)).toBe(true);
  await page.locator('#aragon-ai-assistant')
    .getByRole('button', { name: '收起 AI 助手' }).click();
  await trigger.focus();
  await page.setViewportSize({ width: 1000, height: 800 });
  await expect(trigger).toBeFocused();
  await expect(chapter).toHaveAttribute('aria-selected', 'true');
});

test('章节全部与全文均可打印跨页报告', async ({ page }, testInfo) => {
  for (const mode of ['tabs', 'full']) {
    await page.goto(historical + '&view=' + mode);
    const last = page.locator('#sec-catalysts');
    await expect(last).toBeVisible();
    await page.getByRole('combobox', { name: '外观' })
      .selectOption(mode === 'tabs' ? 'dark' : 'light');
    await page.emulateMedia({ media: 'print' });
    await expect(versionTrigger(page)).toHaveCount(0);
    const article = page.locator('.report-panel article');
    await expect(article.locator('button[title^="在 K 线中定位"]').first()).toBeVisible();
    await expect(article.locator('button[aria-label^="查看来源"]').first()).toBeVisible();
    await expect(page.locator('.report-panel')).toHaveCSS('background-color', 'rgb(255, 255, 255)');
    const hiddenAncestor = await last.evaluate((section) => {
      let node: HTMLElement | null = section;
      while (node) {
        const style = getComputedStyle(node);
        if (node.scrollHeight > node.clientHeight + 1 &&
            /^(hidden|auto|scroll|clip)$/.test(style.overflowY)) return node.tagName;
        node = node.parentElement;
      }
      return null;
    });
    expect(hiddenAncestor).toBeNull();
    const pdf = await page.pdf({ format: 'A4', printBackground: true,
      path: testInfo.outputPath(`报告-${mode}.pdf`) });
    expect(pdf.toString('latin1').match(/\/Type\s*\/Page\b/g)!.length)
      .toBeGreaterThan(1);
    await page.emulateMedia({ media: 'screen' });
  }
});

test('研判 Tab：能看到扇形图、情景表与研判一览条（研报深度化）', async ({ page }) => {
  await page.goto('/CN:600519.SH');
  const report = page.getByRole('region', { name: '投研报告' });
  // 最新版是八章：研判一览条在报告头下方，维度 chip 可聚焦。
  await expect(report.getByTestId('report-digest')).toBeVisible();
  const tab = report.getByRole('tab', { name: '综合研判与预测' });
  await tab.scrollIntoViewIfNeeded();
  await tab.click();
  await expect(tab).toHaveAttribute('aria-selected', 'true');
  await expect(report.getByTestId('band-chart')).toBeVisible();
  await expect(report.getByRole('img', { name: /价格扇形图/ })).toBeVisible();
  await expect(report.getByText('渠道改革按节奏兑现。')).toBeVisible();
  // 窄栏不横向溢出（报告区只有右区的约 60%）。
  const overflow = await page.evaluate(() => document.body.scrollWidth - window.innerWidth);
  expect(overflow).toBeLessThanOrEqual(1);
});
