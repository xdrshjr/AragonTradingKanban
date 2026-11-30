/**
 * 诊断探针 3：量页头里的"视觉语汇不一致"与"两段对齐"。
 *
 * 这些量在**任何宽度**都成立（不像换行只在窄栏出现），所以它们是「乱」的稳定证据：
 *   - 同一行 5 类芯片：圆角半径、高度、边框、底色各不相同；
 *   - meta 左对齐 + actions 靠右 → 两段没有共同的对齐轴；
 *   - 章节/全文分段控件比其他按钮高。
 *
 * 用法：node scripts/probe-report-header-tokens.mjs
 */
import { chromium } from 'playwright';

const BASE = process.env.PROBE_BASE ?? 'http://127.0.0.1:3010';
const SYMBOL = '/CN:600519.SH';

const browser = await chromium.launch();
const page = await browser.newPage({ viewport: { width: 1920, height: 900 } });
await page.goto(BASE + SYMBOL, { waitUntil: 'networkidle' });
await page.waitForSelector('.report-meta', { timeout: 60_000 });

const result = await page.evaluate(() => {
  const describe = (node, text) => {
    const style = getComputedStyle(node);
    const r = node.getBoundingClientRect();
    return {
      text,
      height: Math.round(r.height * 10) / 10,
      width: Math.round(r.width),
      x: Math.round(r.x),
      right: Math.round(r.right),
      radius: style.borderRadius,
      borderWidth: style.borderTopWidth,
      borderColor: style.borderTopColor,
      background: style.backgroundColor,
      fontSize: style.fontSize,
      lineHeight: style.lineHeight,
      padding: style.padding,
      color: style.color,
    };
  };

  const meta = document.querySelector('.report-meta');
  const actions = document.querySelector('.report-actions');
  const toolbar = document.querySelector('.report-toolbar');
  const panel = document.querySelector('.report-panel');
  const panelRect = panel.getBoundingClientRect();

  return {
    panel: { x: Math.round(panelRect.x), width: Math.round(panelRect.width) },
    toolbarDirection: getComputedStyle(toolbar).flexDirection,
    meta: [
      ...meta.children,
    ].map((child, index) => describe(child,
      `${index}:${(child.getAttribute('aria-label') ?? child.textContent ?? '').trim().slice(0, 14)}`)),
    actions: [
      ...actions.children,
    ].map((child, index) => describe(child,
      `${index}:${(child.getAttribute('aria-label') ?? child.textContent ?? '').trim().slice(0, 14)}`)),
    metaBox: describe(meta, 'meta'),
    actionsBox: describe(actions, 'actions'),
  };
});

console.log(`报告栏宽 ${result.panel.width}px，toolbar 方向 ${result.toolbarDirection}\n`);
console.log('── 信息条（.report-meta）───────────────────────────────');
console.log('项目\t高\t宽\t圆角\t边框\t字号\t内边距');
for (const item of result.meta) {
  console.log([item.text, item.height, item.width, item.radius, item.borderWidth, item.fontSize, item.padding].join('\t'));
}
console.log('\n── 操作条（.report-actions）────────────────────────────');
for (const item of result.actions) {
  console.log([item.text, item.height, item.width, item.radius, item.borderWidth, item.fontSize, item.padding].join('\t'));
}
console.log('\n── 对齐 ────────────────────────────────────────────────');
console.log(`meta   左 ${result.metaBox.x} 右 ${result.metaBox.right} 高 ${result.metaBox.height}`);
console.log(`actions 左 ${result.actionsBox.x} 右 ${result.actionsBox.right} 高 ${result.actionsBox.height}`);
console.log(`左轴差 ${result.actionsBox.x - result.metaBox.x}px`);

const heights = new Set(result.actions.map((item) => item.height));
const radii = new Set(result.actions.map((item) => item.radius));
const metaRadii = new Set(result.meta.map((item) => item.radius));
console.log(`\nactions 高度集合 ${JSON.stringify([...heights])}`);
console.log(`actions 圆角集合 ${JSON.stringify([...radii])}`);
console.log(`meta 圆角集合 ${JSON.stringify([...metaRadii])}`);

await browser.close();
