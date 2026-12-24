import type { Metadata, Viewport } from 'next';

import { Providers } from '@/components/shell/Providers';
import { copy } from '@/lib/copy';
import { serverApi } from '@/lib/serverApi';
import { layoutBootstrapScript, themeBootstrapScript } from '@/lib/theme';
import type { Me } from '@/lib/types';

import './globals.css';

/**
 * 品牌名在 metadata 层的唯一真源（docs/diagnoses/ssr-title-brand-duplication/analysis.md §9.5）。
 *
 * 此前本文件把这个字面量硬编码了两遍、`copy.ts` 又存了一份，构成品牌名的第三个真源；而各
 * 子页面也在自己的 `metadata.title` 里拼了一份，那才是首屏标题重复的根因。现在分工是：
 * `copy.ts` 定义品牌，根模板只负责**追加**，子页面只提供页面身份。
 */
const brandName = `${copy.brand} ${copy.brandSuffix}`;

/**
 * 站点级元数据（`metadataBase` / OpenGraph / Twitter）的常量真源。
 *
 * 放在导出的 metadata 对象之外是被守卫逼出来的，也是对的：`web/tests/metadata-title-template.test.ts`
 * 静态扫描「导出的 metadata 对象字面量」与 `generateMetadata` 函数体，禁止其中出现品牌字面量
 * 与 `copy.brand*` 引用——品牌名只能经由 `brandName` 变量进入 metadata。这些常量只被
 * metadata 引用，同样不得写死品牌名（否则就是绕过守卫造出第二处真源）。
 *
 * 为什么必须有 `metadataBase`：生产域名为 https://aragontrading.online/。Next 用它把
 * 相对 URL（图标、og:image）解析成绝对地址；缺省时会落到 localhost:3000，社交平台
 * 抓不到图，分享卡片退化成一行纯文本。
 */
const SITE_URL = 'https://aragontrading.online';
const SITE_TITLE = `${brandName} · 投研报告工作台`;
const SITE_DESCRIPTION =
  '一次生成、反复查看的投研报告工作台：结构化文档、K 线联动、版本化管理，AI 只在生成时消耗一次成本。';

/**
 * 分享卡片图：复用站内既有的 192×192 品牌图标（约 23 KB）。
 *
 * 不新增二进制资产、不引入新依赖。选它而不是 1254×1254 的主标（748 KB）：后者超过
 * 部分抓取器的图片体积上限，抓不到图就等于没有卡片；192 方图配 `summary` 卡片稳定可用。
 * `type` 与文件真实编码一致（PNG），尺寸由 `web/tests/share-metadata.test.ts` 对照
 * PNG 头部实读校验，防止哪天换了图却忘了改声明。
 */
const SHARE_IMAGE = {
  url: '/brand/aragon-icon-192.png',
  width: 192,
  height: 192,
  type: 'image/png',
  alt: SITE_TITLE,
};

export const metadata: Metadata = {
  metadataBase: new URL(SITE_URL),
  title: {
    default: SITE_TITLE,
    template: `%s · ${brandName}`,
  },
  description: SITE_DESCRIPTION,
  applicationName: brandName,
  icons: {
    icon: [
      { url: '/brand/aragon-icon-32.png', sizes: '32x32' },
      { url: '/brand/aragon-icon-192.png', sizes: '192x192' },
    ],
    apple: [{ url: '/brand/aragon-apple-180.png', sizes: '180x180' }],
  },
  robots: { index: false, follow: false },
  openGraph: {
    type: 'website',
    siteName: brandName,
    locale: 'zh_CN',
    title: SITE_TITLE,
    description: SITE_DESCRIPTION,
    images: [SHARE_IMAGE],
  },
  twitter: {
    card: 'summary',
    title: SITE_TITLE,
    description: SITE_DESCRIPTION,
    images: [SHARE_IMAGE],
  },
};

export const viewport: Viewport = {
  width: 'device-width',
  initialScale: 1,
};

/**
 * ★X6（spec §24.3.15a / R-A2）：服务端取一次 `Me`（转发 `aragon_sid`），作为 `['me']` 的 `initialData`。
 *
 * 为什么在布局里取：首屏 HTML 就带着正确的身份（用户名、额度芯片），不会"先游客后用户"地闪一下，
 * 也不会出现 SSR 与 hydrate 后数据不一致。**失败即降级**——API 冷启动、超时、5xx 一律当作"取不到"，
 * 传 `null`，站点按游客渲染并由客户端随后重试；认证接口的一次失败绝不能让整站白屏。
 * 超时刻意比通用的 8 s 短：这是每个页面渲染都要等的那一次请求。
 */
async function loadInitialMe(): Promise<Me | null> {
  try {
    const api = await serverApi();
    return await api.me(2500);
  } catch {
    return null;
  }
}

export default async function RootLayout({ children }: { children: React.ReactNode }) {
  const initialMe = await loadInitialMe();
  return (
    <html lang="zh-CN" data-theme="dark" suppressHydrationWarning>
      <head>
        {/* Both scripts run before paint: no theme flash, no grid jump (§6.3). */}
        <script dangerouslySetInnerHTML={{ __html: themeBootstrapScript }} />
        <script dangerouslySetInnerHTML={{ __html: layoutBootstrapScript }} />
      </head>
      <body>
        <Providers initialMe={initialMe}>{children}</Providers>
      </body>
    </html>
  );
}
