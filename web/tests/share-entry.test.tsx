import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import { ShareButton } from '@/components/report/ShareButton';
import { copyShare } from '@/lib/copy.share';
import { libraryHref } from '@/lib/library';
import { SHARE_PARAMS, shareHref, shareTitle } from '@/lib/share';

/**
 * 缺陷 1：落地页承诺「刷新**与分享**都不变」，但报告页与报告库都没有分享入口
 * （spec §3.1 / AC-SH-1~8）。
 *
 * 这组用例守的是"看起来能用、其实会送错版本"的实现：
 *
 * 1. **链接必须钉住版本**（AC-SH-2）：读者正在看最新版时，URL 里没有 `report=`
 *    （`syncUrl` 会在等于默认时删掉它）。若分享直接复制 `location.href`，
 *    "今天分享、明天对方看到新版"——那句话就成了假的。这是本设计里最容易做错的一条。
 * 2. **只带白名单参数**（AC-SH-3）：`range` 是图表框选，不是报告身份；
 *    未知参数一律不回声（顺带避免把 `?token=` 带出去）。
 * 3. **两种剪贴板失败都要接住**（AC-SH-8）：`clipboard` 不存在（非安全上下文）
 *    与它存在但 `writeText` 抛错（权限拒绝）。只看前者的实现会让"点了没反应"上线。
 */

const SYMBOL = 'NVDA';
const REPORT_ID = '4ea1775b45dd437e819adb660d685e8f';

function stubClipboard(writeText: (value: string) => Promise<void> | undefined) {
  Object.defineProperty(navigator, 'clipboard', {
    configurable: true,
    value: { writeText },
  });
}

function dropClipboard() {
  Object.defineProperty(navigator, 'clipboard', { configurable: true, value: undefined });
}

beforeEach(() => {
  dropClipboard();
});

describe('shareHref · 链接必须可复现（AC-SH-1~4）', () => {
  it('★AC-SH-1：没有当前 query 时是 /{symbol}?report={id}', () => {
    expect(shareHref({ symbol: SYMBOL, reportId: REPORT_ID })).toBe(
      `/${SYMBOL}?report=${REPORT_ID}`,
    );
    // 与唯一实现逐字符相等（不在测试里重写一份模板）。
    expect(shareHref({ symbol: SYMBOL, reportId: REPORT_ID })).toBe(
      libraryHref(SYMBOL, REPORT_ID),
    );
  });

  it('★AC-SH-2：当前 URL 没有 report（在看最新版）时，输出**仍然**带 ?report=', () => {
    const href = shareHref({
      symbol: SYMBOL,
      reportId: REPORT_ID,
      location: { origin: 'https://aragontrading.online', search: '?section=thesis' },
    });
    expect(href).toContain(`report=${REPORT_ID}`);
    expect(href.startsWith('https://aragontrading.online/')).toBe(true);
  });

  it('★AC-SH-2b：location 里有别的 report id 时，当前展示的那一版胜出', () => {
    const href = shareHref({
      symbol: SYMBOL,
      reportId: REPORT_ID,
      location: { search: '?report=deadbeefdeadbeefdeadbeefdeadbeef' },
    });
    expect(href).toBe(`/${SYMBOL}?report=${REPORT_ID}`);
  });

  it('★AC-SH-3：白名单参数保留，range 与未知键丢弃', () => {
    const href = shareHref({
      symbol: SYMBOL,
      reportId: REPORT_ID,
      location: {
        search: `?${SHARE_PARAMS.map((key) => `${key}=v-${key}`).join('&')}&range=2026-01-01..2026-02-01&foo=bar&token=secret`,
      },
    });
    for (const key of SHARE_PARAMS) expect(href).toContain(`${key}=v-${key}`);
    expect(href).not.toContain('range=');
    expect(href).not.toContain('foo=');
    // 未知参数不回声 —— 这是"不把 token 带出去"的唯一保证。
    expect(href).not.toContain('token=');
  });

  it('★AC-SH-4：给 origin 是绝对链接，不给是相对链接', () => {
    expect(
      shareHref({ symbol: SYMBOL, reportId: REPORT_ID, location: { origin: 'https://x.test' } }),
    ).toBe(`https://x.test/${SYMBOL}?report=${REPORT_ID}`);
    expect(shareHref({ symbol: SYMBOL, reportId: REPORT_ID })).toMatch(/^\//);
  });

  it('可访问名里带标题与版本（读者要能分辨自己在分享哪一版）', () => {
    expect(shareTitle('英伟达 · 投研报告', 16)).toContain('英伟达 · 投研报告');
    expect(shareTitle('英伟达 · 投研报告', 16)).toContain('v16');
  });
});

describe('ShareButton · 交互（AC-SH-5~8）', () => {
  it('★AC-SH-6：可访问名含「分享」', () => {
    render(<ShareButton symbol={SYMBOL} reportId={REPORT_ID} title="报告" version={16} />);
    expect(screen.getByRole('button', { name: /分享/ })).toBeInTheDocument();
  });

  it('★AC-SH-5：点击成功 ⇒ 剪贴板收到 shareHref 的结果，且播报「已复制」', async () => {
    const writeText = vi.fn(async (_value: string) => {});
    stubClipboard(writeText);
    render(<ShareButton symbol={SYMBOL} reportId={REPORT_ID} title="报告" version={16} />);

    await userEvent.click(screen.getByRole('button', { name: /分享/ }));

    await waitFor(() => expect(writeText).toHaveBeenCalledTimes(1));
    const copied = writeText.mock.calls[0]?.[0] ?? '';
    expect(copied).toContain(`report=${REPORT_ID}`);
    expect(copied.startsWith(window.location.origin)).toBe(true);
    // `aria-live` 文本切换（不靠颜色传达"已复制"）。
    expect(screen.getByText(copyShare.copied)).toBeInTheDocument();
  });

  it('★AC-SH-8a：clipboard 不存在 ⇒ 调用 onManual(href)，不抛错也不静默', async () => {
    const onManual = vi.fn((_href: string) => undefined);
    render(
      <ShareButton
        symbol={SYMBOL}
        reportId={REPORT_ID}
        title="报告"
        version={16}
        onManual={onManual}
      />,
    );

    await userEvent.click(screen.getByRole('button', { name: /分享/ }));

    await waitFor(() => expect(onManual).toHaveBeenCalledTimes(1));
    const href = onManual.mock.calls[0]?.[0] ?? '';
    expect(href).toBe(
      shareHref({
        symbol: SYMBOL,
        reportId: REPORT_ID,
        location: { origin: window.location.origin, search: window.location.search },
      }),
    );
  });

  it('★AC-SH-8b：writeText 抛错（权限拒绝 / 文档未聚焦）同样走 onManual', async () => {
    stubClipboard(async () => {
      throw new Error('NotAllowedError');
    });
    const onManual = vi.fn((_href: string) => undefined);
    render(
      <ShareButton
        symbol={SYMBOL}
        reportId={REPORT_ID}
        title="报告"
        version={16}
        onManual={onManual}
      />,
    );

    await userEvent.click(screen.getByRole('button', { name: /分享/ }));

    await waitFor(() => expect(onManual).toHaveBeenCalledTimes(1));
    expect(onManual.mock.calls[0]?.[0] ?? '').toContain(`report=${REPORT_ID}`);
  });

  it('不传 onManual（报告库行）时，失败不会抛到调用栈外', async () => {
    stubClipboard(async () => {
      throw new Error('NotAllowedError');
    });
    render(<ShareButton symbol={SYMBOL} reportId={REPORT_ID} title="报告" version={16} compact />);

    await expect(
      userEvent.click(screen.getByRole('button', { name: /分享/ })),
    ).resolves.toBeUndefined();
  });
});
