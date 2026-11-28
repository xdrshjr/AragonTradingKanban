import { readFileSync } from 'node:fs';
import path from 'node:path';

import { describe, expect, it } from 'vitest';

/**
 * VG4 静态守卫（`workflow-entry-visibility` §11.3.5 / AC-V111 / R-V8）。
 *
 * 两条铁律，用源码扫描而不是人工纪律来守：
 *
 * 1. **禁用必须给原因**：不存在"含 `disabled` 属性、却既无 `title` 也无 `disabledReason`"的 `<Button`。
 * 2. **不许有死按钮**：不存在既无 `onClick`、又无 `type="submit"`、又无 `aria-disabled` 的 `<button`。
 *
 * 两类**有据可查**的豁免（不是"先放过"）：
 *
 * - 拖拽件（`data-testid` 以 `wf-palette-` 开头）：落点由画布的 drag/drop 接管，且它们本来就有 `onClick`。
 * - Radix `asChild` 触发器（`DropdownMenuTrigger` / `DialogTrigger` 等）：点击语义由 Radix 注入，
 *   写 `onClick` 反而会与它的内部处理打架。
 *
 * **分阶段启用（C-V9）**：既有代码里裸 `disabled` 很多，一刀切会逼后人加全局豁免（那更糟）。
 * 所以先只守住本轮新增/修改的文件，清单缩短即可扩大覆盖，不需要改规则。
 */
const ROOT = path.resolve(__dirname, '..');

/** 本轮新增 / 修改的文件（§11.3.5 的白名单）。 */
const ENFORCED = [
  'components/workflow/EditorTitleBar.tsx',
  'components/workflow/Toolbar.tsx',
  'components/workflow/BottomDock.tsx',
  'components/workflow/WorkflowEditor.tsx',
  'components/workflow/AssistPanel.tsx',
  'components/workflow/EditorGuide.tsx',
  'components/workflow/WorkflowListClient.tsx',
  'components/workflow/HealthCard.tsx',
  'components/workflow/EffectiveWorkflowChip.tsx',
  'components/workflow/WorkflowOutlineSheet.tsx',
  'components/generation/GenerateButton.tsx',
  'components/report/WorkflowMeta.tsx',
];

/** Radix 以 `asChild` 接管点击的包装组件：其子 `<button>` 不需要自己的 `onClick`。 */
const AS_CHILD_WRAPPERS = ['DropdownMenuTrigger', 'DialogTrigger', 'SheetClose', 'TooltipTrigger', 'DialogClose'];

/**
 * 切出每个 JSX 开标签的属性文本。
 *
 * 关键细节：`onDragStart={(event) => {…}}` 里的 `=>` 含 `>`，直接找 `>` 会**把标签截断**，
 * 于是"有 onClick"被误判成"没有"（这正是本守卫第一版报出的两处假阳性之一）。
 * 因此要跟踪大括号深度：只有深度 0、且不在引号里的 `>` 才是标签结束。
 */
function openTags(source: string, tag: '<Button' | '<button'): { text: string; before: string }[] {
  const out: { text: string; before: string }[] = [];
  let index = 0;
  while ((index = source.indexOf(tag, index)) !== -1) {
    const rest = source.slice(index + 1);
    let cursor = 0;
    let quote: string | null = null;
    let depth = 0;
    while (cursor < rest.length) {
      const ch = rest[cursor];
      if (quote) {
        if (ch === quote && rest[cursor - 1] !== '\\') quote = null;
      } else if (ch === '"' || ch === "'" || ch === '`') {
        quote = ch;
      } else if (ch === '{') {
        depth += 1;
      } else if (ch === '}') {
        depth = Math.max(0, depth - 1);
      } else if (ch === '>' && depth === 0) {
        break;
      }
      cursor += 1;
    }
    out.push({ text: rest.slice(0, cursor), before: source.slice(Math.max(0, index - 240), index) });
    index += 1;
  }
  return out;
}

function source(file: string): string {
  return readFileSync(path.join(ROOT, file), 'utf8');
}

/** 该 `<button>` 是否是 Radix `asChild` 触发器的直接子节点。 */
function isAsChildTrigger(before: string): boolean {
  const tail = before.slice(-160);
  return AS_CHILD_WRAPPERS.some((name) => tail.includes(name)) && tail.includes('asChild');
}

describe('反馈契约静态守卫（AC-V11）', () => {
  it('每个被守的文件都存在（清单写错比规则失效更难发现）', () => {
    for (const file of ENFORCED) expect(() => source(file), file).not.toThrow();
  });

  it('不存在「有 disabled、却既无 title 也无 disabledReason」的 <Button', () => {
    const offenders: string[] = [];
    for (const file of ENFORCED) {
      for (const { text } of openTags(source(file), '<Button')) {
        if (!/\bdisabled=/.test(text)) continue;
        if (/\btitle=/.test(text) || /\bdisabledReason=/.test(text)) continue;
        offenders.push(`${file}: ${text.slice(0, 90)}`);
      }
    }
    expect(offenders).toEqual([]);
  });

  it('不存在死按钮（无 onClick、无 type=submit、无 aria-disabled；拖拽件与 asChild 触发器豁免）', () => {
    const offenders: string[] = [];
    for (const file of ENFORCED) {
      for (const { text, before } of openTags(source(file), '<button')) {
        if (/data-testid="wf-palette-/.test(text)) continue;
        if (isAsChildTrigger(before)) continue;
        if (/\bonClick=/.test(text) || /type="submit"/.test(text) || /aria-disabled/.test(text)) continue;
        offenders.push(`${file}: ${text.slice(0, 90)}`);
      }
    }
    expect(offenders).toEqual([]);
  });

  it('ReasonedButton 是唯一实现：禁用原因走 aria-disabled 而不是原生 disabled', () => {
    const reasoned = source('components/ui/ReasonedButton.tsx');
    expect(reasoned).toContain('disabledReason');
    expect(reasoned).toContain('aria-disabled');
    expect(reasoned).toContain('notify.info');
  });
});
