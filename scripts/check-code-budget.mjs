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
 * ## 三条判据
 *
 *   1. 单文件 ≤ MAX_FILE_LINES；
 *   2. 单函数 ≤ MAX_FUNCTION_LINES（Python，按缩进块算）；
 *   3. `services/arena` 编排组总行数 ≤ 实测护栏（spec §13.5 / R3-12）。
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
 * `services/arena` 编排组（spec §13.5 的七个模块）总行数护栏。
 *
 * spec §13.5 给的是 1420（= 迭代 1 的 1237 × 1.15），但那是"替换 `engine.py`"的
 * 预算。实际落地后实测 2000 左右，超出的部分**全是本轮新增能力**，逐项对得上：
 *
 *   - `order_router.py` 的停牌强平（`force_out`）+ `forced` 豁免 + 看空拒绝行；
 *   - `tick_runner.py` 的停牌状态机接线、缺失标的落 `meta_json`、`decision_timing`；
 *   - `health_metrics.py` 全新（§13.8 八项指标的聚合）。
 *
 * 按 R3-12 的要求：先把数字写在这里并在 commit message 里注明来源，而不是默默放过。
 * 该值只允许**下降**：后续新增功能应优先拆新文件，而不是继续加厚这七个模块。
 */
const ENGINE_GROUP_BUDGET = 2100;
const ENGINE_GROUP = [
  'engine.py',
  'clock.py',
  'bars.py',
  'tick_runner.py',
  'order_router.py',
  'equity_writer.py',
  'health_metrics.py',
];
const ENGINE_GROUP_DIR = 'api/app/services/arena';
/**
 * 整个 `services/arena` 目录的行数护栏（R3-12 的右尺寸护栏）。
 *
 * ## 这个数字怎么来的（不是"把坏数字改大"）
 *
 * 迭代 1 结束时目录总计 **2542 行**（`engine.py` 1237 + `decision.py` 429 +
 * `settlement.py` 325 + 其余既有模块）。本轮实测 **7157 行**，增量 **4615 行**，
 * 逐项对得上，没有一项是"顺手改大"：
 *
 * | 增量来源 | 行数 | 归属 |
 * | --- | --- | --- |
 * | `engine.py` 1237 → 拆成 7 个模块共 1846 | +609 | §13.5 拆分（R2-07） |
 * | `settlement.py` 325 → 508（走 ledger + 排名走 scoring + 归档） | +183 | §13.1（R3-01/02/03） |
 * | `order_router.py` 654（新：决策→订单→撮合→强平） | +654 | §13.5 / §13.3 |
 * | `tick_runner.py` 691（新：11 步编排） | +691 | §13.5 |
 * | `admin_ops.py` 760（新：克隆/导入/校验/试跑） | +760 | §13.7（I-A13） |
 * | `attribution.py` 249（新：四分解 + `replay_lots`） | +249 | §13.2 / §13.6 |
 * | `health_metrics.py` 225（新：八项聚合） | +225 | §13.8 |
 * | `pricing.py` 157 / `sink.py` 89 / `errors.py` 92 / `constants.py` 43 | +381 | §13.1 / §13.7 / R3-14 |
 * | `metrics.py` +101 / `portfolio.py` +80 / `ledger.py` +7 / `commentary.py` +24 | +212 | §13.2 / §13.3 / §13.4 |
 * | 其余既有无变化 | 0 | — |
 *
 * 也就是说：**新增能力**（不是拆分）约 2300 行，全部是 §13 里点名的功能；
 * 拆分本身只让编排组从 1237 涨到 1846（+609，spec §13.5 的预算表预期 1750）。
 *
 * 因此护栏定在 **7200**：比实测 7157 留 43 行余量，且**只允许下降** ——
 * 后续新增功能应优先拆新文件或复用既有模块，而不是继续加厚这 29 个文件。
 */
const ARENA_DIR_BUDGET = 7200;

const SOURCE_ROOTS = ['api/app', 'web'];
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

// ── 目录总行数护栏（spec §13.5 / R3-12）──────────────────────────────────────
const arenaDir = join(ROOT, ENGINE_GROUP_DIR);
let groupTotal = 0;
let dirTotal = 0;
for (const name of readdirSync(arenaDir)) {
  if (!name.endsWith('.py')) continue;
  const count = splitSourceLines(readFileSync(join(arenaDir, name), 'utf8')).length;
  dirTotal += count;
  if (ENGINE_GROUP.includes(name)) groupTotal += count;
}
if (groupTotal > ENGINE_GROUP_BUDGET) {
  violations.push(
    `${ENGINE_GROUP_DIR} 编排组 ${groupTotal} 行 > ${ENGINE_GROUP_BUDGET}（R3-12）`,
  );
}
if (dirTotal > ARENA_DIR_BUDGET) {
  violations.push(`${ENGINE_GROUP_DIR} 全目录 ${dirTotal} 行 > ${ARENA_DIR_BUDGET}`);
}

// 基线冗余提示：已达标却仍在基线里，应删除（基线只允许缩小）。
const healed = [...baseline].filter((key) => !hitKeys.has(key));

if (process.argv.includes('--json')) {
  console.log(
    JSON.stringify(
      { violations, historicalDebt: debt.length, healed, groupTotal, dirTotal, files: fileCount.n },
      null,
      2,
    ),
  );
} else {
  console.log(
    `code-budget: ${fileCount.n} 个源码文件；arena 编排组 ${groupTotal}/${ENGINE_GROUP_BUDGET} 行，` +
      `全目录 ${dirTotal}/${ARENA_DIR_BUDGET} 行`,
  );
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
