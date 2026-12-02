/**
 * 取证：量 header 右侧各控件的实际盒模型与计算样式，
 * 用来证明「外观（调整颜色）」与「今日剩余 / 用户」不是同一套令牌。
 *
 * 用法（仓库根目录，需先起前端）：
 *   node docs/diagnoses/header-action-buttons-style-inconsistent/probes/probe-header-buttons.mjs \
 *        http://localhost:3000/pricing
 */
import { chromium } from './_playwright.mjs';

const url = process.argv[2] ?? 'http://localhost:3000/pricing';

const PROPS = [
  'height',
  'minHeight',
  'borderRadius',
  'borderTopWidth',
  'borderTopColor',
  'backgroundColor',
  'color',
  'fontSize',
  'fontWeight',
  'paddingLeft',
  'paddingRight',
  'lineHeight',
];

const browser = await chromium.launch();
const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
await page.goto(url, { waitUntil: 'networkidle' });
await page.waitForTimeout(1500);

const report = await page.evaluate((props) => {
  const pick = (el) => {
    const cs = getComputedStyle(el);
    const out = { tag: el.tagName.toLowerCase(), text: (el.textContent ?? '').trim().slice(0, 24) };
    for (const p of props) out[p] = cs[p];
    const box = el.getBoundingClientRect();
    out.box = `${Math.round(box.width)}x${Math.round(box.height)}`;
    return out;
  };
  const rows = [];
  const theme = document.querySelector('.theme-select');
  if (theme) rows.push({ name: '外观（调整颜色）', ...pick(theme) });
  const user = document.querySelector('[data-testid="user-menu-trigger"]');
  if (user) rows.push({ name: '用户', ...pick(user) });
  const quota = document.querySelector('[data-testid="quota-chip"]');
  if (quota) rows.push({ name: '今日剩余', ...pick(quota) });
  const neighbours = Array.from(document.querySelectorAll('header a, header button')).slice(0, 12).map(pick);
  return { rows, neighbours };
}, PROPS);

console.log(JSON.stringify(report, null, 2));
await browser.close();
