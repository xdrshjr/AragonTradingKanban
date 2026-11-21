import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, describe, expect, it, vi } from 'vitest';

import { WorkflowListTable } from '@/components/workflow/WorkflowListTable';
import { changesOf, WorkflowRoutingCard } from '@/components/workflow/WorkflowRoutingCard';
import { adminApi } from '@/lib/api.admin';
import type { TemplateSummary } from '@/lib/workflow/types';
import type { RoutingView } from '@/lib/workflow/types.routing';

import { renderWithMe, userMe } from './authHarness';
import { sampleMeta } from './workflowHarness';

vi.mock('next/navigation', () => ({ usePathname: () => '/admin/workflows', useRouter: () => ({ push() {} }) }));

const BUILTIN = sampleMeta({ id: 'wf_builtin_standard', name: '标准五段式研究', isBuiltin: true, isDefault: true, latestVersion: 1 });
const HK = sampleMeta({ id: 'wf_hk', name: '港股专用', latestVersion: 3 });
const US = sampleMeta({ id: 'wf_us', name: '美股专用', latestVersion: 1 });
const DRAFT = sampleMeta({ id: 'wf_draft', name: '草稿流程', latestVersion: null });
const ARCHIVED = sampleMeta({ id: 'wf_old', name: '已归档流程', latestVersion: 2, status: 'archived' });
const TEMPLATES: TemplateSummary[] = [BUILTIN, HK, US, DRAFT, ARCHIVED];

function view(overrides: Partial<RoutingView> = {}): RoutingView {
  const followDefault = { templateId: 'wf_builtin_standard', name: '标准五段式研究', version: 1, source: 'default' as const };
  return {
    enabled: true,
    default: { templateId: 'wf_builtin_standard', name: '标准五段式研究', version: 1 },
    routes: { CN: null, HK: null, US: null },
    effective: { CN: followDefault, HK: followDefault, US: followDefault },
    ...overrides,
  };
}

afterEach(() => vi.restoreAllMocks());

function renderCard() {
  return renderWithMe(<WorkflowRoutingCard templates={TEMPLATES} />, { me: userMe('admin') });
}

describe('changesOf（只提交变化的键）', () => {
  it('与已保存值相同的键不出现；改回「跟随默认」= null', () => {
    const saved = view({ routes: { CN: null, HK: { templateId: 'wf_hk', name: '港股专用', version: 3 }, US: null } });
    expect(changesOf(saved, { CN: '', HK: 'wf_hk', US: '' })).toEqual({});
    expect(changesOf(saved, { CN: 'wf_us', HK: '', US: '' })).toEqual({ CN: 'wf_us', HK: null });
  });
});

describe('「默认与路由」卡', () => {
  it('显示全站默认与三个市场当前生效的流程，下拉只含已发布、活动、非内置的流程', async () => {
    vi.spyOn(adminApi.workflows, 'routing').mockResolvedValue(view());
    renderCard();
    expect(await screen.findByTestId('routing-default')).toHaveTextContent('全站默认：标准五段式研究 v1');
    expect(screen.getByTestId('effective-HK')).toHaveTextContent('当前生效：标准五段式研究 v1（默认）');
    const select = screen.getByLabelText('港股使用的流程');
    const labels = within(select).getAllByRole('option').map((option) => option.textContent);
    expect(labels).toEqual(['跟随默认', '港股专用 v3', '美股专用 v1']);
  });

  it('暂存后一次保存：只发出变化的键，保存后以回读的 effective 为准', async () => {
    const getRouting = vi.spyOn(adminApi.workflows, 'routing');
    const routed = view({
      routes: { CN: null, HK: { templateId: 'wf_hk', name: '港股专用', version: 3 }, US: null },
      effective: {
        ...view().effective,
        HK: { templateId: 'wf_hk', name: '港股专用', version: 3, source: 'route' },
      },
    });
    getRouting.mockResolvedValueOnce(view()).mockResolvedValue(routed); // 保存后列表失效会重新读取
    const setRouting = vi.spyOn(adminApi.workflows, 'setRouting').mockResolvedValue(routed);
    renderCard();
    const save = await screen.findByRole('button', { name: '保存路由' });
    expect(save).toBeDisabled();
    await userEvent.selectOptions(screen.getByLabelText('港股使用的流程'), 'wf_hk');
    expect(screen.getByRole('status')).toHaveTextContent('有未保存的路由修改');
    expect(setRouting).not.toHaveBeenCalled();
    await userEvent.click(save);
    await waitFor(() => expect(setRouting).toHaveBeenCalledWith({ HK: 'wf_hk' }));
    await waitFor(() =>
      expect(screen.getByTestId('effective-HK')).toHaveTextContent('当前生效：港股专用 v3（路由）'),
    );
    expect(screen.getByTestId('effective-CN')).toHaveTextContent('（默认）');
    expect(screen.getByRole('button', { name: '保存路由' })).toBeDisabled();
  });

  it('改回「跟随默认」提交 null；撤销修改丢弃暂存', async () => {
    const saved = view({ routes: { CN: null, HK: { templateId: 'wf_hk', name: '港股专用', version: 3 }, US: null } });
    vi.spyOn(adminApi.workflows, 'routing').mockResolvedValue(saved);
    const setRouting = vi.spyOn(adminApi.workflows, 'setRouting').mockResolvedValue(view());
    renderCard();
    const select = await screen.findByLabelText('港股使用的流程');
    expect(select).toHaveValue('wf_hk');
    await userEvent.selectOptions(select, '');
    await userEvent.click(screen.getByRole('button', { name: '撤销修改' }));
    expect(select).toHaveValue('wf_hk');
    await userEvent.selectOptions(select, '');
    await userEvent.click(screen.getByRole('button', { name: '保存路由' }));
    await waitFor(() => expect(setRouting).toHaveBeenCalledWith({ HK: null }));
  });

  it('保存失败时保留暂存，不假装成功', async () => {
    vi.spyOn(adminApi.workflows, 'routing').mockResolvedValue(view());
    vi.spyOn(adminApi.workflows, 'setRouting').mockRejectedValue(new Error('workflow_route_invalid'));
    renderCard();
    await userEvent.selectOptions(await screen.findByLabelText('美股使用的流程'), 'wf_us');
    await userEvent.click(screen.getByRole('button', { name: '保存路由' }));
    await waitFor(() => expect(screen.getByRole('button', { name: '保存路由' })).toBeEnabled());
    expect(screen.getByLabelText('美股使用的流程')).toHaveValue('wf_us');
  });

  it('总开关关闭时提示路由暂不生效；没有可选流程时给出说明；读取失败降级', async () => {
    vi.spyOn(adminApi.workflows, 'routing').mockResolvedValue(view({ enabled: false }));
    const { unmount } = renderWithMe(<WorkflowRoutingCard templates={[BUILTIN]} />, { me: userMe('admin') });
    expect(await screen.findByText('自定义研究流程已关闭，路由暂不生效。')).toBeInTheDocument();
    expect(screen.getByText(/还没有可用于路由的已发布流程/)).toBeInTheDocument();
    unmount();
    vi.spyOn(adminApi.workflows, 'routing').mockRejectedValue(new Error('x'));
    renderCard();
    expect(await screen.findByText('暂时无法读取路由配置。')).toBeInTheDocument();
  });

  it('没有默认流程时说明回退到内置', async () => {
    vi.spyOn(adminApi.workflows, 'routing').mockResolvedValue(
      view({
        default: null,
        effective: {
          CN: { templateId: null, name: '标准五段式研究', version: null, source: 'builtin-code' },
          HK: { templateId: null, name: '标准五段式研究', version: null, source: 'builtin-code' },
          US: { templateId: null, name: '标准五段式研究', version: null, source: 'builtin-code' },
        },
      }),
    );
    renderCard();
    expect(await screen.findByTestId('routing-default')).toHaveTextContent('未设置默认流程');
    expect(screen.getByTestId('effective-CN')).toHaveTextContent('当前生效：标准五段式研究 内置（内置）');
  });
});

describe('列表「生效于」列', () => {
  const actions = { onClone: vi.fn(), onSetDefault: vi.fn(), onArchive: vi.fn(), busyId: null };

  it('被路由引用的模板显示市场徽标，其余显示 —', () => {
    renderWithMe(
      <WorkflowListTable
        items={[{ ...HK, routedMarkets: ['CN', 'HK'] }, US, BUILTIN]}
        actions={actions}
      />,
      { me: userMe('admin') },
    );
    const table = screen.getByRole('table');
    expect(within(table).getByRole('columnheader', { name: '生效于' })).toBeInTheDocument();
    expect(within(table).getByText('A 股路由')).toBeInTheDocument();
    expect(within(table).getByText('港股路由')).toBeInTheDocument();
    expect(within(table).queryByText('美股路由')).toBeNull();
    expect(within(table).getAllByText('—').length).toBeGreaterThanOrEqual(2);
  });
});
