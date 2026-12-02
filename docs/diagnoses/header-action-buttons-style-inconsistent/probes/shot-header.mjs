/**
 * 取证：截取真页面视口顶部带（header），产出 header-current.png。
 *
 * 用法（仓库根目录，需先起前端）：
 *   node docs/diagnoses/header-action-buttons-style-inconsistent/probes/shot-header.mjs \
 *        http://localhost:3000/pricing \
 *        docs/diagnoses/header-action-buttons-style-inconsistent/header-current.png
 */
import { chromium } from './_playwright.mjs';

const url = process.argv[2] ?? 'http://localhost:3000/pricing';
const out = process.argv[3] ?? 'header-current.png';

const browser = await chromium.launch();
const page = await browser.newPage({ viewport: { width: 1440, height: 900 }, deviceScaleFactor: 2 });
await page.goto(url, { waitUntil: 'networkidle' });
await page.waitForTimeout(800);

const info = await page.evaluate(() => {
  const el = document.querySelector('.theme-select');
  const r = el.getBoundingClientRect();
  return {
    theme: { x: r.x, y: r.y, w: r.width, h: r.height },
    hasUser: Boolean(document.querySelector('[data-testid="user-menu-trigger"]')),
    hasQuota: Boolean(document.querySelector('[data-testid="quota-chip"]')),
  };
});
console.log(JSON.stringify(info));
await page.screenshot({ path: out, clip: { x: 0, y: 0, width: 1440, height: 110 } });
await browser.close();
