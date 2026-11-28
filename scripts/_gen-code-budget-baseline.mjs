#!/usr/bin/env node
/**
 * 一次性辅助脚本：把**当前**已存在的尺寸超限写成 `code-budget-baseline.json`。
 *
 * 为什么不直接手抄：本仓库已有约 60 处历史债，手抄会漏、且行号会漂移。
 * 本脚本用**稳定 key**（`file:<路径>` / `def:<路径>:<函数名>`）记录，
 * 与本轮新增文件（`--exclude` 给的路径前缀）分离 —— 新增文件永不进基线。
 *
 * 用法：node scripts/_gen-code-budget-baseline.mjs
 * 跑完即可删除（它只在建立基线那天用一次）。
 */
import { readdirSync, readFileSync, statSync, writeFileSync } from 'node:fs';
import { join, dirname, relative } from 'node:path';
import { fileURLToPath } from 'node:url';

const ROOT = dirname(dirname(fileURLToPath(import.meta.url)));
const MAX_FILE_LINES = 800;
const MAX_FUNCTION_LINES = 50;

/** 本轮新建/改写的文件：它们**不得**进基线，必须自身达标。 */
const NEW_FILES = new Set([
  'api/app/services/arena/errors.py',
  'api/app/services/arena/constants.py',
  'api/app/services/arena/clock.py',
  'api/app/services/arena/tick_runner.py',
  'api/app/services/arena/bars.py',
  'api/app/services/arena/equity_writer.py',
  'api/app/services/arena/order_router.py',
  'api/app/services/arena/health_metrics.py',
  'api/app/services/arena/attribution.py',
  'api/app/services/arena/sink.py',
  'api/app/services/arena/pricing.py',
  'api/app/services/arena/settlement.py',
  'api/app/services/arena/metrics.py',
  'api/app/services/arena/portfolio.py',
  'api/app/services/arena/engine.py',
  'api/app/services/arena/ledger.py',
  'api/app/services/arena/commentary.py',
  'api/app/services/arena/lifecycle.py',
  'api/app/db/migrations/versions/0016_arena_round2.py',
]);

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

function pythonFunctions(lines) {
  const found = [];
  let current = null;
  let lastMeaningful = 0;
  for (let i = 0; i < lines.length; i += 1) {
    const line = lines[i].trimEnd();
    const indent = line.length - line.trimStart().length;
    const isDef = /^(\s*)(?:async\s+)?def\s+([A-Za-z_]\w*)/.exec(line);
    if (isDef) {
      if (current) found.push({ ...current, end: lastMeaningful });
      current = { name: isDef[2], start: i + 1, indent };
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

const allowed = [];
const skippedNew = [];
for (const root of SOURCE_ROOTS) {
  for (const file of collect(join(ROOT, root))) {
    const rel = relative(ROOT, file).replaceAll('\\', '/');
    const lines = readFileSync(file, 'utf8').split(/\r?\n/);
    const overFile = lines.length > MAX_FILE_LINES;
    const overFns = file.endsWith('.py')
      ? pythonFunctions(lines).filter((fn) => fn.length > MAX_FUNCTION_LINES)
      : [];
    if (!overFile && overFns.length === 0) continue;
    if (NEW_FILES.has(rel)) {
      skippedNew.push(rel);
      continue;
    }
    if (overFile) allowed.push(`file:${rel}`);
    for (const fn of overFns) allowed.push(`def:${rel}:${fn.name}`);
  }
}

writeFileSync(
  join(ROOT, 'scripts/code-budget-baseline.json'),
  `${JSON.stringify(
    {
      note:
        '既有尺寸技术债基线（AC-A36）。只允许缩小：修好的条目必须删除，新增违规不得加入。',
      allowed: [...new Set(allowed)].sort(),
    },
    null,
    2,
  )}\n`,
  'utf8',
);
console.log(`baseline: ${allowed.length} 条历史债入档`);
if (skippedNew.length) {
  console.error(`✗ 本轮新文件自身超限，必须修复而不是豁免：${skippedNew.join(', ')}`);
  process.exit(1);
}
