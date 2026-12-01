import { readFile } from 'node:fs/promises';
import { createHash } from 'node:crypto';
import { expect, test, type Page } from '@playwright/test';

import { browserAvailable, failIfBrowserRequired, SKIP_REASON }
  from './fixtures/browser';

failIfBrowserRequired();
test.skip(!browserAvailable, SKIP_REASON);

const symbol = '/CN:600519.SH';
const brand = 'Aragon，返回首页';
const appearance = (page: Page) => page.getByRole('combobox', { name: '外观' });

async function expectPalette(page: Page, light: boolean) {
  const theme = light ? 'light' : 'dark';
  await expect(page.locator('html')).toHaveAttribute('data-theme', theme);
  await expect(page.locator('html')).toHaveCSS('color-scheme', theme);
  await expect(page.locator('body')).toHaveCSS('background-color',
    light ? 'rgb(251, 250, 247)' : 'rgb(11, 12, 14)');
  const meta = page.locator('meta[name="theme-color"]');
  await expect(meta).toHaveCount(1);
  await expect(meta).toHaveAttribute('content', light ? /#fbfaf7/i : /#0b0c0e/i);
}

for (const [stored, fault, expected] of [
  ['', '', 'dark'], ['dark', '', 'dark'], ['light', '', 'light'],
  ['system', '', 'light'], ['invalid', '', 'dark'],
  ['light', 'getter', 'dark'], ['light', 'read', 'dark'],
  ['light', 'media', 'light'], ['system', 'media', 'dark'],
] as const) {
  test(`首屏和水合配色一致 · ${stored || '缺省'} ${fault}`, async ({ page }) => {
    await page.emulateMedia({ colorScheme: 'light' });
    await page.addInitScript(({ stored, fault }) => {
      if (stored) localStorage.setItem('aragon.theme.v1', stored);
      const denied = () => { throw new DOMException('不可访问', 'SecurityError'); };
      if (fault === 'getter') Object.defineProperty(window, 'localStorage', {
        get: denied,
      });
      if (fault === 'read') Storage.prototype.getItem = denied;
      if (fault === 'media') Object.defineProperty(window, 'matchMedia', {
        value: undefined, configurable: true,
      });
    }, { stored, fault });
    let release!: () => void;
    const hold = new Promise<void>((resolve) => { release = resolve; });
    await page.route(/\/_next\/static\/.*\.js(?:\?|$)/, async route => {
      await hold;
      await route.continue().catch(() => undefined);
    });
    const hydration: string[] = [];
    page.on('console', msg => {
      if (/hydration|hydrated but|did not match/i.test(msg.text()))
        hydration.push(msg.text());
    });
    await page.goto('/', { waitUntil: 'commit' });
    try { await expectPalette(page, expected === 'light'); }
    finally { release(); }
    await page.waitForLoadState();
    // 真实输入确认 React 已接管，再检查一次元数据。
    const select = appearance(page);
    const mode = fault === 'read' || fault === 'getter'
      || !['system', 'light', 'dark'].includes(stored) ? 'dark' : stored;
    await expect(select).toHaveValue(mode);
    await select.selectOption(expected === 'dark' ? 'light' : 'dark');
    await expectPalette(page, expected === 'dark');
    await select.selectOption(mode);
    await expectPalette(page, expected === 'light');
    expect(hydration).toEqual([]);
  });
}

test('外观随页面、标签页和系统设置同步', async ({ page, context }) => {
  await page.goto('/');
  await appearance(page).selectOption('light');
  await page.goto('/reports');
  await page.reload();
  await expectPalette(page, true);
  const second = await context.newPage();
  await second.goto('/');
  await expect(appearance(second)).toHaveValue('light');
  await appearance(second).selectOption('dark');
  await expect(appearance(page)).toHaveValue('dark');
  await expectPalette(page, false);
  await appearance(second).selectOption('system');
  await page.emulateMedia({ colorScheme: 'light' });
  await expectPalette(page, true);
  await page.emulateMedia({ colorScheme: 'dark' });
  await expectPalette(page, false);
  await second.evaluate(() => localStorage.setItem('some-other-key', 'light'));
  await expect(appearance(page)).toHaveValue('system');
  await second.evaluate(() => localStorage.removeItem('aragon.theme.v1'));
  await expect(appearance(page)).toHaveValue('dark');
  await appearance(second).selectOption('light');
  await expectPalette(page, true);
  await second.evaluate(() => localStorage.clear());
  await expectPalette(page, false);
});

const routes = [
  ['guest', '/', '输入一个投资标的'], ['guest', '/reports', '报告库'],
  ['guest', '/login', '登录'], ['guest', '/register', '创建账号'],
  ['guest', '/recover', '找回密码'], ['user', '/account', '账号'],
  ['user', '/account/password', '修改密码'],
  ['user', '/admin', '无权访问管理后台'],
  ['unavailable', '/admin', '暂时无法确认身份'],
  ['forced', '/account/password?forced=1', '请先修改密码'],
  ['admin', '/admin', '概览'], ['admin', '/admin/users', '用户'],
  ['admin', '/admin/invites', '邀请码'], ['admin', '/admin/quota', '额度申请'],
  ['admin', '/admin/audit', '审计日志'], ['admin', '/admin/settings', '系统设置'],
  ['admin', '/admin/workflows', '研究流程'],
  ['admin', '/admin/workflows/appearance', 'workflow-editor'],
  ['open', symbol, '投研报告'],
] as const;

for (const mode of ['dark', 'light'] as const) {
  test(`角色页面和流程编辑器使用${mode}配色`, async ({ page, context }, info) => {
    test.setTimeout(180_000);
    await page.addInitScript(value => localStorage.setItem('aragon.theme.v1', value), mode);
    for (const [role, path, heading] of routes) {
      await test.step(role + ' ' + path, async () => {
        await context.clearCookies();
        if (role !== 'open') await context.addCookies([{
          name: 'aragon_sid', value: 'appearance-' + role,
          url: 'http://127.0.0.1:3010/',
        }]);
        await page.goto(path);
        const marker = heading === 'workflow-editor'
          ? page.getByTestId(heading).locator('.react-flow__node').first()
          : heading === '投研报告' ? page.getByRole('region', { name: heading })
            : page.getByRole('heading', { name: heading, exact: true });
        await expect(marker.first()).toBeVisible();
        expect(new URL(page.url()).pathname).toBe(path.split('?')[0]);
        await expect(appearance(page)).toHaveValue(mode);
        await expectPalette(page, mode === 'light');
        if (path === symbol) await expect(page.locator('.chart-pane-main canvas').first())
          .toBeVisible();
        if (role === 'forced') await expect(page.getByRole('link', { name: brand }))
          .toHaveCount(0);
        await page.screenshot({ path: info.outputPath(role +
          path.replace(/[^a-zA-Z0-9]+/g, '-') + '.png') });
        if (path === '/admin/users') {
          await page.getByTestId('user-row-analyst').getByText('analyst', { exact: true }).click();
          const drawer = page.getByRole('dialog', { name: '用户详情' });
          await expect(drawer.getByText('analyst', { exact: true }).first()).toBeVisible();
          await page.screenshot({ path: info.outputPath('用户详情.png') });
        }
      });
    }
  });
}

test('按报告实宽在两个断点重排，工具按钮保持完整', async ({ page }, info) => {
  await page.goto('/CN:000001.SZ');
  const panel = page.getByRole('region', { name: '投研报告' });
  const splitter = page.getByRole('separator', { name: '调整 K 线与报告宽度' });
  await expect(splitter).toBeVisible();
  const extremes: number[] = [];
  for (const x of [1435, 2]) {
    const box = (await splitter.boundingBox())!;
    await page.mouse.move(box.x + box.width / 2, box.y + 10);
    await page.mouse.down();
    await page.mouse.move(x, box.y + 10, { steps: 10 });
    await page.mouse.up();
    extremes.push(await panel.evaluate(el => el.clientWidth));
  }
  expect(extremes[0]).toBeGreaterThan(450);
  expect(extremes[0]).toBeLessThan(465);
  expect(extremes[1]).toBeGreaterThan(800);
  const cases = [264, 334, 519, 520, 719, 720, 900];
  for (const width of cases) {
    await page.setViewportSize({ width: width + 56, height: 800 });
    await expect.poll(() => panel.evaluate(el => el.clientWidth)).toBe(width);
    const result = await panel.evaluate(el => {
      const actions = el.querySelector<HTMLElement>('.report-actions')!;
      const meta = el.querySelector<HTMLElement>('.report-meta')!;
      const toolbar = actions.parentElement!;
      const outer = el.getBoundingClientRect();
      const rects = [...actions.querySelectorAll('button')]
        .map(button => button.getBoundingClientRect());
      const overflow = rects.some(r => r.width > 0 &&
        (r.left < outer.left - 1 || r.right > outer.right + 1 || r.height < 28));
      const overlap = rects.some((a, i) => rects.slice(i + 1).some(b =>
        Math.min(a.right, b.right) - Math.max(a.left, b.left) > 1 &&
        Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top) > 1));
      const style = getComputedStyle(toolbar);
      const radiusOf = (node: Element) => getComputedStyle(node).borderTopLeftRadius;
      // ★A′-3 的两类形状：信息型（不可点）与交互型（可点）各自只能有一个圆角值。
      // 用**分类**集合而不是全局单值，因为 20/28 两层高度本就是对的（分析 §3.2）。
      // 三个信息型容器的**标签各不相同**，所以第二条、第三条用后代组合符逐个点名：
      // `Tag` 直接是 `<span>`、`TrustBadge` 是 `<button data-testid="trust-badge">`
      // （TrustBadge.tsx:134,139）、`WorkflowMeta` 的胶囊壳是 `<summary>`
      // （WorkflowMeta.tsx:80,82）。合成一个选择器时写成直接子级 `span`，
      // 后两者就会静默漏采 —— 漏采不会让断言变红，只会让它失去意义。
      // `report-time` 排除在外：它是无边框无底色的纯文本行（ReportHeader.tsx:140），
      // 不是芯片，拿来比圆角是测量伪影（分析 §3.2 评审更正 3）。
      const infoRadii = [...el.querySelectorAll(
        '.report-meta > span:not(.report-time),'
        + ' .report-meta [data-testid="trust-badge"],'
        + ' .report-meta [data-testid="workflow-meta"] > summary')].map(radiusOf);
      // 只点名"交互型外壳"：IconButton / DiffBadge（直接子 button）、
      // 版本触发器、分段控件外壳、生成按钮、流程芯片。**不含**分段控件内部的
      // 两个段——它们刻意比外壳小 2px（分析 §3.2 的评审更正 1），是正确形态。
      const controlRadii = [...el.querySelectorAll(
        '.report-actions > button,'
        + ' .report-actions button[data-version-trigger],'
        + ' .report-actions > [role="tablist"],'
        + ' .report-actions > span > button,'
        + ' .report-actions [data-testid="wf-effective-chip"]')].map(radiusOf);
      return { overflow, overlap, metaY: meta.offsetTop, actionsY: actions.offsetTop,
        padding: style.paddingLeft,
        direction: style.flexDirection,
        justifyContent: style.justifyContent,
        actionsX: Math.round(actions.getBoundingClientRect().left),
        metaX: Math.round(meta.getBoundingClientRect().left),
        actionsRight: Math.round(actions.getBoundingClientRect().right),
        toolbarRight: Math.round(toolbar.getBoundingClientRect().right),
        infoRadii, controlRadii,
        excess: toolbar.scrollWidth - toolbar.clientWidth };
    });
    info.annotations.push({ type: '报告实宽 ' + width, description: JSON.stringify(result) });
    expect(result.overflow || result.overlap).toBe(false);
    expect(result.excess).toBeLessThanOrEqual(1);
    expect(result.padding).toBe(width < 520 ? '8px' : '12px');
    // ★A′-6：旧的 `direction === width < 900 ? 'column' : 'row'` 把换行形态本身
    // 写成了期望（分析 §3.6：测试守的是"没坏"，不是"好看"）。断点已重设为
    // 520px，断言改为量结果——谁在什么位置。
    expect(result.direction).toBe(width < 520 ? 'column' : 'row');
    if (width < 520) {
      // column 分支：两段天然同轴，靠左。
      expect(result.metaX).toBe(result.actionsX);
      expect(result.actionsY).toBeGreaterThan(result.metaY);
    } else {
      // row 分支：对齐由**容器**决定（justify-content: flex-end + meta 的
      // margin-inline-end: auto），于是换行后的末行也右收——这正是
      // "生成块不再独自跑到左边缘"的机器化口径。
      // 容差 13px = .report-toolbar 的 padding-inline-end(12px) + 1px 亚像素。
      expect(result.justifyContent).toBe('flex-end');
      expect(Math.abs(result.actionsRight - result.toolbarRight))
        .toBeLessThanOrEqual(13);
    }
    // 形状按"类"唯一（A′-3）：信息型全胶囊、交互型全 6px。
    expect(result.infoRadii.length).toBeGreaterThan(0);
    expect(result.controlRadii.length).toBeGreaterThan(0);
    expect(new Set(result.infoRadii).size).toBe(1);
    expect(new Set(result.controlRadii).size).toBe(1);
  }
});

test('临时版、降级版与早期质量数据可读，导出绑定所选版本', async ({ page }) => {
  await page.goto('/CN:000002.SZ');
  await expect(page.getByRole('region', { name: '投研报告' })
    .getByRole('button', { name: /生成投研报告/ })).toBeVisible();
  for (const [version, label] of [[3, '临时版'], [4, '降级'], [5, '']] as const) {
    const id = createHash('md5').update('appearance-v' + version).digest('hex');
    await page.goto('/CN:000001.SZ?report=' + id);
    const panel = page.getByRole('region', { name: '投研报告' });
    await expect(panel.getByRole('button', { name: /^报告版本/ }))
      .toContainText('v' + version);
    const meta = panel.locator('.report-meta');
    if (label) await expect(meta.getByText(label, { exact: true })).toBeVisible();
    else await expect(meta.getByTestId('trust-badge')).toHaveCount(0);
    const download = page.waitForEvent('download');
    await panel.getByRole('button', { name: '导出 HTML', exact: true }).click();
    expect((await download).url()).toContain('/reports/' + id + '/export');
  }
});

/**
 * ★A′/C′ 的两栏同源口径（`docs/diagnoses/kline-panel-style-parity/analysis.md`
 * §9.3 AC-1…AC-6）。一次取回全部值，避免风格测试里堆十几个 `evaluate`。
 */
async function measureParity(page: Page) {
  return page.evaluate(() => {
    const workbench = document.querySelector<HTMLElement>('.chart-workbench')!;
    const report = document.querySelector<HTMLElement>('.report-panel')!;
    const button = document.querySelector<HTMLElement>('.chart-tool-button')!;
    // 工具条 DOM 顺序里第一个 `[role="group"]` 就是「K 线周期」Segmented
    // （`ChartToolbar.tsx:192`），它源码写 `h-6`（24px），所以这里量到的
    // 是分段控件而不是工具按钮——后者由 AC-2 单独断言。
    const segment = document.querySelector<HTMLElement>(
      '.chart-toolbar [role="group"] > button')!;
    const clear = document.querySelector<HTMLElement>('.chart-studio-clear');
    const readout = document.querySelector<HTMLElement>('.chart-readout')!;
    // `--border-control` 是十六进制令牌，`borderTopColor` 已解析成 rgb()，用探针换算。
    const probe = document.createElement('i');
    probe.style.borderTop = '1px solid var(--border-control)';
    document.documentElement.append(probe);
    const control = getComputedStyle(probe).borderTopColor;
    probe.remove();
    const buttonStyle = getComputedStyle(button);
    return {
      chartBackground: getComputedStyle(workbench).backgroundColor,
      reportBackground: getComputedStyle(report).backgroundColor,
      buttonHeight: button.getBoundingClientRect().height,
      buttonRadius: buttonStyle.borderTopLeftRadius,
      buttonFont: buttonStyle.fontSize,
      buttonBorder: buttonStyle.borderTopColor,
      controlBorder: control,
      segmentHeight: segment.getBoundingClientRect().height,
      clearHeight: clear ? clear.getBoundingClientRect().height : null,
      borderRight: getComputedStyle(workbench).borderRightWidth,
      seam: Math.round(report.getBoundingClientRect().left
        - workbench.getBoundingClientRect().right),
      clipped: readout.scrollHeight - readout.clientHeight,
    };
  });
}

test('K 线与研报两栏同源：底色、按钮令牌、分段热区与接缝', async ({ page }) => {
  await page.setViewportSize({ width: 1484, height: 786 });
  await page.goto(symbol);
  const chart = page.getByRole('region', { name: 'K 线面板', exact: true });
  await expect(chart.locator('.chart-readout')).toBeVisible();
  for (const mode of ['light', 'dark'] as const) {
    await appearance(page).selectOption(mode);
    await expect(page.locator('html')).toHaveAttribute('data-theme', mode);
    const measured = await measureParity(page);
    // AC-1：左栏是面板，不再自认为是页面底板。
    expect(measured.chartBackground).toBe(measured.reportBackground);
    // AC-2：28px / 6px / 12px / --border-control，与右栏 `.report-actions button` 同套。
    expect(measured.buttonHeight).toBe(28);
    expect(measured.buttonRadius).toBe('6px');
    expect(measured.buttonFont).toBe('12px');
    expect(measured.buttonBorder).toBe(measured.controlBorder);
    // AC-3：40px 不再压榨几何尺寸，分段控件回到自己声明的 `h-6`（24px）。
    expect(measured.segmentHeight).toBe(24);
    // AC-4：副图清除 `×` 回到 13px 级的紧凑热区。先确认它真的在页面上：
    // 直接写 `null < 20` 会因为 null 被转成 0 而恒真，断言就退化成空断言。
    expect(measured.clearHeight).not.toBeNull();
    expect(measured.clearHeight!).toBeLessThan(20);
    // AC-5：接缝只剩分隔条一条线。
    expect(measured.borderRight).toBe('0px');
    expect(measured.seam).toBe(1);
    // AC-6：3 列读数（栏宽 504px）不再被静默裁切。
    expect(measured.clipped).toBe(0);
  }
});

test('拖到最窄栏宽时读数仍完整可见', async ({ page }) => {
  await page.addInitScript(() => {
    localStorage.setItem('aragon.layout.v1', JSON.stringify({
      railPx: 200, klineFraction: 380 / 1240,
    }));
  });
  await page.setViewportSize({ width: 1484, height: 786 });
  await page.goto(symbol);
  const chart = page.getByRole('region', { name: 'K 线面板', exact: true });
  expect((await chart.boundingBox())!.width).toBeCloseTo(380, 0);
  const measured = await measureParity(page);
  expect(measured.clipped).toBe(0);
});

test('粗指针下 K 线按钮保留 40px 触控热区', async ({ browser }) => {
  const context = await browser.newContext({
    viewport: { width: 1280, height: 860 }, isMobile: true, hasTouch: true,
  });
  const page = await context.newPage();
  await page.goto(symbol);
  const chart = page.getByRole('region', { name: 'K 线面板', exact: true });
  await expect(chart.locator('.chart-toolbar')).toBeVisible();
  const sizes = await page.evaluate(() => ({
    button: document.querySelector<HTMLElement>(
      '.chart-workbench .chart-tool-button')!.getBoundingClientRect().height,
    segment: document.querySelector<HTMLElement>(
      '.chart-toolbar [role="group"] > button')!.getBoundingClientRect().height,
  }));
  expect(sizes.button).toBeGreaterThanOrEqual(40);
  expect(sizes.segment).toBeGreaterThanOrEqual(40);
  await context.close();
});

test('手机报告的评级与操作均留在报告栏内', async ({ page }) => {
  await page.setViewportSize({ width: 320, height: 568 });
  await page.goto(symbol);
  const panel = page.getByRole('region', { name: '投研报告' });
  const trigger = panel.getByRole('button', { name: /^报告版本/ });
  await expect(trigger).toBeVisible();
  await expect.poll(() => panel.evaluate(el => el.clientWidth)).toBe(264);
  const bounds = (await panel.boundingBox())!;
  const button = (await trigger.boundingBox())!;
  expect(button.x).toBeGreaterThanOrEqual(bounds.x - 1);
  expect(button.x + button.width).toBeLessThanOrEqual(bounds.x + bounds.width + 1);
});

test('品牌链接返回搜索页，后退恢复历史报告和全文', async ({ page }) => {
  await page.goto(symbol + '?report=rpt-600519-v1&view=full');
  const link = page.getByRole('link', { name: brand });
  await expect(link).toHaveAttribute('href', '/');
  const version = page.getByRole('button', { name: /^报告版本/ });
  await expect(version).toContainText('v1');
  const historyUrl = page.url();
  for (const input of ['pointer', 'keyboard']) {
    if (input === 'pointer') await link.locator('img').click();
    else await link.press('Enter');
    await expect(page).toHaveURL(/\/$/);
    await expect(page.getByRole('heading', { name: '输入一个投资标的' })).toBeVisible();
    await page.goBack();
    await expect(page).toHaveURL(historyUrl);
    await expect(version).toContainText('v1');
    await expect(page.getByRole('tab', { name: '全文', exact: true }))
      .toHaveAttribute('aria-selected', 'true');
  }
});

async function measureChartContrast(page: Page) {
  return page.locator('.chart-workbench').evaluate(panel => {
    const canvas = document.createElement('canvas');
    canvas.width = canvas.height = 1;
    const ctx = canvas.getContext('2d')!;
    function luminance() {
      const channels = Array.from(ctx.getImageData(0, 0, 1, 1).data)
        .slice(0, 3).map(value => {
          const srgb = value / 255;
          return srgb <= .04045 ? srgb / 12.92 : ((srgb + .055) / 1.055) ** 2.4;
        });
      return .2126 * channels[0]! + .7152 * channels[1]! + .0722 * channels[2]!;
    }
    function contrast(selector: string, property = 'color') {
      const element = panel.querySelector(selector)!;
      const layers = [];
      let layer = property === 'background-color' ? element.parentElement : element;
      while (layer) {
        layers.unshift(getComputedStyle(layer).backgroundColor);
        layer = layer.parentElement;
      }
      const paint = (color: string) => {
        ctx.fillStyle = color;
        ctx.fillRect(0, 0, 1, 1);
      };
      paint('white');
      layers.forEach(paint);
      const bg = luminance();
      paint(getComputedStyle(element).getPropertyValue(property));
      const fg = luminance();
      return (Math.max(bg, fg) + .05) / (Math.min(bg, fg) + .05);
    }
    return {
      label: contrast('.chart-readout-metric dt'),
      value: contrast('.chart-readout-metric dd'),
      active: contrast('.chart-tool-button[aria-pressed="true"]'),
      dateBorder: contrast('input[type="date"]', 'border-top-color'),
      line: contrast('.chart-pane-main i', 'background-color'),
    };
  });
}

async function sampleChartDownload(page: Page) {
  const [download] = await Promise.all([
    page.waitForEvent('download'),
    page.getByRole('button', { name: '下载 PNG' }).click(),
  ]);
  const file = await readFile((await download.path())!);
  return page.evaluate(async encoded => {
    const image = new Image();
    image.src = 'data:image/png;base64,' + encoded;
    await image.decode();
    const canvas = document.createElement('canvas');
    canvas.width = image.width;
    canvas.height = image.height;
    const ctx = canvas.getContext('2d')!;
    ctx.drawImage(image, 0, 0);
    const pixels = ctx.getImageData(0, 0, image.width, image.height).data;
    const rgb = (offset: number) =>
      (pixels[offset]! << 16) | (pixels[offset + 1]! << 8) | pixels[offset + 2]!;
    const header = new Set<number>();
    const chart = new Set<number>();
    const split = 4 * image.width * Math.round(56 * Math.min(devicePixelRatio, 2));
    for (let offset = 0; offset < pixels.length; offset += 4) {
      (offset < split ? header : chart).add(rgb(offset));
    }
    const css = getComputedStyle(document.documentElement);
    const color = (token: string) => {
      ctx.fillStyle = css.getPropertyValue(token).trim();
      ctx.fillRect(0, 0, 1, 1);
      const [r, g, b] = ctx.getImageData(0, 0, 1, 1).data;
      return (r! << 16) | (g! << 8) | b!;
    };
    return {
      background: rgb(0), text: header.has(color('--text-primary')),
      up: chart.has(color('--chart-up')), down: chart.has(color('--chart-down')),
    };
  }, file.toString('base64'));
}

test('图表切换外观后保留画布、选中读数，PNG 使用当前文字与涨跌色', async ({
  page,
}) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto(symbol);
  const chart = page.getByRole('region', { name: 'K 线面板', exact: true });
  const firstCanvas = chart.locator('.chart-pane-main canvas').first();
  await expect(firstCanvas).toBeVisible();
  const original = await firstCanvas.elementHandle();
  const count = await chart.locator('canvas').count();
  const details = chart.locator('details.chart-toolbar-more');
  if (await details.locator('summary').isVisible()
    && !(await details.evaluate(el => (el as HTMLDetailsElement).open))) {
    await details.locator('summary').click();
  }
  await page.getByRole('region', { name: 'K 线图形' }).press('ArrowLeft');
  await expect(chart.getByText('键盘检视', { exact: true })).toBeVisible();
  const readout = chart.locator('.chart-readout-heading, .chart-readout dl');
  const before = await readout.allInnerTexts();
  for (const mode of ['light', 'dark'] as const) {
    await appearance(page).selectOption(mode);
    await expect(page.locator('html')).toHaveAttribute('data-theme', mode);
    const legend = chart.locator('.chart-pane-main i').first();
    await expect(legend).toHaveCSS('background-color', mode === 'light'
      ? 'rgb(128, 85, 0)' : 'rgb(245, 166, 35)');
    const contrast = await measureChartContrast(page);
    for (const ratio of [contrast.label, contrast.value, contrast.active]) {
      expect(ratio).toBeGreaterThanOrEqual(4.5);
    }
    expect(contrast.dateBorder).toBeGreaterThanOrEqual(3);
    expect(contrast.line).toBeGreaterThanOrEqual(3);
    expect(await original!.evaluate(node => node.isConnected)).toBe(true);
    await expect(chart.locator('canvas')).toHaveCount(count);
    expect(await readout.allInnerTexts()).toEqual(before);
    /* ★A′-1：左栏底色随面板改到 `--bg-surface-1`（#ffffff / #121316），导出 PNG 同步。 */
    expect(await sampleChartDownload(page)).toEqual({
      background: mode === 'light' ? 0xffffff : 0x121316,
      text: true, up: true, down: true,
    });
  }
});
