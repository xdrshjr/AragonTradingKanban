'use client';

import { useState } from 'react';

type State = 'idle' | 'copied' | 'failed';

/**
 * 拦截页的"复制链接"小岛（spec §27.3.4b）。
 *
 * ★v2 修订（P2-3）：`path` 由服务端页面传入（`blockedReturnPath(from)` 的结果），
 * 不再从 `window.location.pathname` 取——用户直接打开 `/blocked/wechat` 时，
 * 那取到的是拦截页自己的 URL，粘贴到系统浏览器只会再看到一屏拦截页。
 *
 * 只复制 `origin + path`：`path` 里天然没有 query（D-7：`?token=` 不能跟着走）。
 * 低版本微信的 `navigator.clipboard` 不可用时不抛错，降级为"长按手动复制"的提示。
 */
export function CopyLinkButton(props: {
  path: string;
  label: string;
  copiedLabel: string;
  failedLabel: string;
}) {
  const [state, setState] = useState<State>('idle');

  const copy = async () => {
    const url = `${window.location.origin}${props.path}`;
    try {
      if (!navigator.clipboard) throw new Error('clipboard unavailable');
      await navigator.clipboard.writeText(url);
      setState('copied');
    } catch {
      setState('failed');
    }
  };

  const text = state === 'copied' ? props.copiedLabel : props.label;

  return (
    <div className="flex flex-col items-center gap-1.5">
      <button
        type="button"
        onClick={() => void copy()}
        className="inline-flex h-8 items-center rounded-[var(--radius-sm)] bg-[var(--accent)] px-3 text-[12.5px] font-medium text-[var(--accent-text)] transition-[filter] hover:brightness-110"
      >
        {text}
      </button>
      {state === 'failed' ? (
        <p role="status" className="text-[11px] leading-relaxed text-[var(--text-tertiary)]">
          {props.failedLabel}
        </p>
      ) : null}
    </div>
  );
}
