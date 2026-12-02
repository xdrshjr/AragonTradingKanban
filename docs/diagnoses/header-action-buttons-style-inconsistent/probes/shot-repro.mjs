/**
 * 取证：截最小复现页 repro/header-buttons.html，并打印三个控件的几何。
 *
 * 用法（仓库根目录，不需要起前端）：
 *   node docs/diagnoses/header-action-buttons-style-inconsistent/probes/shot-repro.mjs \
 *        docs/diagnoses/header-action-buttons-style-inconsistent/repro/header-buttons.html \
 *        docs/diagnoses/header-action-buttons-style-inconsistent/repro/repro-current.png
 */
import { chromium } from './_playwright.mjs';
import { pathToFileURL } from 'node:url';
import { resolve } from 'node:path';

const file = resolve(process.argv[2] ?? 'repro/header-buttons.html');
const out = process.argv[3] ?? 'repro-current.png';

const browser = await chromium.launch();
const page = await browser.newPage({ viewport: { width: 900, height: 420 }, deviceScaleFactor: 2 });
await page.goto(pathToFileURL(file).href);
await page.waitForTimeout(300);

const metrics = await page.evaluate(() => {
  const read = (sel) => {
    const el = document.querySelector(sel);
    const cs = getComputedStyle(el);
    const r = el.getBoundingClientRect();
    const row = document.querySelector('#current').getBoundingClientRect();
    return {
      sel,
      box: `${Math.round(r.width)}x${Math.round(r.height)}`,
      height: cs.height,
      radius: cs.borderRadius,
      bg: cs.backgroundColor,
      fontSize: cs.fontSize,
      fontWeight: cs.fontWeight,
      topInset: Math.round(r.top - row.top),
      bottomInset: Math.round(row.bottom - r.bottom),
    };
  };
  return [read('.theme-select'), read('.quota-chip'), read('.user-trigger')];
});
console.log(JSON.stringify(metrics, null, 2));

await page.screenshot({ path: out, fullPage: true });
await browser.close();
