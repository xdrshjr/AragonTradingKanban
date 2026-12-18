/**
 * 诊断探针：K 线面板（左栏）与研报面板（右栏）的样式规格差异、
 * 以及「拖拽中线缩小左栏」时读数区被静默裁切 / 工具栏顶掉主图的两个症状。
 *
 * 本文件只测量、不改被测代码。它是 `docs/diagnoses/kline-panel-style-parity/
 * analysis.md` 里每条数字的复算入口：同一份脚本在修复前后各跑一次，差值就是修复效果。
 *
 * 前置：前端在跑（npm run dev 或 next start），fake API 在 8010。
 *
 *   # 终端 1
 *   cd web
 *   set "FAKE_API_PORT=8010"
 *   node tests/e2e/fixtures/fake-api.mjs
 *
 *   # 终端 2（生产构建见 analysis.md §2 的环境陷阱）
 *   cd web
 *   set "NEXT_PUBLIC_API_BASE=http://127.0.0.1:8010"
 *   set "INTERNAL_API_BASE=http://127.0.0.1:8010"
 *   set "AGENT_MODE=mock"
 *   npx next start --port 3010        # 或 npx next dev --port 3010
 *
 *   # 终端 3
 *   cd web
 *   node scripts/probe-kline-panel-parity.mjs
 *   set "PROBE_SHOTS=docs/diagnoses/kline-panel-style-parity/shots"  # 可选：存截图（相对仓库根）
 *   node scripts/probe-kline-panel-parity.mjs
 *
 * 退出码 0 = 测量完成（不代表"没缺陷"）；抛错 = 环境没起来。
 */
import { mkdirSync } from 'node:fs';
import { join, resolve } from 'node:path';

import { chromium } from 'playwright';

const BASE = process.env.PROBE_BASE ?? 'http://127.0.0.1:3010';
const SYMBOL = process.env.PROBE_SYMBOL ?? '/CN:600519.SH';
const SHOTS = process.env.PROBE_SHOTS ? resolve(process.env.PROBE_SHOTS) : null;
/** 用户截图 2226×1179 是 1.5 倍 DPR 的物理像素，CSS 视口约 1484×786；1280×860 是常见笔记本。 */
const VIEWPORTS = [[1484, 786], [1280, 860]];

const round = (value) => Math.round(value * 10) / 10;

/** 页面内测量：一次取回全部结论所需的值（在浏览器上下文执行，不能引用 Node 侧的量）。 */
function measure() {
  const round = (value) => Math.round(value * 10) / 10;
  const q = (selector) => document.querySelector(selector);
  const style = (node) => (node ? getComputedStyle(node) : null);
  const box = (node) => (node
    ? { x: round(node.getBoundingClientRect().x), y: round(node.getBoundingClientRect().y),
      w: round(node.getBoundingClientRect().width), h: round(node.getBoundingClientRect().height) }
    : null);
  const workbench = q('.chart-workbench');
  if (!workbench) return { collapsed: true };
  const readout = q('.chart-readout');
  const grid = q('.chart-readout-grid');
  const indicators = q('.chart-readout-indicators');
  const heading = q('.chart-readout-heading');
  const toolbar = q('.chart-toolbar');
  const details = q('details.chart-toolbar-more');
  const canvas = q('.chart-pane-main .chart-pane-canvas');
  const report = q('.report-panel');
  const segment = q('.chart-toolbar [role="group"] > button');
  const segmentGroup = q('.chart-toolbar [role="group"]');
  const chartButton = q('.chart-toolbar-more > summary') ?? q('.chart-toolbar .chart-tool-button');
  const reportButton = q('.report-actions button[aria-label]') ?? q('.report-actions button');
  const reportTab = q('.report-section-rail [role="tab"]');
  const studioClear = q('.chart-studio-clear');
  const rowOver = (container, rows) => {
    if (!container) return null;
    const bottom = container.getBoundingClientRect().bottom;
    return rows.map((row) => round(row.getBoundingClientRect().bottom - bottom))
      .filter((over) => over > 0);
  };
  const rows = readout ? [
    ...readout.querySelectorAll('.chart-readout-grid > *'),
    ...readout.querySelectorAll('.chart-readout-indicators'),
  ] : [];
  return {
    viewport: { w: innerWidth, h: innerHeight },
    chartWidth: round(workbench.getBoundingClientRect().width),
    reportWidth: report ? round(report.getBoundingClientRect().width) : null,
    /** A) 底色：左栏 canvas / 右栏 surface-1 */
    backgrounds: {
      chartPanel: style(workbench).backgroundColor,
      chartReadout: style(readout)?.backgroundColor ?? null,
      reportPanel: report ? style(report).backgroundColor : null,
    },
    /** B) 视觉令牌：左栏 vs 右栏 */
    tokens: {
      chartButton: chartButton ? { ...box(chartButton),
        radius: style(chartButton).borderTopLeftRadius,
        font: style(chartButton).fontSize,
        border: `${style(chartButton).borderTopWidth} ${style(chartButton).borderTopColor}`,
        minHeight: style(chartButton).minHeight } : null,
      chartSegment: segment ? { ...box(segment),
        radius: style(segment).borderTopLeftRadius, font: style(segment).fontSize,
        minHeight: style(segment).minHeight,
        declaredHeightClass: /h-6/.test(segment.className) ? 'h-6 (24px)' : 'other' } : null,
      chartSegmentGroup: box(segmentGroup),
      chartStudioClear: studioClear ? { ...box(studioClear),
        radius: style(studioClear).borderTopLeftRadius, font: style(studioClear).fontSize } : null,
      reportButton: reportButton ? { ...box(reportButton),
        radius: style(reportButton).borderTopLeftRadius, font: style(reportButton).fontSize,
        border: `${style(reportButton).borderTopWidth} ${style(reportButton).borderTopColor}` } : null,
      reportTab: reportTab ? { ...box(reportTab),
        radius: style(reportTab).borderTopLeftRadius, font: style(reportTab).fontSize } : null,
    },
    /** C) 读数区：固定高度 vs 内容高度 */
    readout: readout ? {
      cssHeight: style(readout).height,
      clientH: readout.clientHeight,
      scrollH: readout.scrollHeight,
      clippedPx: readout.scrollHeight - readout.clientHeight,
      columns: grid ? style(grid).gridTemplateColumns.split(' ').length : null,
      headingH: heading ? round(heading.getBoundingClientRect().height) : null,
      gridH: grid ? round(grid.getBoundingClientRect().height) : null,
      indicatorsH: indicators ? round(indicators.getBoundingClientRect().height) : null,
      hints: [...document.querySelectorAll('.chart-readout-hint')]
        .map((node) => round(node.getBoundingClientRect().height)),
      /** 每行底边超出容器可视底边的像素（>0 即被裁） */
      rowsCutByPx: rowOver(readout, rows),
    } : null,
    /** D) 工具栏：行数 / 高度 / 是否挤掉主图 */
    toolbar: toolbar ? {
      h: round(toolbar.getBoundingClientRect().height),
      mode: details ? `more-${details.open ? 'open' : 'closed'}` : 'wide',
      maxHeight: style(toolbar).maxHeight,
      scrollH: toolbar.scrollHeight,
      clientH: toolbar.clientHeight,
    } : null,
    canvasY: canvas ? round(canvas.getBoundingClientRect().y) : null,
    canvasH: canvas ? round(canvas.getBoundingClientRect().height) : null,
  };
}

async function shot(page, name) {
  if (!SHOTS) return;
  mkdirSync(SHOTS, { recursive: true });
  await page.locator('.chart-workbench').screenshot({ path: join(SHOTS, `${name}.png`) });
}

/** 把中线拖到「K 线栏宽 = targetWidth」的位置，按 8px 一步走，模拟真实拖拽。 */
async function dragTo(page, targetWidth) {
  const splitter = page.getByRole('separator', { name: '调整 K 线与报告宽度' });
  const box = (await splitter.boundingBox()) ?? null;
  if (!box) return false;
  const y = box.y + 400;
  await page.mouse.move(box.x + box.width / 2, y);
  await page.mouse.down();
  let x = box.x + box.width / 2;
  const target = box.x + box.width / 2 - (await page.evaluate(
    (width) => Math.max(0, (document.querySelector('.chart-workbench')
      ?.getBoundingClientRect().width ?? 0) - width), targetWidth));
  while (x > target) {
    x = Math.max(target, x - 8);
    await page.mouse.move(x, y);
    await page.waitForTimeout(15);
  }
  await page.waitForTimeout(180);
  await page.mouse.up();
  await page.waitForTimeout(120);
  return true;
}

const browser = await chromium.launch();
const page = await browser.newPage({ viewport: { width: VIEWPORTS[0][0], height: VIEWPORTS[0][1] } });
const log = (...args) => console.log(...args);

for (const [width, height] of VIEWPORTS) {
  for (const theme of ['light', 'dark']) {
    await page.addInitScript((value) => localStorage.setItem('aragon.theme.v1', value), theme);
    await page.setViewportSize({ width, height });
    await page.goto(BASE + SYMBOL, { waitUntil: 'domcontentloaded' });
    await page.waitForSelector('.chart-workbench', { timeout: 60_000 });
    /**
     * 每一档都必须从**默认比例**开始：上一档的拖拽会被 zustand 写进
     * `localStorage['aragon.layout.v1']`，不清掉的话第二档量到的是「上一档拖到的宽度」，
     * 数字看着合理、其实与视口无关（本节点第一版就踩了这个坑）。
     */
    await page.evaluate(() => localStorage.removeItem('aragon.layout.v1'));
    await page.reload({ waitUntil: 'domcontentloaded' });
    await page.waitForSelector('.chart-workbench', { timeout: 60_000 });
    await page.waitForTimeout(700);
    const initial = await page.evaluate(measure);
    if (initial.collapsed) {
      log(`✗ ${theme} ${width}×${height}：K 线面板被折叠（视口 <1280），跳过`);
      continue;
    }
    log(`\n══ ${theme} ${width}×${height} ── K 线栏 ${initial.chartWidth}px / 研报栏 ${initial.reportWidth}px`);
    log(`底色：K 线 ${initial.backgrounds.chartPanel}（读数区 ${initial.backgrounds.chartReadout}）`
      + ` vs 研报 ${initial.backgrounds.reportPanel}`);
    log('令牌：');
    for (const [name, value] of Object.entries(initial.tokens)) {
      if (!value) continue;
      log(`  ${name.padEnd(18)} h=${value.h} w=${value.w} 圆角=${value.radius ?? '—'} `
        + `字号=${value.font ?? '—'} 边框=${value.border ?? '—'}`
        + `${value.minHeight ? ` min-height=${value.minHeight}` : ''}`
        + `${value.declaredHeightClass ? ` 声明高度=${value.declaredHeightClass}` : ''}`);
    }
    const readout = initial.readout;
    if (readout) {
      log(`读数区：css 高度 ${readout.cssHeight}，内容 ${readout.scrollH}px `
        + `⇒ 裁掉 ${readout.clippedPx}px（${readout.columns} 列；heading ${readout.headingH} / `
        + `grid ${readout.gridH} / 指标行 ${readout.indicatorsH}）`);
      if (readout.rowsCutByPx.length) {
        log(`  ⚠ 被裁的行底边超出容器：${JSON.stringify(readout.rowsCutByPx)}px`);
      }
    }
    if (initial.toolbar) {
      log(`工具栏：${initial.toolbar.mode} 高 ${initial.toolbar.h}px `
        + `(max-height ${initial.toolbar.maxHeight}，内容 ${initial.toolbar.scrollH}/${initial.toolbar.clientH})`
        + `；主图 y=${initial.canvasY} 高=${initial.canvasH}`);
    }
    await shot(page, `${theme}-${width}x${height}-initial`);

    if (theme !== 'dark' || width !== VIEWPORTS[0][0]) continue;

    // 拖拽：缩窄左栏，逐档采样；跨过 560px 断点时的跳变就是「拖拽时样式没正常适配」
    log('\n拖拽中线（缩窄 K 线栏）：');
    for (const targetWidth of [520, 470, 420, 380]) {
      if (!(await dragTo(page, targetWidth))) {
        log('  ✗ 找不到分隔条');
        break;
      }
      const step = await page.evaluate(measure);
      log(`  栏宽 ${step.chartWidth}px → 工具栏 ${step.toolbar?.mode} 高 ${step.toolbar?.h}px，`
        + `主图 y=${step.canvasY}，读数被裁 ${step.readout?.clippedPx}px，`
        + `行超出 ${JSON.stringify(step.readout?.rowsCutByPx ?? [])}`);
      await shot(page, `drag-${Math.round(step.chartWidth)}`);
    }

    // 窄栏打开「更多」：主图被顶下去多少
    const details = page.locator('details.chart-toolbar-more');
    if (await details.count()) {
      const before = await page.evaluate(measure);
      await details.locator('summary').click();
      await page.waitForTimeout(300);
      const opened = await page.evaluate(measure);
      log(`\n「更多」展开：工具栏 ${before.toolbar.h}px → ${opened.toolbar.h}px，`
        + `主图 y ${before.canvasY} → ${opened.canvasY}`
        + `（下移 ${round(opened.canvasY - before.canvasY)}px）`);
      await shot(page, 'more-open');
      await details.locator('summary').click();
      await page.waitForTimeout(200);
    }

    // I-03：hover 到早期缺数柱时，读数内容会变高多少（决定能否改成"内容高度"）
    const pane = page.getByRole('region', { name: 'K 线图形' }).first();
    if (await pane.count()) {
      const latest = await page.evaluate(measure);
      await pane.focus();
      for (let i = 0; i < 200; i += 1) await pane.press('ArrowLeft');
      await page.waitForTimeout(400);
      const early = await page.evaluate(measure);
      log('\nhover 到早期缺数柱（I-03 现在靠"固定高度"压住的变化量）：');
      log(`  heading ${latest.readout.headingH} → ${early.readout.headingH}px，`
        + `指标行 ${latest.readout.indicatorsH} → ${early.readout.indicatorsH}px，`
        + `hint ${JSON.stringify(latest.readout.hints)} → ${JSON.stringify(early.readout.hints)}，`
        + `内容总高 ${latest.readout.scrollH} → ${early.readout.scrollH}px`);
      await shot(page, 'early-bar');
    }
  }
}

await browser.close();
log('\n完成。以上数字对应的缺陷清单见 docs/diagnoses/kline-panel-style-parity/analysis.md');
