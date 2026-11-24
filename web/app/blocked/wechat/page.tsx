import type { Metadata } from 'next';
import { redirect } from 'next/navigation';

import { CopyLinkButton } from '@/components/site/CopyLinkButton';
import { copyWechatGuard as t } from '@/lib/copy.wechatGuard';
import { siteGuard } from '@/lib/siteGuard';
import { WECHAT_RELEASE_PATH, blockedReturnPath } from '@/lib/wechat';

/**
 * 微信内置浏览器拦截页（spec §27.3.4）。
 *
 * 由 `web/middleware.ts` **rewrite**（不是 307、不是 403）到这里：微信 webview 对 4xx/5xx
 * 常替换成自家的错误插页，用户就看不到"请改用浏览器"的指引了（D-2 / R-7）。
 *
 * 这一屏**无身份**：不调 `serverApi()`、不渲染用户名/额度，即使有人在微信里带着
 * `aragon_sid` 打开也不含任何可被肩窥或截图泄露的信息（AC-WX-12）。`from` 只用于算出
 * `target`，不作为可见文本渲染（D-7）。
 */

/** 开关是运行时读的：这一页**绝不能**被静态预渲染（否则构建期的值会被永久烧进产物，R-9）。 */
export const dynamic = 'force-dynamic';
export const revalidate = 0;

export const metadata: Metadata = { title: t.title };

export default async function WeChatBlockedPage({
  searchParams,
}: {
  searchParams: Promise<{ from?: string | string[] }>;
}) {
  const { from } = await searchParams;
  const target = blockedReturnPath(from);

  // 每次进入都读（有 5 秒缓存）：管理员关掉开关后，微信里最多再被拦 5 秒（D-5）。
  const guard = await siteGuard();
  // ★v2 修订（P0-1）：**不能**直接 redirect(target)。中间件看不见开关，会把这次新请求
  // 再 rewrite 回本页 ⇒ 无限重定向（ERR_TOO_MANY_REDIRECTS）。必须先经放行路由
  // （它复核开关并签发 60 秒通行 Cookie），见 §27.3.4b 与 D-11。
  if (!guard.wechatBlockEnabled) {
    redirect(`${WECHAT_RELEASE_PATH}?to=${encodeURIComponent(target)}`);
  }

  return (
    <main className="flex min-h-dvh items-center justify-center p-6">
      <div className="max-w-[520px] text-center">
        <p className="text-[12px] tracking-[0.14em] text-[var(--text-tertiary)]">ARAGON</p>
        <h1 className="mt-2 text-[18px] font-semibold tracking-tight text-[var(--text-primary)]">{t.title}</h1>
        <p className="mt-2 text-[12.5px] leading-relaxed text-[var(--text-secondary)]">{t.lead}</p>
        <ol className="mt-4 space-y-1.5 text-left text-[12.5px] leading-relaxed text-[var(--text-secondary)]">
          {t.steps.map((step, index) => (
            <li key={step} className="flex gap-2">
              <span className="mono shrink-0 text-[var(--text-tertiary)]">{index + 1}.</span>
              <span>{step}</span>
            </li>
          ))}
        </ol>
        <div className="mt-5 flex items-center justify-center gap-2">
          {/* ★v2 修订（P2-3）：把落点作为 path 传进去，不再依赖 window.location.pathname。 */}
          <CopyLinkButton path={target} label={t.copy} copiedLabel={t.copied} failedLabel={t.failed} />
        </div>
        <p className="mt-5 text-[11.5px] leading-relaxed text-[var(--text-tertiary)]">{t.note}</p>
      </div>
    </main>
  );
}
