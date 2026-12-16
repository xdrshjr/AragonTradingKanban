/**
 * 命令面板按页面上下文过滤可用项。
 *
 * 真实故障（生产首页）：Ctrl+K 打开面板只显示 7 项中的
 * 「报告库 / 生成最新版本 / 导出 HTML / 导出 Markdown / 切换 K 线面板 / 重置布局 /
 * 切换明暗主题」。首页根本没有当前报告或工作台布局，执行「导出 HTML」后面板关闭、
 * 无下载、无 toast、无任何反馈（静默无效）。根因：`CommandPalette` 把 generate /
 * export / toggleChart / resetLayout 当成无条件存在的固定项，而 `LandingSearch` 给
 * 它们的实现是 `() => undefined` 空函数。
 *
 * 判定口径与既有「不传即不出现」一致：调用方不传 = 当前上下文不可用 = 整项不出现。
 *
 * 1. 首页 `LandingSearch` 的面板不再出现导出 / 生成 / 切 K 线 / 重置布局；
 *    仍有「报告库」与「切换明暗主题」，输入「导出」给出空态「没有匹配的命令」。
 * 2. `CommandPalette` 在对应回调缺省时整项消失，传入时出现且点击生效并收起面板。
 */

import { act, render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const routerPush = vi.fn();
vi.mock('next/navigation', () => ({
  useRouter: () => ({ push: routerPush, replace: vi.fn() }),
}));

import { CommandPalette, type CommandPaletteProps } from '@/components/shell/CommandPalette';
import { LandingSearch } from '@/components/shell/LandingSearch';
import { copy } from '@/lib/copy';
import { useUiStore } from '@/lib/store';
import type { ReportSummary } from '@/lib/types';

function baseProps(overrides: Partial<CommandPaletteProps> = {}): CommandPaletteProps {
  return {
    instruments: [],
    reports: [] as ReportSummary[],
    onSelectInstrument: vi.fn(),
    onSelectVersion: vi.fn(),
    ...overrides,
  };
}

const CONTEXT_LESS_LABELS = [
  copy.command.actions.generate,
  copy.command.actions.exportHtml,
  copy.command.actions.exportMarkdown,
  copy.command.actions.toggleChart,
  copy.command.actions.resetLayout,
];

beforeEach(() => {
  routerPush.mockReset();
  useUiStore.setState({ commandPaletteOpen: true });
});

describe('CommandPalette · 首页（无报告 / 无工作台上下文）', () => {
  it('不出现导出 / 生成 / 切 K 线 / 重置布局，只保留可执行的项', () => {
    render(<LandingSearch />);

    for (const label of CONTEXT_LESS_LABELS) {
      expect(screen.queryByText(label)).toBeNull();
    }
    expect(screen.getByText(copy.library.open)).toBeTruthy();
    expect(screen.getByText(/切换明暗主题/)).toBeTruthy();
  });

  it('输入「导出」后给出空态文案，而不是一个点了没反应的选项', async () => {
    render(<LandingSearch />);

    await userEvent.type(screen.getByRole('textbox'), '导出');

    expect(screen.queryByText(copy.command.actions.exportHtml)).toBeNull();
    expect(screen.queryByText(copy.command.actions.exportMarkdown)).toBeNull();
    expect(screen.getByText(copy.command.empty)).toBeTruthy();
  });

  it('「报告库」仍可打开（跳转 /reports 并收起面板）', async () => {
    render(<LandingSearch />);

    await userEvent.click(screen.getByText(copy.library.open));

    expect(routerPush).toHaveBeenCalledWith('/reports');
    expect(useUiStore.getState().commandPaletteOpen).toBe(false);
  });
});

describe('CommandPalette · 回调缺省时整项消失、传入时生效', () => {
  it('五个上下文回调全缺省：五项都不出现', () => {
    render(<CommandPalette {...baseProps()} />);

    for (const label of CONTEXT_LESS_LABELS) {
      expect(screen.queryByText(label)).toBeNull();
    }
  });

  it('导出回调传入时出现，点击后调用 onExport 并收起面板', async () => {
    const onExport = vi.fn();
    render(<CommandPalette {...baseProps({ onExport })} />);

    await userEvent.click(screen.getByText(copy.command.actions.exportHtml));

    expect(onExport).toHaveBeenCalledWith('html');
    expect(useUiStore.getState().commandPaletteOpen).toBe(false);
  });

  it('生成 / 切 K 线 / 重置布局的回调各自独立门控', async () => {
    const onGenerate = vi.fn();
    const onToggleChart = vi.fn();
    const onResetLayout = vi.fn();
    render(<CommandPalette {...baseProps({ onGenerate, onToggleChart, onResetLayout })} />);

    await userEvent.click(screen.getByText(copy.command.actions.toggleChart));
    expect(onToggleChart).toHaveBeenCalledTimes(1);
    expect(onGenerate).not.toHaveBeenCalled();
    expect(onResetLayout).not.toHaveBeenCalled();

    // 每项执行后都会收起面板，所以下一次点击前要重新打开。
    act(() => {
      useUiStore.setState({ commandPaletteOpen: true });
    });
    await userEvent.click(screen.getByText(copy.command.actions.generate));
    expect(onGenerate).toHaveBeenCalledTimes(1);

    act(() => {
      useUiStore.setState({ commandPaletteOpen: true });
    });
    await userEvent.click(screen.getByText(copy.command.actions.resetLayout));
    expect(onResetLayout).toHaveBeenCalledTimes(1);
    expect(useUiStore.getState().commandPaletteOpen).toBe(false);
  });
});
