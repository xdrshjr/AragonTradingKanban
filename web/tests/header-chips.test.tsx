import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';

import { screen } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import { QuotaChip } from '@/components/auth/QuotaChip';
import { UserMenu } from '@/components/auth/UserMenu';
import { ThemeSelect } from '@/components/ui/ThemeSelect';

import { GUEST, renderWithMe, resetAuthUi, userMe } from './authHarness';

// UserMenu 的登录态分支用 `useRouter()`；这里只补桩，其余导出保持真实。
vi.mock('next/navigation', async (importOriginal) => ({
  ...(await importOriginal<typeof import('next/navigation')>()),
  useRouter: () => ({ refresh() {}, push() {}, replace() {} }),
}));

/**
 * header 右侧三个控件（`.theme-select` / `QuotaChip` / `UserMenu` 触发器）的**令牌层**
 * 回归守卫（`docs/diagnoses/header-action-buttons-style-inconsistent/analysis.md` §6③ 更正块）。
 *
 * 为什么断令牌而不是几何：`vitest.config.ts` 设了 `css: false`，jsdom 里
 * `getComputedStyle` 拿不到 Tailwind 与 `globals.css` 的效果，量高度只会得到空值。
 * 真几何由 `tests/e2e/appearance.spec.ts` 的 `header 右侧控件同源` 用例守。
 *
 * 这一组用例在修复前**全部为红**：`.theme-select` 当年是 32px / `--radius-sm` /
 * `--bg-surface-1` / 13px，与 pill 的三个值互不相同。
 */

const ROOT = process.cwd();
const source = (relative: string) => readFileSync(resolve(ROOT, relative), 'utf8');

const CSS = source('app/globals.css');
const COMPONENTS = {
  quotaChip: source('components/auth/QuotaChip.tsx'),
  userMenu: source('components/auth/UserMenu.tsx'),
};

/** 取第一条 `selector { … }` 的声明体；`@media` 里的同名块另取（见 `narrowBlock`）。 */
function declarationBlock(selector: string, from = CSS): string {
  const start = from.indexOf(`${selector} {`);
  if (start < 0) throw new Error(`globals.css 里找不到 ${selector} 块`);
  const open = from.indexOf('{', start);
  return from.slice(open + 1, from.indexOf('}', open));
}

const themeSelectBlock = declarationBlock('.theme-select');
const narrowBlock = declarationBlock('.theme-select', CSS.slice(CSS.indexOf('@media')));

beforeEach(resetAuthUi);

describe('header 右侧胶囊控件：视觉规格只有一个真源', () => {
  it('.theme-select 不再自带另一套几何/配色（32px、6px、surface-1）', () => {
    expect(themeSelectBlock).not.toMatch(/min-height:\s*32px/);
    expect(themeSelectBlock).not.toMatch(/border-radius:\s*var\(--radius-sm\)/);
    expect(themeSelectBlock).not.toMatch(/--bg-surface-1/);
  });

  it('.theme-select 与 QuotaChip / UserMenu 用同一组 pill 令牌', () => {
    // 28px = `h-7`（Button.tsx 的 size="sm" 也是它），全圆角，surface-2 底色。
    expect(themeSelectBlock).toMatch(/min-height:\s*28px/);
    // 与 Tailwind 的 `rounded-full` 同值（v4 编译成 2147483647px）。
    // 写 999px 视觉上也是胶囊，但计算值是 `999px`，与相邻 pill 的 `3.35544e+07px`
    // 不同源——那会让「唯一值」断言永远红，也掩盖将来"以为改了其实没改"的漂移。
    expect(themeSelectBlock).toMatch(/border-radius:\s*2147483647px/);
    expect(themeSelectBlock).toMatch(/background:\s*var\(--bg-surface-2\)/);
    // 字号/字重与 QuotaChip 同档，并消灭「一个控件两个字号」。
    expect(themeSelectBlock).toMatch(/font-size:\s*11\.5px/);
    expect(themeSelectBlock).toMatch(/font-weight:\s*500/);
    expect(themeSelectBlock).toMatch(/padding-inline:\s*10px/);
    // 内部 select 继承，不再自己写 12px。
    expect(declarationBlock('.theme-select select')).toMatch(/font-size:\s*inherit/);
    expect(declarationBlock('.theme-select select')).not.toMatch(/font-size:\s*12px/);
  });

  it('hover 与 pill 一致（surface-3），不是画布上的 --bg-hover', () => {
    const hover = declarationBlock('.theme-select:hover');
    expect(hover).toMatch(/--bg-surface-3/);
    expect(hover).not.toMatch(/--bg-hover/);
    // UserMenu 触发器的 hover 就是 surface-3——两者必须同源。
    expect(COMPONENTS.userMenu).toContain('hover:bg-[var(--bg-surface-3)]');
  });

  it('窄屏图标态是 28×28，且水平内距复位（否则图标被压成 6px 宽）', () => {
    expect(narrowBlock).toMatch(/width:\s*28px/);
    expect(narrowBlock).toMatch(/height:\s*28px/);
    // 基础规则的 min-height 仍在管高度，窄屏必须一并写死。
    expect(narrowBlock).toMatch(/min-height:\s*28px/);
    expect(narrowBlock).toMatch(/padding-inline:\s*0/);
  });

  it('聚焦时胶囊仍是胶囊（无层规则，Tailwind 的 focus-visible:rounded-full 会被压掉）', () => {
    expect(CSS).toContain(':where(a, button).rounded-full:focus-visible { border-radius: 2147483647px; }');
    // 反向守卫：不得改成层内的 Tailwind 变体，那条规则实测静默失效。
    expect(CSS).not.toMatch(/focus-visible\\:rounded-full/);
    expect(COMPONENTS.quotaChip).not.toMatch(/focus-visible:rounded-full/);
    expect(COMPONENTS.userMenu).not.toMatch(/focus-visible:rounded-full/);
  });
});

describe('三个控件的根元素带同一组令牌', () => {
  it('ThemeSelect / QuotaChip / UserMenu 的根元素都落在 pill 体系里', () => {
    renderWithMe(<QuotaChip />, { me: userMe('user', { usedToday: 1, remaining: 2 }) });
    const chip = screen.getByTestId('quota-chip');
    expect(chip.className).toMatch(/\bh-7\b/);
    expect(chip.className).toMatch(/\brounded-full\b/);
    expect(chip.className).toContain('bg-[var(--bg-surface-2)]');
    // 常态描边必须与相邻的 <button> 同源，否则 <a> 拿不到 --border-control 的重定向。
    expect(chip.className).toContain('border-[var(--border-control)]');
    expect(chip.className).not.toContain('border-[var(--border-strong)]');
  });

  it('已登录的 UserMenu 触发器与 QuotaChip 同档：h-7 / rounded-full / surface-2', () => {
    renderWithMe(<UserMenu />, { me: userMe('user') });
    const trigger = screen.getByTestId('user-menu-trigger');
    expect(trigger.className).toMatch(/\bh-7\b/);
    expect(trigger.className).toMatch(/\brounded-full\b/);
    expect(trigger.className).toContain('bg-[var(--bg-surface-2)]');
  });

  it('游客态「登录 / 注册」也是胶囊，修复不把一处不一致换成另一处', () => {
    renderWithMe(<UserMenu />, { me: GUEST });
    for (const name of ['登录', '注册']) {
      const button = screen.getByRole('button', { name });
      expect(button.className).toMatch(/\brounded-full\b/);
      expect(button.className).not.toContain('rounded-[var(--radius-sm)]');
      expect(button.className).toMatch(/\bh-7\b/);
    }
    // 变成胶囊之后 hover 也必须是 pill 的 surface-3：圆角刚对齐、鼠标一放上去又
    // 变成"在画布上加 3.5% 白"（--bg-hover），等于把不齐从静态态搬到交互态。
    const signIn = screen.getByRole('button', { name: '登录' });
    expect(signIn.className).toContain('hover:bg-[var(--bg-surface-3)]');
    expect(signIn.className).not.toContain('hover:bg-[var(--bg-hover)]');
  });

  it('ThemeSelect 仍由 `.theme-select` 承载规格（加 Tailwind 类会静默失效）', () => {
    renderWithMe(<ThemeSelect />, { me: GUEST });
    const label = screen.getByRole('combobox', { name: '外观' }).closest('label');
    expect(label).not.toBeNull();
    expect(label!.className).toBe('theme-select');
  });
});

/**
 * 缺陷 1：移动端（390px）落地页顶栏没有「注册」。
 *
 * 根因不是"没渲染"，而是 `hidden … sm:block` 这对断点类把已渲染的按钮藏了：
 * `hidden` 无条件 `display:none`，`sm:block` 只在 ≥640px 覆盖它。所以判据必须是
 * **类名层面不带 `hidden`/`sm:block`** —— jsdom 里 `css: false`，量不出真实可见性，
 * 真几何由 `tests/e2e/` 的浏览器用例守。
 */
describe('游客态「注册」在移动端也常显（缺陷 1）', () => {
  it('注册按钮不带 hidden / sm:block，两端同时成立', () => {
    renderWithMe(<UserMenu />, { me: GUEST });
    const signUp = screen.getByRole('button', { name: '注册' });
    expect(signUp.className.split(/\s+/)).not.toContain('hidden');
    expect(signUp.className).not.toContain('sm:block');
  });

  it('登录与注册同为常显，二者不再出现"一显一藏"的分叉', () => {
    renderWithMe(<UserMenu />, { me: GUEST });
    for (const name of ['登录', '注册']) {
      const button = screen.getByRole('button', { name });
      expect(button.className.split(/\s+/), `${name} 不该被断点类藏起来`).not.toContain('hidden');
    }
  });

  it('注册仍是唯一带描边高亮的主 CTA（桌面端的视觉决策在移动端不减配）', () => {
    renderWithMe(<UserMenu />, { me: GUEST });
    const signUp = screen.getByRole('button', { name: '注册' });
    expect(signUp.className).toContain('border-[var(--accent)]/30');
    expect(signUp.className).toContain('bg-[var(--accent-weak)]');
    const signIn = screen.getByRole('button', { name: '登录' });
    expect(signIn.className).not.toContain('bg-[var(--accent-weak)]');
  });

  it('源码里 `hidden … sm:block` 这一对 token 已删除（防回归到"只在桌面可见"）', () => {
    expect(COMPONENTS.userMenu).not.toMatch(/hidden[^"]*sm:block/);
  });
});
