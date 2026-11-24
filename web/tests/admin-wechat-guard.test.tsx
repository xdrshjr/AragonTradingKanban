import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { SettingsForm } from '@/components/admin/SettingsForm';
import { adminApi } from '@/lib/api.admin';
import { copyAdmin } from '@/lib/copy.admin';
import type { AdminSettings } from '@/lib/types';

import { makeClient, renderWithMe, resetAuthUi, userMe } from './authHarness';

/**
 * §27.3.9 后台开关 UI（AC-WX-9 / AC-WX-2）。
 *
 * 与 `RecoverySection` 完全同构：独立保存、严格布尔（JSON 里是 `true`/`false`，**不是** `1`）、
 * 后端未返回该键时整区不渲染。区域用 `section[aria-labelledby="settings-wechat"]` 定位，
 * 页面上有多个「保存」按钮，按按钮文本全局找会撞车。
 */

const t = copyAdmin.settings;

const BASE_SETTINGS: AdminSettings = {
  registrationMode: 'open',
  defaultDailyReport: 3,
  defaultDailyDeepAsk: 10,
  signupBonus: 0,
  siteDailyCap: 60,
  authRecoveryEnabled: true,
  wechatBlockEnabled: true,
};

function renderSettings(settings: AdminSettings, client = makeClient()) {
  // 照 `admin-bulk.test.tsx:401-405` 的既有先例：桩 `adminSettings()` 而不是塞查询缓存。
  // 塞缓存会在挂载时立刻触发一次 refetch（staleTime 默认 0），失败后整块表单被 ErrorState
  // 换掉，之前拿到的 DOM 节点全部脱离文档 —— 点击会静默无效。
  vi.spyOn(adminApi, 'adminSettings').mockResolvedValue(settings);
  const view = renderWithMe(<SettingsForm />, { me: userMe('admin'), client });
  return { ...view, client };
}

/** 微信拦截那一张卡片（`AdminCard` 渲染成 `section[aria-labelledby]`）。 */
async function wechatCard(): Promise<HTMLElement> {
  const heading = await screen.findByRole('heading', { name: t.wechat.title });
  const card = heading.closest('section');
  expect(card).not.toBeNull();
  return card as HTMLElement;
}

beforeEach(() => {
  resetAuthUi();
});

afterEach(() => {
  vi.restoreAllMocks();
});

describe('AC-WX-9：开关渲染与文案', () => {
  it('默认开启：说明、状态、延迟提示与再开启提示都在', async () => {
    renderSettings(BASE_SETTINGS);
    const card = await wechatCard();

    expect(within(card).getByText(t.wechat.body)).toBeInTheDocument();
    const toggle = within(card).getByRole('switch') as HTMLInputElement;
    expect(toggle).toBeChecked();
    expect(within(card).getByText(t.wechat.on)).toBeInTheDocument();
    expect(within(card).getByText(t.wechat.delayHint)).toBeInTheDocument();
    // ★P0-1：反方向的 60 秒窗口也要说清，否则管理员会以为开关是二进制瞬时的。
    expect(within(card).getByText(t.wechat.reEnableHint)).toBeInTheDocument();
  });

  it('关闭态渲染 off 文案', async () => {
    renderSettings({ ...BASE_SETTINGS, wechatBlockEnabled: false });
    const card = await wechatCard();

    expect(within(card).getByRole('switch')).not.toBeChecked();
    expect(within(card).getByText(t.wechat.off)).toBeInTheDocument();
  });

  it('后端未返回该键（旧版本）⇒ 整区不渲染', async () => {
    const { wechatBlockEnabled: _omitted, ...legacy } = BASE_SETTINGS;
    renderSettings(legacy as AdminSettings);

    // 其余区域照常渲染（页面没有整体崩掉）。
    expect(await screen.findByRole('heading', { name: t.recovery.title })).toBeInTheDocument();
    expect(screen.queryByRole('heading', { name: t.wechat.title })).not.toBeInTheDocument();
    expect(screen.queryByRole('switch', { name: new RegExp(t.wechat.label) })).not.toBeInTheDocument();
  });
});

describe('AC-WX-9：保存发的是严格布尔', () => {
  it('关掉开关 ⇒ PATCH { wechatBlockEnabled: false }（真布尔，不是 1）', async () => {
    const patch = vi
      .spyOn(adminApi, 'adminPatchSettings')
      .mockResolvedValue({ ...BASE_SETTINGS, wechatBlockEnabled: false });
    const user = userEvent.setup();
    const { client } = renderSettings(BASE_SETTINGS);
    const card = await wechatCard();

    const toggle = within(card).getByRole('switch');
    expect(within(card).getByRole('button', { name: copyAdmin.common.save })).toBeDisabled(); // 没改之前不可点

    await user.click(toggle);
    // 重新查询：切换后 React 会重渲染这一段，之前拿到的节点可能已经脱离文档。
    const saveButton = within(card).getByRole('button', { name: copyAdmin.common.save });
    expect(saveButton).toBeEnabled();
    await user.click(saveButton);

    await waitFor(() => expect(patch).toHaveBeenCalledTimes(1));
    const body = patch.mock.calls[0]![0] as unknown as Record<string, unknown>;
    expect(body).toEqual({ wechatBlockEnabled: false });
    expect(typeof body.wechatBlockEnabled).toBe('boolean');
    // 保存后把响应写回查询缓存（区域立即反映新值，不用等下一轮轮询）。
    await waitFor(() => expect(client.getQueryData(['admin', 'settings'])).toMatchObject({ wechatBlockEnabled: false }));
  });

  it('改回开启 ⇒ PATCH { wechatBlockEnabled: true }', async () => {
    const patch = vi
      .spyOn(adminApi, 'adminPatchSettings')
      .mockResolvedValue({ ...BASE_SETTINGS, wechatBlockEnabled: true });
    const user = userEvent.setup();
    renderSettings({ ...BASE_SETTINGS, wechatBlockEnabled: false });
    const card = await wechatCard();

    await user.click(within(card).getByRole('switch'));
    await user.click(within(card).getByRole('button', { name: copyAdmin.common.save }));

    await waitFor(() => expect(patch).toHaveBeenCalledWith({ wechatBlockEnabled: true }));
  });

  it('未改动时保存按钮保持禁用（不会发出空 PATCH）', async () => {
    const patch = vi.spyOn(adminApi, 'adminPatchSettings');
    renderSettings(BASE_SETTINGS);
    const card = await wechatCard();

    expect(within(card).getByRole('button', { name: copyAdmin.common.save })).toBeDisabled();
    expect(patch).not.toHaveBeenCalled();
  });
});

describe('文案不拼出"已已开启"（P2-2）', () => {
  it('saved 模板不以"已"开头，与 on/off 组合后读得通', () => {
    expect(t.wechat.saved.startsWith('已')).toBe(false);
    expect(t.wechat.saved).toContain('{state}');
    expect(t.wechat.saved.replace('{state}', t.wechat.on)).toBe('微信内置浏览器拦截：已开启 · 微信内无法打开');
    expect(t.wechat.saved.replace('{state}', t.wechat.off)).toBe('微信内置浏览器拦截：已关闭 · 微信内可访问');
  });
});
