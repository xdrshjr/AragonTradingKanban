#!/usr/bin/env node
/**
 * `npm run ci` — the one command §15 asks for: lint + typecheck + unit/contract
 * tests on both sides. Fails fast on the first red step.
 */
import { spawnSync } from 'node:child_process';
import { existsSync, readFileSync } from 'node:fs';
import { join, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';

import { isWin, npmCommand, spawnOptions } from './lib/process.mjs';

const ROOT = dirname(dirname(fileURLToPath(import.meta.url)));
const npm = npmCommand();
const webDir = join(ROOT, 'web');

// ★v9（K6/K7 / AC-104）：契约夹具必须**存在**且**版本可读**。
// 它是前后端码表的唯一跨语言真源；缺了它，双向断言会静默变成"两边都不查"。
// 检查放在第一步：一条零成本的 fail-fast，比在 pytest/vitest 里各红一次更早。
const CONTRACT = join(ROOT, 'contracts', 'run_error_codes.json');
if (!existsSync(CONTRACT)) {
  process.stderr.write(`\u001b[31m✗ contracts/run_error_codes.json 缺失（AC-104 的契约夹具）\u001b[0m\n`);
  process.exit(1);
}
try {
  const contract = JSON.parse(readFileSync(CONTRACT, 'utf-8'));
  if (!Array.isArray(contract.codes) || !Array.isArray(contract.httpCodes) || !Array.isArray(contract.sseEvents)) {
    throw new Error('codes / httpCodes / sseEvents 必须都是数组');
  }
  if (!contract.codes.length || new Set(contract.codes).size !== contract.codes.length) {
    throw new Error('run 码必须非空且不重复；数量与后端一致性由契约测试验证');
  }
} catch (error) {
  process.stderr.write(`\u001b[31m✗ contracts/run_error_codes.json 不可用：${error.message}\u001b[0m\n`);
  process.exit(1);
}
const venvPython = isWin
  ? join(ROOT, 'api', '.venv', 'Scripts', 'python.exe')
  : join(ROOT, 'api', '.venv', 'bin', 'python');
const python = existsSync(venvPython) ? venvPython : isWin ? 'python' : 'python3';

const steps = [
  { label: 'api · ruff', cmd: python, args: ['-m', 'ruff', 'check', 'app', 'tests'], cwd: join(ROOT, 'api') },
  // `ruff format --check` 还没进门禁：实测 `python -m ruff format --check app tests` 在本仓库
  // 会点出 109 个文件（历史格式从未统一），把它塞进门禁等于让 `npm run ci` 从第一天就红，
  // 然后被人加 `|| true`。正确的做法是单独一轮「全仓格式化 + 入 CI」，不属于单个特性的范围。
  { label: 'api · pytest', cmd: python, args: ['-m', 'pytest', '-q'], cwd: join(ROOT, 'api') },
  { label: 'web · typecheck', cmd: npm, args: ['run', 'typecheck'], cwd: webDir },
  { label: 'web · lint', cmd: npm, args: ['run', 'lint'], cwd: webDir },
  { label: 'web · vitest', cmd: npm, args: ['run', 'test'], cwd: webDir },
  // 首屏预算只有进了 CI 才是门禁：`check-bundle.mjs` 在此之前**没有任何 npm script 入口**，
  // 于是"`npm run ci` 绿"与"首屏 ≤ 预算"之间没有任何关系——那条验收项会以"通过"的
  // 面目永久存在。
  { label: 'web · build', cmd: npm, args: ['run', 'build'], cwd: webDir },
  { label: 'web · bundle', cmd: npm, args: ['run', 'bundle'], cwd: webDir },
  // 尺寸门禁（AC-A36 / C-3）：`CLAUDE.md` §二 的单文件 800 行、单函数 50 行此前只有
  // 人工自查（`ruff` 只覆盖复杂度与行宽），于是那条验收标准没有执行体。
  // 基线内的历史债不阻塞（它会永远红），基线外的新增即红。
  //
  // `shell: false` 是必须的：`process.execPath` 在 Windows 上是 `D:\Program Files\nodejs\node.exe`，
  // 走 `cmd.exe /c` 会被空格拆成 `D:\Program`，门禁直接 command-not-found（假红）。
  // `shell: true` 存在的理由只是启动 `npm.cmd` 这类 shim，直接调 node 不需要。
  {
    label: 'repo · code-budget',
    cmd: process.execPath,
    args: ['scripts/check-code-budget.mjs'],
    cwd: ROOT,
    shell: false,
  },
];

let failed = 0;
for (const step of steps) {
  process.stdout.write(`\n\u001b[36m▸ ${step.label}\u001b[0m\n`);
  const r = spawnSync(
    step.cmd,
    step.args,
    spawnOptions({ cwd: step.cwd, stdio: 'inherit', shell: step.shell ?? isWin }),
  );
  if ((r.status ?? 1) !== 0) {
    // 每一步都是门禁。「ruff 没装就跳过」这条旁路是历史遗留，而它正是 §7.3 点名的
    // 那种假绿（"lint 红也只是跳过"）——ruff 已经在 CI 里，旁路已删。
    failed += 1;
    process.stderr.write(`\u001b[31m✗ ${step.label} failed\u001b[0m\n`);
    break;
  }
}

if (failed > 0) process.exit(1);
process.stdout.write('\n\u001b[32m✓ CI green\u001b[0m\n');
