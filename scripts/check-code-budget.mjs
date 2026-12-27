#!/usr/bin/env node
/**
 * 文件 / 函数尺寸门禁（spec §14.1 / AC-A36 / C-3）。
 *
 * 为什么需要它：`CLAUDE.md` §二 的阈值（单文件 800 行、单函数 50 行）此前只有人工
 * 自查，`ruff` 只覆盖复杂度与行宽。没有执行体的验收标准等于没有标准 —— 这正是
 * spec R3-10 记录的原话。本脚本是 AC-A36 的**唯一**执行体，并入 `npm run ci`。
 *
 * ## 基线豁免（为什么不是"全绿"）
 *
 * `CLAUDE.md` 的阈值是**目标**，不是既成事实：本仓库本轮开工前已有 60 处超限
 * （`services/character/aragon_runner.py` 1428 行、`numeric_claims.py` 1539 行、
 * `web/lib/types.ts` 2244 行……），全部与本轮无关。若门禁对历史债直接报红，
 * 它就永远红、永远被忽略，等于没有门禁。
 *
 * 所以判定是：**基线内允许存在，基线外新增即红**。基线写在
 * `scripts/code-budget-baseline.json`，只允许缩小（修好的条目必须从基线删掉，
 * 否则脚本会提示"已达标仍在基线里"）。
 *
 * ## 两条判据
 *
 *   1. 单文件 ≤ MAX_FILE_LINES；
 *   2. 单函数 ≤ MAX_FUNCTION_LINES（Python，按缩进块算）。
 *
 * ## 覆盖范围
 *
 * `api/app` + **`api/tests`** + `web`：测试目录曾经漏检（见 `SOURCE_ROOTS` 的注释），
 * 现在与产品代码同一套阈值、同一个基线文件。
 *
 * 用法：`node scripts/check-code-budget.mjs [--json] [--prune]`
 * 退出码：0 = 无新增违规；1 = 存在新增违规（列出清单）。
 */
import { readdirSync, readFileSync, statSync } from 'node:fs';
import { join, dirname, relative } from 'node:path';
import { fileURLToPath } from 'node:url';

const ROOT = dirname(dirname(fileURLToPath(import.meta.url)));

/** 阈值：与 `.claude-index/config.md` 的 strict preset 取最紧的一列。 */
const MAX_FILE_LINES = 800;
const MAX_FUNCTION_LINES = 50;

/**
 * 扫描范围。**`api/tests` 本轮补上**：在此之前测试目录完全不在判据里，于是
 * 「单文件 ≤ 800 行」对测试文件是空的 —— 实测 `api/tests/test_admin_api.py`
 * 已达 1461 行、`test_numeric_claims.py` 1066 行、`api/tests/quant_gold.py` 的
 * `gold_model_document()` 127 行，全部**漏检**。测试代码同样是代码：一个千行的
 * 测试文件在评审时没有人能读完，新增用例只会继续往里堆。
 *
 * 补扫描会一次性暴露出此前从未被统计过的既有超限（它们已存在于上一版 HEAD，
 * 与本轮改动无关），按既有规则入 `code-budget-baseline.json` 作为历史债；
 * 新增/新改的测试文件不得进基线（例如本轮 `api/tests/test_quality_v2.py`
 * 实测 878 行 ⇒ 拆成两个 ≤ 800 行的文件，而不是给自己开豁免）。
 */
const SOURCE_ROOTS = ['api/app', 'api/tests', 'web'];
const SKIP_DIRS = new Set([
  'node_modules',
  '.next',
  'dist',
  'build',
  'coverage',
  '__pycache__',
  '.venv',
  '.ruff_cache',
  '.pytest_cache',
]);
const EXTS = new Set(['.py', '.ts', '.tsx']);

/** 递归收集源码文件。 */
function collect(dir, out = []) {
  let entries;
  try {
    entries = readdirSync(dir);
  } catch {
    return out;
  }
  for (const name of entries) {
    if (SKIP_DIRS.has(name)) continue;
    const full = join(dir, name);
    if (statSync(full).isDirectory()) {
      collect(full, out);
      continue;
    }
    const dot = name.lastIndexOf('.');
    if (dot > 0 && EXTS.has(name.slice(dot))) out.push(full);
  }
  return out;
}

/**
 * 找 Python 里的函数体长度。
 *
 * 用"缩进块"而不是 AST：门禁要在无 Python 依赖的 CI 步骤里也能跑，
 * 而 Python 的函数体边界由缩进唯一决定 —— 对本判据已经足够。
 */
export function pythonFunctions(lines) {
  const found = [];
  let current = null;
  let lastMeaningful = 0;
  for (let i = 0; i < lines.length; i += 1) {
    const line = lines[i].trimEnd();
    const indent = line.length - line.trimStart().length;
    const isDef = /^(\s*)(?:async\s+)?def\s+([A-Za-z_]\w*)/.exec(line);
    if (isDef) {
      if (current) found.push({ ...current, end: lastMeaningful });
      current = { name: isDef[2], start: i + 1, indent: indent };
      lastMeaningful = i + 1;
      continue;
    }
    if (!line.trim()) continue;
    if (current && indent <= current.indent) {
      found.push({ ...current, end: lastMeaningful });
      current = null;
    }
    lastMeaningful = i + 1;
  }
  if (current) found.push({ ...current, end: lastMeaningful });
  return found.map((fn) => ({ ...fn, length: fn.end - fn.start + 1 }));
}

/**
 * 把文件内容切成"行"，**不把结尾换行算成一行**。
 *
 * 为什么不用 `raw.split(/\r?\n/)`：那会给每个以换行结尾的文件多算一行。
 * 本仓库的源码全部以换行结尾，于是 29 个文件的目录会被虚增 29 行 ——
 * 门禁会对着 7198 行的目录喊"7227 行超限"。行数判据必须与
 * `read_file`/编辑器显示的行号一致，否则修的人永远找不到那 29 行。
 */
function splitSourceLines(raw) {
  const body = raw.endsWith('\r\n') ? raw.slice(0, -2) : raw.endsWith('\n') ? raw.slice(0, -1) : raw;
  return body.split(/\r?\n/);
}

/** 基线：`{allowed: ["<key>", ...]}`。key 用**稳定标识**（路径 + 函数名），不用行号。 */
function loadBaseline() {
  try {
    const raw = JSON.parse(
      readFileSync(join(ROOT, 'scripts/code-budget-baseline.json'), 'utf8'),
    );
    return new Set(Array.isArray(raw.allowed) ? raw.allowed : []);
  } catch {
    return new Set();
  }
}

const baseline = loadBaseline();
const violations = [];
const debt = [];
const hitKeys = new Set();

/** 记一条超限：基线内 → 历史债；基线外 → 新增违规。 */
function flag(key, message) {
  if (baseline.has(key)) {
    debt.push(message);
    hitKeys.add(key);
    return;
  }
  violations.push(`${message}  [key: ${key}]`);
}

const fileCount = { n: 0 };
for (const root of SOURCE_ROOTS) {
  for (const file of collect(join(ROOT, root))) {
    const lines = splitSourceLines(readFileSync(file, 'utf8'));
    const rel = relative(ROOT, file).replaceAll('\\', '/');
    fileCount.n += 1;
    if (lines.length > MAX_FILE_LINES) {
      flag(`file:${rel}`, `${rel}: ${lines.length} 行 > ${MAX_FILE_LINES}`);
    }
    if (!file.endsWith('.py')) continue;
    for (const fn of pythonFunctions(lines)) {
      if (fn.length <= MAX_FUNCTION_LINES) continue;
      flag(
        `def:${rel}:${fn.name}`,
        `${rel}:${fn.start} ${fn.name}() ${fn.length} 行 > ${MAX_FUNCTION_LINES}`,
      );
    }
  }
}

// 基线冗余提示：已达标却仍在基线里，应删除（基线只允许缩小）。
const healed = [...baseline].filter((key) => !hitKeys.has(key));

if (process.argv.includes('--json')) {
  console.log(
    JSON.stringify(
      { violations, historicalDebt: debt.length, healed, files: fileCount.n },
      null,
      2,
    ),
  );
} else {
  console.log(`code-budget: ${fileCount.n} 个源码文件`);
  console.log(`历史债（基线内，不阻塞）：${debt.length} 处`);
  if (healed.length) {
    console.log(`提示：${healed.length} 条基线已达标，请从 code-budget-baseline.json 删除：`);
    for (const key of healed.slice(0, 10)) console.log(`  - ${key}`);
  }
  if (violations.length) {
    console.error(`\n✗ ${violations.length} 处**新增**超限（AC-A36 不通过）：`);
    for (const item of violations) console.error(`  - ${item}`);
  } else {
    console.log('✓ 本轮无新增尺寸超限（AC-A36 通过）');
  }
}
process.exit(violations.length ? 1 : 0);
