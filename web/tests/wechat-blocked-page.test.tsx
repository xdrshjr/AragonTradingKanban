import { render, screen } from '@testing-library/react';
import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import WeChatBlockedPage from '@/app/blocked/wechat/page';
import { copyWechatGuard as t } from '@/lib/copy.wechatGuard';

/**
 * §27.3.4 拦截页（AC-WX-12 / AC-WX-14 / AC-WX-21）。
 *
 * 异步 RSC + `redirect()` 的写法照抄既有先例 `web/tests/admin-console.test.tsx:30-36,97,102`：
 * `vi.mock('next/navigation')` 把 `redirect` 换成 `throw new Error('REDIRECT:…')`，
 * 页面组件直接 `await` 调用，再用 `render(await Page(...))` 断言渲染结果。
 */

const guardState = vi.hoisted(() => ({
  value: { wechatBlockEnabled: true, ttlSec: 5, forcedAllow: false },
}));

vi.mock('@/lib/siteGuard', () => ({
  siteGuard: async () => guardState.value,
  resetSiteGuardCache: () => {},
}));

vi.mock('next/navigation', () => ({
  redirect: (to: string) => {
    throw new Error(`REDIRECT:${to}`);
  },
}));

function params(from?: string | string[]) {
  return { searchParams: Promise.resolve(from === undefined ? {} : { from }) };
}

beforeEach(() => {
  guardState.value = { wechatBlockEnabled: true, ttlSec: 5, forcedAllow: false };
});

afterEach(() => {
  vi.restoreAllMocks();
});

describe('AC-WX-12：开关开启 ⇒ 渲染指引页，且不含任何身份信息', () => {
  it('标题 / 说明 / 三个步骤 / 复制按钮 / 尾注都在', async () => {
    render(await WeChatBlockedPage(params('/600519.SH')));

    expect(screen.getByRole('heading', { name: t.title })).toBeInTheDocument();
    expect(screen.getByText(t.lead)).toBeInTheDocument();
    for (const step of t.steps) expect(screen.getByText(step)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: t.copy })).toBeInTheDocument();
    expect(screen.getByText(t.note)).toBeInTheDocument();
  });

  it('不渲染用户名 / 额度 / 退出登录这类身份元素（无 serverApi 调用）', async () => {
    const { container } = render(await WeChatBlockedPage(params('/600519.SH')));
    const text = container.textContent ?? '';
    for (const forbidden of ['额度', '退出登录', '账号', '管理员后台', '个人中心']) {
      expect(text).not.toContain(forbidden);
    }
    expect(container.querySelectorAll('a[href^="/admin"], a[href^="/account"]').length).toBe(0);
    // 模块层面就没有身份读取：只断言 import 语句（注释里解释"不调 serverApi"是正确写法）。
    const source = readFileSync(join(process.cwd(), 'app', 'blocked', 'wechat', 'page.tsx'), 'utf8');
    const imports = source.match(/^import[\s\S]*?from\s+'[^']+';$/gm) ?? [];
    expect(imports.length).toBeGreaterThan(0);
    for (const line of imports) {
      expect(line).not.toMatch(/serverApi|@\/lib\/auth'|useMe/);
    }
  });

  it('AC-WX-12（P2-3）：from 不作为可见文本渲染', async () => {
    const { container } = render(await WeChatBlockedPage(params('/600519.SH?token=SECRET')));
    expect(container.textContent).not.toContain('600519.SH');
    expect(container.textContent).not.toContain('SECRET');
  });

  it('AC-WX-7：query 一律不进页面（from 只保留 pathname 的语义由 safeNext 兜住）', async () => {
    const { container } = render(await WeChatBlockedPage(params('/a?token=SECRET')));
    expect(container.innerHTML).not.toContain('SECRET');
  });
});

describe('AC-WX-21：开关关闭 ⇒ 跳放行路由（不是直接跳回原路径）', () => {
  it('REDIRECT:/blocked/wechat/release?to=%2F600519.SH', async () => {
    guardState.value = { wechatBlockEnabled: false, ttlSec: 5, forcedAllow: false };
    await expect(WeChatBlockedPage(params('/600519.SH'))).rejects.toThrow(
      'REDIRECT:/blocked/wechat/release?to=%2F600519.SH',
    );
  });

  it('运维兜底（forcedAllow ⇒ 有效值 false）走同一条放行路径', async () => {
    guardState.value = { wechatBlockEnabled: false, ttlSec: 5, forcedAllow: true };
    await expect(WeChatBlockedPage(params('/reports'))).rejects.toThrow(
      'REDIRECT:/blocked/wechat/release?to=%2Freports',
    );
  });

  it('from 指向拦截页自己时收敛到 /（否则就是死循环的起点）', async () => {
    guardState.value = { wechatBlockEnabled: false, ttlSec: 5, forcedAllow: false };
    await expect(WeChatBlockedPage(params('/blocked/wechat'))).rejects.toThrow(
      'REDIRECT:/blocked/wechat/release?to=%2F',
    );
  });

  it('缺 from ⇒ 目标是首页', async () => {
    guardState.value = { wechatBlockEnabled: false, ttlSec: 5, forcedAllow: false };
    await expect(WeChatBlockedPage(params())).rejects.toThrow('REDIRECT:/blocked/wechat/release?to=%2F');
  });

  it('★RV-2：带查询串的拦截页 URL 也收敛到首页（否则就是永久重定向环）', async () => {
    guardState.value = { wechatBlockEnabled: false, ttlSec: 5, forcedAllow: false };
    await expect(WeChatBlockedPage(params('/blocked/wechat?from=/x'))).rejects.toThrow(
      'REDIRECT:/blocked/wechat/release?to=%2F',
    );
  });
});

describe('运行时不变量', () => {
  it('force-dynamic + revalidate=0：开关是运行时读的，这一页绝不能静态预渲染（R-9）', async () => {
    const mod = await import('@/app/blocked/wechat/page');
    expect(mod.dynamic).toBe('force-dynamic');
    expect(mod.revalidate).toBe(0);
  });

  it('metadata 标题取自文案模块（不重复写字面量）', async () => {
    const mod = await import('@/app/blocked/wechat/page');
    expect(mod.metadata.title).toBe(t.title);
  });
});
