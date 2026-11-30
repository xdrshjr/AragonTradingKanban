/**
 * 诊断探针 2：把报告栏拖到最小/最大，量页头在**极窄**下的崩塌。
 *
 * 为什么必须拖分隔条而不是改 CSS 变量：栏宽由 `web/lib/layout.ts::computeWidths()`
 * 在 resize/拖拽时写回 `--report-w`，外部改变量会被下一次 resize 覆盖。
 *
 * 用法：node scripts/probe-report-header-narrow.mjs
 */
import { chromium } from 'playwright';
import { dirname, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

const BASE = process.env.PROBE_BASE ?? 'http://127.0.0.1:3010';
const SYMBOL = '/CN:600519.SH';
// 用脚本自身位置推导截图目录：相对 cwd 写会在 `web/` 下另起一棵 `web/docs/` 假目录。
const OUT = resolve(dirname(fileURLToPath(import.meta.url)),
  '../../docs/diagnoses/report-header-toolbar-overflow/shots');

const browser = await chromium.launch();
const page = await browser.newPage({ viewport: { width: 1533, height: 813 } });
await page.goto(BASE + SYMBOL, { waitUntil: 'networkidle' });
await page.waitForSelector('.report-top', { timeout: 60_000 });

const splitter = page.getByRole('separator', { name: '调整 K 线与报告宽度' });

async function dragTo(x) {
  const box = await splitter.boundingBox();
  await page.mouse.move(box.x + box.width / 2, box.y + 10);
  await page.mouse.down();
  await page.mouse.move(x, box.y + 10, { steps: 12 });
  await page.mouse.up();
  await page.waitForTimeout(250);
}

async function measure(label) {
  const data = await page.evaluate(() => {
    const panel = document.querySelector('.report-panel');
    const top = document.querySelector('.report-top');
    const toolbar = document.querySelector('.report-toolbar');
    const meta = document.querySelector('.report-meta');
    const actions = document.querySelector('.report-actions');
    const tabsList = document.querySelector('.report-tabs [role="tablist"]');
    const panelRect = panel.getBoundingClientRect();

    const items = (host) => (host ? [...host.children].map((child) => {
      const r = child.getBoundingClientRect();
      return {
        text: (child.getAttribute('aria-label') ?? child.textContent ?? '').trim().slice(0, 16),
        x: Math.round(r.x), y: Math.round(r.y),
        w: Math.round(r.width), h: Math.round(r.height),
        pastRight: Math.round(r.right - panelRect.right),
      };
    }) : []);

    // 章节 Tab 被横向切掉多少个
    const tabButtons = tabsList ? [...tabsList.querySelectorAll('[role="tab"]')] : [];
    const visibleTabs = tabButtons.filter((tab) => {
      const r = tab.getBoundingClientRect();
      const lr = tabsList.getBoundingClientRect();
      return r.right <= lr.right + 1 && r.left >= lr.left - 1;
    }).length;

    const actionItems = items(actions);
    const metaItems = items(meta);
    return {
      panelWidth: Math.round(panel.clientWidth),
      direction: getComputedStyle(toolbar).flexDirection,
      topHeight: Math.round(top.getBoundingClientRect().height),
      topScroll: top.scrollHeight - top.clientHeight,
      metaRows: new Set(metaItems.map((i) => i.y)).size,
      actionRows: new Set(actionItems.map((i) => i.y)).size,
      metaItems,
      actionItems,
      metaPast: metaItems.filter((i) => i.pastRight > 1).map((i) => i.text),
      actionPast: actionItems.filter((i) => i.pastRight > 1).map((i) => i.text),
      tabs: { total: tabButtons.length, visible: visibleTabs,
        overflow: tabsList ? tabsList.scrollWidth - tabsList.clientWidth : null },
    };
  });
  console.log(`\n=== ${label}：报告栏 ${data.panelWidth}px（toolbar ${data.direction}）===`);
  console.log(`页头高 ${data.topHeight}px / 内部可滚 ${data.topScroll}px`);
  console.log(`meta ${data.metaRows} 行 · actions ${data.actionRows} 行`);
  console.log(`章节 Tab ${data.tabs.visible}/${data.tabs.total} 可见，横向溢出 ${data.tabs.overflow}px`);
  console.log(`右越界 meta=${JSON.stringify(data.metaPast)} actions=${JSON.stringify(data.actionPast)}`);
  console.log('meta 项：');
  for (const item of data.metaItems) {
    console.log(`   ${item.text.padEnd(16)} @(${item.x},${item.y}) ${item.w}x${item.h}`);
  }
  console.log('actions：');
  for (const item of data.actionItems) {
    console.log(`   ${item.text.padEnd(16)} @(${item.x},${item.y}) ${item.w}x${item.h}`);
  }
  await page.locator('.report-top').screenshot({ path: `${OUT}/${label}.png` }).catch(() => undefined);
  return data;
}

await dragTo(760);
await measure('narrow-min-460');
await dragTo(1435);
await measure('wide-max');
await dragTo(1000);
await measure('mid-800');

await browser.close();
