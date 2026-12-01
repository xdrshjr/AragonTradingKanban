/**
 * 评审复核探针：复算 `docs/diagnoses/kline-panel-style-parity/analysis.md`
 * 的根因数字，并**注入候选修复的 CSS** 量出改完之后还剩什么。
 *
 * 与同目录 `probe-kline-panel-parity.mjs` 的分工：
 *   - 那个量「现状」（读数是事实）；
 *   - 这个量「机制与修法边界」（`min-height` 到底怎么赢、热区会不会抢点击、
 *     读数区能不能透明、抬块高会不会压扁主图、「更多」浮层化后还剩多少位移）。
 *
 * 只读：不改被测代码，所有修复都以 `addStyleTag` 注入到运行时。
 *
 * 前置：
 *   :: 终端 1
 *   cd web
 *   set "FAKE_API_PORT=8010"
 *   node tests/e2e/fixtures/fake-api.mjs
 *
 *   :: 终端 2（dev 在本机起不来，必须生产构建，见 analysis.md §2 环境陷阱）
 *   cd web
 *   set "NEXT_PUBLIC_API_BASE=http://127.0.0.1:8010"
 *   set "INTERNAL_API_BASE=http://127.0.0.1:8010"
 *   set "AGENT_MODE=mock"
 *   npx next start --port 3010
 *
 *   :: 终端 3
 *   cd web
 *   node scripts/probe-kline-panel-parity-review.mjs
 *
 * 退出码 0 = 测量完成；抛错 = 环境没起来。
 */
import { mkdirSync } from 'node:fs';
import { join, resolve } from 'node:path';

import { chromium } from 'playwright';

const BASE = process.env.PROBE_BASE ?? 'http://127.0.0.1:3010';
const SYMBOL = process.env.PROBE_SYMBOL ?? '/CN:600519.SH';
const SHOTS = process.env.PROBE_SHOTS ? resolve(process.env.PROBE_SHOTS) : null;

const round = (value) => Math.round(value * 10) / 10;
const log = (...args) => console.log(...args);

/** 结论 §9.3 里「A′」阶段的收敛版 CSS（与本文件一起复算）。 */
const FIX_A = `
.chart-workbench { background: var(--bg-surface-1); border-right: 0; }
.chart-readout { background: var(--bg-surface-1); }
@media (pointer: coarse) {
  .chart-workbench button, .chart-toolbar summary, .chart-settings button {
    min-height: 40px; min-width: 40px;
  }
}
@media (pointer: fine) {
  .chart-workbench button, .chart-toolbar summary, .chart-settings button {
    min-height: 0; min-width: 0;
  }
}
.chart-workbench .chart-tool-button {
  min-height: 28px; padding: 0 10px; font-size: 12px;
  border-radius: var(--radius-sm); border: 1px solid var(--border-control);
}
`;

/** 结论 §9.3 里「C′」阶段的收敛版 CSS。 */
const FIX_C = `
@container (max-width: 560px) { .chart-readout { height: max(236px, 30dvh); } }
@container (max-width: 340px) { .chart-readout { height: max(312px, 40dvh); } }
.chart-toolbar { max-height: none; overflow: visible; }
.chart-toolbar-more[open] { padding-bottom: 0; }
.chart-toolbar-more > .chart-toolbar-actions {
  position: absolute; top: calc(100% - 2px); right: 6px;
  width: min(360px, calc(100% - 12px)); max-height: 62dvh; overflow: auto;
  padding: 8px; border: 1px solid var(--border-control);
  border-radius: var(--radius-sm); background: var(--bg-surface-2);
  box-shadow: var(--shadow-pop); z-index: 20;
}
`;

/** 页面内测量：一次取回全部结论所需的值。 */
function measure() {
  const roundIn = (value) => Math.round(value * 10) / 10;
  const q = (selector) => document.querySelector(selector);
  const styleOf = (node) => (node ? getComputedStyle(node) : null);
  const box = (node) => (node
    ? { x: roundIn(node.getBoundingClientRect().x),
      y: roundIn(node.getBoundingClientRect().y),
      w: roundIn(node.getBoundingClientRect().width),
      h: roundIn(node.getBoundingClientRect().height) }
    : null);
  const workbench = q('.chart-workbench');
  if (!workbench) return { collapsed: true };
  const readout = q('.chart-readout');
  const grid = q('.chart-readout-grid');
  const indicators = q('.chart-readout-indicators');
  const canvas = q('.chart-pane-main .chart-pane-canvas');
  const mainPane = canvas ? canvas.getBoundingClientRect() : null;
  const report = q('.report-panel');
  const segment = q('.chart-toolbar [role="group"] > button');
  const chartButton = q('.chart-toolbar-more > summary')
    ?? q('.chart-toolbar .chart-tool-button');
  const details = q('details.chart-toolbar-more');
  const popover = q('details.chart-toolbar-more > .chart-toolbar-actions');
  const toolbar = q('.chart-toolbar');
  return {
    width: roundIn(workbench.getBoundingClientRect().width),
    panelBg: styleOf(workbench).backgroundColor,
    readoutBg: readout ? styleOf(readout).backgroundColor : null,
    reportBg: report ? styleOf(report).backgroundColor : null,
    button: chartButton ? { ...box(chartButton),
      font: styleOf(chartButton).fontSize,
      radius: styleOf(chartButton).borderTopLeftRadius,
      border: styleOf(chartButton).borderTopColor } : null,
    segment: segment ? { ...box(segment), font: styleOf(segment).fontSize } : null,
    studioClear: q('.chart-studio-clear') ? box(q('.chart-studio-clear')) : null,
    columns: grid ? styleOf(grid).gridTemplateColumns.split(' ').length : null,
    blockH: readout ? readout.clientHeight : null,
    contentH: readout ? readout.scrollHeight : null,
    clip: readout ? readout.scrollHeight - readout.clientHeight : null,
    indicatorH: indicators ? roundIn(indicators.getBoundingClientRect().height) : null,
    scrollbarWidth: readout ? readout.offsetWidth - readout.clientWidth : null,
    canvasY: mainPane ? roundIn(mainPane.y) : null,
    canvasH: mainPane ? roundIn(mainPane.height) : null,
    canvasBottom: mainPane ? roundIn(mainPane.bottom) : null,
    vh: innerHeight,
    mode: details ? `more-${details.open ? 'open' : 'closed'}` : 'wide',
    toolbarH: toolbar ? roundIn(toolbar.getBoundingClientRect().height) : null,
    toolbarMaxH: toolbar ? styleOf(toolbar).maxHeight : null,
    popover: popover && styleOf(popover).position === 'absolute' ? (() => {
      const rect = popover.getBoundingClientRect();
      const shell = workbench.getBoundingClientRect();
      return {
        left: roundIn(rect.left), right: roundIn(rect.right),
        top: roundIn(rect.top), bottom: roundIn(rect.bottom),
        insideColumn: rect.left >= shell.left - 1 && rect.right <= shell.right + 1,
        insideViewport: rect.top >= 0 && rect.bottom <= innerHeight,
      };
    })() : null,
  };
}

async function shot(page, name) {
  if (!SHOTS) return;
  mkdirSync(SHOTS, { recursive: true });
  await page.locator('.chart-workbench').screenshot({ path: join(SHOTS, `${name}.png`) });
}

const browser = await chromium.launch();

async function open({ width = 1484, height = 786, theme = 'dark' } = {}) {
  const context = await browser.newContext({ viewport: { width, height } });
  const page = await context.newPage();
  await page.addInitScript((value) => {
    localStorage.setItem('aragon.theme.v1', value);
    localStorage.removeItem('aragon.layout.v1');
  }, theme);
  await page.goto(BASE + SYMBOL, { waitUntil: 'domcontentloaded' });
  await page.waitForSelector('.chart-workbench', { timeout: 60_000 });
  await page.waitForTimeout(900);
  return { context, page };
}

/* ── 0. 机制：`min-height` 是被「级联层」打败的吗？ ────────────────── */
{
  const page = await browser.newPage();
  await page.goto(`${BASE}/`, { waitUntil: 'domcontentloaded' });
  const mechanism = await page.evaluate(() => {
    document.body.innerHTML = `
      <div id="layer"><button style="height:24px">x</button></div>
      <div id="unlayer"><button style="height:24px">y</button></div>
      <style>@layer utilities { #layer button { min-height: 40px; } }</style>
      <style>#unlayer button { min-height: 40px; }</style>`;
    return {
      layered: getComputedStyle(document.querySelector('#layer button')).height,
      unlayered: getComputedStyle(document.querySelector('#unlayer button')).height,
    };
  });
  log('\n══ 0. 机制复核：`height:24px` + `min-height:40px`');
  log(`  写在 @layer utilities 里 → height = ${mechanism.layered}`);
  log(`  未分层              → height = ${mechanism.unlayered}`);
  log('  两者相同 ⇒ 这是 min-height 天生压过 height，与级联层无关'
    + '（analysis.md §3.3 的归因已就地更正）');
  await page.close();
}

/* ── 1. 现状基线 ───────────────────────────────────────────────────── */
const base = await open();
{
  const before = await base.page.evaluate(measure);
  log('\n══ 1. 现状（dark 1484×786，默认比例与默认偏好）');
  log(`  栏宽 ${before.width}；面板底色 ${before.panelBg} / 读数 ${before.readoutBg}`
    + ` / 右栏 ${before.reportBg}`);
  log(`  按钮 ${JSON.stringify(before.button)}`);
  log(`  分段 ${JSON.stringify(before.segment)}；副图清除 ${JSON.stringify(before.studioClear)}`);
  log(`  读数：${before.columns} 列，块高 ${before.blockH}，内容 ${before.contentH}，`
    + `裁 ${before.clip}px，滚动条占位 ${before.scrollbarWidth}px`);
  log(`  主图 y=${before.canvasY} 高=${before.canvasH} 底=${before.canvasBottom} / 视口 ${before.vh}`);
  log(`  工具栏 ${before.mode} ${before.toolbarH}px（max-height ${before.toolbarMaxH}）`);
  await shot(base.page, 'review-before');

  /* 「更多」展开的现状位移 */
  const details = base.page.locator('details.chart-toolbar-more');
  if (await details.count()) {
    await details.locator('summary').click();
    await base.page.waitForTimeout(320);
    const opened = await base.page.evaluate(measure);
    log(`  「更多」展开：工具栏 ${before.toolbarH} → ${opened.toolbarH}px，`
      + `主图 y ${before.canvasY} → ${opened.canvasY}`
      + `（Δ ${round(opened.canvasY - before.canvasY)}），底边 ${opened.canvasBottom}`);
    await shot(base.page, 'review-more-open');
    await details.locator('summary').click();
    await base.page.waitForTimeout(200);
  }
}

/* ── 2. 注入 A′：底色 / 令牌 / 热区 ───────────────────────────────── */
{
  await base.page.addStyleTag({ content: FIX_A });
  await base.page.waitForTimeout(350);
  const afterA = await base.page.evaluate(measure);
  log('\n══ 2. 注入 A′（§9.3）');
  log(`  面板底色 ${afterA.panelBg} / 读数 ${afterA.readoutBg} / 右栏 ${afterA.reportBg}`
    + ` ⇒ 两栏同源 = ${afterA.panelBg === afterA.reportBg}`);
  log(`  按钮 ${JSON.stringify(afterA.button)}`);
  log(`  分段 ${JSON.stringify(afterA.segment)}；副图清除 ${JSON.stringify(afterA.studioClear)}`);
  await shot(base.page, 'review-after-A');

  /* 伪元素热区在桌面端的真实几何（对 A-3 原始写法的反证）：
     用**隔离夹具**量，避免被页面真实 gap 干扰。 */
  const steal = await base.page.evaluate(() => {
    const style = document.createElement('style');
    style.textContent = `
      .probe-btn { height: 24px; width: 28px; border: 1px solid #888;
        position: relative; background: #fff; }
      .probe-btn::after { content: ''; position: absolute; inset: -6px; }`;
    document.head.appendChild(style);
    const owner = (x, y) => {
      const node = document.elementFromPoint(x, y);
      if (!node) return null;
      return node.tagName === 'BUTTON' ? node.textContent : `(${node.tagName})`;
    };
    const rows = {};
    for (const gap of [1, 5]) {
      const host = document.createElement('div');
      host.style.cssText = `display:inline-flex;gap:${gap}px;position:fixed;`
        + `top:${300 + gap}px;left:400px;z-index:9999;`;
      for (const label of ['A', 'B']) {
        const button = document.createElement('button');
        button.className = 'probe-btn';
        button.textContent = label;
        host.appendChild(button);
      }
      document.body.appendChild(host);
      const [first, second] = host.querySelectorAll('button');
      const a = first.getBoundingClientRect();
      const b = second.getBoundingClientRect();
      const y = a.top + a.height / 2;
      rows[`gap${gap}`] = {
        aRight: Math.round(a.right), bLeft: Math.round(b.left),
        atArightMinus3: owner(a.right - 3, y),
        atArightMinus8: owner(a.right - 8, y),
        inGap: owner((a.right + b.left) / 2, y),
        heightWithPseudo: Math.round(a.height + 12),
      };
      host.remove();
    }
    return rows;
  });
  log('  隔离夹具：两个 28×24 按钮 + `::after{inset:-6px}`');
  for (const [key, row] of Object.entries(steal)) {
    log(`    ${key}: A.right=${row.aRight} B.left=${row.bLeft}；`
      + `A.right−3 命中「${row.atArightMinus3}」、A.right−8 命中「${row.atArightMinus8}」、`
      + `间隙命中「${row.inGap}」；` + `伪热区高度 ${row.heightWithPseudo}px`);
  }
  log('    ⇒ 后一个控件（DOM 顺序靠后者）吞掉整段间隙，并反过来盖住前一个控件'
    + '（gap 1px 时前一个右缘 5px 归后者）；'
    + '且 24px 高的分段按钮加 −6px 只到 36px，**够不到 40px**。');

}

/* ── 3. 注入 C′：读数块高 + 「更多」浮层 ──────────────────────────── */
{
  await base.page.addStyleTag({ content: FIX_C });
  await base.page.waitForTimeout(400);
  const afterC = await base.page.evaluate(measure);
  log('\n══ 3. 注入 C′（§9.3）');
  log(`  读数：${afterC.columns} 列，块高 ${afterC.blockH}，内容 ${afterC.contentH}，裁 ${afterC.clip}px`);
  log(`  主图 y=${afterC.canvasY} 高=${afterC.canvasH}（spec §4.1 下限 240）`);
  const details = base.page.locator('details.chart-toolbar-more');
  const beforeOpen = await base.page.evaluate(measure);
  await details.locator('summary').click();
  await base.page.waitForTimeout(320);
  const opened = await base.page.evaluate(measure);
  log(`  「更多」展开：主图 y ${beforeOpen.canvasY} → ${opened.canvasY}`
    + `（Δ ${round(opened.canvasY - beforeOpen.canvasY)}，断言应为 0）`);
  log(`  浮层几何 ${JSON.stringify(opened.popover)}`);
  await shot(base.page, 'review-after-C-more-open');
  await details.locator('summary').click();
  await base.page.waitForTimeout(200);

  /* I-03：hover 到早期缺数柱，canvas y 不得变 */
  const pane = base.page.locator('.chart-pane-main .chart-pane-canvas').first();
  const paneBox = await pane.boundingBox();
  await base.page.evaluate(() => {
    const body = document.querySelector('.chart-scroll-body');
    if (body) body.scrollTop = 0;
  });
  await base.page.waitForTimeout(200);
  const latest = await base.page.evaluate(measure);
  await base.page.mouse.move(paneBox.x + 40, paneBox.y + 40, { steps: 4 });
  await base.page.waitForTimeout(420);
  const early = await base.page.evaluate(measure);
  log(`  I-03：hover 早期柱 canvas y ${latest.canvasY} → ${early.canvasY}`
    + `（Δ ${round(early.canvasY - latest.canvasY)}，断言 ≤1）`);
  log(`  此时内容 ${early.contentH} vs 块高 ${early.blockH}`
    + ` ⇒ 最坏情况仍需内部滚动 ${early.clip}px（§9.5 的遗留项）`);
  await shot(base.page, 'review-after-C-early-bar');
}
await base.context.close();

/* ── 4. 边界：2 列（抽屉等价）与 5 列 ─────────────────────────────── */
for (const [label, opts, squeeze] of [
  ['2 列（容器压到 330px）', {}, true],
  ['5 列（1920×1080 默认比例）', { width: 1920, height: 1080 }, false],
]) {
  const session = await open(opts);
  await session.page.addStyleTag({ content: `${FIX_A}${FIX_C}` });
  if (squeeze) {
    await session.page.evaluate(() => {
      document.querySelector('.chart-workbench').parentElement.style.width = '330px';
    });
    await session.page.waitForTimeout(400);
  }
  const state = await session.page.evaluate(measure);
  log(`\n══ 4. 边界：${label}（栏宽 ${state.width}）`);
  log(`  ${state.columns} 列，块高 ${state.blockH}，内容 ${state.contentH}，裁 ${state.clip}px`);
  await session.context.close();
}

/* ── 5. 对比度：A′ 之后是否仍满足 appearance.spec.ts:408 ──────────── */
for (const theme of ['light', 'dark']) {
  const session = await open({ theme });
  const contrast = () => session.page.locator('.chart-workbench').evaluate((panel) => {
    const canvas = document.createElement('canvas');
    canvas.width = canvas.height = 1;
    const ctx = canvas.getContext('2d');
    const luminance = () => {
      const data = Array.from(ctx.getImageData(0, 0, 1, 1).data).slice(0, 3)
        .map((value) => {
          const srgb = value / 255;
          return srgb <= 0.04045 ? srgb / 12.92 : ((srgb + 0.055) / 1.055) ** 2.4;
        });
      return 0.2126 * data[0] + 0.7152 * data[1] + 0.0722 * data[2];
    };
    const ratio = (selector, property = 'color') => {
      const element = panel.querySelector(selector);
      if (!element) return null;
      const layers = [];
      let layer = property === 'background-color' ? element.parentElement : element;
      while (layer) {
        layers.unshift(getComputedStyle(layer).backgroundColor);
        layer = layer.parentElement;
      }
      const paint = (color) => { ctx.fillStyle = color; ctx.fillRect(0, 0, 1, 1); };
      paint('white');
      layers.forEach(paint);
      const bg = luminance();
      paint(getComputedStyle(element).getPropertyValue(property));
      const fg = luminance();
      return Math.round(((Math.max(bg, fg) + 0.05) / (Math.min(bg, fg) + 0.05)) * 100) / 100;
    };
    return {
      label: ratio('.chart-readout-metric dt'),
      value: ratio('.chart-readout-metric dd'),
      active: ratio('.chart-tool-button[aria-pressed="true"]'),
      dateBorder: ratio('input[type="date"]', 'border-top-color'),
      line: ratio('.chart-pane-main i', 'background-color'),
    };
  });
  const before = await contrast();
  await session.page.addStyleTag({ content: FIX_A });
  await session.page.waitForTimeout(300);
  const after = await contrast();
  log(`\n══ 5. 对比度 · ${theme}（要求 label/value/active ≥4.5，dateBorder/line ≥3）`);
  log(`  现状 ${JSON.stringify(before)}`);
  log(`  A′ 之后 ${JSON.stringify(after)}`);
  await session.context.close();
}

await browser.close();
log('\n完成（评审复核）。结论与断言见 analysis.md §9「评审结论」。');
