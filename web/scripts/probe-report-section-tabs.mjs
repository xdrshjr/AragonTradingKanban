/**
 * 诊断探针：量报告面板「章节导航」的几何关系（docs/diagnoses/report-section-tabs-layout）。
 *
 * 修复前量 `.report-tabs` 横向页签条的溢出；修复后同一脚本改为量：
 *   - `.report-tabs` 是否已消失（应为 null）
 *   - `.report-section-rail` 竖向菜单在各容器宽度下的显示/隐藏、各项是否竖向排列（y 递增、x 相同）
 *   - `aside.right <= article.left`
 *   - aria-controls 是否悬空、页面与面板是否横向溢出
 *
 * 只读：不改被测代码，只改视口、量 boundingRect、截图。
 * 前置：
 *   cd web
 *   node tests/e2e/fixtures/fake-api.mjs
 *   npx next dev --port 3010   # NEXT_PUBLIC_API_BASE=http://127.0.0.1:8010
 * 用法：
 *   cd web
 *   node scripts/probe-report-section-tabs.mjs
 */
import { mkdirSync } from 'node:fs';
import { dirname, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

import { chromium } from 'playwright';

const BASE = process.env.PROBE_BASE ?? 'http://127.0.0.1:3010';
const SYMBOL = process.env.PROBE_SYMBOL ?? '/CN:600519.SH';
const OUT = resolve(
  dirname(fileURLToPath(import.meta.url)),
  '../../docs/diagnoses/report-section-tabs-layout/shots',
);
mkdirSync(OUT, { recursive: true });

const VIEWPORTS = [
  { width: 1533, height: 813 }, // 用户截图 3042×1624 @2x 的 CSS 视口 → 报告栏 780
  { width: 1440, height: 900 }, // 报告栏 732
  { width: 1920, height: 1080 }, // 报告栏 977
  { width: 900, height: 800 }, // 报告栏 844
  { width: 620, height: 800 }, // 报告栏 564（<720，rail 隐藏）
  { width: 520, height: 800 }, // 报告栏 464（最小 460 附近）
];

const browser = await chromium.launch();
const page = await browser.newPage({ viewport: VIEWPORTS[1] });
await page.goto(BASE + SYMBOL, { waitUntil: 'networkidle' });
await page.waitForSelector('.report-top', { timeout: 60_000 });

async function measure() {
  return page.evaluate(() => {
    const round = (value) => Math.round(value * 10) / 10;
    const box = (node) => {
      if (!node) return null;
      const r = node.getBoundingClientRect();
      return {
        x: round(r.x), y: round(r.y),
        w: round(r.width), h: round(r.height),
        right: round(r.right), bottom: round(r.bottom),
      };
    };
    const panel = document.querySelector('.report-panel');
    const top = document.querySelector('.report-top');
    const tabs = document.querySelector('.report-tabs');
    const rail = document.querySelector('.report-section-rail');
    const article = document.querySelector('#report-body');
    const list = rail?.querySelector('[role="tablist"]') ?? null;
    const visible = [...document.querySelectorAll('[data-print="full"]')]
      .filter((node) => node.getBoundingClientRect().width > 0);
    const visibleWindow = visible.find((node) =>
      node.scrollHeight > node.clientHeight + 1 &&
      /^(auto|scroll)$/.test(getComputedStyle(node).overflowY));
    const listRect = list?.getBoundingClientRect() ?? null;
    const tabsButtons = list ? [...list.querySelectorAll('[role="tab"]')] : [];
    const visibleTabs = tabsButtons.filter((tab) => {
      if (!listRect) return false;
      const r = tab.getBoundingClientRect();
      return r.left >= listRect.left - 0.5 && r.right <= listRect.right + 0.5;
    });
    const railDisplay = rail ? getComputedStyle(rail).display : null;
    const railItems = tabsButtons.map((tab) => box(tab));
    const railRect = rail ? rail.getBoundingClientRect() : null;
    const articleRect = article ? article.getBoundingClientRect() : null;
    const dangling = [...document.querySelectorAll('[role="tab"][aria-controls]')]
      .filter((tab) => !document.getElementById(tab.getAttribute('aria-controls')));
    const tocButton = document.querySelector('.report-toc-button');
    return {
      viewport: { w: innerWidth, h: innerHeight },
      panelWidth: Math.round(panel.clientWidth),
      panel: box(panel),
      top: box(top),
      topHeight: round(top.getBoundingClientRect().height),
      topScrollable: top.scrollHeight - top.clientHeight,
      tabs: box(tabs),
      tabsExists: Boolean(tabs),
      rail: box(rail),
      railDisplay,
      railVisible: railDisplay !== null && railDisplay !== 'none',
      railTabsDisplay: list ? getComputedStyle(list).display : null,
      tablist: box(list),
      tabCount: tabsButtons.length,
      visibleTabCount: visibleTabs.length,
      hiddenTabTitles: tabsButtons
        .filter((tab) => !visibleTabs.includes(tab))
        .map((tab) => tab.textContent?.trim()),
      tabsOverflow: list ? list.scrollWidth - list.clientWidth : 0,
      tabsHorizontalScroll: list ? /auto|scroll/.test(getComputedStyle(list).overflowX) : false,
      railVerticalNav: railItems.length > 1
        ? railItems.every((item, index) => index === 0
          || (item.y > railItems[index - 1].y && item.x === railItems[0].x))
        : null,
      railLeftOfArticle: railRect && articleRect && railRect.width > 0
        ? Math.round(railRect.right) <= Math.round(articleRect.left) + 1
        : null,
      danglingAriaControls: dangling.length,
      tocButtonVisible: tocButton ? getComputedStyle(tocButton).display !== 'none' : null,
      firstTab: box(tabsButtons[0]),
      lastTab: box(tabsButtons[tabsButtons.length - 1]),
      scrollArea: visibleWindow ? box(visibleWindow) : null,
      scrollAreaOverflowY: visibleWindow
        ? visibleWindow.scrollHeight - visibleWindow.clientHeight : null,
      article: box(article),
      horizontalScrollPage: document.body.scrollWidth - innerWidth,
      panelOverflowX: panel.scrollWidth - panel.clientWidth,
    };
  });
}

const summary = [];
for (const viewport of VIEWPORTS) {
  await page.setViewportSize(viewport);
  await page.waitForTimeout(400);
  const data = await measure();
  summary.push(data);
  await page.screenshot({ path: `${OUT}/report-${viewport.width}.png` });
  await page.locator('.report-top').screenshot({ path: `${OUT}/top-${viewport.width}.png` })
    .catch(() => undefined);
  console.log(`\n=== 视口 ${viewport.width}×${viewport.height} → 报告栏 ${data.panelWidth}px ===`);
  console.log(`页头 .report-top 高 ${data.topHeight}px（可滚 ${data.topScrollable}px）`);
  console.log(`.report-tabs 存在=${data.tabsExists}（应为 false）`);
  console.log(`竖向菜单 .report-section-rail display=${data.railDisplay} 可见=${data.railVisible} 盒=${JSON.stringify(data.rail)}`);
  console.log(`菜单项 ${data.tabCount} 个，完全可见 ${data.visibleTabCount} 个；被裁标题：${JSON.stringify(data.hiddenTabTitles)}`);
  console.log(`菜单项竖向排列=${data.railVerticalNav}，rail 在正文左侧=${data.railLeftOfArticle}`);
  console.log(`aria-controls 悬空数=${data.danglingAriaControls}，页头目录入口可见=${data.tocButtonVisible}`);
  console.log(`页面横向溢出 ${data.horizontalScrollPage}px，面板横向溢出 ${data.panelOverflowX}px`);
}

console.log('\n\n=== 汇总 ===');
console.log('视口\t报告栏\t.report-tabs\trail可见\t菜单项\t可见项\t横向溢出\t竖向排列\trail位于正文左\t悬空aria-controls\t页面横溢');
for (const data of summary) {
  console.log([
    data.viewport.w, data.panelWidth, data.tabsExists, data.railVisible,
    data.tabCount, data.visibleTabCount, data.tabsOverflow, data.railVerticalNav,
    data.railLeftOfArticle, data.danglingAriaControls, data.horizontalScrollPage,
  ].join('\t'));
}

await browser.close();
