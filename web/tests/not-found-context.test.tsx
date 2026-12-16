import { render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

/**
 * 404 文案按路由语境区分的回归护栏。
 *
 * 缺陷形状：全站 404 只有一套「找不到这个标的」文案，根级 `app/not-found.tsx` 与收银台
 * `notFound()` 都借用了它，于是 `/nonexistent-path-xyz` 与 `/billing/checkout/abc123`
 * 都在说「标的尚未解析」——与当前路由语境完全无关。
 *
 * 这里钉住三件事：
 * 1. 收银台 404 说的是订单，且绝不出现「标的」；
 * 2. 标的 404（`app/[symbol]/not-found.tsx`）保留原有的标的文案；
 * 3. 根级通用 404 不再复用标的文案。
 */

vi.mock('next/link', () => ({
  __esModule: true,
  default: ({ href, children }: { href: string; children?: React.ReactNode }) => (
    <a href={href}>{children}</a>
  ),
}));

const { copy } = await import('@/lib/copy');
const { copyNotFound } = await import('@/lib/copy.notFound');
const { copyBilling } = await import('@/lib/copy.billing');
const RootNotFoundModule = await import('@/app/not-found');
const WorkspaceNotFoundModule = await import('@/app/[symbol]/not-found');
const CheckoutNotFoundModule = await import('@/app/billing/checkout/[outTradeNo]/not-found');

describe('404 文案按路由语境区分', () => {
  it('收银台 404：文案与订单相关，绝不说「标的」', () => {
    render(<CheckoutNotFoundModule.default />);
    expect(
      screen.getByRole('heading', { name: copyBilling.checkout.notFoundTitle }),
    ).toBeInTheDocument();
    expect(screen.queryByText(/标的/)).not.toBeInTheDocument();
    expect(
      screen.getByRole('link', { name: copyBilling.checkout.goToBilling }),
    ).toHaveAttribute('href', '/billing');
    expect(CheckoutNotFoundModule.metadata.title).toBe(copyBilling.checkout.notFoundTitle);
  });

  it('标的 404：保留标的文案与「返回搜索」', () => {
    render(<WorkspaceNotFoundModule.default />);
    expect(
      screen.getByRole('heading', { name: copy.errors.notFoundTitle }),
    ).toBeInTheDocument();
    expect(screen.getByText(copy.errors.notFoundBody)).toBeInTheDocument();
    expect(
      screen.getByRole('link', { name: copy.errors.backToSearch }),
    ).toHaveAttribute('href', '/');
  });

  it('通用 404：使用页面级文案，不再说「找不到这个标的」', () => {
    render(<RootNotFoundModule.default />);
    expect(
      screen.getByRole('heading', { name: copyNotFound.page.title }),
    ).toBeInTheDocument();
    expect(screen.queryByText(/标的/)).not.toBeInTheDocument();
    expect(
      screen.getByRole('link', { name: copyNotFound.page.home }),
    ).toHaveAttribute('href', '/');
    expect(RootNotFoundModule.metadata.title).toBe(copyNotFound.page.title);
  });
});
