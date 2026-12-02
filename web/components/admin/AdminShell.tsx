'use client';

import { useQuery } from '@tanstack/react-query';
import { ArrowLeft, CreditCard, Gauge, History, KeyRound, Settings2, Ticket, Trophy, Users, Workflow } from 'lucide-react';
import Link from 'next/link';
import { usePathname } from 'next/navigation';

import { adminApi } from '@/lib/api.admin';
import { useCan } from '@/lib/auth';
import { cn } from '@/lib/cn';
import { copy, fill } from '@/lib/copy';
import { copyAdmin } from '@/lib/copy.admin';

import { UserMenu } from '../auth/UserMenu';
import { BrandMark } from '../ui/BrandMark';
import { ThemeSelect } from '../ui/ThemeSelect';
import { notify } from '../ui/Toast';
import { adminKeys } from './keys';

interface NavItem {
  href: string;
  label: string;
  icon: React.ReactNode;
  /** `/admin` 只在精确匹配时高亮，其它按前缀。 */
  exact?: boolean;
  /** 需要的权限；缺省不额外要求（进入后台本身已要求 `admin.overview.read`）。 */
  permission?: string;
  badge?: number;
}

const ICON = 'size-3.5 shrink-0';

/** 研究流程入口要的权限（§11.3.4）：导航项与页面守卫共用同一个键字面量。 */
const WORKFLOW_PERMISSION = 'admin.workflow.manage';

/** 竞技台后台要求 `arena.manage`（admin/root 持有，user 无）。 */
const ARENA_PERMISSION = 'arena.manage';

/** 无权限项的说明文案：一个真源，组件里不内联中文。 */
function deniedHint(permission: string): string {
  return fill(copyAdmin.nav.needsPermission, { permission });
}

function isActive(pathname: string | null, item: NavItem): boolean {
  if (!pathname) return false;
  return item.exact ? pathname === item.href : pathname === item.href || pathname.startsWith(`${item.href}/`);
}

function currentLabel(pathname: string | null, items: NavItem[]): string {
  return items.find((item) => isActive(pathname, item))?.label ?? copyAdmin.nav.overview;
}

/**
 * 后台外壳（§24.3.15d）：顶部 52px 头（品牌 + 面包屑 + `UserMenu`）、左 200px 导航、右侧内容区 `max-w-[1120px]`。
 *
 * 窄屏（< 900px）导航收成顶部横向 Tabs 的外观——但它们是**真链接**（路由切换），所以用
 * `<nav>` + `aria-current="page"`，而不是 Radix `Tabs`（`role=tab` 不能承载路由跳转）。
 * 整个外壳只在 `/admin/**` 路由使用，不进工作台首屏包。
 *
 * 页面自己滚动：`body { overflow: hidden }` 是工作台的设定，这里让内容区成为唯一的滚动容器。
 */
/** 编辑器页（`/admin/workflows/<id>`）是全出血的 70/30 工作台：去掉 `max-w` 容器，占满视口高度。 */
function isFullBleedPath(pathname: string | null): boolean {
  return pathname !== null && /^\/admin\/workflows\/[^/]+\/?$/.test(pathname);
}

export function AdminShell({ children, fullBleed }: { children: React.ReactNode; fullBleed?: boolean }) {
  const pathname = usePathname();
  const canRead = useCan('admin.quota.manage');
  const canWorkflow = useCan(WORKFLOW_PERMISSION);
  const canArena = useCan(ARENA_PERMISSION);
  // 导航项的权限名 → 是否授予（§11.3.4：无权限的项仍然列出，只是降级为“说明”）。
  const granted: Record<string, boolean> = {
    [WORKFLOW_PERMISSION]: canWorkflow,
    [ARENA_PERMISSION]: canArena,
  };
  const bleed = fullBleed ?? isFullBleedPath(pathname);

  // 待处理额度申请的红点数字：失败就安静（它只是个提示，不该让整个外壳报错）。
  const pending = useQuery({
    queryKey: adminKeys.quotaRequests('pending'),
    queryFn: () => adminApi.adminQuotaRequests('pending'),
    enabled: canRead,
    refetchInterval: 60_000,
    retry: false,
  });
  const pendingCount = pending.data?.total ?? 0;

  const items: NavItem[] = [
    { href: '/admin', label: copyAdmin.nav.overview, icon: <Gauge className={ICON} aria-hidden="true" />, exact: true },
    { href: '/admin/users', label: copyAdmin.nav.users, icon: <Users className={ICON} aria-hidden="true" /> },
    { href: '/admin/invites', label: copyAdmin.nav.invites, icon: <Ticket className={ICON} aria-hidden="true" /> },
    {
      href: '/admin/quota',
      label: copyAdmin.nav.quota,
      icon: <KeyRound className={ICON} aria-hidden="true" />,
      badge: pendingCount,
    },
    // ★§11.3.4「入口分级而非消失」：研究流程入口**永远列出**。没有权限时仍是同一个
    // <Link>（键盘可达、可聚焦），但 aria-disabled + data-denied，点击只解释缺哪个权限。
    {
      href: '/admin/workflows',
      label: copyAdmin.nav.workflows,
      icon: <Workflow className={ICON} aria-hidden="true" />,
      permission: WORKFLOW_PERMISSION,
    },
    // 竞技台与「研究流程」同属功能页签簇（审计/计费/设置属于系统簇），插在两者之间。
    {
      href: '/admin/arena',
      label: copyAdmin.nav.arena,
      icon: <Trophy className={ICON} aria-hidden="true" />,
      permission: ARENA_PERMISSION,
    },
    { href: '/admin/audit', label: copyAdmin.nav.audit, icon: <History className={ICON} aria-hidden="true" /> },
    // ★§28（user-subscription-payment）：计费管理入口。`admin` 与 `root` 都进得来
    // （`admin.billing.manage`），但页签里的「网关设置」只对 root 显示 ——
    // 真正的控制点是服务端策略表里那两条 `billing.gateway.manage`。
    {
      href: '/admin/billing',
      label: copyAdmin.nav.billing,
      icon: <CreditCard className={ICON} aria-hidden="true" />,
    },
    { href: '/admin/settings', label: copyAdmin.nav.settings, icon: <Settings2 className={ICON} aria-hidden="true" /> },
  ];

  return (
    <div className="flex h-dvh flex-col bg-[var(--bg-canvas)] text-[var(--text-primary)]">
      <a
        href="#admin-main"
        className="sr-only focus:not-sr-only focus:absolute focus:left-3 focus:top-2 focus:z-50 focus:rounded focus:bg-[var(--bg-surface-3)] focus:px-3 focus:py-1.5 focus:text-[12px]"
      >
        {copyAdmin.nav.skip}
      </a>

      <header className="flex min-h-[var(--header-h)] flex-wrap shrink-0 items-center justify-between gap-3 border-b border-[var(--border-subtle)] bg-[var(--bg-surface-1)] px-4">
        <div className="flex min-w-0 items-center gap-3">
          <Link href="/" className="flex items-center gap-2" aria-label={copy.brandHome}>
            <BrandMark />
            <span className="hidden text-[13px] font-semibold tracking-tight sm:inline">{copy.brand}</span>
          </Link>
          <span aria-hidden="true" className="text-[var(--text-tertiary)]">
            /
          </span>
          <nav aria-label={copyAdmin.nav.breadcrumb} className="flex min-w-0 items-center gap-1.5 text-[12.5px]">
            <Link
              href="/admin"
              className="text-[var(--text-tertiary)] transition-colors hover:text-[var(--text-primary)]"
            >
              {copyAdmin.title}
            </Link>
            {pathname !== '/admin' ? (
              <>
                <span aria-hidden="true" className="text-[var(--text-tertiary)]">
                  /
                </span>
                <span aria-current="page" className="truncate font-medium text-[var(--text-primary)]">
                  {currentLabel(pathname, items)}
                </span>
              </>
            ) : null}
          </nav>
        </div>
        <div className="flex items-center gap-2">
          <Link
            href="/"
            className="hidden items-center gap-1.5 rounded-[var(--radius-sm)] px-2 py-1 text-[12px] text-[var(--text-secondary)] transition-colors hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)] sm:flex"
          >
            <ArrowLeft className="size-3.5" aria-hidden="true" />
            {copyAdmin.backHome}
          </Link>
          <ThemeSelect />
          <UserMenu />
        </div>
      </header>

      <div className="flex min-h-0 flex-1 flex-col min-[900px]:flex-row">
        <nav
          aria-label={copyAdmin.nav.label}
          className={cn(
            'shrink-0 border-b border-[var(--border-subtle)] bg-[var(--bg-surface-1)] min-[900px]:w-[200px] min-[900px]:border-b-0 min-[900px]:border-r',
            // 全出血的编辑器自带返回入口：收起 200px 导航，让 70/30 工作台占满视口宽度（AC-W26）。
            bleed && 'hidden',
          )}
        >
          <ul className="flex gap-0.5 overflow-x-auto px-2 min-[900px]:flex-col min-[900px]:overflow-visible min-[900px]:p-3">
            {items.map((item) => {
              const active = isActive(pathname, item);
              // 权限是否授予在渲染前一次性读出（hook 不能进 map）。
              const denied = item.permission !== undefined && granted[item.permission] !== true;
              const hint = denied && item.permission ? deniedHint(item.permission) : null;
              return (
                <li key={item.href} className="shrink-0">
                  <Link
                    href={item.href}
                    data-admin-nav="true"
                    data-denied={hint ? 'true' : undefined}
                    aria-disabled={hint ? 'true' : undefined}
                    // 带权限的入口固定 tabIndex=0：无权限时仍在 Tab 顺序里，键盘用户也能听到原因（不用 <span>）。
                    tabIndex={item.permission ? 0 : undefined}
                    title={hint ?? undefined}
                    onClick={
                      hint
                        ? (event) => {
                            // 不导航：入口留在原位，只解释缺哪个权限——这就是“分级而非消失”。
                            event.preventDefault();
                            notify.info(hint);
                          }
                        : undefined
                    }
                    aria-current={active ? 'page' : undefined}
                    className={cn(
                      'relative flex items-center gap-2 whitespace-nowrap border-b-2 border-transparent px-3 py-2.5 text-[12.5px] font-medium',
                      'text-[var(--text-tertiary)] transition-colors duration-[var(--dur-fast)]',
                      'hover:text-[var(--text-secondary)]',
                      'min-[900px]:rounded-[var(--radius-sm)] min-[900px]:border-b-0 min-[900px]:py-1.5 min-[900px]:hover:bg-[var(--bg-hover)]',
                      hint && 'cursor-not-allowed opacity-60 hover:bg-transparent hover:text-[var(--text-tertiary)]',
                    )}
                  >
                    {item.icon}
                    <span>{item.label}</span>
                    {item.badge ? (
                      <span
                        title={fill(copyAdmin.nav.pendingBadge, { n: item.badge })}
                        className="num ml-auto inline-flex min-w-[18px] items-center justify-center rounded-full bg-[var(--danger)] px-1.5 text-[10.5px] font-semibold leading-[18px] text-[var(--danger-text)]"
                      >
                        <span aria-hidden="true">{item.badge > 99 ? '99+' : item.badge}</span>
                        <span className="sr-only">{fill(copyAdmin.nav.pendingBadge, { n: item.badge })}</span>
                      </span>
                    ) : null}
                  </Link>
                </li>
              );
            })}
          </ul>
        </nav>

        <main
          id="admin-main"
          tabIndex={-1}
          data-full-bleed={bleed || undefined}
          className={cn('min-h-0 flex-1 outline-none', bleed ? 'overflow-hidden' : 'overflow-y-auto')}
        >
          {bleed ? (
            children
          ) : (
            <div className="mx-auto w-full max-w-[1120px] px-4 py-6 min-[900px]:px-6">{children}</div>
          )}
        </main>
      </div>
    </div>
  );
}
