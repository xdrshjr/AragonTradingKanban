/**
 * 取证：逐个导出 header 内 button / select / .theme-select 的边框、底色、圆角、字号，
 * 用于证明「同一个控件里存在两个字号」（label 13px vs select 12px）。
 *
 * 用法（仓库根目录，需先起前端）：
 *   node docs/diagnoses/header-action-buttons-style-inconsistent/probes/probe-borders.mjs \
 *        http://localhost:3000/pricing
 */
import { chromium } from './_playwright.mjs';

const url = process.argv[2] ?? 'http://localhost:3000/pricing';
const browser = await chromium.launch();
const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
await page.goto(url, { waitUntil: 'networkidle' });
await page.waitForTimeout(800);

const out = await page.evaluate(() => {
  const results = [];
  const els = Array.from(document.querySelectorAll('header button, header select, header .theme-select'));
  for (const el of els) {
    const cs = getComputedStyle(el);
    results.push({
      tag: el.tagName.toLowerCase(),
      text: (el.textContent ?? '').trim().slice(0, 16),
      cls: (el.className?.toString() ?? '').slice(0, 120),
      border: cs.borderTopColor,
      borderWidth: cs.borderTopWidth,
      bg: cs.backgroundColor,
      radius: cs.borderTopLeftRadius,
      height: cs.height,
      fontSize: cs.fontSize,
      fontWeight: cs.fontWeight,
    });
  }
  return results;
});
console.log(JSON.stringify(out, null, 2));
await browser.close();
