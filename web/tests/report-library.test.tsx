import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { act, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { ReportLibraryClient, type ReportLibraryClientProps } from '@/components/library/ReportLibraryClient';
import { ReportLibraryRow } from '@/components/library/ReportLibraryRow';
import { copy } from '@/lib/copy';
import { degradeCodeLabel } from '@/lib/copy.trust';
import { copyLibraryRecovery } from '@/lib/copy.libraryRecovery';
import { copyLibraryStates } from '@/lib/copy.libraryStates';
import { libraryHref } from '@/lib/library';
import type { LibraryResponse, ReportLibraryItem, ReportSummary } from '@/lib/types';

/**
 * ★v14（U1 / U7 / spec §23.3.8 / AC-137 / AC-143 / AC-150）：报告库的一行 + 整张列表。
 *
 * 这组用例守的是四种"看起来能用、其实在骗人"的实现：
 *
 * 1. **行链接不带 `?report=`**（AC-143 / U-0b）。点了 v12 却打开 v13，界面完全正常，
 *    只有读的人会发现结论对不上——所以断言 href 的形状，而不只是"有 a 标签"。
 * 2. **stance 只靠颜色**（§23.3.8）。色条 + 无文字徽章对色盲用户等于没有结论；
 *    所以每种 stance 都必须能找到 `copy.report.stance[...]` 的文字。
 * 3. **回收站的行混进星标/永久删除**（AC-150）。回收站只给「恢复」；且"还剩 N 天"
 *    必须由 `deletedAt` 算出来（假时钟固定"今天"，否则这条断言只是运气）。
 * 4. **挂载后又发一次 `/reports`**（★P2-10 / AC-137）。`initialData` 配
 *    `initialDataUpdatedAt` 才能让首屏那一页真的被复用；漏了 `initialDataUpdatedAt`
 *    TanStack 会把它当成"无限陈旧"，于是每个首屏都白跑一次网络——首屏预算与
 *    AC-137 的"只发一次"同时失效，而界面上看不出任何区别。本文件用"计数器为零"
 *    外加一个**反面样本**（同一夹具去掉 `initialData` 后请求确实发出）守住它。
 *
 * 组件的三个状态（空库 / 搜不到 / 回收站空）文案各不相同，也在这里各断言一次：
 * 一句"暂无数据"是敷衍（§23.3.8 第 4 条）。
 */

/* ── 夹具 ────────────────────────────────────────────────────────────────── */

/** AC-143 的正则要求 32 位小写 hex —— 夹具也用同形的 id，别让用例因为夹具而永远绿。 */
const REPORT_ID = '0123456789abcdef0123456789abcdef';
const SYMBOL = '600519.SH';
const NAME = '贵州茅台';
const HEADLINE = '毛利率承压，维持中性';

function makeItem(
  item: Partial<ReportLibraryItem> = {},
  report: Partial<ReportSummary> = {},
): ReportLibraryItem {
  return {
    report: {
      id: REPORT_ID,
      instrumentId: 'CN:600519.SH',
      version: 12,
      status: 'ready',
      title: `${NAME} · 投研报告`,
      headline: HEADLINE,
      stance: 'hold',
      asOf: '2026-02-01',
      generatedAt: '2026-02-09T12:00:00.000Z',
      isLatest: false,
      pinned: false,
      archived: false,
      provisional: false,
      groundedRatio: 0.87,
      quality: { groundedRatio: 0.87, missingSections: [], prunedBlocks: 0, source: 'aragon' },
      costKnown: false,
      docBytes: 2048,
      ...report,
    },
    instrument: { id: 'CN:600519.SH', symbol: SYMBOL, name: NAME, market: 'CN', currency: 'CNY' },
    docSha1: null,
    integrity: 'ok',
    deletedAt: null,
    ...item,
  };
}

function makeLibraryResponse(
  items: ReportLibraryItem[],
  overrides: Partial<LibraryResponse> = {},
): LibraryResponse {
  return {
    items,
    nextCursor: null,
    total: items.length,
    counts: { latest: items.length, all: items.length, starred: 0, archived: 0, trash: 0 },
    active: [],
    ...overrides,
  };
}

/* ── 行的用例（AC-143 / §23.3.8 / AC-150）────────────────────────────────── */

describe('ReportLibraryRow · 一行就是一份报告（AC-143）', () => {
  it('★AC-143：整行是一个 libraryHref 链接，标的/版本/标题/可信度都在行里', () => {
    render(<ReportLibraryRow item={makeItem()} />);

    const row = screen.getByRole('option');
    expect(row).toHaveAttribute('data-report-id', REPORT_ID);
    expect(within(row).getByText(NAME)).toBeInTheDocument();
    expect(within(row).getByText(SYMBOL)).toBeInTheDocument();
    expect(within(row).getByText('v12')).toBeInTheDocument();
    expect(within(row).getByText(HEADLINE)).toBeInTheDocument();
    // `groundedRatio` 0.87 → 87%（取整在组件里，唯一实现）
    expect(within(row).getByText('87%')).toBeInTheDocument();

    const link = within(row).getByRole('link', { name: new RegExp(NAME) });
    const href = link.getAttribute('href');
    // AC-143：形状是硬要求——少一个 `?report=` 就会打开"最新版"而不是这一版。
    expect(href).toMatch(/^\/[A-Za-z0-9._-]+\?report=[0-9a-f]{32}$/);
    // 并且与唯一实现 `libraryHref()` 逐字符相等（不在测试里重写一份模板）。
    expect(href).toBe(libraryHref(SYMBOL, REPORT_ID));
  });

  it('★§23.3.8：可信度缺失是「—」，不是 0%（"不知道" ≠ "零可信"）', () => {
    render(
      <ReportLibraryRow
        item={makeItem({}, {
          groundedRatio: null,
          quality: { groundedRatio: 0, missingSections: [], prunedBlocks: 0, source: 'aragon' },
        })}
      />,
    );

    const row = screen.getByRole('option');
    expect(within(row).getByText('—')).toBeInTheDocument();
    expect(within(row).queryByText('0%')).toBeNull();
  });

  it('★§23.3.8：stance 不只靠颜色——四种结论都有文字徽章', () => {
    for (const stance of ['buy', 'hold', 'sell', 'watch'] as const) {
      const { unmount } = render(<ReportLibraryRow item={makeItem({}, { stance })} />);
      expect(within(screen.getByRole('option')).getByText(copy.report.stance[stance])).toBeInTheDocument();
      unmount();
    }
  });

  it('★AC-147/§23.5.4：损坏的正文与临时版各有一枚文字徽章，不靠颜色区分', () => {
    render(<ReportLibraryRow item={makeItem({ integrity: 'corrupt' }, { provisional: true })} />);

    const row = screen.getByRole('option');
    expect(within(row).getByText(copy.library.integrityCorrupt)).toBeInTheDocument();
    expect(within(row).getByText(copy.report.provisional)).toBeInTheDocument();
  });

  it('★缺陷 1：行内有一个可访问名含「分享」的按钮（落地页承诺的入口）', () => {
    render(<ReportLibraryRow item={makeItem()} />);

    const row = screen.getByRole('option');
    const share = within(row).getByRole('button', { name: /分享/ });
    expect(share).toBeInTheDocument();
    // 行本身仍然是"点行 = 打开报告"（分享按钮不劫持整行链接）。
    expect(within(row).getByRole('link')).toHaveAttribute('href', libraryHref(SYMBOL, REPORT_ID));
  });

  it('★缺陷 1：回收站的行没有分享按钮（那里的动作只剩「恢复」）', () => {
    render(<ReportLibraryRow item={makeItem()} trash />);
    expect(screen.queryByRole('button', { name: /分享/ })).toBeNull();
  });

  it('★缺陷 3：降级不必靠百分比解释——徽标带成因 title，且不含「接地率」', () => {
    render(
      <ReportLibraryRow
        item={makeItem({}, {
          status: 'degraded',
          groundedRatio: 0.9983,
          quality: {
            groundedRatio: 0.9983,
            missingSections: [],
            prunedBlocks: 0,
            source: 'aragon',
            grounding: {
              factClaims: 602,
              factMissing: 1,
              totalMissing: 1,
              distinctMissing: 1,
              distinctClaims: 602,
              sampledBlocks: 0,
              sampledValues: 0,
              projectionClaims: 0,
              derivedClaims: 0,
              identifierClaims: 0,
              skipped: null,
              samples: [],
              rules: 'claims-v3',
            },
            degradeReasons: ['clamped_fields'],
          },
        })}
      />,
    );

    const row = screen.getByRole('option');
    // 601/602 印成 99.8%，不是 100%（唯一取整实现）。
    expect(within(row).getByText('99.8%')).toBeInTheDocument();
    const degrade = within(row).getByRole('button', { name: /降级：/ });
    expect(degrade.getAttribute('aria-label')).toContain(degradeCodeLabel('clamped_fields'));
  });
});

/**
 * ★审计缺陷 3（analysis §7.3 / 方案 B′-1）：失败生成的临时版必须**有出口**。
 *
 * 三条断言各对一处抱怨：
 *
 * 1. 行内出现「重试」与「删除这一版」（`runErrors.ts` 早就声明了 `retry`，只是没接出来）；
 * 2. 临时版**不印 `v{n}`**（失败说明书占着版本号是服务端语义，但列表上不该把它读成"有一版"）；
 * 3. 正式版的行一个字都不许变（星标位照旧，没有重试/删除）—— 这是防回归的那一半。
 */
describe('ReportLibraryRow · 临时版的恢复出口（缺陷 3 / B′-1）', () => {
  it('★缺陷 3：临时版行渲染「重试」与「删除这一版」，点击把整条 item 交给调用方', async () => {
    const onRetry = vi.fn();
    const onDeleteProvisional = vi.fn();
    const item = makeItem({}, { provisional: true, status: 'provisional', version: 14 });

    render(<ReportLibraryRow item={item} onRetry={onRetry} onDeleteProvisional={onDeleteProvisional} />);

    const row = screen.getByRole('option');
    await userEvent.click(within(row).getByRole('button', { name: copyLibraryRecovery.actions.retry }));
    expect(onRetry).toHaveBeenCalledWith(item);

    await userEvent.click(within(row).getByRole('button', { name: copyLibraryRecovery.actions.deleteProvisional }));
    expect(onDeleteProvisional).toHaveBeenCalledWith(item);
  });

  it('★缺陷 3：临时版行不印 v14，改说「生成失败」（版本号空洞只改展示，不改语义）', () => {
    render(
      <ReportLibraryRow item={makeItem({}, { provisional: true, status: 'provisional', version: 14 })} onRetry={() => {}} />,
    );

    const row = screen.getByRole('option');
    expect(within(row).queryByText('v14')).toBeNull();
    expect(within(row).getByText(copyLibraryRecovery.incompleteVersion)).toBeInTheDocument();
    // 临时版徽章仍在（它说的是"这份东西是什么"，与版本位说的是"它没有版本号"互补）。
    expect(within(row).getByText(copy.report.provisional)).toBeInTheDocument();
  });

  it('★缺陷 3 回归：正式版的行照旧——有星标、没有重试/删除', () => {
    render(
      <ReportLibraryRow
        item={makeItem()}
        onToggleStar={vi.fn()}
        onRetry={() => {}}
        onDeleteProvisional={() => {}}
      />,
    );

    const row = screen.getByRole('option');
    expect(within(row).getByText('v12')).toBeInTheDocument();
    expect(within(row).getByRole('button', { name: copy.library.actions.star })).toBeInTheDocument();
    expect(within(row).queryByRole('button', { name: copyLibraryRecovery.actions.retry })).toBeNull();
    expect(within(row).queryByRole('button', { name: copyLibraryRecovery.actions.deleteProvisional })).toBeNull();
  });

  it('★缺陷 3：没有 `canManage` 的主体看不到这两个动作（与恢复同一口径）', () => {
    render(
      <ReportLibraryRow
        item={makeItem({}, { provisional: true, status: 'provisional' })}
        canManage={false}
        onRetry={() => {}}
        onDeleteProvisional={() => {}}
      />,
    );

    expect(screen.queryByRole('button', { name: copyLibraryRecovery.actions.retry })).toBeNull();
    expect(screen.queryByRole('button', { name: copyLibraryRecovery.actions.deleteProvisional })).toBeNull();
  });
});

/**
 * ★缺陷 1：行的可访问名必须挂在**唯一可聚焦元素**上，且字段之间有分隔、
 * 并包含评级。
 *
 * 生产实测的坏形态是 `NVIDIA Corp.NVDA中性…v163 天前100%降级` ——
 * 名字由 `<a>` 内部 7 段裸文本拼接而来（行内间隙只来自 flex `gap`，不产生字符），
 * 于是 `v16` + `3 天前` 被连读成 `v163 天前`。三条断言正好各守一个失败原因。
 */
describe('ReportLibraryRow · 可访问名（缺陷 1）', () => {
  it('★缺陷 1：可聚焦的链接是可访问名的持有者（aria-label 不再挂在不可聚焦的容器上）', () => {
    render(<ReportLibraryRow item={makeItem()} />);

    const row = screen.getByRole('option');
    const link = within(row).getByRole('link');
    const label = link.getAttribute('aria-label');
    expect(label).toBeTruthy();
    // 外层容器不再自带一个会和链接打架的名字。
    expect(row.getAttribute('aria-label')).toBeNull();
  });

  it('★缺陷 1：名字不粘连——不出现 Corp.NVDA 与 v<n><n> 天前 这类串接', () => {
    render(<ReportLibraryRow item={makeItem()} />);
    const label = within(screen.getByRole('option')).getByRole('link').getAttribute('aria-label') ?? '';

    expect(label).not.toMatch(/Corp\.\S/);
    expect(label).not.toMatch(/v\d+ ?\d+ ?天前/);
    // 版本与相对时间之间有标点分隔（它们是两个字段，不是一段话）。
    expect(label).toMatch(/v12，/);
  });

  it('★缺陷 1：名字里说得出评级（stance 是视觉上最醒目的语义）', () => {
    render(<ReportLibraryRow item={makeItem({}, { stance: 'sell' })} />);
    const label = within(screen.getByRole('option')).getByRole('link').getAttribute('aria-label') ?? '';

    expect(label).toContain(copy.report.stance.sell);
  });
});

describe('ReportLibraryRow · 回收站模式（AC-150）', () => {
  it('★AC-150：回收站的行只有「恢复」，没有星标按钮（也没有"永久删除"）', async () => {
    const onRestore = vi.fn();
    const item = makeItem({ deletedAt: new Date(Date.now() - 5 * 86_400_000).toISOString() });

    render(<ReportLibraryRow item={item} trash trashRetentionDays={30} onRestore={onRestore} />);

    const restore = screen.getByRole('button', { name: copy.library.actions.restore });
    expect(screen.queryByRole('button', { name: copy.library.actions.star })).toBeNull();
    expect(screen.queryByRole('button', { name: copy.library.actions.unstar })).toBeNull();

    await userEvent.click(restore);
    expect(onRestore).toHaveBeenCalledTimes(1);
    expect(onRestore).toHaveBeenCalledWith(item);
  });

  it('★AC-150：剩余天数由 deletedAt 算（假时钟），文案取自唯一实现', () => {
    vi.useFakeTimers();
    try {
      vi.setSystemTime(new Date('2026-02-10T12:00:00.000Z'));
      // 5 天前删除、保留 30 天 ⇒ 还剩 25 天。
      const item = makeItem({ deletedAt: '2026-02-05T12:00:00.000Z' });
      render(<ReportLibraryRow item={item} trash trashRetentionDays={30} />);

      expect(
        screen.getByText(copy.library.trashDaysLeft.replace('{days}', '25')),
      ).toBeInTheDocument();
    } finally {
      vi.useRealTimers();
    }
  });
});

describe('ReportLibraryRow · 星标', () => {
  it('★aria-pressed 反映 pinned；点击把整条 item 交给调用方（不自己写）', async () => {
    const onToggleStar = vi.fn();
    const item = makeItem();

    const first = render(<ReportLibraryRow item={item} onToggleStar={onToggleStar} />);
    const star = screen.getByRole('button', { name: copy.library.actions.star });
    expect(star).toHaveAttribute('aria-pressed', 'false');
    await userEvent.click(star);
    expect(onToggleStar).toHaveBeenCalledTimes(1);
    expect(onToggleStar).toHaveBeenCalledWith(item);
    first.unmount();

    render(<ReportLibraryRow item={makeItem({}, { pinned: true })} onToggleStar={vi.fn()} />);
    const unstar = screen.getByRole('button', { name: copy.library.actions.unstar });
    expect(unstar).toHaveAttribute('aria-pressed', 'true');
  });
});

/* ── 列表的用例（AC-137 / AC-150）────────────────────────────────────────── */

/**
 * `ReportLibraryClient` 只认两样外部世界：`next/navigation` 与 `globalThis.fetch`。
 * 前者用 `vi.mock` 给一个可改写的 `searchParams`（`?scope=` / `?q=` 就是这样进来的），
 * 后者逐条 stub —— 这里没有网络，也**不允许**有（断言之一就是"没发请求"）。
 */
const nav = vi.hoisted(() => ({ search: '', replace: vi.fn() }));

vi.mock('next/navigation', () => ({
  useRouter: () => ({
    replace: nav.replace,
    push: vi.fn(),
    refresh: vi.fn(),
    prefetch: vi.fn(),
    back: vi.fn(),
    forward: vi.fn(),
  }),
  useSearchParams: () => new URLSearchParams(nav.search),
}));

const fetchMock = vi.fn<typeof fetch>();

function jsonResponse(body: unknown, status = 200): Response {
  return {
    ok: status >= 200 && status < 300,
    status,
    json: async () => body,
    text: async () => JSON.stringify(body),
  } as unknown as Response;
}

function renderClient(props: Partial<ReportLibraryClientProps> = {}) {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false, gcTime: 0 }, mutations: { retry: false } },
  });
  const view = render(
    <QueryClientProvider client={client}>
      <ReportLibraryClient
        initialData={makeLibraryResponse([makeItem()])}
        initialDataUpdatedAt={Date.now()}
        initialScope="all"
        enabled
        trashRetentionDays={30}
        {...props}
      />
    </QueryClientProvider>,
  );
  return { ...view, client };
}

/** 记录每次请求的 URL（`api.reportLibrary()` 拼出来的形状是 `/api/v1/reports?...`）。 */
function requestedUrls(): string[] {
  return fetchMock.mock.calls.map(([input]) => String(input));
}

beforeEach(() => {
  nav.search = '';
  nav.replace.mockReset();
  fetchMock.mockReset();
  // 默认：任何"不该发出"的请求都拿到一个合法的空库，而不是 reject —— 让失败原因只是断言，不是噪声。
  fetchMock.mockImplementation(async () => jsonResponse(makeLibraryResponse([])));
  vi.stubGlobal('fetch', fetchMock);
});

afterEach(() => {
  vi.unstubAllGlobals();
});

describe('ReportLibraryClient · 列表（AC-137）', () => {
  it('★AC-137：按日分组 + aria-live 播报"已加载 N 份"', () => {
    const today = new Date().toISOString();
    const twoDaysAgo = new Date(Date.now() - 2 * 86_400_000).toISOString();
    renderClient({
      initialData: makeLibraryResponse([
        makeItem({}, { id: 'a'.repeat(32), generatedAt: today }),
        makeItem({}, { id: 'b'.repeat(32), generatedAt: twoDaysAgo }),
      ]),
    });

    expect(screen.getByRole('listbox', { name: copy.library.title })).toBeInTheDocument();
    expect(screen.getAllByRole('option')).toHaveLength(2);
    expect(screen.getByRole('heading', { level: 2, name: copy.library.groups.today })).toBeInTheDocument();
    expect(screen.getByRole('heading', { level: 2, name: copy.library.groups.thisWeek })).toBeInTheDocument();

    // 列表刷新对读屏用户不能是"什么都没发生"（§23.3.8 第 3 条）。
    const live = screen.getByText(copy.library.loaded.replace('{count}', '2'));
    expect(live).toHaveAttribute('aria-live', 'polite');
  });

  it('★§23.3.8：空库说的是「还没有生成的报告」，不是「没有匹配」', () => {
    renderClient({ initialData: makeLibraryResponse([]) });

    expect(screen.getByText(copy.library.empty)).toBeInTheDocument();
    expect(screen.getByText(copy.library.emptyBody)).toBeInTheDocument();
    expect(screen.queryByText(copy.library.emptySearch)).toBeNull();
    expect(screen.queryByRole('listbox')).toBeNull();
  });

  it('★AC-137：搜不到时是另一句话（`q` 进 URL，空库与空搜索结果不共用文案）', () => {
    nav.search = 'q=zzz';
    renderClient({ initialQuery: 'zzz', initialData: makeLibraryResponse([]) });

    expect(screen.getByText(copy.library.emptySearch)).toBeInTheDocument();
    expect(screen.getByText(copy.library.emptySearchBody)).toBeInTheDocument();
    expect(screen.queryByText(copy.library.empty)).toBeNull();
  });

  it('★AC-150：scope=trash 才出现回收站提示，行上是「恢复」而不是星标', () => {
    nav.search = 'scope=trash';
    const deleted = makeItem({ deletedAt: new Date(Date.now() - 3 * 86_400_000).toISOString() });
    renderClient({ initialScope: 'trash', initialData: makeLibraryResponse([deleted]) });

    expect(
      screen.getByText(`${copy.library.trashNotice}。${copy.library.trashNoticePurge}。`),
    ).toBeInTheDocument();
    // 非回收站那一句键位提示不该同时存在（两条分支是互斥的）。
    expect(screen.queryByText(copy.library.keys)).toBeNull();

    expect(screen.getByRole('button', { name: copy.library.actions.restore })).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: copy.library.actions.star })).toBeNull();
  });

  it('★后端不支持时说实话，且不画一个空列表（`enabled=false`）', () => {
    renderClient({ enabled: false });

    expect(screen.getByText(copy.library.needsNewerBackend)).toBeInTheDocument();
    expect(screen.queryByRole('listbox')).toBeNull();
  });
});

/**
 * ★缺陷 2：空态文案必须按 scope 分开，且空态要有**恢复出口**。
 *
 * 旧实现在 `?scope=archived`（无关键词）时落到 `copy.library.empty`——
 * 「还没有生成的报告」。对一位有 22 份报告的用户，这句话与事实相反：
 * 他筛的是一个空集合，不是从没生成过。
 */
describe('ReportLibraryClient · 空态文案与出口（缺陷 2）', () => {
  it('★缺陷 2：归档为空时不得说「还没有生成的报告」', () => {
    nav.search = 'scope=archived';
    renderClient({ initialScope: 'archived', initialData: makeLibraryResponse([]) });

    expect(screen.getByText(copyLibraryStates.emptyArchived)).toBeInTheDocument();
    expect(screen.queryByText(copy.library.empty)).toBeNull();
  });

  it('★缺陷 2：星标为空时同理（两句都不复用「还没有生成的报告」）', () => {
    nav.search = 'scope=starred';
    renderClient({ initialScope: 'starred', initialData: makeLibraryResponse([]) });

    expect(screen.getByText(copyLibraryStates.emptyStarred)).toBeInTheDocument();
    expect(screen.queryByText(copy.library.empty)).toBeNull();
  });

  it('★缺陷 2：空态提供「清除筛选」出口，点它之后回到全部版本', async () => {
    nav.search = 'scope=archived';
    renderClient({ initialScope: 'archived', initialData: makeLibraryResponse([]) });

    const clear = screen.getByRole('button', { name: /清除筛选/ });
    await userEvent.click(clear);
    // 回落到默认 scope（URL 里不再带 `scope=archived`）。
    expect(nav.replace.mock.calls.at(-1)?.[0]).toBe('/reports');
  });

  it('★缺陷 2：真的没有报告时仍说「还没有生成的报告」（`all` 分支不能被改坏）', () => {
    renderClient({ initialData: makeLibraryResponse([]) });
    expect(screen.getByText(copy.library.empty)).toBeInTheDocument();
    // 全部版本本来就没有可清除的筛选，不该出现这条按钮。
    expect(screen.queryByRole('button', { name: /清除筛选/ })).toBeNull();
  });
});

/**
 * ★缺陷 4：`P` 星标只对 `canCurate` 的主体生效，但**没有权限时必须说话**。
 *
 * 生产实测：游客点选一行后连按两次 `P`，计数 `0 → 0`、innerText 长度不变、
 * 截图逐字节相同。同页相邻的 `E` 会弹升级对话框，`P` 却绝对静默——
 * 于是用户无法区分「我没选中」与「功能坏了」。
 */
describe('ReportLibraryClient · P 键无权限要说话（缺陷 4）', () => {
  it('★缺陷 4：canCurate=false 时按 P 给出提示，而不是静默', async () => {
    // `notify.info` 内部走的是 `toast(message)`（不是 `toast.info`），所以 spy 必须
    // 挂在这一层——否则用例会「通过」于一个根本不存在的调用路径。
    const { notify } = await import('@/components/ui/Toast');
    // `notify.info` 的返回类型来自 sonner（`string | number`），所以桩要返回一个 id。
    const spy = vi.spyOn(notify, 'info').mockImplementation(() => 0);
    try {
      renderClient({
        initialData: makeLibraryResponse([makeItem({}, { canCurate: false })]),
      });

      await userEvent.keyboard('p');
      expect(spy).toHaveBeenCalledWith(copyLibraryStates.starRequiresCurator);
    } finally {
      spy.mockRestore();
    }
  });

  /**
   * `Delete 归档` 与 `P 星标` 是**同型**静默门（analysis §13.3）：旧实现在
   * `canManage === false` 时同样静默 `break`。修了 `P` 而不修它，等于让这两个键
   * 继续「按了没反应」，所以这里也钉一条。
   */
  it('★缺陷 4：canManage=false 时按 Delete 给出提示，而不是静默归档', async () => {
    const { notify } = await import('@/components/ui/Toast');
    const spy = vi.spyOn(notify, 'info').mockImplementation(() => 0);
    try {
      renderClient({
        initialData: makeLibraryResponse([makeItem({}, { canManage: false })]),
      });

      await userEvent.keyboard('{Delete}');
      expect(spy).toHaveBeenCalledWith(copyLibraryStates.archiveRequiresManage);
    } finally {
      spy.mockRestore();
    }
  });

  it('★缺陷 4：页脚按能力拼装——无 canCurate 时给 P 星标加注「需管理员」', () => {
    renderClient({
      initialData: makeLibraryResponse([makeItem({}, { canCurate: false, canManage: false })]),
    });

    const footer = screen.getByText(/↑↓ 选择/);
    expect(footer).toHaveTextContent(copyLibraryStates.keysNeedsCurator);
    expect(footer).toHaveTextContent(copyLibraryStates.keysNeedsManage);
  });

  it('★缺陷 4：有 canCurate 时页脚不加注（不把能力说小）', () => {
    renderClient({ initialData: makeLibraryResponse([makeItem()]) });
    const footer = screen.getByText(/↑↓ 选择/);
    expect(footer).not.toHaveTextContent(copyLibraryStates.keysNeedsCurator);
  });
});

describe('ReportLibraryClient · 首屏不重复请求（★P2-10 / AC-137）', () => {
  it('★P2-10：带 initialDataUpdatedAt ⇒ 挂载后不再发 `/reports`', async () => {
    renderClient({ initialData: makeLibraryResponse([makeItem()]), initialDataUpdatedAt: Date.now() });

    // 给 TanStack 的 mount effect 与任何后续调度一个机会：该发的话，就在这段时间里发。
    await act(async () => {
      await new Promise((resolve) => setTimeout(resolve, 30));
    });

    expect(requestedUrls().filter((url) => url.includes('/reports'))).toEqual([]);
    // 首屏那一页确实被用上了（否则上面那条空数组可能只是"列表根本没渲染"）。
    expect(screen.getAllByRole('option')).toHaveLength(1);
  });

  it('★P2-10 反面样本（同一个 bug 的现场）：initialDataUpdatedAt=0 时挂载立刻重发一次', async () => {
    // 这正是漏传 `initialDataUpdatedAt` 的后果：TanStack 把 initialData 当作"无限陈旧"。
    renderClient({ initialData: makeLibraryResponse([makeItem()]), initialDataUpdatedAt: 0 });

    await waitFor(() => {
      expect(requestedUrls().some((url) => url.includes('/reports?scope=all'))).toBe(true);
    });
  });

  it('★P2-10 反面样本：没有 initialData（scope 与 initialScope 不同）时请求确实会发出', async () => {
    nav.search = 'scope=starred';
    renderClient({ initialScope: 'all', initialData: makeLibraryResponse([makeItem()]) });

    await waitFor(() => {
      expect(requestedUrls().some((url) => url.includes('/reports?scope=starred'))).toBe(true);
    });
  });
});

describe('ReportLibraryClient · 三个非常态（§23.3.8 第 4 条之外的骨架与错误）', () => {
  it('★pending 时是骨架而不是空列表（组件没有 test id，所以按 Skeleton 的 class 数）', async () => {
    // 永不 resolve：查询停在 pending，且不会有第二次请求打扰断言。
    fetchMock.mockImplementation(() => new Promise<Response>(() => {}));
    // scope 与 initialScope 不同 ⇒ 组件不把 initialData 交给查询 ⇒ 首帧是 pending。
    nav.search = 'scope=starred';
    const { container } = renderClient({ initialScope: 'all' });

    await waitFor(() => expect(fetchMock).toHaveBeenCalled());
    expect(screen.queryByRole('listbox')).toBeNull();
    expect(screen.queryByText(copy.library.allLoaded)).toBeNull();
    // `Skeleton` 只带 class（`aria-hidden` + `animate-pulse`），没有 test id ⇒ 按唯一 class 计数。
    expect(container.querySelectorAll('.animate-pulse')).toHaveLength(6);
  });

  it('★HTTP 500 ⇒ 错误卡片带「重试」，点了会真的再请求一次', async () => {
    fetchMock.mockImplementation(async () =>
      jsonResponse(
        { error: { code: 'internal_error', message: '服务端出错了', requestId: 'req-42', detail: {} } },
        500,
      ),
    );
    nav.search = 'scope=starred';
    renderClient({ initialScope: 'all' });

    expect(await screen.findByText('服务端出错了')).toBeInTheDocument();
    expect(screen.getByText(new RegExp(`req-42`))).toBeInTheDocument();

    const retry = screen.getByRole('button', { name: copy.library.retry });
    const before = fetchMock.mock.calls.length;
    await userEvent.click(retry);
    await waitFor(() => expect(fetchMock.mock.calls.length).toBeGreaterThan(before));
    expect(screen.queryByRole('listbox')).toBeNull();
  });
});
