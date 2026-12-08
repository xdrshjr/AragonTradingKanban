'use client';

/**
 * 「分享（复制链接）」按钮（缺陷 1 / spec §3.1.3 / AC-SH-5~8）。
 *
 * 落地页第三张卖点卡承诺「刷新**与分享**都不变」。前半句是真的（`?report=` 就是版本指针），
 * 后半句在技术上也已经是真的（同一个 URL 换个人打开就是同一版）——**缺的只是把这条
 * URL 交给用户的那只手**。这个按钮就是那只手。
 *
 * 三条实现纪律：
 *
 * 1. **`window` 只在 `onClick` 里读**。渲染期一个字节都不碰，所以报告头被 SSR 时
 *    不会产生水合不一致（它是 client component，但确实是 SSR 出来的）。
 * 2. **两种失败都要接住**（评审 R-09）：`navigator.clipboard` **不存在**
 *    （非安全上下文 `http://<ip>`）**与**它存在但 `writeText` **抛错**
 *    （权限拒绝 / 文档未聚焦）。只看 `undefined` 会让生产上点分享**静默无反应**——
 *    那比没有按钮更糟。
 * 3. **自身无状态浮层**（评审 R-10）：失败时只通过 `onManual(href)` 上报，
 *    由调用方渲染那份按需加载的 `ShareFromUrlDialog`。报告库里**每一行**都可能有一个
 *    这样的按钮，让它各自背一个浮层框架会吃掉首屏只剩的几 kB（R-1）。
 */

import { Check, Share2 } from 'lucide-react';
import { useCallback, useEffect, useRef, useState } from 'react';

import { copyShare } from '@/lib/copy.share';
import { shareHref, shareTitle } from '@/lib/share';

import { IconButton } from '../ui/Button';
import { notify } from '../ui/Toast';

type State = 'idle' | 'copied';

export interface ShareButtonProps {
  symbol: string;
  /** 当前展示的那一版 id。 */
  reportId: string;
  /** 只用于可访问名：`'<标题> v<版本>'`。 */
  title: string;
  version: number;
  /** 报告库行用它压小一号（与星标按钮同尺寸）。 */
  compact?: boolean;
  /**
   * 复制失败时的退路。**不传** ⇒ 退路是 `notify.error`（报告库行没有浮层容器）。
   * 传了 ⇒ 调用方渲染只读输入框（报告头）。
   */
  onManual?: (href: string) => void;
  testId?: string;
}

export function ShareButton({
  symbol, reportId, title, version, compact = false, onManual, testId,
}: ShareButtonProps) {
  const [state, setState] = useState<State>('idle');
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);

  useEffect(() => () => {
    if (timer.current) clearTimeout(timer.current);
  }, []);

  const label = shareTitle(title, version);

  const handleClick = useCallback(async () => {
    // ① 同步算链接（纯函数；`window` 只在这一刻被读）。
    const href = shareHref({
      symbol,
      reportId,
      location: { origin: window.location.origin, search: window.location.search },
    });

    // ② 先判可用：非安全上下文下 `clipboard` 整个不存在。
    if (!navigator.clipboard?.writeText) {
      if (onManual) onManual(href);
      else notify.error(copyShare.failed);
      return;
    }

    // ③ 再兜住"存在但抛错"（权限拒绝 / 文档未聚焦）。
    try {
      await navigator.clipboard.writeText(href);
      setState('copied');
      notify.success(copyShare.copied);
      if (timer.current) clearTimeout(timer.current);
      timer.current = setTimeout(() => setState('idle'), 1600);
    } catch {
      if (onManual) onManual(href);
      else notify.error(copyShare.failed);
    }
  }, [onManual, reportId, symbol]);

  const copied = state === 'copied';
  return (
    <>
      <IconButton
        label={label}
        className={compact ? '!size-6' : undefined}
        data-testid={testId}
        onClick={() => void handleClick()}
      >
        {copied
          ? <Check className="size-3.5" aria-hidden="true" />
          : <Share2 className="size-3.5" aria-hidden="true" />}
      </IconButton>
      {/* 反馈不靠颜色：图标 + `aria-live` 文本各变一次（与 `CopyButton` 同规格）。 */}
      <span aria-live="polite" className="sr-only">
        {copied ? copyShare.copied : ''}
      </span>
    </>
  );
}
