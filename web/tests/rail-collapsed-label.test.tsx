import { render } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

import { SymbolRail, type RailItem } from '@/components/shell/SymbolRail';
import type { Instrument } from '@/lib/types';

/**
 * 回归测试：窄屏折叠态的标的栏把代码截成 5 位残码。
 *
 * 现象（390x844 视口）：折叠栏里每个 32x32 按钮的可见文本是 `shortSymbol(...)`
 * 之后的 `.slice(0, 5)` —— `600519.SH` → 「60051」、`300750.SZ` → 「30075」。
 * 这些既不是合法代码也不是简称，用户无法辨认是哪只股票。
 *
 * 期望：折叠栏显示可辨认的完整代码（去市场后缀），如 `600519`、`300750`。
 */

function instrument(symbol: string, name: string): Instrument {
  return {
    id: `CN:${symbol}`,
    symbol,
    name,
    market: 'CN',
    currency: 'CNY',
  } as Instrument;
}

function railItem(symbol: string, name: string): RailItem {
  return { instrument: instrument(symbol, name), origin: 'current' };
}

const noop = vi.fn();

/** 折叠栏按钮的可见文本（不含只读图标按钮 —— 它没有 title）。 */
function collapsedLabels(container: HTMLElement): string[] {
  return Array.from(container.querySelectorAll('button[title]')).map((button) =>
    (button.textContent ?? '').trim(),
  );
}

describe('窄屏折叠标的栏：代码不能被截成 5 位残码', () => {
  it('折叠栏显示完整代码（去后缀），不出现 60051 这类截断残码', () => {
    const items = [
      railItem('600519.SH', '贵州茅台'),
      railItem('300750.SZ', '宁德时代'),
      railItem('001232.SZ', '嘉立创'),
      railItem('688018.SH', '乐鑫科技'),
      railItem('AAPL', '苹果'),
      railItem('NVDA', '英伟达'),
      railItem('SONY', '索尼'),
    ];

    const { container } = render(
      <SymbolRail
        instruments={items}
        watchlist={[]}
        selectedId={null}
        collapsed
        onSelect={noop}
        onResolved={noop}
        onToggleWatchlist={noop}
        onGenerate={noop}
      />,
    );

    expect(collapsedLabels(container)).toEqual([
      '600519',
      '300750',
      '001232',
      '688018',
      'AAPL',
      'NVDA',
      'SONY',
    ]);
    // 残码（5 位纯数字）一个都不许出现。
    expect(collapsedLabels(container).some((label) => /^\d{5}$/.test(label))).toBe(false);
  });

  it('折叠栏按钮的 title 仍保留「名称 + 完整代码」作为可访问名', () => {
    const { container } = render(
      <SymbolRail
        instruments={[railItem('600519.SH', '贵州茅台')]}
        watchlist={[]}
        selectedId={null}
        collapsed
        onSelect={noop}
        onResolved={noop}
      />,
    );

    const button = container.querySelector('button[title]')!;
    expect(button.getAttribute('title')).toBe('贵州茅台 600519.SH');
    expect(button.textContent?.trim()).toBe('600519');
  });
});
