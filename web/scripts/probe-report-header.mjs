/**
 * 诊断探针：量报告页头（.report-top）在各视口宽度下的几何关系。
 *
 * 视口宽度是报告栏宽度的**唯一**输入（`web/lib/layout.ts::computeWidths`），
 * 浏览器缩放同样表现为 CSS 视口变窄 —— 所以这一组测量同时覆盖"拖分隔条"与"改缩放"。
 *
 * 只读：不改被测代码，只重置视口、量 boundingRect、截图。
 * 用法：node scripts/probe-report-header.mjs
 */
import { chromium } from 'playwright';
import { dirname, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

const BASE = process.env.PROBE_BASE ?? 'http://127.0.0.1:3010';
const SYMBOL = '/CN:600519.SH';
// 用脚本自身位置推导截图目录：相对 cwd 写会在 `web/` 下另起一棵 `web/docs/` 假目录。
const OUT = resolve(dirname(fileURLToPath(import.meta.url)),
  '../../docs/diagnoses/report-header-toolbar-overflow/shots');

const VIEWPORTS = [1920, 1770, 1680, 1536, 1440, 1366, 1280, 1100, 960];

const browser = await chromium.launch();
const page = await browser.newPage({ viewport: { width: 1533, height: 813 } });
await page.goto(BASE + SYMBOL, { waitUntil: 'networkidle' });
await page.waitForSelector('.report-top', { timeout: 60_000 });

/** 量一次：所有关键盒子的 rect、行数、溢出、越界、重叠、被裁切。 */
async function measure() {
  return page.evaluate(() => {
    const panel = document.querySelector('.report-panel');
    const top = document.querySelector('.report-top');
    const toolbar = document.querySelector('.report-toolbar');
    const meta = document.querySelector('.report-meta');
    const actions = document.querySelector('.report-actions');
    const tabs = document.querySelector('.report-tabs');
    const panelRect = panel.getBoundingClientRect();

    const box = (node) => {
      if (!node) return null;
      const r = node.getBoundingClientRect();
      return { x: Math.round(r.x), y: Math.round(r.y), w: Math.round(r.width), h: Math.round(r.height) };
    };

    /** 直接子元素逐个量；同时判断"视觉上被容器右侧裁掉"。 */
    const items = (host) => (host ? [...host.children].map((child) => {
      const r = child.getBoundingClientRect();
      return {
        text: (child.getAttribute('aria-label') ?? child.textContent ?? '').trim().slice(0, 18),
        x: Math.round(r.x), y: Math.round(r.y),
        w: Math.round(r.width), h: Math.round(r.height),
        overflowRight: Math.round(r.right - panelRect.right),
        clipped: child.scrollWidth > child.clientWidth + 1,
      };
    }) : []);

    const overlaps = (list) => {
      const hits = [];
      for (let i = 0; i < list.length; i += 1) {
        for (let j = i + 1; j < list.length; j += 1) {
          const a = list[i];
          const b = list[j];
          const ix = Math.min(a.x + a.w, b.x + b.w) - Math.max(a.x, b.x);
          const iy = Math.min(a.y + a.h, b.y + b.h) - Math.max(a.y, b.y);
          if (ix > 1 && iy > 1) hits.push(`${a.text} ↔ ${b.text}`);
        }
      }
      return hits;
    };

    const rows = (list) => new Set(list.map((item) => item.y)).size;
    const metaItems = items(meta);
    const actionItems = items(actions);

    return {
      viewport: window.innerWidth,
      panelWidth: Math.round(panel.clientWidth),
      toolbarDirection: getComputedStyle(toolbar).flexDirection,
      toolbarPadding: getComputedStyle(toolbar).padding,
      toolbarOverflow: toolbar.scrollWidth - toolbar.clientWidth,
      topHeight: Math.round(top.getBoundingClientRect().height),
      topScrollable: top.scrollHeight - top.clientHeight,
      metaRows: rows(metaItems),
      actionRows: rows(actionItems),
      metaItems,
      actionItems,
      metaOverlaps: overlaps(metaItems),
      actionOverlaps: overlaps(actionItems),
      metaPastRight: metaItems.filter((item) => item.overflowRight > 1).map((item) => item.text),
      actionsPastRight: actionItems.filter((item) => item.overflowRight > 1).map((item) => item.text),
      metaClipped: metaItems.filter((item) => item.clipped).map((item) => item.text),
      actionsClipped: actionItems.filter((item) => item.clipped).map((item) => item.text),
      tabsOverflow: (() => {
        const list = document.querySelector('.report-tabs [role="tablist"]');
        return list ? list.scrollWidth - list.clientWidth : null;
      })(),
      tabsBox: box(tabs),
      metaBox: box(meta),
      actionsBox: box(actions),
    };
  });
}

const summary = [];
for (const width of VIEWPORTS) {
  await page.setViewportSize({ width, height: 813 });
  await page.waitForTimeout(350);
  const data = await measure();
  summary.push(data);
  await page.locator('.report-top').screenshot({ path: `${OUT}/top-${width}.png` })
    .catch(() => undefined);

  console.log(`\n=== 视口 ${data.viewport}px → 报告栏 ${data.panelWidth}px ===`);
  console.log(`toolbar: ${data.toolbarDirection} / padding ${data.toolbarPadding} / 溢出 ${data.toolbarOverflow}px`);
  console.log(`行数: meta ${data.metaRows} 行, actions ${data.actionRows} 行, 页头总高 ${data.topHeight}px (可滚 ${data.topScrollable}px)`);
  console.log(`右越界: meta ${JSON.stringify(data.metaPastRight)}`);
  console.log(`右越界: actions ${JSON.stringify(data.actionsPastRight)}`);
  console.log(`被裁字: actions ${JSON.stringify(data.actionsClipped)}`);
  console.log(`重叠: meta ${JSON.stringify(data.metaOverlaps)} actions ${JSON.stringify(data.actionOverlaps)}`);
  console.log(`tabs 横向溢出 ${data.tabsOverflow}px`);
  console.log('actions 从左到右：');
  for (const item of data.actionItems) {
    console.log(`   ${item.text.padEnd(20)} @(${item.x},${item.y}) ${item.w}x${item.h} 越界${item.overflowRight}`);
  }
}

console.log('\n\n=== 汇总 ===');
console.log('视口\t报告栏\ttoolbar方向\tmeta行\tactions行\t页头高\tactions右越界\t页头可滚');
for (const data of summary) {
  console.log([
    data.viewport, data.panelWidth, data.toolbarDirection, data.metaRows,
    data.actionRows, data.topHeight, data.actionsPastRight.length, data.topScrollable,
  ].join('\t'));
}

await browser.close();
