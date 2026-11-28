'use client';

import { Info, Lightbulb, ShieldAlert, TriangleAlert } from 'lucide-react';

import { cn } from '@/lib/cn';
import type { Tone } from '@/lib/types';

/**
 * Callout（`callout` 块）。
 *
 * ★机构级 §15.2：新 tone 走**既有 tone 表扩展**，不新增组件。本轮新增两个：
 *
 * - `data`：数据口径说明（数据源、截止时间、延迟、口径）。用中性灰，因为它是
 *   背景信息而不是警告；用蓝色会与「说明」混淆。
 * - `risk`：缺数据/降级提示（`systemCallouts` 的 `missing*` / `overfit` 系列）。
 *   用 `--danger` 的弱底色，但不给红色图标——它是"这条结论的证据弱"，不是错误。
 *
 * **未知 tone 必须有默认样式**：后端 `CalloutTone` 现在是三个值的 `Literal`，但
 * 老报告（v1 之前的手写块）和未来新增的 tone 都可能落进来。所以两张表都做
 * `?? STYLES.info` 兜底 —— 这一条是硬约束（`callout-block` 用例守着），
 * 因为"未知 tone 渲染成没有底色也没有图标"会让整块内容看起来像坏掉了。
 */

interface ToneStyle {
  bar: string;
  bg: string;
  icon: React.ReactNode;
  label: string;
  text: string;
}

const STYLES: Record<string, ToneStyle> = {
  info: {
    bar: 'bg-[var(--info)]',
    bg: 'bg-[var(--info-weak)]',
    icon: <Info className="size-3.5" />,
    label: '说明',
    text: 'text-[var(--info)]',
  },
  warn: {
    bar: 'bg-[var(--warn)]',
    bg: 'bg-[var(--warn-weak)]',
    icon: <TriangleAlert className="size-3.5" />,
    label: '注意',
    text: 'text-[var(--warn)]',
  },
  insight: {
    bar: 'bg-[var(--accent)]',
    bg: 'bg-[var(--accent-weak)]',
    icon: <Lightbulb className="size-3.5" />,
    label: '洞察',
    text: 'text-[var(--accent)]',
  },
  // ★机构级新增：数据口径说明（背景信息，不是警告）。
  data: {
    bar: 'bg-[var(--border-strong)]',
    bg: 'bg-[var(--bg-surface-2)]',
    icon: <Info className="size-3.5" />,
    label: '口径',
    text: 'text-[var(--text-secondary)]',
  },
  // ★机构级新增：证据不足 / 降级提示。
  risk: {
    bar: 'bg-[var(--danger)]',
    bg: 'bg-[var(--danger-weak)]',
    icon: <ShieldAlert className="size-3.5" />,
    label: '证据不足',
    text: 'text-[var(--danger)]',
  },
};

/** 未知 tone 的统一兜底：`info` 的样式 + 原文案照常显示。 */
const FALLBACK = STYLES.info as ToneStyle;

export function calloutStyle(tone: string | null | undefined): ToneStyle {
  return STYLES[tone ?? ''] ?? FALLBACK;
}

export function CalloutCard({
  tone,
  title,
  text,
  renderText,
}: {
  tone: Tone | string;
  title: string;
  text: string;
  renderText?: (value: string) => React.ReactNode;
}) {
  const style = calloutStyle(tone);
  return (
    <aside
      data-callout-tone={tone}
      data-callout-fallback={STYLES[tone] ? undefined : 'true'}
      className={cn(
        'relative overflow-hidden rounded-[var(--radius-md)] border border-[var(--border-subtle)] pl-3 pr-3 py-2.5',
        style.bg,
      )}
    >
      <span aria-hidden="true" className={cn('absolute inset-y-0 left-0 w-[3px]', style.bar)} />
      <div className="flex items-start gap-2">
        <span className={cn('mt-[3px] shrink-0', style.text)} aria-hidden="true">
          {style.icon}
        </span>
        <div className="min-w-0">
          <p className={cn('text-[12.5px] font-semibold leading-snug', style.text)}>{title}</p>
          <p className="mt-0.5 text-[12.5px] leading-relaxed text-[var(--text-secondary)]">
            {renderText ? renderText(text) : text}
          </p>
        </div>
      </div>
    </aside>
  );
}
