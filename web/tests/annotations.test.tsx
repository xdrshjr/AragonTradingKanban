import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';

import { act, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, describe, expect, it, vi } from 'vitest';

import {
  AnnotationDock,
  type AnnotationDockProps,
  type AnnotationItem,
} from '@/components/report/annotations/AnnotationDock';

/**
 * WP annotations 的前端验收面（`annotations-api` + `annotation-dock` 契约）：
 *
 * 1. 渲染：列表按 `GET /api/v1/reports/{reportId}/annotations` 返回的形状显示 note / bookmark；
 * 2. 增删改：note 与 bookmark 的新建、正文编辑（PATCH）、删除（DELETE）；
 * 3. 越权态：guest 401 与跨对象 404 **不渲染任何东西**（仅本人可见），
 *    而对已加载条目做 PATCH/DELETE 收到 404 时显示"无法访问"且不崩；
 * 4. 跳块：点书签（或任一条目的块锚点）调用 `onJumpToBlock(blockId)`；
 * 5. 懒加载：`ReportPanel` 用 `next/dynamic` 引入 `AnnotationDock`，不是静态 import，
 *    props 名称与类型与契约逐字一致。
 */

const ROOT = resolve(__dirname, '..');
const source = (relative: string) => readFileSync(resolve(ROOT, relative), 'utf8');

type FetchInput = RequestInfo | URL;

interface Recorded {
  url: string;
  method: string;
  body: unknown;
}

const jsonResponse = (body: unknown, status = 200): Response =>
  ({
    ok: status >= 200 && status < 300,
    status,
    json: async () => body,
    text: async () => JSON.stringify(body),
  }) as unknown as Response;

const errorResponse = (status: number, code: string, detail: Record<string, unknown> = {}): Response =>
  jsonResponse(
    { error: { code, message: 'x', requestId: '-', detail } },
    status,
  );

const recordCall = (input: FetchInput, init?: RequestInit): Recorded => ({
  url: typeof input === 'string' ? input : input instanceof URL ? input.toString() : String(input),
  method: (init?.method ?? 'GET').toUpperCase(),
  body: init?.body ? JSON.parse(String(init.body)) : undefined,
});

const NOTE: AnnotationItem = {
  id: 'ann_note_1',
  reportId: 'rp_1',
  blockId: 'business#2',
  kind: 'note',
  quote: '直营占比提升带来吨价上行。',
  body: '毛利率能否延续是关键。',
  createdAt: '2026-02-10T09:00:00Z',
};

const BOOKMARK: AnnotationItem = {
  id: 'ann_bm_1',
  reportId: 'rp_1',
  blockId: 'valuation#0',
  kind: 'bookmark',
  quote: null,
  body: null,
  createdAt: '2026-02-10T09:01:00Z',
};

function installFetch(handler: (call: Recorded) => Response) {
  const calls: Recorded[] = [];
  const mock = vi.fn(async (input: FetchInput, init?: RequestInit) => {
    const recorded = recordCall(input, init);
    calls.push(recorded);
    return handler(recorded);
  });
  vi.stubGlobal('fetch', mock);
  return { calls, mock };
}

function renderDock(props: Partial<AnnotationDockProps> = {}) {
  const onJumpToBlock = vi.fn();
  const view = render(
    <AnnotationDock
      reportId={props.reportId ?? 'rp_1'}
      activeBlockId={props.activeBlockId ?? null}
      onJumpToBlock={props.onJumpToBlock ?? onJumpToBlock}
    />,
  );
  return { view, onJumpToBlock };
}

afterEach(() => {
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

/* ── ①② 渲染与增删改 ─────────────────────────────────────────────────────── */

describe('AnnotationDock 渲染与增删改', () => {
  it('GET 列表 → 渲染 note 与 bookmark，数量与正文正确，请求走真实接口路径', async () => {
    const { calls } = installFetch((call) => {
      if (call.method === 'GET') return jsonResponse({ items: [NOTE, BOOKMARK] });
      return jsonResponse({ error: { code: 'unexpected', message: 'x', requestId: '-', detail: {} } }, 500);
    });
    renderDock();

    const dock = await screen.findByTestId('annotation-dock');
    expect(within(dock).getByTestId('annotation-count')).toHaveTextContent('2 条');
    expect(screen.getByTestId(`annotation-body-${NOTE.id}`)).toHaveTextContent('毛利率能否延续是关键。');
    expect(screen.getByTestId(`annotation-body-${BOOKMARK.id}`)).toHaveTextContent('书签');

    const listCall = calls.find((call) => call.method === 'GET');
    expect(listCall?.url).toContain('/api/v1/reports/rp_1/annotations');
  });

  it('没有活跃块且列表为空时不渲染任何东西（不占版面）', async () => {
    const { calls } = installFetch((call) => {
      if (call.method === 'GET') return jsonResponse({ items: [] });
      return errorResponse(500, 'unexpected');
    });
    const { view } = renderDock();
    await waitFor(() => expect(calls.length).toBeGreaterThan(0));
    await act(async () => {
      await new Promise((done) => setTimeout(done, 0));
    });
    expect(view.container.firstChild).toBeNull();
  });

  it('新增 note：POST {blockId, kind:"note", body}，返回项追加到列表', async () => {
    const user = userEvent.setup();
    const created: AnnotationItem = { ...NOTE, id: 'ann_note_2', body: '新写的一条批注' };
    const { calls } = installFetch((call) => {
      if (call.method === 'GET') return jsonResponse({ items: [] });
      if (call.method === 'POST') return jsonResponse(created, 201);
      return errorResponse(500, 'unexpected');
    });
    renderDock({ activeBlockId: 'business#2' });

    await user.click(await screen.findByTestId('annotation-add-note'));
    await user.type(screen.getByTestId('annotation-draft'), '新写的一条批注');
    await user.click(screen.getByTestId('annotation-save'));

    await screen.findByTestId(`annotation-body-${created.id}`);
    const post = calls.find((call) => call.method === 'POST');
    expect(post?.url).toContain('/api/v1/reports/rp_1/annotations');
    expect(post?.body).toEqual({ blockId: 'business#2', kind: 'note', body: '新写的一条批注' });
  });

  it('新增 bookmark：POST kind:"bookmark"，点书签调用 onJumpToBlock(blockId)', async () => {
    const user = userEvent.setup();
    const created: AnnotationItem = { ...BOOKMARK, id: 'ann_bm_2', blockId: 'business#2' };
    const { calls } = installFetch((call) => {
      if (call.method === 'GET') return jsonResponse({ items: [] });
      if (call.method === 'POST') return jsonResponse(created, 201);
      return errorResponse(500, 'unexpected');
    });
    const { onJumpToBlock } = renderDock({ activeBlockId: 'business#2' });

    await user.click(await screen.findByTestId('annotation-add-bookmark'));
    await screen.findByTestId(`annotation-jump-${created.id}`);
    const post = calls.find((call) => call.method === 'POST');
    expect(post?.body).toEqual({ blockId: 'business#2', kind: 'bookmark' });

    await user.click(screen.getByTestId(`annotation-jump-${created.id}`));
    expect(onJumpToBlock).toHaveBeenCalledWith('business#2');
  });

  it('点列表里的书签（已存在）也会跳块', async () => {
    const user = userEvent.setup();
    installFetch((_call) => jsonResponse({ items: [BOOKMARK] }));
    const { onJumpToBlock } = renderDock();
    await user.click(await screen.findByTestId(`annotation-jump-${BOOKMARK.id}`));
    expect(onJumpToBlock).toHaveBeenCalledWith(BOOKMARK.blockId);
  });

  it('编辑 note：PATCH /api/v1/annotations/{id} body {body}，列表就地更新', async () => {
    const user = userEvent.setup();
    const updated: AnnotationItem = { ...NOTE, body: '改写后的批注' };
    const { calls } = installFetch((call) => {
      if (call.method === 'GET') return jsonResponse({ items: [NOTE] });
      if (call.method === 'PATCH') return jsonResponse(updated);
      return errorResponse(500, 'unexpected');
    });
    renderDock();

    await user.click(await screen.findByTestId(`annotation-edit-${NOTE.id}`));
    const draft = screen.getByTestId(`annotation-edit-draft-${NOTE.id}`);
    await user.clear(draft);
    await user.type(draft, '改写后的批注');
    await user.click(screen.getByTestId(`annotation-edit-save-${NOTE.id}`));

    await waitFor(() => {
      expect(screen.getByTestId(`annotation-body-${NOTE.id}`)).toHaveTextContent('改写后的批注');
    });
    const patch = calls.find((call) => call.method === 'PATCH');
    expect(patch?.url).toContain(`/api/v1/annotations/${NOTE.id}`);
    expect(patch?.body).toEqual({ body: '改写后的批注' });
  });

  it('删除：DELETE /api/v1/annotations/{id}（204）后条目消失', async () => {
    const user = userEvent.setup();
    const { calls } = installFetch((call) => {
      if (call.method === 'GET') return jsonResponse({ items: [NOTE, BOOKMARK] });
      if (call.method === 'DELETE') return jsonResponse(undefined, 204);
      return errorResponse(500, 'unexpected');
    });
    renderDock({ activeBlockId: 'business#2' });

    await user.click(await screen.findByTestId(`annotation-delete-${NOTE.id}`));
    await waitFor(() => {
      expect(screen.queryByTestId(`annotation-body-${NOTE.id}`)).not.toBeInTheDocument();
    });
    expect(screen.getByTestId(`annotation-body-${BOOKMARK.id}`)).toBeInTheDocument();
    const del = calls.find((call) => call.method === 'DELETE');
    expect(del?.url).toContain(`/api/v1/annotations/${NOTE.id}`);
  });

  it('形状不合法的条目被丢弃（缺字段/未知 kind 不会让整块 UI 崩）', async () => {
    installFetch(() =>
      jsonResponse({
        items: [
          NOTE,
          { id: 'ann_bad', reportId: 'rp_1', blockId: 'x#1', kind: 'sticker' },
          { id: 'ann_bad2' },
          null,
        ],
      }),
    );
    renderDock();
    await screen.findByTestId('annotation-dock');
    expect(screen.getByTestId('annotation-count')).toHaveTextContent('1 条');
  });
});

/* ── ③ 越权态：仅本人可见 ─────────────────────────────────────────────────── */

describe('越权态（仅本人可见，guest 401 / 跨对象 404 不泄露存在性）', () => {
  it('guest 401 → 不渲染任何东西', async () => {
    const { calls } = installFetch(() => errorResponse(401, 'unauthorized', { reason: 'no_session' }));
    const { view } = renderDock();
    await waitFor(() => expect(calls.length).toBeGreaterThan(0));
    await act(async () => {
      await new Promise((done) => setTimeout(done, 0));
    });
    expect(view.container.firstChild).toBeNull();
    expect(screen.queryByTestId('annotation-dock')).not.toBeInTheDocument();
  });

  it('跨对象 404（报告不是我的 / 批注不存在）→ 同样不渲染任何东西', async () => {
    const { calls } = installFetch(() => errorResponse(404, 'report_not_found'));
    const { view } = renderDock({ activeBlockId: 'secret#0' });
    await waitFor(() => expect(calls.length).toBeGreaterThan(0));
    await act(async () => {
      await new Promise((done) => setTimeout(done, 0));
    });
    expect(view.container.firstChild).toBeNull();
  });

  it('对已加载条目的 DELETE 收到 404 → 显示"无法访问"且不崩、条目仍在', async () => {
    const user = userEvent.setup();
    installFetch((call) => {
      if (call.method === 'GET') return jsonResponse({ items: [NOTE] });
      if (call.method === 'DELETE') return jsonResponse({ error: { code: 'not_found', message: 'x', requestId: '-', detail: {} } }, 404);
      return errorResponse(500, 'unexpected');
    });
    renderDock();
    await user.click(await screen.findByTestId(`annotation-delete-${NOTE.id}`));
    await waitFor(() => {
      expect(screen.getByTestId('annotation-error')).toHaveTextContent('无法访问该批注');
    });
    expect(screen.getByTestId(`annotation-body-${NOTE.id}`)).toBeInTheDocument();
  });

  it('服务端 400 校验信息原样展示（不是笼统的失败）', async () => {
    const user = userEvent.setup();
    installFetch((call) => {
      if (call.method === 'GET') return jsonResponse({ items: [] });
      if (call.method === 'POST') {
        return jsonResponse(
          { error: { code: 'bad_request', message: '笔记必须包含正文', requestId: '-', detail: {} } },
          400,
        );
      }
      return errorResponse(500, 'unexpected');
    });
    renderDock({ activeBlockId: 'business#2' });
    await user.click(await screen.findByTestId('annotation-add-note'));
    await user.type(screen.getByTestId('annotation-draft'), '正文');
    await user.click(screen.getByTestId('annotation-save'));
    await waitFor(() => {
      expect(screen.getByTestId('annotation-error')).toHaveTextContent('笔记必须包含正文');
    });
  });

  it('编辑途中 PATCH 收到 404（别人的批注）→ 显示"无法访问"且正文保持原值', async () => {
    const user = userEvent.setup();
    installFetch((call) => {
      if (call.method === 'GET') return jsonResponse({ items: [NOTE] });
      if (call.method === 'PATCH') return errorResponse(404, 'not_found');
      return errorResponse(500, 'unexpected');
    });
    renderDock();

    await user.click(await screen.findByTestId(`annotation-edit-${NOTE.id}`));
    const draft = screen.getByTestId(`annotation-edit-draft-${NOTE.id}`);
    await user.clear(draft);
    await user.type(draft, '篡改别人的批注');
    await user.click(screen.getByTestId(`annotation-edit-save-${NOTE.id}`));

    await waitFor(() => {
      expect(screen.getByTestId('annotation-error')).toHaveTextContent('无法访问该批注');
    });
    // 失败不改本地状态：草稿还在编辑器里，列表行没有被悄悄改写。
    expect(draft).toHaveValue('篡改别人的批注');
    expect(screen.queryByTestId(`annotation-body-${NOTE.id}`)).not.toBeInTheDocument();
  });

  it('保存时会话过期（POST 401）→ 显示"无法访问"且草稿不丢、条目不被追加', async () => {
    const user = userEvent.setup();
    const { calls } = installFetch((call) => {
      if (call.method === 'GET') return jsonResponse({ items: [] });
      if (call.method === 'POST') return errorResponse(401, 'unauthorized', { reason: 'no_session' });
      return errorResponse(500, 'unexpected');
    });
    renderDock({ activeBlockId: 'business#2' });

    await user.click(await screen.findByTestId('annotation-add-note'));
    await user.type(screen.getByTestId('annotation-draft'), '写了一半');
    await user.click(screen.getByTestId('annotation-save'));

    await waitFor(() => {
      expect(screen.getByTestId('annotation-error')).toHaveTextContent('无法访问该批注');
    });
    expect(screen.getByTestId('annotation-draft')).toHaveValue('写了一半');
    expect(screen.getByTestId('annotation-count')).toHaveTextContent('0 条');
    expect(calls.filter((call) => call.method === 'POST')).toHaveLength(1);
  });

  it('未提供 onJumpToBlock（可选 prop）时点书签不崩', async () => {
    const user = userEvent.setup();
    installFetch(() => jsonResponse({ items: [BOOKMARK] }));
    render(
      <AnnotationDock reportId="rp_1" activeBlockId={null} />,
    );
    const jump = await screen.findByTestId(`annotation-jump-${BOOKMARK.id}`);
    await user.click(jump);
    // 没有回调就只是没有副作用——条目还在、没有错误面板。
    expect(screen.getByTestId(`annotation-body-${BOOKMARK.id}`)).toBeInTheDocument();
    expect(screen.queryByTestId('annotation-error')).not.toBeInTheDocument();
  });

  it('reportId 含保留字符时被 URL 编码进请求路径（不注入额外路径段）', async () => {
    const { calls } = installFetch(() => jsonResponse({ items: [] }));
    renderDock({ reportId: 'rp/../other?x=1' });
    await waitFor(() => expect(calls.length).toBeGreaterThan(0));
    const firstUrl = calls.at(0)?.url ?? '';
    expect(firstUrl).toContain('/api/v1/reports/rp%2F..%2Fother%3Fx%3D1/annotations');
    expect(firstUrl).not.toContain('/reports/rp/../other');
  });
});

/* ── ④ 懒加载与契约 ───────────────────────────────────────────────────────── */

describe('懒加载与 props 契约', () => {
  it('ReportPanel 用 next/dynamic 懒加载 AnnotationDock，不静态 import', () => {
    const panel = source('components/report/ReportPanel.tsx');
    expect(panel).toContain("import('./annotations/AnnotationDock')");
    expect(panel).toMatch(
      /const AnnotationDock = dynamic\(\s*\(\) => import\('\.\/annotations\/AnnotationDock'\)/,
    );
    expect(panel).not.toMatch(/import \{ AnnotationDock \} from/);
    expect(panel).toContain('<AnnotationDock');
    // ssr: false —— 不进首屏，只在浏览器侧按需加载（check-bundle 的 250 kB 预算）。
    expect(panel.match(/ssr: false/g)?.length ?? 0).toBeGreaterThanOrEqual(6);
  });

  it('props 名称与类型与契约逐字一致（不得改动）', () => {
    const text = source('components/report/annotations/AnnotationDock.tsx');
    expect(text).toContain('export interface AnnotationDockProps');
    expect(text).toContain('reportId: string;');
    expect(text).toContain('activeBlockId?: string | null;');
    expect(text).toContain('onJumpToBlock?: (blockId: string) => void;');
    expect(text).toContain('export default AnnotationDock;');
  });

  it('没有任何报告组件静态 import 它（懒加载边界不被绕过）', () => {
    for (const file of [
      'components/report/ReportPanel.tsx',
      'components/report/ReportRenderer.tsx',
      'components/report/ReportHeader.tsx',
    ]) {
      expect(source(file)).not.toMatch(/import \{ AnnotationDock \} from/);
    }
  });
});
