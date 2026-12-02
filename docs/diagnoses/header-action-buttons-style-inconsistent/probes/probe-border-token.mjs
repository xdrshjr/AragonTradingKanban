/**
 * 取证：把同一组 Tailwind class 分别贴到 <button> 与 <a>，
 * 证明 globals.css:168-171 的「强边框重定向到 --border-control」只命中表单元素，
 * <a> 拿到的仍是弱描边。这决定了 QuotaChip 在 <a>/<button> 两态间会视觉跳变。
 *
 * 用法（仓库根目录，需先起前端）：
 *   node docs/diagnoses/header-action-buttons-style-inconsistent/probes/probe-border-token.mjs \
 *        http://localhost:3000/pricing
 */
import { chromium } from './_playwright.mjs';

const url = process.argv[2] ?? 'http://localhost:3000/pricing';
const browser = await chromium.launch();
const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
await page.goto(url, { waitUntil: 'networkidle' });
await page.waitForTimeout(600);

const out = await page.evaluate(() => {
  const host = document.createElement('div');
  host.style.cssText = 'position:fixed;left:0;top:0;opacity:0;pointer-events:none';
  const cls =
    'inline-flex h-7 items-center gap-1.5 rounded-full border border-[var(--border-strong)] ' +
    'bg-[var(--bg-surface-2)] px-2.5 text-[11.5px] font-medium';
  host.innerHTML =
    `<button id="as-button" class="${cls}">b</button>` +
    `<a id="as-anchor" href="#" class="${cls}">a</a>`;
  document.body.appendChild(host);
  const read = (id) => {
    const cs = getComputedStyle(document.getElementById(id));
    return { border: cs.borderTopColor, bg: cs.backgroundColor, radius: cs.borderTopLeftRadius };
  };
  return { asButton: read('as-button'), asAnchor: read('as-anchor') };
});
console.log(JSON.stringify(out, null, 2));
await browser.close();
