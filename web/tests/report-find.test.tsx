import { existsSync, readFileSync } from 'node:fs';
import { join, resolve } from 'node:path';

import { act, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { useRef } from 'react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { AskPanel } from '@/components/ask/AskPanel';
import { ReportPanel } from '@/components/report/ReportPanel';
import { SelectionAsk } from '@/components/report/SelectionAsk';
import { copy } from '@/lib/copy';
import {
  clearFindHighlights,
  countFindMatches,
  createFindHighlighter,
  findMatches,
  FIND_HIT_SELECTOR,
  MAX_FIND_MATCHES,
  normalizeFindQuery,
} from '@/lib/reportFind';
import { useUiStore } from '@/lib/store';

import { depthDetail } from './depthHarness';
import {
  applyReaderPrefs,
  DEFAULT_READER_PREFS,
  loadReaderPrefs,
  loadScrollPosition,
  READER_PREFS_KEY,
  READER_SHELL_VAR,
  READER_SCROLL_KEY,
  saveScrollPosition,
  saveReaderPrefs,
} from '@/lib/readingPrefs';

/**
 * WP reading 的纯逻辑 / 边界单测（从 reading-experience.test.tsx 拆出，
 * 避免单个测试文件超过 800 行阈值）：
 *
 * - `lib/reportFind.ts` 的 DOM 引擎（命中统计、截断、跳过区、陈旧高亮清理）；
 * - `lib/readingPrefs.ts` 的存储容错（抛异常的 localStorage、损坏的滚动表、淘汰）；
 * - 两个源码/产物级守卫：`.report-prose` 真的消费三个 CSS 变量；
 *   构建产物里三个新组件确实住在 async chunk（无 `.next` 时跳过）；
 * - 选中追问的跨模块边界（SelectionAsk → store → AskPanel，含跨报告丢弃）。
 *
 * 组件主路径（不劫持 Ctrl/Cmd+F、上下一个跳转、切版本重算、选中追问）
 * 留在 `reading-experience.test.tsx` 的 acceptance 覆盖里。
 */

const ROOT = resolve(__dirname, '..');
const source = (relative: string) => readFileSync(resolve(ROOT, relative), 'utf8');

beforeEach(() => {
  useUiStore.setState({
    askPrefill: null,
    assistantOpen: false,
    sourceDrawer: { open: false, activeSourceId: null },
  });
});

afterEach(() => {
  vi.restoreAllMocks();
  localStorage.clear();
  clearFindHighlights(document);
});

describe('reportFind 引擎：命中统计与陈旧高亮清理', () => {
  it('无匹配时显示「无匹配」；命中数统计与大小写不敏感都成立', () => {
    const host = document.createElement('div');
    host.innerHTML = '<p>Alpha alpha ALPHA 贝塔</p>';
    const outcome = findMatches(host, 'alpha');
    expect(outcome.matches).toHaveLength(3);
    expect(findMatches(host, '   ').matches).toHaveLength(0);
    expect(findMatches(host, '伽马').matches).toHaveLength(0);
  });

  it('回退引擎：React 就地改写文本节点后 clearFindHighlights 丢弃陈旧分段，不把旧正文拼回段落', () => {
    const host = document.createElement('div');
    document.body.appendChild(host);
    const paragraph = document.createElement('p');
    const head = document.createTextNode('清香龙头渠道重构。直营占比提升。');
    const citation = document.createElement('span');
    citation.textContent = '[S1]';
    const suffix = document.createTextNode('直营占比提升。');
    paragraph.append(head, citation, suffix);
    host.appendChild(paragraph);

    const outcome = findMatches(host, '直营占比提升');
    expect(outcome.matches).toHaveLength(2);
    createFindHighlighter(host).render(outcome.matches, 0);
    expect(host.querySelectorAll(FIND_HIT_SELECTOR)).toHaveLength(2);

    // 模拟 React 切版本：只改写它持有的两个文本节点（与 RichText 同构）。
    // 新 head 恰好等于拆分后留在原节点里的前缀 —— 值比较识别不出这次改写，
    // 必须靠写拦截器判定「内容已变 ⇒ 拆出来的分段是陈旧副本」。
    head.textContent = '清香龙头渠道重构。';
    suffix.textContent = '（新尾注）';
    clearFindHighlights(host);

    expect(host.querySelectorAll(FIND_HIT_SELECTOR)).toHaveLength(0);
    expect(paragraph.textContent).toBe('清香龙头渠道重构。[S1]（新尾注）');
    expect(findMatches(host, '直营占比提升新解').matches).toHaveLength(0);
    expect(findMatches(host, '（新尾注）').matches).toHaveLength(1);
    host.remove();
  });

  it('DOM 已含上一轮 <mark> 时清掉高亮即可重新匹配（不跨节点漏命中）', () => {
    const host = document.createElement('div');
    document.body.appendChild(host);
    host.innerHTML = '<p>茅台直营占比提升。直营占比提升。直营占比提升。</p>';
    const first = findMatches(host, '直营占');
    expect(first.matches).toHaveLength(3);
    createFindHighlighter(host).render(first.matches, 0);
    expect(host.querySelectorAll(FIND_HIT_SELECTOR)).toHaveLength(3);
    // 不清高亮：命中全落在 `mark[data-report-find-hit]` 里，被 SKIP_ANCESTOR_SELECTOR
    // 跳过 → 「直营占比」跨 mark+文本节点，找不回来（正是修复前逐字输入的 0 命中）。
    expect(findMatches(host, '直营占比').matches).toHaveLength(0);

    clearFindHighlights(host);
    expect(host.querySelectorAll(FIND_HIT_SELECTOR)).toHaveLength(0);
    expect(findMatches(host, '直营占比').matches).toHaveLength(3);
    host.remove();
  });
});

describe('reportFind 引擎：边界与跳过区', () => {
  it('findMatches 不重叠、只匹配单个文本节点，且命中带 blockId', () => {
    const host = document.createElement('div');
    host.innerHTML = '<p data-block-id="thesis#0">aaaa 甲<b>乙</b>丙</p>';
    if (!host.firstElementChild) throw new Error('fixture 缺段落');
    // 'aa' 在同一节点里不重叠 ⇒ 2 处，而不是 3 处。
    expect(findMatches(host, 'aa').matches).toHaveLength(2);
    expect(findMatches(host, 'aa').matches[0]!.index).toBe(0);
    expect(findMatches(host, 'aa').matches[1]!.index).toBe(1);
    // 跨行内标签的短语不算命中（Range 必须落在同一 Text 上）。
    expect(findMatches(host, '甲乙').matches).toHaveLength(0);
    const hit = findMatches(host, '甲').matches[0];
    expect(hit?.blockId).toBe('thesis#0');
    expect(hit?.text).toBe('甲');
    expect(hit?.start).toBe(5);
    expect(hit?.end).toBe(6);
  });

  it('命中超过上限时 truncate 并标记 truncated（UI 显示 n+），countFindMatches 只计数', () => {
    const host = document.createElement('div');
    host.innerHTML = `<p>${'命中 '.repeat(10)}</p>`;
    const capped = findMatches(host, '命中', 3);
    expect(capped.matches).toHaveLength(3);
    expect(capped.truncated).toBe(true);
    expect(capped.matches.map((m) => m.index)).toEqual([0, 1, 2]);
    // limit=1（或 0、负数）都被收敛成正数，不会退化成"无上限"。
    expect(findMatches(host, '命中', 0).matches).toHaveLength(1);
    expect(findMatches(host, '命中', -5).matches).toHaveLength(1);
    expect(countFindMatches(host, '命中')).toBe(10);
    expect(MAX_FIND_MATCHES).toBeGreaterThan(0);
  });

  it('跳过区不参与查找：script/style/noscript/svg/表单控件与 data-print="hide" 工具栏', () => {
    const host = document.createElement('div');
    host.innerHTML = [
      '<p>正文里的目标词</p>',
      '<script>const 目标词 = 1;</script>',
      '<style>.目标词 { color: red }</style>',
      '<noscript>目标词</noscript>',
      '<svg><text>目标词</text></svg>',
      '<textarea>目标词</textarea>',
      '<input value="目标词" />',
      '<select><option>目标词</option></select>',
      '<div data-print="hide"><button>目标词</button></div>',
    ].join('');
    const outcome = findMatches(host, '目标词');
    expect(outcome.matches).toHaveLength(1);
    expect(outcome.matches[0]!.blockId).toBeNull();
  });

  it('normalizeFindQuery 只 trim（不折叠内部空格），无查询的容器返回空结果', () => {
    expect(normalizeFindQuery('  直营\u00a0占比\t\n')).toBe('直营 占比');
    expect(findMatches(null, '直营')).toEqual({ query: '直营', matches: [], truncated: false });
    expect(findMatches(document.createElement('div'), '')).toEqual({
      query: '', matches: [], truncated: false,
    });
  });

  it('回退引擎：render 的 active 切换不改 DOM 身份；clear 后容器回到原文本节点', () => {
    const host = document.createElement('div');
    document.body.appendChild(host);
    host.innerHTML = '<p>开头 目标 中间 目标 结尾</p>';
    const before = host.textContent;
    const outcome = findMatches(host, '目标');
    const highlighter = createFindHighlighter(host);
    expect(highlighter.kind).toBe('mark');
    highlighter.render(outcome.matches, 0);
    const marks = Array.from(host.querySelectorAll<HTMLElement>(FIND_HIT_SELECTOR));
    expect(marks).toHaveLength(2);
    expect(marks[0]).toHaveAttribute('data-report-find-active', 'true');
    highlighter.render(outcome.matches, 1);
    expect(host.querySelectorAll<HTMLElement>(FIND_HIT_SELECTOR)[0])
      .not.toHaveAttribute('data-report-find-active');
    expect(host.querySelectorAll<HTMLElement>(FIND_HIT_SELECTOR)[1])
      .toHaveAttribute('data-report-find-active', 'true');
    highlighter.render([]);
    expect(host.querySelectorAll(FIND_HIT_SELECTOR)).toHaveLength(0);
    expect(host.textContent).toBe(before);
    host.remove();
  });
});

describe('readingPrefs：存储容错与 CSS 变量写入', () => {
  it('localStorage 抛异常时读写都不抛：读回落默认档，写只 console.warn', () => {
    const throwing = {
      getItem: () => { throw new Error('privacy mode'); },
      setItem: () => { throw new Error('quota'); },
    } as unknown as Storage;
    expect(loadReaderPrefs(throwing)).toEqual(DEFAULT_READER_PREFS);
    expect(loadScrollPosition('rp_x', 'tabs', throwing)).toBe(0);
    const warn = vi.spyOn(console, 'warn').mockImplementation(() => {});
    saveReaderPrefs({ fontSize: 'lg', lineHeight: 'loose', width: 'wide' }, throwing);
    saveScrollPosition('rp_x', 'tabs', 120, throwing);
    expect(warn).toHaveBeenCalled();
  });

  it('scroll 表损坏 / 非法条目被忽略，不影响有效条目；按 at 淘汰最旧项（≤40 条）', () => {
    localStorage.setItem(READER_SCROLL_KEY, '{not json');
    expect(loadScrollPosition('rp_a', 'tabs')).toBe(0);

    localStorage.setItem(READER_SCROLL_KEY, JSON.stringify({
      'tabs:rp_ok': { top: 210.4, at: 1 },
      'tabs:rp_negative': { top: -5, at: 2 },
      'tabs:rp_nan': { top: 'nope', at: 3 },
      'tabs:rp_null': null,
    }));
    expect(loadScrollPosition('rp_ok', 'tabs')).toBe(210);
    expect(loadScrollPosition('rp_negative', 'tabs')).toBe(0);
    expect(loadScrollPosition('rp_nan', 'tabs')).toBe(0);
    expect(loadScrollPosition('rp_null', 'tabs')).toBe(0);
    // 空 reportId 永远返回 0，且不写盘。
    expect(loadScrollPosition('', 'tabs')).toBe(0);
    saveScrollPosition('', 'tabs', 100);
    expect(localStorage.getItem(READER_SCROLL_KEY)).not.toContain('"":');

    for (let i = 0; i < 45; i += 1) saveScrollPosition(`rp_${i}`, 'tabs', i + 1);
    const map = JSON.parse(localStorage.getItem(READER_SCROLL_KEY) ?? '{}') as Record<string, unknown>;
    expect(Object.keys(map).length).toBeLessThanOrEqual(40);
    expect(loadScrollPosition('rp_44', 'tabs')).toBe(45);
    expect(loadScrollPosition('rp_0', 'tabs')).toBe(0);
  });

  it('applyReaderPrefs 写四个变量；目标为 null 时安静返回；默认档与现状逐字一致', () => {
    const el = document.createElement('div');
    applyReaderPrefs(el, DEFAULT_READER_PREFS);
    expect(el.style.getPropertyValue('--report-font-size')).toBe('15px');
    expect(el.style.getPropertyValue('--report-line-height')).toBe('1.8');
    expect(el.style.getPropertyValue('--report-max-width')).toBe('820px');
    expect(el.style.getPropertyValue(READER_SHELL_VAR)).toBe('900px');
    applyReaderPrefs(el, { fontSize: 'xl', lineHeight: 'loose', width: 'wide' });
    expect(el.style.getPropertyValue('--report-font-size')).toBe('19px');
    expect(el.style.getPropertyValue('--report-line-height')).toBe('2.1');
    expect(el.style.getPropertyValue('--report-max-width')).toBe('1000px');
    expect(() => applyReaderPrefs(null, DEFAULT_READER_PREFS)).not.toThrow();
  });

  it('偏好键名与形状是跨包契约（aragon.reader.prefs.v1，只存三档字面量）', () => {
    saveReaderPrefs({ fontSize: 'sm', lineHeight: 'compact', width: 'narrow' });
    expect(READER_PREFS_KEY).toBe('aragon.reader.prefs.v1');
    expect(JSON.parse(localStorage.getItem(READER_PREFS_KEY) ?? 'null')).toEqual({
      fontSize: 'sm', lineHeight: 'compact', width: 'narrow',
    });
    // 写盘前先归一化：非法值不会落进存储。
    saveReaderPrefs({ fontSize: 'giant', lineHeight: 'x', width: 'y' } as never);
    expect(JSON.parse(localStorage.getItem(READER_PREFS_KEY) ?? 'null')).toEqual(
      DEFAULT_READER_PREFS,
    );
  });
});

describe('globals.css 消费三个 CSS 变量（reader-prefs 契约的消费端）', () => {
  it('.report-prose 用 --report-font-size/--report-line-height/--report-max-width 且默认值=现状', () => {
    const css = source('app/globals.css');
    expect(css).toContain('font-size: var(--report-font-size, 15px)');
    expect(css).toContain('line-height: var(--report-line-height, 1.8)');
    expect(css).toContain('max-width: var(--report-max-width, 820px)');
    // 打印态不能被偏好宽度带偏。
    expect(css).toMatch(/@media print[\s\S]*max-width:\s*none/);
  });
});

describe('构建产物守卫：三个新组件住在 async chunk（无 .next 时跳过）', () => {
  const nextDir = join(ROOT, '.next');
  const manifestPath = join(nextDir, 'react-loadable-manifest.json');
  const appManifestPath = join(nextDir, 'app-build-manifest.json');

  it('ReadingControls / SelectionAsk / AnnotationDock 都在 react-loadable-manifest 且不与首屏相交', (ctx) => {
    if (!existsSync(manifestPath) || !existsSync(appManifestPath)) return ctx.skip();
    const loadable = JSON.parse(readFileSync(manifestPath, 'utf8')) as Record<
      string, { files?: string[] }
    >;
    const app = JSON.parse(readFileSync(appManifestPath, 'utf8')) as {
      pages: Record<string, string[]>;
    };
    const firstLoad = new Set(app.pages['/[symbol]/page'] ?? []);
    for (const name of ['ReadingControls', 'SelectionAsk', 'AnnotationDock']) {
      const entry = Object.entries(loadable).find(([key]) => key.includes(name));
      expect(entry, `${name} 必须在 react-loadable-manifest 里（next/dynamic 边界）`).toBeTruthy();
      const files = (entry![1].files ?? []).map((f) => f.split('\\').join('/'));
      expect(files.length).toBeGreaterThan(0);
      expect(files.filter((f) => firstLoad.has(f))).toEqual([]);
    }
  });
});

describe('选中追问的跨模块边界（SelectionAsk → store → AskPanel）', () => {
  it('别版报告的预填被丢弃并消费，当前版草稿不被写脏', async () => {
    render(
      <AskPanel
        reportId="rp_ask_b"
        open
        onOpenChange={() => undefined}
        deepAvailable={false}
        dailyLimit={5}
        onJumpToBlock={() => undefined}
      />,
    );
    const textarea = screen.getByRole('textbox', { name: copy.ask.questionLabel });
    act(() => {
      useUiStore.getState().prefillAsk({ reportId: 'rp_other', snippet: '别版报告的片段' });
    });
    await waitFor(() => {
      expect(useUiStore.getState().askPrefill).toBeNull();
    });
    expect((textarea as HTMLTextAreaElement).value).toBe('');
  });

  it('片段按 maxSnippetChars 截断；换报告后上一版的入口收起', async () => {
    const user = userEvent.setup();
    function Harness(props: { reportId: string }) {
      const ref = useRef<HTMLDivElement | null>(null);
      return (
        <div>
          <SelectionAsk reportId={props.reportId} containerRef={ref} maxSnippetChars={6} />
          <div ref={ref}>
            <p>营收同比 +15.2%，主要来自直营渠道改革。</p>
          </div>
        </div>
      );
    }
    const selectParagraph = () => {
      const range = document.createRange();
      range.selectNodeContents(screen.getByText(/营收同比/));
      const selection = window.getSelection()!;
      selection.removeAllRanges();
      selection.addRange(range);
      act(() => {
        document.dispatchEvent(new Event('selectionchange'));
      });
    };
    const view = render(<Harness reportId="rp_trunc_a" />);
    selectParagraph();
    const button = await screen.findByTestId('selection-ask');
    await user.click(button);
    expect(useUiStore.getState().askPrefill?.snippet).toBe('营收同比 +');

    selectParagraph();
    await screen.findByTestId('selection-ask');
    view.rerender(<Harness reportId="rp_trunc_b" />);
    await waitFor(() => {
      expect(screen.queryByTestId('selection-ask')).not.toBeInTheDocument();
    });
  });
});

describe('ReportPanel 边界：深链优先 vs 阅读位置记忆', () => {
  it('无深链时按 reportId 恢复 tabs 位置；带 ?section 深链时不恢复（跨 ReportPanel+ReadingControls）', async () => {
    const detail = depthDetail();
    const panel = (extra: { initialSection?: string }) => (
      <ReportPanel
        instrumentName="贵州茅台"
        reports={[detail.report]}
        detail={detail}
        onGenerate={() => undefined}
        onSelectVersion={() => undefined}
        onExport={() => undefined}
        {...extra}
      />
    );
    saveScrollPosition(detail.report.id, 'tabs', 320);

    const plain = render(panel({}));
    await screen.findByTestId('reading-controls');
    const scroller = plain.container.querySelector<HTMLElement>('[data-report-scroll=""]')!;
    expect(scroller).not.toBeNull();
    await waitFor(() => expect(scroller.scrollTop).toBe(320));
    plain.unmount();

    const deep = render(panel({ initialSection: 'thesis' }));
    await screen.findByTestId('reading-controls');
    const deepScroller = deep.container.querySelector<HTMLElement>('[data-report-scroll=""]')!;
    await waitFor(() => expect(deepScroller.scrollTop).toBe(0));
  });
});
