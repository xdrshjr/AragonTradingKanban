import { fireEvent, render, renderHook, screen } from '@testing-library/react';
import { CommandPalette } from '@/components/shell/CommandPalette';
import { AuthShell } from '@/components/auth/AuthShell';
import { useHotkeys } from '@/lib/keyboard';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { useUiStore } from '@/lib/store';
import { subscribeTheme, THEME_KEY, themeBootstrapScript } from '@/lib/theme';

afterEach(() => {
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
  localStorage.clear();
  document.head.querySelector('#theme-color')?.remove();
});

describe('主题的首帧与接管', () => {
  it.each([
    [null, 'dark'], ['invalid', 'dark'], ['dark', 'dark'],
    ['light', 'light'], ['system', 'light'],
  ])('读取偏好 %s，解析为 %s', (mode, resolved) => {
    if (mode) localStorage.setItem(THEME_KEY, mode);
    vi.stubGlobal('matchMedia', () => ({ matches: true }));
    Function(themeBootstrapScript)();
    const metas = document.head.querySelectorAll<HTMLMetaElement>(
      'meta[name="theme-color"]',
    );
    expect(metas).toHaveLength(1);
    expect(document.documentElement.dataset.theme).toBe(resolved);
    expect(document.documentElement.style.colorScheme).toBe(resolved);
    expect(metas[0]?.content).toBe(resolved === 'light' ? '#fbfaf7' : '#0b0c0e');
    useUiStore.getState().hydrateTheme();
    expect(useUiStore.getState().resolvedTheme).toBe(resolved);
  });

  it('存储不可读时回落深色，不可写时继续在当前页面切换', () => {
    vi.spyOn(Storage.prototype, 'getItem').mockImplementation(() => {
      throw new Error('读取受限');
    });
    vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => {
      throw new Error('写入受限');
    });
    useUiStore.getState().hydrateTheme();
    expect(useUiStore.getState().theme).toBe('dark');
    useUiStore.getState().setTheme('light');
    expect(document.documentElement.dataset.theme).toBe('light');
  });

  it('存储 getter 受限时首帧及接管都可用', () => {
    vi.spyOn(window, 'localStorage', 'get').mockImplementation(() => {
      throw new Error('禁止存储');
    });
    Function(themeBootstrapScript)();
    expect(document.documentElement.dataset.theme).toBe('dark');
    const stop = subscribeTheme(vi.fn(), vi.fn());
    useUiStore.getState().hydrateTheme();
    useUiStore.getState().setTheme('light');
    expect(document.documentElement.dataset.theme).toBe('light');
    stop();
  });

  it.each([['system', 'dark'], ['light', 'light']])(
    '缺少媒体 API 时可以解析 %s',
    (mode, resolved) => {
      vi.stubGlobal('matchMedia', undefined);
      localStorage.setItem(THEME_KEY, mode);
      Function(themeBootstrapScript)();
      expect(document.documentElement.dataset.theme).toBe(resolved);
      useUiStore.getState().hydrateTheme();
      expect(useUiStore.getState().resolvedTheme).toBe(resolved);
    },
  );

  it('监听主题键和清空事件，在卸载时解绑媒体与存储', () => {
    const media = new EventTarget();
    const onStorage = vi.fn();
    const onSystem = vi.fn();
    vi.stubGlobal('matchMedia', () => media);
    const stop = subscribeTheme(onStorage, onSystem);
    const changed = (key: string | null, storageArea = localStorage) =>
      window.dispatchEvent(new StorageEvent('storage', { key, storageArea }));
    changed('其他设置');
    changed(THEME_KEY, sessionStorage);
    changed(THEME_KEY);
    changed(null);
    media.dispatchEvent(new Event('change'));
    expect(onStorage).toHaveBeenCalledTimes(2);
    expect(onSystem).toHaveBeenCalledOnce();
    stop();
    changed(THEME_KEY);
    media.dispatchEvent(new Event('change'));
    expect(onStorage).toHaveBeenCalledTimes(2);
    expect(onSystem).toHaveBeenCalledOnce();
  });

  it('系统事件仅更新跟随系统偏好，且不写回磁盘', () => {
    let matches = false;
    vi.stubGlobal('matchMedia', () => ({ matches }));
    const state = useUiStore.getState();
    state.setTheme('system');
    const write = vi.spyOn(Storage.prototype, 'setItem');
    matches = true;
    state.syncSystemTheme();
    expect(document.documentElement.dataset.theme).toBe('light');
    expect(write).not.toHaveBeenCalled();
    state.setTheme('dark');
    state.syncSystemTheme();
    expect(document.documentElement.dataset.theme).toBe('dark');
  });

  it.each([true, false])('T 键从系统配色 %s 切换', (matches) => {
    vi.stubGlobal('matchMedia', () => ({ matches }));
    const state = useUiStore.getState();
    state.setTheme('system');
    renderHook(() => useHotkeys({ onCycleTheme: state.toggleTheme }));
    fireEvent.keyDown(window, { key: 't' });
    expect(localStorage.getItem(THEME_KEY)).toBe(matches ? 'dark' : 'light');
  });

  it.each([true, false])('命令面板从系统配色 %s 切换', (matches) => {
    vi.stubGlobal('matchMedia', () => ({ matches }));
    useUiStore.getState().setTheme('system');
    useUiStore.getState().toggleCommandPalette(true);
    render(<CommandPalette instruments={[]} reports={[]}
      onSelectInstrument={vi.fn()} onSelectVersion={vi.fn()}
      onGenerate={vi.fn()} onExport={vi.fn()} onToggleChart={vi.fn()} />);
    fireEvent.click(screen.getByText(/切换明暗主题/));
    expect(localStorage.getItem(THEME_KEY)).toBe(matches ? 'dark' : 'light');
    expect(useUiStore.getState().commandPaletteOpen).toBe(false);
  });

  it('强制改密页保留外观控件和输入内容', () => {
    render(<AuthShell bare title="更改密码"><input aria-label="新密码" /></AuthShell>);
    const field = screen.getByLabelText('新密码');
    fireEvent.change(field, { target: { value: '尚未提交' } });
    fireEvent.change(screen.getByRole('combobox', { name: '外观' }), {
      target: { value: 'light' },
    });
    expect(screen.queryByRole('link')).toBeNull();
    expect(field).toHaveValue('尚未提交');
    expect(document.documentElement.dataset.theme).toBe('light');
  });
});
