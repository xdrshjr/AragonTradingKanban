import { screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { AdminShell } from '@/components/admin/AdminShell';
import { WorkflowPermissionGate } from '@/components/admin/WorkflowGuard';
import { notify } from '@/components/ui/Toast';
import { adminApi } from '@/lib/api.admin';
import { fill } from '@/lib/copy';
import { copyAdmin } from '@/lib/copy.admin';
import { permissionsForRole } from '@/lib/permissions';
import type { Me } from '@/lib/types';

import { renderWithMe, resetAuthUi, userMe } from './authHarness';

/**
 * §11.3.4「入口分级而非消失」。
 *
 * 没有 `admin.workflow.manage` 的人看到的导航**项数不变**：研究流程仍在原位，
 * 只是降级为「说明」——`aria-disabled`、`tabIndex=0`（键盘可达）、点击弹提示，
 * 绝不换成 `<span>`，也绝不让页面白屏或 `redirect()`。
 */

const nav = vi.hoisted(() => ({ pathname: '/admin' }));
vi.mock('next/navigation', () => ({
  usePathname: () => nav.pathname,
  useRouter: () => ({ refresh() {}, push() {}, replace() {} }),
}));

// 提示走 sonner，jsdom 里没有 Toaster：只断言 `notify.info` 被调用与文案。
vi.mock('@/components/ui/Toast', () => ({
  notify: { info: vi.fn(), success: vi.fn(), error: vi.fn(), warn: vi.fn(), copied: vi.fn() },
  ToastProvider: () => null,
}));

/** `service` 角色：继承 admin 但词表里减去了 `admin.workflow.manage`。 */
function serviceMe(): Me {
  return { ...userMe('admin'), permissions: [...permissionsForRole('service')] };
}

const HINT = fill(copyAdmin.nav.needsPermission, { permission: 'admin.workflow.manage' });

function renderShell(me: Me) {
  return renderWithMe(
    <AdminShell>
      <p>x</p>
    </AdminShell>,
    { me },
  );
}

function navLinks(container: HTMLElement): Element[] {
  return [...container.querySelectorAll('[data-admin-nav]')];
}

beforeEach(() => {
  resetAuthUi();
  nav.pathname = '/admin';
  vi.spyOn(adminApi, 'adminQuotaRequests').mockResolvedValue({ items: [], total: 0 });
  vi.mocked(notify.info).mockClear();
});

afterEach(() => vi.restoreAllMocks());

describe('AdminShell：研究流程入口分级', () => {
  it('导航项数量与角色无关（admin 与 service 数量相等，研究流程都在）', () => {
    const admin = renderShell(userMe('admin'));
    const adminHrefs = navLinks(admin.container).map((a) => a.getAttribute('href'));
    admin.unmount();

    const service = renderShell(serviceMe());
    const serviceHrefs = navLinks(service.container).map((a) => a.getAttribute('href'));

    expect(serviceHrefs).toHaveLength(adminHrefs.length);
    expect(adminHrefs).toContain('/admin/workflows');
    expect(serviceHrefs).toContain('/admin/workflows');
  });

  it('无权限：仍是 <Link>（不是 span），aria-disabled、tabIndex=0、data-denied、title 写明权限键', () => {
    const { container } = renderShell(serviceMe());
    const navEl = within(screen.getByRole('navigation', { name: copyAdmin.nav.label }));
    const link = navEl.getByRole('link', { name: new RegExp(copyAdmin.nav.workflows) });

    expect(link.tagName).toBe('A');
    expect(link).toHaveAttribute('href', '/admin/workflows');
    expect(link).toHaveAttribute('aria-disabled', 'true');
    expect(link).toHaveAttribute('tabindex', '0');
    expect(link).toHaveAttribute('data-denied', 'true');
    expect(link).toHaveAttribute('title', HINT);
    expect(link).toHaveTextContent(copyAdmin.nav.workflows);

    // 其余入口不受影响，也没有被误标成拒绝态。
    // ★v2（V-05）：`service.minus` 里同时有 `admin.workflow.manage` 与 `arena.manage`，
    // 所以 `service` 角色下的被拒项恰好是这两项（不是一项）。
    const deniedHrefs = navLinks(container)
      .filter((el) => el.getAttribute('data-denied') === 'true')
      .map((el) => el.getAttribute('href'));
    expect(deniedHrefs).toEqual(['/admin/workflows', '/admin/arena']);
  });

  it('无权限：点击后 notify.info 说明缺哪个权限（文案含 admin.workflow.manage）', async () => {
    renderShell(serviceMe());
    const link = within(screen.getByRole('navigation', { name: copyAdmin.nav.label })).getByRole('link', {
      name: new RegExp(copyAdmin.nav.workflows),
    });

    await userEvent.click(link);

    expect(notify.info).toHaveBeenCalledTimes(1);
    const [message] = vi.mocked(notify.info).mock.calls[0] ?? [];
    expect(message).toContain('admin.workflow.manage');
  });

  it('有权限：与今天完全一致——可点、无降级属性、点击不弹提示', async () => {
    const { container } = renderShell(userMe('admin'));
    const link = within(screen.getByRole('navigation', { name: copyAdmin.nav.label })).getByRole('link', {
      name: new RegExp(copyAdmin.nav.workflows),
    });

    expect(link).not.toHaveAttribute('aria-disabled');
    expect(link).not.toHaveAttribute('data-denied');
    expect(link).toHaveAttribute('href', '/admin/workflows');

    // 链接本身照常导航：这里在容器层取消默认行为，只为不让 jsdom 真的去跳转。
    container.addEventListener('click', (event) => event.preventDefault());
    await userEvent.click(link);
    expect(notify.info).not.toHaveBeenCalled();
  });
});

describe('WorkflowPermissionGate：页面级拒绝态', () => {
  it('无权限：渲染拒绝态（说明权限键 + 回 /admin 的链接），不白屏、不重定向', () => {
    renderWithMe(
      <WorkflowPermissionGate>
        <p>流程列表</p>
      </WorkflowPermissionGate>,
      { me: serviceMe() },
    );

    expect(screen.getByTestId('admin-workflows-denied')).toBeInTheDocument();
    expect(screen.getByRole('alert')).toHaveTextContent(HINT);
    expect(screen.getByRole('link', { name: copyAdmin.nav.backToAdmin })).toHaveAttribute('href', '/admin');
    expect(screen.queryByText('流程列表')).not.toBeInTheDocument();
  });

  it('有权限：照常渲染子内容', () => {
    renderWithMe(
      <WorkflowPermissionGate>
        <p>流程列表</p>
      </WorkflowPermissionGate>,
      { me: userMe('admin') },
    );

    expect(screen.getByText('流程列表')).toBeInTheDocument();
    expect(screen.queryByTestId('admin-workflows-denied')).not.toBeInTheDocument();
  });
});
