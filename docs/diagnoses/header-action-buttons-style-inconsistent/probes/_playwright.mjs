/**
 * 共享加载器：从任意深度向上找到 web/node_modules/playwright-core。
 *
 * 为什么不用 `import { chromium } from '../web/...'`：ESM 的相对 import 是相对
 * **脚本自身**解析的，脚本一旦被移动（.run/ → docs/.../probes/）就断。
 * 所以这里用 existsSync 逐级上溯，再从绝对路径动态 import。
 */
import { existsSync } from 'node:fs';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';

export function findPlaywright() {
  let dir = dirname(fileURLToPath(import.meta.url));
  for (let depth = 0; depth < 8; depth += 1) {
    const candidate = join(dir, 'web', 'node_modules', 'playwright-core', 'index.mjs');
    if (existsSync(candidate)) return pathToFileURL(candidate).href;
    const parent = resolve(dir, '..');
    if (parent === dir) break;
    dir = parent;
  }
  throw new Error(
    'playwright-core 未找到：请在包含 web/node_modules 的仓库内运行本脚本。',
  );
}

export const { chromium } = await import(findPlaywright());
