import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';

import { act, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { useRef, useState } from 'react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { AskPanel } from '@/components/ask/AskPanel';
import { AnnotationDock } from '@/components/report/annotations/AnnotationDock';
import { ReadingControls } from '@/components/report/ReadingControls';
import { ReadingView } from '@/components/report/ReadingView';
import { ReportPanel } from '@/components/report/ReportPanel';
import { SelectionAsk } from '@/components/report/SelectionAsk';
import type { ReportDetail } from '@/lib/types';

import { depthDetail } from './depthHarness';
import { copy } from '@/lib/copy';
import { readerCopy } from '@/lib/copy.reader';
import {
  attachScrollMemory,
  DEFAULT_READER_PREFS,
  loadReaderPrefs,
  loadScrollPosition,
  normalizeReaderPrefs,
  READER_PREFS_KEY,
  readerPrefsToVars,
  restoreScrollPosition,
  saveReaderPrefs,
  saveScrollPosition,
} from '@/lib/readingPrefs';
import { clearFindHighlights, FIND_HIT_SELECTOR } from '@/lib/reportFind';
import { useUiStore } from '@/lib/store';
import type { ReportDoc } from '@/lib/types';

/**
 * WP reading 的验收面（spec §3 WP-reading）：
 *
 * 1. 报告内查找：**不劫持** Ctrl/Cmd+F，命中高亮，上下一个可跳转；
 * 2. 排版偏好：localStorage `aragon.reader.prefs.v1` + 驱动三个 CSS 变量；
 * 3. 阅读位置记忆：按 reportId + view 存续，显式 ?section/?block 深链优先；
 * 4. 选中追问：浮出入口 → 预填 AskPanel 输入框，不新增任何后端接口；
 * 5. AnnotationDock 桩按契约导出且被 next/dynamic 懒加载；
 * 6. 新文案全部在 `lib/copy.reader.ts`，`lib/copy.ts` 不增行。
 */

const ROOT = resolve(__dirname, '..');
const source = (relative: string) => readFileSync(resolve(ROOT, relative), 'utf8');

function controlsHarness(options: {
  reportId?: string;
  view?: 'tabs' | 'full';
  deepLinkActive?: boolean;
  text?: string[];
} = {}) {
  const { reportId = 'rp_1', view = 'tabs', deepLinkActive = false } = options;
  const paragraphs = options.text ?? [
    '茅台渠道改革与直营占比提升。直营占比提升带来吨价上行。',
    '直营占比提升的另一面是批发渠道收缩。',
  ];
  function Harness() {
    const ref = useRef<HTMLDivElement | null>(null);
    return (
      <div>
        <ReadingControls
          targetRef={ref}
          reportId={reportId}
          view={view}
          deepLinkActive={deepLinkActive}
        />
        <div ref={ref} data-testid="reader-scroller">
          <div className="report-prose">
            {paragraphs.map((text) => <p key={text}>{text}</p>)}
          </div>
        </div>
      </div>
    );
  }
  return render(<Harness />);
}

beforeEach(() => {
  localStorage.clear();
  useUiStore.setState({
    askPrefill: null,
    assistantOpen: false,
    sourceDrawer: { open: false, activeSourceId: null },
  });
});

afterEach(() => {
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
  clearFindHighlights(document);
});

/* ── ① 报告内查找 ──────────────────────────────────────────────────────────── */

describe('报告内查找（不劫持 Ctrl/Cmd+F，命中高亮，上下一个可跳转）', () => {
  it('Ctrl/Cmd+F 不被劫持：不 preventDefault、不弹自建查找栏', () => {
    controlsHarness();
    const plain = new KeyboardEvent('keydown', {
      key: 'f', ctrlKey: true, bubbles: true, cancelable: true,
    });
    expect(window.dispatchEvent(plain)).toBe(true);
    expect(plain.defaultPrevented).toBe(false);
    expect(screen.queryByTestId('reading-find')).not.toBeInTheDocument();

    const withMeta = new KeyboardEvent('keydown', {
      key: 'f', metaKey: true, bubbles: true, cancelable: true,
    });
    expect(window.dispatchEvent(withMeta)).toBe(true);
    expect(screen.queryByTestId('reading-find')).not.toBeInTheDocument();
  });

  it('Ctrl/Cmd+Shift+F 打开自建查找栏；输入关键词后命中被高亮，上下一个可跳转', async () => {
    const user = userEvent.setup();
    controlsHarness();

    const shortcut = new KeyboardEvent('keydown', {
      key: 'F', ctrlKey: true, shiftKey: true, bubbles: true, cancelable: true,
    });
    act(() => {
      window.dispatchEvent(shortcut);
    });
    expect(shortcut.defaultPrevented).toBe(true);
    await screen.findByTestId('reading-find');

    const input = screen.getByRole('textbox', { name: readerCopy.controls.findLabel });
    await user.type(input, '直营占比');

    await waitFor(() => {
      expect(document.querySelectorAll(FIND_HIT_SELECTOR)).toHaveLength(3);
    });
    expect(screen.getByTestId('reading-find-count')).toHaveTextContent('1/3');
    const marks = Array.from(document.querySelectorAll<HTMLElement>(FIND_HIT_SELECTOR));
    expect(marks[0]).toHaveAttribute('data-report-find-active', 'true');
    expect(marks[1]).not.toHaveAttribute('data-report-find-active');

    await user.click(screen.getByRole('button', { name: readerCopy.controls.findNext }));
    expect(screen.getByTestId('reading-find-count')).toHaveTextContent('2/3');
    expect(document.querySelector('[data-report-find-active="true"]')).toBe(marks[1]);

    await user.click(screen.getByRole('button', { name: readerCopy.controls.findPrev }));
    expect(screen.getByTestId('reading-find-count')).toHaveTextContent('1/3');
    // 循环：从 1/3 再往前退一格回到 3/3，再按下一个回 1/3。
    await user.click(screen.getByRole('button', { name: readerCopy.controls.findPrev }));
    expect(screen.getByTestId('reading-find-count')).toHaveTextContent('3/3');
    expect(document.querySelector('[data-report-find-active="true"]')).toBe(marks[2]);
    await user.click(screen.getByRole('button', { name: readerCopy.controls.findNext }));
    expect(screen.getByTestId('reading-find-count')).toHaveTextContent('1/3');

    // 关闭查找：高亮拆干净，DOM 里不再残留 <mark>。
    await user.click(screen.getByRole('button', { name: readerCopy.controls.findClose }));
    expect(document.querySelectorAll(FIND_HIT_SELECTOR)).toHaveLength(0);
    expect(screen.queryByTestId('reading-find')).not.toBeInTheDocument();
  });

  it('回退 <mark> 引擎下逐字输入不抖成「无匹配」（每段输入之间让 effect 真的跑完）', async () => {
    const user = userEvent.setup();
    controlsHarness();
    const shortcut = new KeyboardEvent('keydown', {
      key: 'f', ctrlKey: true, shiftKey: true, bubbles: true, cancelable: true,
    });
    act(() => {
      window.dispatchEvent(shortcut);
    });
    const input = screen.getByRole('textbox', { name: readerCopy.controls.findLabel });

    // 真实浏览器是「每敲一个键 → 一次 effect」：旧实现把上一前缀拆成 mark+文本，
    // 下一个字符跨节点 → 0 命中（3→0→3→0）。每段分开 await 才能复现该路径。
    await user.type(input, '直');
    await waitFor(() => {
      expect(document.querySelectorAll(FIND_HIT_SELECTOR)).toHaveLength(3);
    });
    await user.type(input, '营占');
    await waitFor(() => {
      expect(screen.getByTestId('reading-find-count')).toHaveTextContent('1/3');
    });
    expect(document.querySelectorAll(FIND_HIT_SELECTOR)).toHaveLength(3);
    await user.type(input, '比');
    await waitFor(() => {
      expect(document.querySelectorAll(FIND_HIT_SELECTOR)).toHaveLength(3);
    });
    expect(screen.getByTestId('reading-find-count')).toHaveTextContent('1/3');
    expect(document.querySelectorAll('[data-report-find-active="true"]')).toHaveLength(1);
  });

  it('切版本（React 就地更新 RichText 同构段落）后段落只剩新文本，命中数与最终正文一致', async () => {
    const user = userEvent.setup();
    function VersionProbe(props: { reportId: string; head: string; suffix: string }) {
      const ref = useRef<HTMLDivElement | null>(null);
      return (
        <div>
          <ReadingControls targetRef={ref} reportId={props.reportId} view="tabs" />
          <div ref={ref} data-testid="version-scroller">
            <div className="report-prose">
              <p data-testid="version-paragraph">
                {props.head}
                <span>[S1]</span>
                {props.suffix}
              </p>
            </div>
          </div>
        </div>
      );
    }

    const view = render(
      <VersionProbe reportId="rp_v1" head="清香龙头渠道重构。直营占比提升。" suffix="直营占比提升。" />,
    );
    const shortcut = new KeyboardEvent('keydown', {
      key: 'F', ctrlKey: true, shiftKey: true, bubbles: true, cancelable: true,
    });
    act(() => {
      window.dispatchEvent(shortcut);
    });
    const input = await screen.findByRole('textbox', { name: readerCopy.controls.findLabel });
    await user.type(input, '直营占比提升');
    await waitFor(() => {
      expect(document.querySelectorAll(FIND_HIT_SELECTOR)).toHaveLength(2);
    });
    const paragraph = screen.getByTestId('version-paragraph');
    expect(paragraph.textContent).toBe('清香龙头渠道重构。直营占比提升。[S1]直营占比提升。');

    // 切换版本：同一棵 React 树、同一批文本节点被就地改写（reportId 变化触发
    // ReadingControls 在新 DOM 上重算；RichText 同构结构保持不变）。
    view.rerender(
      <VersionProbe reportId="rp_v2" head="清香龙头渠道重构。直营占比提升新解。" suffix="（新尾注）" />,
    );
    await waitFor(() => {
      expect(paragraph.textContent).toBe('清香龙头渠道重构。直营占比提升新解。[S1]（新尾注）');
    });
    await waitFor(() => {
      expect(document.querySelectorAll(FIND_HIT_SELECTOR)).toHaveLength(1);
    });
    expect(screen.getByTestId('reading-find-count')).toHaveTextContent('1/1');
    // 旧查询片段（旧 head 的『。直营占比提升。』尾段）绝不能留在段落里。
    expect(paragraph.textContent).not.toContain('提升。直营');
    expect(paragraph.textContent).not.toContain('提升。[S1]直营');
    expect(document.querySelectorAll('[data-report-find-active="true"]')).toHaveLength(1);
  });

  it('ReportPanel：切换报告版本时正文子树按 reportId 重新挂载，旧 <mark> 不残留', async () => {
    const user = userEvent.setup();
    const base = depthDetail();
    const versioned = (id: string, version: number, text: string): ReportDetail => ({
      ...base,
      report: { ...base.report, id, version },
      doc: {
        ...base.doc,
        sections: base.doc.sections.map((section, index) =>
          index === 0
            ? { ...section, blocks: [{ type: 'paragraph' as const, text }] }
            : section),
      },
    });
    const panel = (detail: ReportDetail) => (
      <ReportPanel
        instrumentName="贵州茅台"
        reports={[detail.report]}
        detail={detail}
        onGenerate={() => undefined}
        onSelectVersion={() => undefined}
        onExport={() => undefined}
      />
    );

    const view = render(panel(versioned('report-v1', 1, '核心逻辑：直营占比提升。')));
    await screen.findByTestId('reading-controls');
    const shortcut = new KeyboardEvent('keydown', {
      key: 'F', ctrlKey: true, shiftKey: true, bubbles: true, cancelable: true,
    });
    act(() => {
      window.dispatchEvent(shortcut);
    });
    const input = await screen.findByRole('textbox', { name: readerCopy.controls.findLabel });
    await user.type(input, '直营占比提升');
    await waitFor(() => {
      expect(document.getElementById('report-body')?.textContent).toContain('核心逻辑：直营占比提升。');
    });
    await waitFor(() => {
      expect(document.querySelectorAll(FIND_HIT_SELECTOR)).toHaveLength(1);
    });

    view.rerender(panel(versioned('report-v2', 2, '核心逻辑：直营占比提升新解。')));
    await waitFor(() => {
      const body = document.getElementById('report-body');
      expect(body?.textContent).toContain('核心逻辑：直营占比提升新解。');
    });
    const body = document.getElementById('report-body')!;
    expect(body.textContent).not.toContain('提升。');
    expect(body.querySelectorAll(FIND_HIT_SELECTOR)).toHaveLength(1);
    expect(screen.getByTestId('reading-find-count')).toHaveTextContent('1/1');
  });
});

/* ── ② 排版偏好 ────────────────────────────────────────────────────────────── */

describe('排版偏好（localStorage aragon.reader.prefs.v1 + CSS 变量）', () => {
  it('契约默认值与现状一致：15px / 1.8 / 820px', () => {
    expect(READER_PREFS_KEY).toBe('aragon.reader.prefs.v1');
    expect(DEFAULT_READER_PREFS).toEqual({
      fontSize: 'md', lineHeight: 'normal', width: 'normal',
    });
    expect(readerPrefsToVars(DEFAULT_READER_PREFS)).toEqual({
      fontSize: '15px', lineHeight: '1.8', maxWidth: '820px',
    });
  });

  it('点选档位 → 写入 localStorage 形状并驱动 --report-font-size/--report-line-height/--report-max-width', async () => {
    const user = userEvent.setup();
    controlsHarness();
    const scroller = screen.getByTestId('reader-scroller');

    // 默认档在挂载时就已写到容器上（未动过偏好的读者版式不变）。
    await waitFor(() => {
      expect(scroller.style.getPropertyValue('--report-font-size')).toBe('15px');
    });
    expect(scroller.style.getPropertyValue('--report-line-height')).toBe('1.8');
    expect(scroller.style.getPropertyValue('--report-max-width')).toBe('820px');

    const fontGroup = screen.getByRole('group', { name: readerCopy.controls.fontSize });
    await user.click(within(fontGroup).getByRole('button', { name: readerCopy.fontSize.lg }));
    const lineGroup = screen.getByRole('group', { name: readerCopy.controls.lineHeight });
    await user.click(within(lineGroup).getByRole('button', { name: readerCopy.lineHeight.loose }));
    const widthGroup = screen.getByRole('group', { name: readerCopy.controls.width });
    await user.click(within(widthGroup).getByRole('button', { name: readerCopy.width.wide }));

    expect(JSON.parse(localStorage.getItem(READER_PREFS_KEY) ?? 'null')).toEqual({
      fontSize: 'lg', lineHeight: 'loose', width: 'wide',
    });
    expect(scroller.style.getPropertyValue('--report-font-size')).toBe('17px');
    expect(scroller.style.getPropertyValue('--report-line-height')).toBe('2.1');
    expect(scroller.style.getPropertyValue('--report-max-width')).toBe('1000px');
    expect(within(fontGroup).getByRole('button', { name: readerCopy.fontSize.lg }))
      .toHaveAttribute('aria-pressed', 'true');
  });

  it('刷新后（重新挂载）从 localStorage 恢复偏好并应用到 CSS 变量', async () => {
    saveReaderPrefs({ fontSize: 'xl', lineHeight: 'compact', width: 'narrow' });
    controlsHarness();
    const scroller = screen.getByTestId('reader-scroller');
    await waitFor(() => {
      expect(scroller.style.getPropertyValue('--report-font-size')).toBe('19px');
    });
    expect(scroller.style.getPropertyValue('--report-line-height')).toBe('1.55');
    expect(scroller.style.getPropertyValue('--report-max-width')).toBe('620px');
  });

  it('存储内容损坏 / 非法档位时逐项回落默认值（不抛、不整份作废）', () => {
    expect(normalizeReaderPrefs(null)).toEqual(DEFAULT_READER_PREFS);
    expect(normalizeReaderPrefs({ fontSize: 'xxl', lineHeight: 'loose' })).toEqual({
      fontSize: 'md', lineHeight: 'loose', width: 'normal',
    });
    localStorage.setItem(READER_PREFS_KEY, '{not json');
    const warn = vi.spyOn(console, 'warn').mockImplementation(() => {});
    expect(loadReaderPrefs()).toEqual(DEFAULT_READER_PREFS);
    expect(warn).toHaveBeenCalled();
  });

  it('「恢复默认排版」把三个档位一次重置回默认值', async () => {
    const user = userEvent.setup();
    saveReaderPrefs({ fontSize: 'sm', lineHeight: 'loose', width: 'wide' });
    controlsHarness();
    const scroller = screen.getByTestId('reader-scroller');
    await waitFor(() => {
      expect(scroller.style.getPropertyValue('--report-font-size')).toBe('13px');
    });
    await user.click(screen.getByRole('button', { name: readerCopy.controls.reset }));
    expect(scroller.style.getPropertyValue('--report-font-size')).toBe('15px');
    expect(JSON.parse(localStorage.getItem(READER_PREFS_KEY) ?? 'null')).toEqual(
      DEFAULT_READER_PREFS,
    );
  });
});

/* ── ③ 阅读位置记忆 ────────────────────────────────────────────────────────── */

describe('阅读位置记忆（按 reportId+view 存续，深链优先）', () => {
  it('attachScrollMemory 节流保存；不同 reportId / view 各记各的', () => {
    vi.useFakeTimers();
    try {
      const scroller = document.createElement('div');
      document.body.appendChild(scroller);
      scroller.scrollTop = 320;
      const detach = attachScrollMemory(scroller, 'rp_scroll', 'full', 50);
      scroller.dispatchEvent(new Event('scroll'));
      expect(loadScrollPosition('rp_scroll', 'full')).toBe(0);
      act(() => {
        vi.advanceTimersByTime(60);
      });
      expect(loadScrollPosition('rp_scroll', 'full')).toBe(320);
      expect(loadScrollPosition('rp_scroll', 'tabs')).toBe(0);
      expect(loadScrollPosition('rp_other', 'full')).toBe(0);

      // 卸载时把最后一格位置落盘。
      scroller.scrollTop = 480;
      scroller.dispatchEvent(new Event('scroll'));
      detach();
      expect(loadScrollPosition('rp_scroll', 'full')).toBe(480);
      scroller.remove();
    } finally {
      vi.useRealTimers();
    }
  });

  it('刷新恢复到记忆位置；显式 ?section/?block 深链优先（不恢复，落 0）', async () => {
    saveScrollPosition('rp_restore', 'tabs', 250);
    const first = controlsHarness({ reportId: 'rp_restore' });
    const scroller = screen.getByTestId('reader-scroller');
    await waitFor(() => expect(scroller.scrollTop).toBe(250));
    first.unmount();

    saveScrollPosition('rp_deeplink', 'tabs', 420);
    controlsHarness({ reportId: 'rp_deeplink', deepLinkActive: true });
    const deepScroller = screen.getByTestId('reader-scroller');
    await waitFor(() => expect(deepScroller.scrollTop).toBe(0));
  });

  it('restoreScrollPosition 在无记忆记录时归零（换报告不把上一份的位置留下）', () => {
    const scroller = document.createElement('div');
    scroller.scrollTop = 999;
    expect(restoreScrollPosition(scroller, 'rp_unknown', 'tabs')).toBe(0);
    expect(scroller.scrollTop).toBe(0);
  });

  it('深链滚动之后才挂载的 ReadingControls 不得把位置清零（懒加载 chunk 晚于 60ms）', async () => {
    function Harness() {
      const ref = useRef<HTMLDivElement | null>(null);
      const [mounted, setMounted] = useState(false);
      return (
        <div>
          {mounted ? (
            <ReadingControls targetRef={ref} reportId="rp_deeplink_late" view="tabs" deepLinkActive />
          ) : null}
          <div ref={ref} data-testid="late-scroller">
            <div className="report-prose">
              <p>核心逻辑段落，深链会落在这里。</p>
            </div>
          </div>
          <button type="button" data-testid="mount-controls" onClick={() => setMounted(true)}>
            挂载工具条
          </button>
        </div>
      );
    }
    const user = userEvent.setup();
    saveScrollPosition('rp_deeplink_late', 'tabs', 420);
    render(<Harness />);
    const scroller = screen.getByTestId('late-scroller');
    // 深链 effect 已经滚到目标块（这里用一个非零位置代表）。
    scroller.scrollTop = 640;
    await user.click(screen.getByTestId('mount-controls'));
    await act(async () => {
      await new Promise((done) => setTimeout(done, 30));
    });
    expect(scroller.scrollTop).toBe(640);
  });

  it('深链只在落地那一版优先；换版本后 deepLinkActive 仍为真也照常按 reportId 恢复', async () => {
    function Harness() {
      const ref = useRef<HTMLDivElement | null>(null);
      const [reportId, setReportId] = useState('rp_deeplink_v1');
      return (
        <div>
          <ReadingControls
            targetRef={ref}
            reportId={reportId}
            view="tabs"
            deepLinkActive
          />
          <div ref={ref} data-testid="switch-scroller">
            <div className="report-prose">
              <p>版本切换后的正文段落。</p>
            </div>
          </div>
          <button
            type="button"
            data-testid="switch-version"
            onClick={() => setReportId('rp_deeplink_v2')}
          >
            切换版本
          </button>
        </div>
      );
    }
    const user = userEvent.setup();
    saveScrollPosition('rp_deeplink_v1', 'tabs', 420);
    saveScrollPosition('rp_deeplink_v2', 'tabs', 275);
    render(<Harness />);
    const scroller = screen.getByTestId('switch-scroller');
    // 落地版：深链优先 → 不恢复旧位置（保持顶部，滚动归深链 effect）。
    await waitFor(() => expect(scroller.scrollTop).toBe(0));

    await user.click(screen.getByTestId('switch-version'));
    await waitFor(() => expect(scroller.scrollTop).toBe(275));
  });

  it('全文视图（view=full）按 reportId 恢复；深链（activeSectionId）时不恢复', async () => {
    const doc: ReportDoc = {
      schema: 'aragon.research.report/v1',
      instrument: { symbol: '600519.SH', name: '贵州茅台', market: 'CN', currency: 'CNY' },
      asOf: '2026-02-10T00:00:00Z',
      headline: '趋势偏强',
      rating: { stance: 'buy', conviction: 3, horizon: '6-12m' },
      summary: '示例摘要',
      keyMetrics: [],
      sections: [
        { id: 'thesis', title: '核心逻辑', blocks: [{ type: 'paragraph', text: '核心段落' }] },
        { id: 'valuation', title: '估值', blocks: [{ type: 'paragraph', text: '估值段落' }] },
      ],
      risks: [],
      sources: [],
      disclaimer: '仅供研究参考。',
    };
    saveScrollPosition('rp_full', 'full', 180);
    const plain = render(<ReadingView reportId="rp_full" doc={doc} />);
    const scroller = plain.container.querySelector<HTMLElement>('[data-report-scroll="full"]')!;
    expect(scroller).not.toBeNull();
    await waitFor(() => expect(scroller.scrollTop).toBe(180));
    plain.unmount();

    saveScrollPosition('rp_full_link', 'full', 260);
    const deep = render(
      <ReadingView reportId="rp_full_link" doc={doc} activeSectionId="valuation" />,
    );
    const deepScroller = deep.container.querySelector<HTMLElement>(
      '[data-report-scroll="full"]',
    )!;
    await waitFor(() => expect(deepScroller.scrollTop).toBe(0));
  });
});

/* ── ④ 选中追问 ────────────────────────────────────────────────────────────── */

describe('选中正文预填 AskPanel（复用 store / AskPanel，不新增后端接口）', () => {
  function selectionHarness(maxChars?: number) {
    function Harness() {
      const ref = useRef<HTMLDivElement | null>(null);
      return (
        <div>
          <SelectionAsk reportId="rp_ask" containerRef={ref} maxSnippetChars={maxChars} />
          <div ref={ref} data-testid="ask-scroller">
            <div className="report-prose">
              <p>营收同比 +15.2%，主要来自直营渠道改革。</p>
            </div>
          </div>
        </div>
      );
    }
    return render(<Harness />);
  }

  it('选中正文 → 浮出入口；点击把片段预填进 AskPanel 输入框，且不触发任何网络请求', async () => {
    const user = userEvent.setup();
    const fetchMock = vi.fn();
    vi.stubGlobal('fetch', fetchMock);
    selectionHarness();

    const paragraph = screen.getByText(/营收同比/);
    const range = document.createRange();
    range.selectNodeContents(paragraph);
    const selection = window.getSelection()!;
    selection.removeAllRanges();
    selection.addRange(range);
    act(() => {
      document.dispatchEvent(new Event('selectionchange'));
    });

    const button = await screen.findByTestId('selection-ask');
    expect(button).toHaveTextContent(readerCopy.selectionAsk.ask);
    await user.click(button);

    const prefill = useUiStore.getState().askPrefill;
    expect(prefill?.snippet).toContain('营收同比 +15.2%');
    expect(prefill?.reportId).toBe('rp_ask');
    expect(useUiStore.getState().assistantOpen).toBe(true);
    // 片段只是草稿：点击入口不发任何请求（不新增后端接口）。
    expect(fetchMock).not.toHaveBeenCalled();

    // 挂上真正的 AskPanel：输入框里就是预填的片段，且预填请求被消费一次。
    render(
      <AskPanel
        reportId="rp_ask"
        open
        onOpenChange={() => undefined}
        deepAvailable={false}
        dailyLimit={5}
        onJumpToBlock={() => undefined}
      />,
    );
    const textarea = screen.getByRole('textbox', { name: copy.ask.questionLabel });
    await waitFor(() => {
      expect((textarea as HTMLTextAreaElement).value).toContain('营收同比 +15.2%');
    });
    expect(useUiStore.getState().askPrefill).toBeNull();
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it('同一个 AskPanel 连续两次选中追问都能预填（token 单调递增，第二次不被去重丢掉）', async () => {
    render(
      <AskPanel
        reportId="rp_ask2"
        open
        onOpenChange={() => undefined}
        deepAvailable={false}
        dailyLimit={5}
        onJumpToBlock={() => undefined}
      />,
    );
    const textarea = screen.getByRole('textbox', { name: copy.ask.questionLabel });

    act(() => {
      useUiStore.getState().prefillAsk({ reportId: 'rp_ask2', snippet: '第一次片段' });
    });
    await waitFor(() => {
      expect((textarea as HTMLTextAreaElement).value).toContain('第一次片段');
    });
    expect(useUiStore.getState().askPrefill).toBeNull();

    act(() => {
      useUiStore.getState().prefillAsk({ reportId: 'rp_ask2', snippet: '第二次片段' });
    });
    await waitFor(() => {
      expect((textarea as HTMLTextAreaElement).value).toContain('第二次片段');
    });
    expect((textarea as HTMLTextAreaElement).value).not.toContain('第一次片段');
    expect(useUiStore.getState().askPrefill).toBeNull();

    // 第三次也照常：token 只增不减，从不回到 1。
    act(() => {
      useUiStore.getState().prefillAsk({ reportId: 'rp_ask2', snippet: '第三次片段' });
    });
    await waitFor(() => {
      expect((textarea as HTMLTextAreaElement).value).toContain('第三次片段');
    });
    expect(useUiStore.getState().askPrefill).toBeNull();
  });

  it('选区在报告正文之外（页头/控制条）不浮出入口', async () => {
    function Harness() {
      const ref = useRef<HTMLDivElement | null>(null);
      return (
        <div>
          <p data-testid="outside">正文外的文字</p>
          <SelectionAsk reportId="rp_ask" containerRef={ref} />
          <div ref={ref}>
            <p>正文里的文字</p>
          </div>
        </div>
      );
    }
    render(<Harness />);
    const range = document.createRange();
    range.selectNodeContents(screen.getByTestId('outside'));
    const selection = window.getSelection()!;
    selection.removeAllRanges();
    selection.addRange(range);
    act(() => {
      document.dispatchEvent(new Event('selectionchange'));
    });
    await act(async () => {
      await new Promise((done) => setTimeout(done, 40));
    });
    expect(screen.queryByTestId('selection-ask')).not.toBeInTheDocument();
  });

  it('sanitizeSelection：折叠空白、去控制字符、按码点截断', async () => {
    const mod = await import('@/components/report/SelectionAsk');
    expect(mod.sanitizeSelection('  甲\n\n 乙\t丙  ')).toBe('甲 乙 丙');
    expect(mod.sanitizeSelection('一二三四五', 3)).toBe('一二三');
    expect(mod.sanitizeSelection('   ')).toBe('');
  });

  it('两个新阅读组件都不引用 API 客户端（不新增后端接口）', () => {
    for (const file of [
      'components/report/SelectionAsk.tsx',
      'components/report/ReadingControls.tsx',
    ]) {
      const text = source(file);
      expect(text).not.toMatch(/from '@\/lib\/api/);
      expect(text).not.toMatch(/\bfetch\(/);
    }
  });
});

/* ── ⑤ AnnotationDock 桩 + 懒加载 + 文案边界 ──────────────────────────────── */

describe('AnnotationDock 桩与懒加载契约', () => {
  it('桩返回 null，且按契约导出 AnnotationDockProps（props 名称与类型不得改动）', () => {
    const dock = render(
      <AnnotationDock reportId="rp_1" activeBlockId={null} onJumpToBlock={() => undefined} />,
    );
    expect(dock.container.firstChild).toBeNull();
    const text = source('components/report/annotations/AnnotationDock.tsx');
    expect(text).toContain('export interface AnnotationDockProps');
    expect(text).toContain('reportId: string;');
    expect(text).toContain('activeBlockId?: string | null;');
    expect(text).toContain('onJumpToBlock?: (blockId: string) => void;');
  });

  it('ReportPanel 以 next/dynamic 懒加载三个新组件（不进首屏 chunk）', () => {
    const panel = source('components/report/ReportPanel.tsx');
    for (const spec of [
      "import('./ReadingControls')",
      "import('./SelectionAsk')",
      "import('./annotations/AnnotationDock')",
    ]) {
      expect(panel, spec).toContain(spec);
    }
    expect(panel).toMatch(/const ReadingControls = dynamic\(\s*\(\) => import\('\.\/ReadingControls'\)/);
    expect(panel).toMatch(/const SelectionAsk = dynamic\(\s*\(\) => import\('\.\/SelectionAsk'\)/);
    expect(panel).toMatch(
      /const AnnotationDock = dynamic\(\s*\(\) => import\('\.\/annotations\/AnnotationDock'\)/,
    );
    // 没有把三者之一静态 import 进首屏 chunk。
    expect(panel).not.toMatch(/import \{ (ReadingControls|SelectionAsk|AnnotationDock) \} from/);
    // 新组件的 chunk 都带 `ssr: false`（与既有 ReadingView/ReportDigest 同一形态）。
    expect(panel.match(/ssr: false/g)?.length ?? 0).toBeGreaterThanOrEqual(6);
  });

  it('新文案全部位于 lib/copy.reader.ts；lib/copy.ts 行数不增加（≤ 800）', () => {
    const reader = source('lib/copy.reader.ts');
    for (const key of [
      'findEmpty',
      'findCount',
      'selectionAsk',
      'prefillTemplate',
      'prefsLabel',
    ]) {
      expect(reader, key).toContain(key);
    }
    const copyLines = source('lib/copy.ts').split('\n').length;
    expect(copyLines).toBeLessThanOrEqual(800);
    for (const file of [
      'components/report/ReadingControls.tsx',
      'components/report/SelectionAsk.tsx',
    ]) {
      expect(source(file)).toContain("from '@/lib/copy.reader'");
      expect(source(file)).not.toMatch(/from '@\/lib\/copy\.ts'/);
    }
  });
});
