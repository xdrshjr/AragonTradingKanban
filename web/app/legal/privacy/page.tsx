import type { Metadata } from 'next';
import Link from 'next/link';

import { SiteFooter } from '@/components/shell/SiteFooter';
import { SiteNav } from '@/components/shell/SiteNav';
import { BrandMark } from '@/components/ui/BrandMark';
import { copy } from '@/lib/copy';
import { copyLegal, type LegalDocument, type LegalSection } from '@/lib/copy.legal';

/**
 * `/legal/privacy` 隐私政策（RSC，静态公开页）。
 *
 * 与 `/legal/terms` 同构：内容全部来自 `copyLegal.privacy`，没有 fetch 与客户端状态，
 * 构建期静态产出；`metadata.title` 只写页面身份，品牌名由根布局 `title.template`
 * 唯一追加。章节的锚点、目录与 `aria-labelledby` 由同一份 `LegalSection[]` 生成。
 */
export const metadata: Metadata = {
  title: copyLegal.privacy.title,
  description: copyLegal.privacy.description,
};

const LINK_CLASS =
  'text-[var(--accent)] underline-offset-2 hover:underline';

/** 页头：品牌回首页 + 与全站同源的 `SiteNav`。 */
function LegalHeader() {
  return (
    <header className="flex min-w-0 flex-wrap items-center justify-between gap-3">
      <Link href="/" aria-label={copy.brandHome} className="flex min-w-0 items-center gap-2">
        <BrandMark size={24} />
        <span className="flex items-baseline gap-1.5">
          <span className="text-[13px] font-semibold tracking-tight text-[var(--text-primary)]">
            {copy.brand}
          </span>
          <span className="hidden text-[11px] text-[var(--text-tertiary)] sm:inline">
            {copy.brandSuffix}
          </span>
        </span>
      </Link>
      <SiteNav />
    </header>
  );
}

/** 单个章节块：标题锚点 + 段落 + 可选要点清单。 */
function DocumentSection({ section }: { section: LegalSection }) {
  const headingId = `${section.id}-heading`;
  return (
    <section id={section.id} aria-labelledby={headingId} className="mt-7 scroll-mt-6">
      <h2
        id={headingId}
        className="text-[15px] font-semibold tracking-tight text-[var(--text-primary)]"
      >
        {section.heading}
      </h2>
      {section.paragraphs.map((paragraph) => (
        <p
          key={paragraph}
          className="mt-2 text-[12.5px] leading-relaxed text-[var(--text-secondary)]"
        >
          {paragraph}
        </p>
      ))}
      {section.bullets ? (
        <ul className="mt-2 list-disc space-y-1 pl-5 text-[12.5px] leading-relaxed text-[var(--text-secondary)]">
          {section.bullets.map((item) => (
            <li key={item}>{item}</li>
          ))}
        </ul>
      ) : null}
    </section>
  );
}

/** 页内目录：锚点与章节 id 同源。 */
function DocumentToc({ doc }: { doc: LegalDocument }) {
  return (
    <nav
      aria-label={copyLegal.tocLabel.replace('{title}', doc.title)}
      className="mt-6 rounded-[var(--radius-md)] border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-3"
    >
      <ol className="grid gap-1 sm:grid-cols-2">
        {doc.sections.map((section) => (
          <li key={section.id}>
            <a
              href={`#${section.id}`}
              className="text-[11.5px] text-[var(--text-secondary)] underline-offset-2 hover:text-[var(--text-primary)] hover:underline"
            >
              {section.heading}
            </a>
          </li>
        ))}
      </ol>
    </nav>
  );
}

interface LegalArticleProps {
  doc: LegalDocument;
  /** 另一份法律文档的互链（条款 ↔ 隐私）。 */
  related: { href: string; label: string };
}

function LegalArticle({ doc, related }: LegalArticleProps) {
  return (
    <article className="mt-8">
      <h1 className="text-[22px] font-semibold tracking-tight text-[var(--text-primary)]">
        {doc.title}
      </h1>
      <p className="mt-1 text-[11px] text-[var(--text-tertiary)]">
        {copyLegal.updated.replace('{date}', doc.updatedAt)}
      </p>
      <p className="mt-4 text-[13px] leading-relaxed text-[var(--text-secondary)]">
        {doc.intro}
      </p>
      <p className="mt-2 text-[12px]">
        <Link href={related.href} className={LINK_CLASS}>
          {related.label}
        </Link>
      </p>
      <DocumentToc doc={doc} />
      {doc.sections.map((section) => (
        <DocumentSection key={section.id} section={section} />
      ))}
    </article>
  );
}

export default function PrivacyPage() {
  return (
    <main className="mx-auto flex min-h-dvh w-full max-w-[760px] flex-col px-5 py-8">
      <LegalHeader />
      <LegalArticle
        doc={copyLegal.privacy}
        related={{ href: '/legal/terms', label: copyLegal.related.terms }}
      />
      <SiteFooter className="mt-12" />
    </main>
  );
}
