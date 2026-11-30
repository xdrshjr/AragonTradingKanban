import { readdirSync, readFileSync, statSync } from 'node:fs';
import { join, relative, sep } from 'node:path';

import { describe, expect, it } from 'vitest';

/**
 * 首屏 `<title>` 品牌名重复的静态护栏
 * （`docs/diagnoses/ssr-title-brand-duplication/analysis.md` §9.6 / 评审结论）。
 *
 * 这个 bug 的形状是「责任重叠」而不是某处笔误：根布局 `app/layout.tsx` 的 `title.template`
 * 已经负责追加品牌名，而 11 个子页面的 `metadata.title` 又各自拼了一遍
 * `${copy.brand} ${copy.brandSuffix}`，于是每一页的首屏标题都出现两次品牌名。
 * 病根是**规则没有守卫**——谁下次再新建一个页面、顺手在 title 里写上品牌，
 * 缺陷就原地复发，而任何运行时测试都发现不了（vitest 跑在 jsdom，没有 Next 的 SSR
 * metadata 管线，`document.title` 只能来自 mock，那是一层假护栏）。
 *
 * 因此这里不看渲染结果，直接**读源码**扫描 `metadata` / `generateMetadata` 区域，
 * 与 `web/tests/soft-404-dynamic-segment.test.ts:123` 的既有做法一致。
 *
 * 判据只有两条，都必须是「能被违反」的断言（见同目录 `metadata-title-template` 的反证记录）：
 *
 * 1. metadata 区域里**不允许**出现 `copy.brand` / `copy.brandSuffix`——品牌名只能由根模板追加；
 * 2. metadata 区域里**不允许**出现品牌名的字面量（`Aragon` / `Research Terminal`）——
 *    否则有人绕过 `copy.ts` 硬编码，护栏会被悄悄绕过。
 *
 * 白名单为空是刻意的：首页 `app/page.tsx` 曾经写死 `title: 'Aragon Research Terminal'`，
 * 那是品牌名的第二处真源（§9.4 更正：它能显示正确纯属「根 layout + page 只有两项、
 * 根模板从未被 stash」的偶然免疫），现已改为由根 `default` 接管。
 */

const WEB_ROOT = process.cwd();
const APP_DIR = 'app';

/** 品牌名在 `lib/copy.ts` 里的两个片段，禁止在 metadata 区域里出现。 */
const BRAND_TOKENS = ['copy.brand', 'copy.brandSuffix'];

/** 品牌名的字面量写法，禁止在 metadata 区域里出现（防止绕过 copy.ts）。 */
const BRAND_LITERALS = ['Aragon', 'Research Terminal'];

function listTsxFiles(dir: string): string[] {
  const found: string[] = [];
  for (const entry of readdirSync(dir)) {
    const full = join(dir, entry);
    if (statSync(full).isDirectory()) {
      found.push(...listTsxFiles(full));
    } else if (entry.endsWith('.tsx')) {
      found.push(full);
    }
  }
  return found;
}

/**
 * 从 `openIndex` 处的 `{` 开始，返回配平到对应 `}` 的整段子串。
 *
 * 只处理 `{}` 配平，不解析字符串内的花括号——本仓库的 metadata 对象里没有模板字面量内嵌
 * 对象的情况；一旦出现，断言会退化成「整段扫描」，方向仍然安全（宁可多报）。
 */
function braceBlock(source: string, openIndex: number): string {
  let depth = 0;
  for (let i = openIndex; i < source.length; i += 1) {
    const ch = source[i];
    if (ch === '{') depth += 1;
    else if (ch === '}') {
      depth -= 1;
      if (depth === 0) return source.slice(openIndex, i + 1);
    }
  }
  return source.slice(openIndex);
}

/**
 * `export async function generateMetadata(` 之后、**函数体** `{` 之前的全部签名文本。
 *
 * 不能用 `[^{]*\{` 图省事：本仓唯一的 `generateMetadata`
 * （`app/arena/[seasonId]/page.tsx`）签名是解构形参 `{ params }: PageProps`，
 * 那个 `{` 是**参数**的左花括号，不是函数体的左花括号。按 `[^{]*\{` 抓，
 * `braceBlock()` 会把 `{ params }` 当成整个函数体返回——于是该页面
 * **一次都没有被扫描过**，护栏对它恒真通过。这是 `analysis.md` §缺陷 1
 * 想防的「空转断言」换了个位置复发，必须按真实签名解析。
 *
 * 做法：从形参表的 `(` 起手工配平圆括号，跳过解构花括号，停在随后的 `{`。
 * 返回 `null` 表示签名结构超出本函数能可靠处理的范围，调用方据此断言
 * 「解析器本身没走空」，而不是静默少扫一个文件。
 */
function generateMetadataBody(source: string, searchFrom: number): string | null {
  const parenOpen = source.indexOf('(', searchFrom);
  if (parenOpen < 0) return null;
  let depth = 0;
  for (let i = parenOpen; i < source.length; i += 1) {
    const ch = source[i];
    if (ch === '(') depth += 1;
    else if (ch === ')') {
      depth -= 1;
      if (depth === 0) {
        // 形参表结束，函数体左花括号必须在 `): Promise<Metadata>` 之后。
        const bodyOpen = source.indexOf('{', i + 1);
        return bodyOpen < 0 ? null : braceBlock(source, bodyOpen);
      }
    }
  }
  return null;
}

/**
 * 收集一个文件里所有「能决定 title」的区域：`export const metadata` 的对象字面量，
 * 以及 `generateMetadata` 的函数体。区域之外的注释、JSX 正文一概不进来，
 * 以免把「说明文字里提到品牌名」误判成违规。
 */
function titleRegions(source: string): string[] {
  const regions: string[] = [];
  for (const match of source.matchAll(/export const metadata[^=]*=\s*\{/g)) {
    const open = match.index + match[0].length - 1;
    regions.push(braceBlock(source, open));
  }
  for (const match of source.matchAll(/export (?:async )?function generateMetadata\b/g)) {
    const body = generateMetadataBody(source, match.index + match[0].length);
    if (body !== null) regions.push(body);
  }
  return regions;
}

interface Violation {
  file: string;
  token: string;
  snippet: string;
}

function scanForbidden(files: string[], tokens: string[]): Violation[] {
  const violations: Violation[] = [];
  for (const file of files) {
    const source = readFileSync(file, 'utf8');
    for (const region of titleRegions(source)) {
      for (const token of tokens) {
        if (region.includes(token)) {
          violations.push({
            file: relative(WEB_ROOT, file).split(sep).join('/'),
            token,
            snippet: region.replace(/\s+/g, ' ').slice(0, 160),
          });
        }
      }
    }
  }
  return violations;
}

const tsxFiles = listTsxFiles(join(WEB_ROOT, APP_DIR));

describe('metadata.title 不得自带品牌名（根模板是唯一责任人）', () => {
  it('扫描面覆盖到全部页面（不是空转）', () => {
    // 没有这条断言，上面两个用例在「目录读不到」时会静默通过。
    expect(tsxFiles.length).toBeGreaterThan(20);
    const withMetadata = tsxFiles.filter((file) => titleRegions(readFileSync(file, 'utf8')).length > 0);
    expect(withMetadata.length).toBeGreaterThan(15);
  });

  it('generateMetadata 的动态段页面也被扫到（解构形参不得让区域退化成参数表）', () => {
    // 反证记录：修复前 `[^{]*\{` 会把 `{ params }` 当函数体，该文件等于没扫，
    // 于是「删掉 copy.brand」这条断言对它恒真通过。这里直接钉住区域形态。
    const arenaSeason = readFileSync(join(WEB_ROOT, APP_DIR, 'arena', '[seasonId]', 'page.tsx'), 'utf8');
    const regions = titleRegions(arenaSeason);
    expect(regions).toHaveLength(1);
    // 必须包含函数体里的真实语句，而不是只剩 `{ params }`。
    expect(regions[0]).toContain('loadArenaBootstrap');
    expect(regions[0]).toContain('return {');
    expect(regions[0]).not.toBe('{ params }');
  });

  it('metadata 区域不出现 copy.brand / copy.brandSuffix', () => {
    expect(scanForbidden(tsxFiles, BRAND_TOKENS)).toEqual([]);
  });

  it('metadata 区域不出现品牌名字面量（不得绕过 copy.ts）', () => {
    expect(scanForbidden(tsxFiles, BRAND_LITERALS)).toEqual([]);
  });
});

describe('根模板是品牌名的唯一真源', () => {
  const layout = readFileSync(join(WEB_ROOT, APP_DIR, 'layout.tsx'), 'utf8');

  it('品牌名由 copy.brand + copy.brandSuffix 组合，而非硬编码', () => {
    expect(layout).toContain('const brandName = `${copy.brand} ${copy.brandSuffix}`');
  });

  it('title.template 用 %s 占位并只追加一次品牌名', () => {
    const template = /template:\s*`([^`]*)`/.exec(layout)?.[1] ?? '';
    expect(template).toContain('%s');
    expect(template.startsWith('%s · ${brandName}')).toBe(true);
    // 模板里只允许出现一次品牌变量；出现两次就是本缺陷回到根模板内部。
    expect(template.match(/\$\{brandName\}/g)?.length ?? 0).toBe(1);
  });
});

describe('copy.ts 仍是品牌的单一来源', () => {
  const copy = readFileSync(join(WEB_ROOT, 'lib', 'copy.ts'), 'utf8');

  it('导出 brand 与 brandSuffix 两个片段', () => {
    expect(copy).toMatch(/brand:\s*'[^']+'/);
    expect(copy).toMatch(/brandSuffix:\s*'[^']+'/);
  });
});
