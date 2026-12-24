import { existsSync, readFileSync } from 'node:fs';
import { join } from 'node:path';

import { beforeEach, describe, expect, it, vi } from 'vitest';

/**
 * 分享预览与站点级元数据的回归护栏（share-seo）。
 *
 * 商业级站点的最低要求：任意页面被转发到社交平台或微信时都要有一张说得清的卡片。
 * 这需要三样东西同时在场，缺一个卡片就退化成一行光秃秃的文本链接：
 *
 * 1. 根布局 `metadataBase` —— 没有它，Next 把相对分享图解析到 localhost:3000，
 *    抓取器拉不到图；
 * 2. 根布局的站点级 OpenGraph / Twitter 字段 —— 站点名、语言、类型、描述；
 * 3. 工作台 `generateMetadata` 的 openGraph 标题与描述 —— Next 对 `openGraph`
 *    是整段替换，子段必须自己把卡片写全。
 *
 * 同时钉住既有约束：`metadata` 区域（`export const metadata` 对象与 `generateMetadata`
 * 函数体）不得出现品牌字面量或 `copy.brand*` 引用——品牌名只由根布局的
 * `title.template` 追加（`metadata-title-template.test.ts` 的静态守卫）。
 * 本文件把守卫规则**再断言一遍**，避免两个测试漂移：品牌由变量注入，而不是在
 * 分享字段里硬编码。
 */

const WEB_ROOT = process.cwd();
const LAYOUT_FILE = join(WEB_ROOT, 'app', 'layout.tsx');
const WORKSPACE_FILE = join(WEB_ROOT, 'app', '[symbol]', 'page.tsx');

const BRAND_TOKENS = ['copy.brand', 'copy.brandSuffix'];
const BRAND_LITERALS = ['Aragon', 'Research Terminal'];

const instrument = vi.fn();

vi.mock('@/lib/serverApi', () => ({
  serverApi: async () => ({ instrument }),
}));

vi.mock('next/navigation', () => ({
  notFound: () => {
    const error = new Error('NEXT_NOT_FOUND');
    (error as Error & { digest?: string }).digest = 'NEXT_HTTP_ERROR_FALLBACK;404';
    throw error;
  },
}));

const { ApiError } = await import('@/lib/api');
const { copy } = await import('@/lib/copy');
const { generateMetadata } = await import('@/app/[symbol]/page');

const layoutSource = readFileSync(LAYOUT_FILE, 'utf8');
const workspaceSource = readFileSync(WORKSPACE_FILE, 'utf8');

/** 从 `openIndex` 处的 `{` 起配平到对应 `}` 的整段子串。 */
function braceBlock(source: string, openIndex: number): string {
  let depth = 0;
  for (let i = openIndex; i < source.length; i += 1) {
    if (source[i] === '{') depth += 1;
    else if (source[i] === '}') {
      depth -= 1;
      if (depth === 0) return source.slice(openIndex, i + 1);
    }
  }
  return source.slice(openIndex);
}

/**
 * `export const metadata` 的对象字面量 + `generateMetadata` 函数体，即“metadata 区域”。
 * 只取这两处：区域之外的常量与注释里出现品牌变量是设计使然（品牌由 `brandName` 注入）。
 */
function metadataRegions(source: string): string[] {
  const regions: string[] = [];
  for (const match of source.matchAll(/export const metadata[^=]*=\s*\{/g)) {
    regions.push(braceBlock(source, match.index + match[0].length - 1));
  }
  for (const match of source.matchAll(/export async function generateMetadata\b/g)) {
    const open = source.indexOf('{', source.indexOf(')', match.index + match[0].length) + 1);
    if (open >= 0) regions.push(braceBlock(source, open));
  }
  return regions;
}

function findForbidden(source: string, tokens: string[]): string[] {
  const hits: string[] = [];
  for (const region of metadataRegions(source)) {
    for (const token of tokens) {
      if (region.includes(token)) hits.push(token);
    }
  }
  return hits;
}

/** 取 `export const metadata` 的那个对象字面量文本。 */
function metadataObject(source: string): string {
  const match = /export const metadata[^=]*=\s*\{/.exec(source);
  if (!match) return '';
  return braceBlock(source, match.index + match[0].length - 1);
}

/** 取 `export const <name> = { … }` 的常量对象字面量（如 SHARE_IMAGE）。 */
function namedObject(source: string, name: string): string {
  const match = new RegExp(`const ${name}\\b[^=]*=\\s*\\{`).exec(source);
  if (!match) return '';
  return braceBlock(source, match.index + match[0].length - 1);
}

/** 在一个对象字面量里取某个属性键对应的子对象（如 metadata 里的 openGraph / twitter）。 */
function fieldObject(block: string, key: string): string {
  const match = new RegExp(`\\b${key}:\\s*\\{`).exec(block);
  if (!match) return '';
  return braceBlock(block, match.index + match[0].length - 1);
}

/** 读取 PNG 的 IHDR 宽高：声明的分享图尺寸必须与真实文件一致。 */
function pngSize(path: string): { width: number; height: number } {
  const buffer = readFileSync(path);
  expect(buffer.subarray(1, 4).toString('ascii')).toBe('PNG');
  return { width: buffer.readUInt32BE(16), height: buffer.readUInt32BE(20) };
}

/** 取源码里 `SHARE_IMAGE` 常量对象字面量（根布局与工作台各有一份）。 */
function shareImageBlock(source: string): string {
  return namedObject(source, 'SHARE_IMAGE');
}

/** 从 `SHARE_IMAGE` 字面量里解析出声明字段（url / 宽高 / MIME）。 */
function imageDeclared(block: string): {
  url: string;
  width: number;
  height: number;
  type: string;
} {
  return {
    url: /url:\s*'([^']+)'/.exec(block)?.[1] ?? '',
    width: Number(/width:\s*(\d+)/.exec(block)?.[1] ?? 0),
    height: Number(/height:\s*(\d+)/.exec(block)?.[1] ?? 0),
    type: /type:\s*'([^']+)'/.exec(block)?.[1] ?? '',
  };
}

/** 把站点图标声明解析成 `{ url, sizes }` 列表（metadata ↔ 磁盘资产边界）。 */
function declaredIcons(metadata: string): { url: string; sizes: string }[] {
  const icons = fieldObject(metadata, 'icons');
  const found: { url: string; sizes: string }[] = [];
  const re = /url:\s*'([^']+)'(?:,\s*sizes:\s*'([^']+)')?/g;
  for (const match of icons.matchAll(re)) {
    found.push({ url: match[1] ?? '', sizes: match[2] ?? '' });
  }
  return found;
}

describe('根布局：站点级分享与元数据', () => {
  const metadata = metadataObject(layoutSource);

  it('导出 metadata 对象本身（扫描面不是空转）', () => {
    expect(metadata.length).toBeGreaterThan(200);
    expect(metadata).toContain('title:');
    expect(metadata).toContain('description:');
  });

  it('声明 metadataBase 并与生产域名绑定', () => {
    expect(metadata).toMatch(/metadataBase:\s*new URL\(SITE_URL\)/);
    expect(layoutSource).toContain("const SITE_URL = 'https://aragontrading.online'");
    expect(() => new URL('https://aragontrading.online')).not.toThrow();
  });

  it('openGraph 带齐 siteName / locale / type / description 与分享图', () => {
    const openGraph = fieldObject(metadata, 'openGraph');
    expect(openGraph.length).toBeGreaterThan(80);
    expect(openGraph).toContain("type: 'website'");
    expect(openGraph).toContain('siteName: brandName');
    expect(openGraph).toContain("locale: 'zh_CN'");
    expect(openGraph).toContain('description: SITE_DESCRIPTION');
    expect(openGraph).toContain('title: SITE_TITLE');
    expect(openGraph).toContain('images: [SHARE_IMAGE]');
  });

  it('twitter 声明 summary 卡片及标题、描述、图', () => {
    const twitter = fieldObject(metadata, 'twitter');
    expect(twitter.length).toBeGreaterThan(80);
    expect(twitter).toContain("card: 'summary'");
    expect(twitter).toContain('title: SITE_TITLE');
    expect(twitter).toContain('description: SITE_DESCRIPTION');
    expect(twitter).toContain('images: [SHARE_IMAGE]');
  });

  it('分享图指向真实存在的本地 PNG，声明尺寸与文件一致', () => {
    const image = namedObject(layoutSource, 'SHARE_IMAGE');
    const url = /url:\s*'([^']+)'/.exec(image)?.[1] ?? '';
    expect(url.startsWith('/brand/')).toBe(true);
    const file = join(WEB_ROOT, 'public', url.replace(/^\//, ''));
    const actual = pngSize(file);
    const declared = {
      width: Number(/width:\s*(\d+)/.exec(image)?.[1] ?? 0),
      height: Number(/height:\s*(\d+)/.exec(image)?.[1] ?? 0),
    };
    expect(actual).toEqual(declared);
    expect(image).toContain("type: 'image/png'");
  });

  it('title.template 仍是品牌追加的唯一出口（未被分享字段改写）', () => {
    expect(metadata).toContain('template: `%s · ${brandName}`');
    expect(layoutSource).toContain('const brandName = `${copy.brand} ${copy.brandSuffix}`');
  });

  it('metadataBase 把相对分享图解析为生产域名的绝对地址（不是本地回环）', () => {
    const image = imageDeclared(shareImageBlock(layoutSource));
    const base = new URL('https://aragontrading.online');
    expect(new URL(image.url, base).toString()).toBe(
      'https://aragontrading.online/brand/aragon-icon-192.png',
    );
    // 根因是「缺省时 Next 回落到 localhost」，所以 metadata 区域本身不得写死本地地址。
    expect(metadata).not.toContain('localhost');
    expect(metadata).not.toContain('127.0.0.1');
  });

  it('metadata 声明的站点图标都真实存在，声明尺寸与文件一致（元数据 ↔ 磁盘资产边界）', () => {
    const icons = declaredIcons(metadata);
    expect(icons.length).toBeGreaterThanOrEqual(3);
    for (const icon of icons) {
      expect(icon.url.startsWith('/')).toBe(true);
      const file = join(WEB_ROOT, 'public', icon.url.replace(/^\//, ''));
      expect(existsSync(file)).toBe(true);
      const actual = pngSize(file);
      if (icon.sizes) {
        expect(`${actual.width}x${actual.height}`).toBe(icon.sizes);
      }
    }
  });

  it('站点级标题只含一次品牌变量（分享字段不把品牌叠加两遍）', () => {
    const siteTitle = /const SITE_TITLE = `([^`]*)`/.exec(layoutSource)?.[1] ?? '';
    expect(siteTitle.length).toBeGreaterThan(0);
    expect(siteTitle.match(/\$\{brandName\}/g)?.length ?? 0).toBe(1);
    // 模板 `%s · ${brandName}` 负责追加；default/openGraph/twitter 都只引用同一个常量。
    expect(metadata).toContain('default: SITE_TITLE');
    expect(metadata).not.toMatch(/title:\s*`[^`]*\$\{brandName\}[^`]*\$\{brandName\}/);
  });
});

describe('工作台 generateMetadata：分享卡片', () => {
  const INSTRUMENT = {
    id: 'AAPL.US',
    name: '苹果',
    market: 'US',
    currency: 'USD',
  } as never;

  function params(symbol: string) {
    return { params: Promise.resolve({ symbol }) };
  }

  beforeEach(() => {
    instrument.mockReset();
  });

  it('真实标的返回 openGraph 标题与描述，标题保持既有形态', async () => {
    instrument.mockResolvedValue({ items: [INSTRUMENT] });
    const result = await generateMetadata(params('AAPL.US'));
    expect(result.title).toBe('苹果 投研报告');
    expect(result.openGraph).toMatchObject({
      type: 'website',
      locale: 'zh_CN',
      title: '苹果 投研报告',
    });
    const description = result.openGraph && 'description' in result.openGraph
      ? result.openGraph.description
      : undefined;
    expect(typeof description).toBe('string');
    expect(description).toContain('苹果');
    expect(description).toContain('投研报告');
    expect(result.openGraph && 'images' in result.openGraph ? result.openGraph.images : null).toBeTruthy();
  });

  it('同时给出 twitter 卡片字段（Next 对 twitter 同样是整段替换）', async () => {
    instrument.mockResolvedValue({ items: [INSTRUMENT] });
    const result = await generateMetadata(params('AAPL.US'));
    expect(result.twitter).toMatchObject({
      card: 'summary',
      title: '苹果 投研报告',
    });
    const twitterDescription = result.twitter && 'description' in result.twitter
      ? result.twitter.description
      : undefined;
    expect(typeof twitterDescription).toBe('string');
    expect(twitterDescription).toContain('苹果');
    const twitterImages =
      result.twitter && 'images' in result.twitter ? result.twitter.images : null;
    expect(twitterImages).toBeTruthy();
  });

  it('openGraph 的站点名来自 copy 真源，且不在 metadata 区域硬编码品牌', async () => {
    instrument.mockResolvedValue({ items: [INSTRUMENT] });
    const result = await generateMetadata(params('AAPL.US'));
    const siteName = result.openGraph && 'siteName' in result.openGraph ? result.openGraph.siteName : undefined;
    expect(typeof siteName).toBe('string');
    expect((siteName ?? '').length).toBeGreaterThan(0);
    expect(findForbidden(workspaceSource, [...BRAND_TOKENS, ...BRAND_LITERALS])).toEqual([]);
  });

  it('未知标的仍 404，故障仍抛给 error.tsx（分享字段不改变判定）', async () => {
    instrument.mockResolvedValue({ items: [] });
    await expect(generateMetadata(params('ZZZZZZ'))).rejects.toMatchObject({
      digest: 'NEXT_HTTP_ERROR_FALLBACK;404',
    });
  });

  it('API 超时仍抛 ApiError（分享字段不得把故障吞成一张兜底卡片）', async () => {
    instrument.mockRejectedValue(
      new ApiError(408, { error: { code: 'timeout', message: '请求超时', requestId: '-', detail: {} } }),
    );
    const failure = generateMetadata(params('AAPL.US'));
    await expect(failure).rejects.toBeInstanceOf(ApiError);
    await expect(failure).rejects.not.toMatchObject({ digest: 'NEXT_HTTP_ERROR_FALLBACK;404' });
  });

  it('openGraph / twitter 的 title 与顶层 title 完全一致，不被模板二次追加品牌', async () => {
    instrument.mockResolvedValue({ items: [INSTRUMENT] });
    const result = await generateMetadata(params('AAPL.US'));
    const openGraphTitle = result.openGraph && 'title' in result.openGraph ? result.openGraph.title : null;
    const twitterTitle = result.twitter && 'title' in result.twitter ? result.twitter.title : null;
    expect(openGraphTitle).toBe(result.title);
    expect(twitterTitle).toBe(result.title);
    // 品牌由根模板唯一追加：子页分享标题里不得出现品牌字面量或其拼合形态。
    expect(String(result.title)).not.toContain(copy.brand);
    expect(String(result.title)).not.toContain(copy.brandSuffix);
  });

  it('标的名为空串 / 含空白时描述仍然成形（不出现 undefined / null 字面量）', async () => {
    instrument.mockResolvedValue({ items: [{ ...(INSTRUMENT as object), name: '   ' }] });
    const result = await generateMetadata(params('AAPL.US'));
    const description =
      result.openGraph && 'description' in result.openGraph ? result.openGraph.description : '';
    expect(typeof description).toBe('string');
    expect(description).not.toContain('undefined');
    expect(description).not.toContain('null');
    expect(description).toContain('投研报告');
  });
});

/**
 * 跨模块边界：子页的分享字段必须与根布局的站点真源拼得上。
 *
 * Next 的 metadata 管线是「根布局提供 metadataBase，子页给出相对 URL」——两处各自正确、
 * 组合起来才成立。这里不渲染 Next，只验证这两个模块的**接口契约**：url 形态、站点名、
 * 图片尺寸，以及「根 layout 给了 metadataBase 子页才敢写相对路径」这条依赖。
 */
describe('跨模块边界：工作台分享字段 ↔ 根布局站点真源', () => {
  const layoutMetadata = metadataObject(layoutSource);
  const siteBase = /metadataBase:\s*new URL\((SITE_URL)\)/.exec(layoutMetadata)?.[1] ?? '';

  it('根布局确实提供了 metadataBase，子页才敢写相对图片路径', () => {
    expect(siteBase).toBe('SITE_URL');
    expect(layoutSource).toContain("const SITE_URL = 'https://aragontrading.online'");
  });

  it('子页分享图是相对路径（交给 metadataBase 解析），且与根布局同一资产', () => {
    const workspaceImage = imageDeclared(shareImageBlock(workspaceSource));
    const rootImage = imageDeclared(shareImageBlock(layoutSource));
    expect(workspaceImage.url.startsWith('/')).toBe(true);
    expect(workspaceImage.url).toBe(rootImage.url);
    expect(workspaceImage.width).toBe(rootImage.width);
    expect(workspaceImage.height).toBe(rootImage.height);
    expect(workspaceImage.type).toBe(rootImage.type);
    // 相对路径经生产域名解析后必须是可抓取的绝对地址。
    expect(new URL(workspaceImage.url, 'https://aragontrading.online').origin).toBe(
      'https://aragontrading.online',
    );
  });

  it('子页分享图同样指向真实存在的 PNG 且声明尺寸与文件一致', () => {
    const image = imageDeclared(shareImageBlock(workspaceSource));
    const file = join(WEB_ROOT, 'public', image.url.replace(/^\//, ''));
    expect(existsSync(file)).toBe(true);
    expect(pngSize(file)).toEqual({ width: image.width, height: image.height });
  });

  it('子页 siteName 与根布局 openGraph.siteName 同源（都来自 copy 真源，非硬编码）', () => {
    const rootOpenGraph = fieldObject(layoutMetadata, 'openGraph');
    expect(rootOpenGraph).toContain('siteName: brandName');
    // 根：brandName = copy.brand + copy.brandSuffix；子页：SHARE_SITE_NAME 同一拼法。
    expect(layoutSource).toContain('const brandName = `${copy.brand} ${copy.brandSuffix}`');
    expect(workspaceSource).toContain('const SHARE_SITE_NAME = `${copy.brand} ${copy.brandSuffix}`');
    expect(workspaceSource).not.toMatch(/const SHARE_SITE_NAME = '[^']*Aragon/);
  });

  it('两处 locale 都是 zh_CN（og:locale 不会被写成一地鸡毛的混合值）', () => {
    expect(fieldObject(layoutMetadata, 'openGraph')).toContain("locale: 'zh_CN'");
    expect(workspaceSource).toContain("const SHARE_LOCALE = 'zh_CN'");
  });
});

/**
 * 运行期真值：把根 layout 导出的 metadata 对象**真的 import 进来**读一遍。
 *
 * 上面的用例都在读源码文本，能证明「字段写了」，证明不了「字段拼出来是什么」——
 * `SITE_TITLE` / `siteName` 是模板字符串拼的，拼错、拼成空串、品牌拼两遍，静态断言一个都看不见。
 * 只有在运行期把这个对象取出来，才能确认 `metadataBase` 是 URL 实例、`siteName` 真的等于
 * `copy.brand + copy.brandSuffix`、`og:image` 的相对路径可被 metadataBase 解析。
 */
describe('运行期：根 layout 导出的 metadata 对象真值', () => {
  it('metadataBase 是 URL 实例且等于生产域名；siteName 等于 copy 真源拼合', async () => {
    const { metadata } = await import('@/app/layout');
    expect(metadata.metadataBase).toBeInstanceOf(URL);
    expect((metadata.metadataBase as URL).origin).toBe('https://aragontrading.online');

    const expectedBrand = `${copy.brand} ${copy.brandSuffix}`;
    expect(metadata.applicationName).toBe(expectedBrand);
    const openGraph = metadata.openGraph as { siteName?: string; locale?: string; type?: string };
    expect(openGraph.siteName).toBe(expectedBrand);
    expect(openGraph.locale).toBe('zh_CN');
    expect(openGraph.type).toBe('website');
    expect(metadata.title).toMatchObject({ template: `%s · ${expectedBrand}` });
  });

  it('分享图相对路径经 metadataBase 解析为可抓取的绝对地址', async () => {
    const { metadata } = await import('@/app/layout');
    const base = metadata.metadataBase as URL;
    const openGraph = metadata.openGraph as { images?: Array<{ url: string }> };
    const images = openGraph.images ?? [];
    expect(images.length).toBeGreaterThan(0);
    for (const image of images) {
      const resolved = new URL(image.url, base);
      expect(resolved.protocol).toBe('https:');
      expect(resolved.origin).toBe('https://aragontrading.online');
    }
    const twitter = metadata.twitter as { card?: string; images?: Array<{ url: string }> } | undefined;
    expect(twitter?.card).toBeTruthy();
    expect((twitter?.images ?? []).length).toBeGreaterThan(0);
  });

  it('title.default 与 openGraph.title 同源且品牌只出现一次', async () => {
    const { metadata } = await import('@/app/layout');
    const expectedBrand = `${copy.brand} ${copy.brandSuffix}`;
    const defaultValue =
      typeof metadata.title === 'object' && metadata.title !== null && 'default' in metadata.title
        ? String(metadata.title.default)
        : '';
    expect(defaultValue.length).toBeGreaterThan(0);
    expect(defaultValue.split(expectedBrand)).toHaveLength(2);
  });
});

describe('metadata 品牌守卫：分享字段没有绕过 copy.ts 单一真源', () => {
  it('根布局 metadata 区域不含 copy.brand* 与品牌字面量', () => {
    expect(metadataRegions(layoutSource).length).toBeGreaterThan(0);
    expect(findForbidden(layoutSource, BRAND_TOKENS)).toEqual([]);
    expect(findForbidden(layoutSource, BRAND_LITERALS)).toEqual([]);
  });

  it('工作台 metadata 区域不含 copy.brand* 与品牌字面量', () => {
    expect(metadataRegions(workspaceSource).length).toBeGreaterThan(0);
    expect(findForbidden(workspaceSource, BRAND_TOKENS)).toEqual([]);
    expect(findForbidden(workspaceSource, BRAND_LITERALS)).toEqual([]);
  });

  it('扫描器本身不是空转：故意注入品牌名会被抓到', () => {
    // 锚点取 `generateMetadata` 函数体内必然存在的 `const title =` 一行：
    // 注入点必须落回 metadata 区域，否则这条“反证”会因为替换没命中而静默恒真。
    const anchor = '  const title = `${name} 投研报告`;';
    expect(workspaceSource).toContain(anchor);
    const poisoned = workspaceSource.replace(anchor, `${anchor} // copy.brand`);
    expect(poisoned).not.toBe(workspaceSource);
    expect(findForbidden(poisoned, BRAND_TOKENS)).toContain('copy.brand');
    // 同时验证字面量分支也真的会抓到（两种禁词走同一条扫描路径）。
    const literalPoisoned = workspaceSource.replace(anchor, `${anchor} // Aragon`);
    expect(findForbidden(literalPoisoned, BRAND_LITERALS)).toContain('Aragon');
  });
});

/**
 * 真正的跨模块边界：把根布局导出的 `metadata` 与工作台 `generateMetadata` 的返回值，
 * 真的喂进 Next 自己的 metadata 解析器（`resolveOpenGraph` / `resolveTwitter` /
 * `resolveTitle`），看两段字段合起来到底产出什么卡片。
 *
 * 上面的用例各自证明了「各自字段写了」，但 Next 的合并不是简单对象合并：
 * `mergeMetadata` 对 `openGraph` / `twitter` 是整段替换，且 `metadataBase` 只从
 * 父级继承（`source.metadataBase ?? target.metadataBase`）。这里按真实的合并顺序
 * 复现一次：先根布局，再工作台；断言最终解析出的 og:image 是生产域名的绝对地址、
 * 工作台 og:title 保持既有形态且不再被套上品牌模板。
 */
describe('跨模块边界：Next metadata 解析器真实合并后的卡片', () => {
  const PRODUCTION_ORIGIN = 'https://aragontrading.online';
  const INSTRUMENT = {
    id: 'AAPL.US',
    name: '苹果',
    market: 'US',
    currency: 'USD',
  } as never;

  interface ResolvedOpenGraph {
    title?: { absolute?: string; template?: string | null } | string;
    siteName?: string | null;
    locale?: string | null;
    type?: string;
    description?: string | null;
    images?: Array<{ url: string | URL; width?: number; height?: number; type?: string }>;
  }

  interface ResolvedTwitter {
    card?: string;
    title?: { absolute?: string } | string;
    description?: string | null;
    images?: Array<{ url: string | URL }>;
  }

  async function loadResolvers() {
    return import('next/dist/lib/metadata/resolvers/resolve-opengraph.js');
  }

  /** 根布局 metadata 的运行时真值，作为合并的第一段（`target`）。 */
  async function rootMetadata() {
    const { metadata } = await import('@/app/layout');
    return metadata;
  }

  beforeEach(() => {
    instrument.mockReset();
  });

  it('工作台卡片：解析后的 og:image / twitter:image 是生产域名的绝对地址', async () => {
    const { resolveOpenGraph, resolveTwitter } = await loadResolvers();
    const root = await rootMetadata();
    const base = root.metadataBase as URL;
    expect(base.origin).toBe(PRODUCTION_ORIGIN);

    instrument.mockResolvedValue({ items: [INSTRUMENT] });
    const child = await generateMetadata({ params: Promise.resolve({ symbol: 'AAPL.US' }) });

    // 子段没有自带 metadataBase —— 必须靠继承根布局那一个（否则会落回 localhost）。
    expect(child.metadataBase).toBeUndefined();

    const context = { trailingSlash: false, isStaticMetadataRouteFile: false };
    const og = (await resolveOpenGraph(
      child.openGraph as never,
      base,
      Promise.resolve('/AAPL.US'),
      context,
      null,
    )) as ResolvedOpenGraph;
    const tw = resolveTwitter(child.twitter as never, base, context, null) as ResolvedTwitter;

    const expectedUrl = `${PRODUCTION_ORIGIN}/brand/aragon-icon-192.png`;
    // Next 15 把解析后的图片 url 交给 `new URL(...)`，读回绝对是字符串。
    expect(String(og.images?.[0]?.url)).toBe(expectedUrl);
    expect(String(tw.images?.[0]?.url)).toBe(expectedUrl);
    expect(og.siteName).toBe(`${copy.brand} ${copy.brandSuffix}`);
    expect(og.locale).toBe('zh_CN');
    expect(og.type).toBe('website');
    expect(tw.card).toBe('summary');
  });

  it('整段替换后工作台卡片不丢站点字段：siteName / locale / type / 分享图都在', async () => {
    const { resolveOpenGraph } = await loadResolvers();
    const root = await rootMetadata();
    const base = root.metadataBase as URL;

    instrument.mockResolvedValue({ items: [INSTRUMENT] });
    const child = await generateMetadata({ params: Promise.resolve({ symbol: 'AAPL.US' }) });

    const resolvedChild = (await resolveOpenGraph(
      child.openGraph as never,
      base,
      Promise.resolve('/AAPL.US'),
      { trailingSlash: false, isStaticMetadataRouteFile: false },
      null,
    )) as ResolvedOpenGraph;

    // 根布局的 openGraph 字段集与子页重复一遍，替换后仍在场（对比根解析结果）。
    const resolvedRoot = (await resolveOpenGraph(
      root.openGraph as never,
      base,
      Promise.resolve('/'),
      { trailingSlash: false, isStaticMetadataRouteFile: false },
      null,
    )) as ResolvedOpenGraph;
    expect(Object.keys(resolvedChild).sort()).toEqual(Object.keys(resolvedRoot).sort());
    expect(resolvedChild.siteName).toBe(resolvedRoot.siteName);
    expect(resolvedChild.locale).toBe(resolvedRoot.locale);
    expect(resolvedChild.type).toBe(resolvedRoot.type);
    expect(resolvedChild.images?.[0]?.width).toBe(resolvedRoot.images?.[0]?.width);
  });

  it('工作台 og:title 保持 `${name} 投研报告`，且解析阶段不会被根模板追加品牌', async () => {
    const { resolveOpenGraph } = await loadResolvers();
    const { resolveTitle } = await import('next/dist/lib/metadata/resolvers/resolve-title.js');
    const root = await rootMetadata();
    const base = root.metadataBase as URL;

    // 根布局的 title.template 是工作台 title 的唯一品牌追加出口。
    const rootTitleTemplate =
      typeof root.title === 'object' && root.title !== null && 'template' in root.title
        ? String(root.title.template)
        : null;
    expect(rootTitleTemplate).toBe(`%s · ${copy.brand} ${copy.brandSuffix}`);

    instrument.mockResolvedValue({ items: [INSTRUMENT] });
    const child = await generateMetadata({ params: Promise.resolve({ symbol: 'AAPL.US' }) });

    // 首屏 <title>：模板只追加一次品牌。
    const resolvedTitle = resolveTitle(child.title, rootTitleTemplate);
    expect(resolvedTitle.absolute).toBe(`苹果 投研报告 · ${copy.brand} ${copy.brandSuffix}`);
    expect(String(resolvedTitle.absolute).split(copy.brand)).toHaveLength(2);

    // og:title：不套模板（根 openGraph 没有 title.template），保持既有形态。
    const resolvedOg = (await resolveOpenGraph(
      child.openGraph as never,
      base,
      Promise.resolve('/AAPL.US'),
      { trailingSlash: false, isStaticMetadataRouteFile: false },
      null,
    )) as ResolvedOpenGraph;
    const ogTitle =
      typeof resolvedOg.title === 'string' ? resolvedOg.title : resolvedOg.title?.absolute;
    expect(ogTitle).toBe('苹果 投研报告');
    expect(String(ogTitle)).not.toContain(copy.brand);
  });
});
