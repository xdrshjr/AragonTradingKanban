import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, describe, expect, it, vi } from 'vitest';

import { CreateWorkflowDialog } from '@/components/workflow/CreateWorkflowDialog';
import { StarterGallery, StarterThumbnail } from '@/components/workflow/StarterGallery';
import { adminApi } from '@/lib/api.admin';
import type { TemplateSummary } from '@/lib/workflow/types';
import type { StarterSummary } from '@/lib/workflow/types.routing';

import { renderWithMe, userMe } from './authHarness';
import { sampleMeta } from './workflowHarness';

const STARTERS: StarterSummary[] = [
  { id: 'starter_quick', name: '快速扫描', description: 'd', scenario: '盘中速览、批量刷新', stepCount: 4, gateCount: 0, levels: [['S1'], ['S2'], ['S3'], ['S4']] },
  { id: 'starter_deep', name: '深度研究', description: 'd', scenario: '重点标的的完整研究', stepCount: 8, gateCount: 2, levels: [['S1'], ['S2', 'S3', 'S4'], ['G1'], ['S5'], ['S6', 'S7'], ['G2'], ['S8']] },
  { id: 'starter_risk_first', name: '风险优先', description: 'd', scenario: '高波动 / 事件驱动标的', stepCount: 6, gateCount: 1, levels: [['S1'], ['S2'], ['S3'], ['G1'], ['S4'], ['S5'], ['S6']] },
  { id: 'starter_global', name: '港美股口径', description: 'd', scenario: 'HK / US 标的', stepCount: 7, gateCount: 1, levels: [['S1'], ['S2', 'S3', 'S4'], ['G1'], ['S5'], ['S6'], ['S7']] },
];

const TEMPLATES: TemplateSummary[] = [sampleMeta({ id: 'wf_x', name: '估值加强版', latestVersion: 2 })];

afterEach(() => vi.restoreAllMocks());

function renderDialog(onSubmit = vi.fn(), initial: Partial<React.ComponentProps<typeof CreateWorkflowDialog>> = {}) {
  return renderWithMe(
    <CreateWorkflowDialog open onOpenChange={() => undefined} templates={TEMPLATES} onSubmit={onSubmit} {...initial} />,
    { me: userMe('admin') },
  );
}

describe('起步模板缩略图（纯 SVG）', () => {
  it('每个步骤一个矩形、每个检查点一个菱形，并带名称与步骤数的 aria-label', () => {
    render(<StarterThumbnail levels={[['S1'], ['S2', 'S3'], ['G1'], ['S4']]} label="深度研究，8 步" />);
    const svg = screen.getByRole('img', { name: '深度研究，8 步' });
    expect(svg.tagName.toLowerCase()).toBe('svg');
    expect(svg.querySelectorAll('rect')).toHaveLength(5);
    expect(svg.querySelectorAll('rect[transform]')).toHaveLength(1);
  });

  it('没有 label 时对读屏隐藏；空流程画两个锚点', () => {
    const { container } = render(<StarterThumbnail levels={[]} />);
    expect(container.querySelector('svg')).toHaveAttribute('aria-hidden', 'true');
    expect(container.querySelectorAll('circle')).toHaveLength(2);
  });
});

describe('StarterGallery', () => {
  it('空白 + 内置 + 4 个起步模板，原生单选，缩略图 aria-label 含名称与步骤数', () => {
    render(<StarterGallery starters={STARTERS} value="blank" onChange={() => undefined} />);
    const group = screen.getByRole('radiogroup', { name: '从模板库开始' });
    expect(within(group).getAllByRole('radio')).toHaveLength(6);
    expect(within(group).getByRole('radio', { name: '空白流程' })).toBeChecked();
    expect(within(group).getByRole('img', { name: '深度研究，8 步' })).toBeInTheDocument();
    expect(within(group).getByText('8 步 · 2 个检查点')).toBeInTheDocument();
    expect(within(group).getByText('适合：盘中速览、批量刷新')).toBeInTheDocument();
  });

  it('键盘可达：Tab 进入后方向键切换选中项', async () => {
    const onChange = vi.fn();
    render(<StarterGallery starters={STARTERS} value="blank" onChange={onChange} />);
    await userEvent.tab();
    expect(screen.getByRole('radio', { name: '空白流程' })).toHaveFocus();
    await userEvent.keyboard('{ArrowDown}');
    expect(onChange).toHaveBeenCalledWith('builtin');
  });
});

describe('新建流程对话框 · 模板库', () => {
  it('选起步模板：名称自动带「（副本）」，提交 from={starter}', async () => {
    vi.spyOn(adminApi.workflows, 'starters').mockResolvedValue({ items: STARTERS });
    const onSubmit = vi.fn();
    renderDialog(onSubmit);
    const radio = await screen.findByRole('radio', { name: '港美股口径' });
    await userEvent.click(radio);
    expect(screen.getByLabelText('名称')).toHaveValue('港美股口径（副本）');
    await userEvent.click(screen.getByRole('button', { name: '创建并编辑' }));
    expect(onSubmit).toHaveBeenCalledWith({
      name: '港美股口径（副本）',
      description: '',
      from: { starter: 'starter_global' },
    });
  });

  it('已填写的名称不会被起步模板名覆盖', async () => {
    vi.spyOn(adminApi.workflows, 'starters').mockResolvedValue({ items: STARTERS });
    renderDialog(vi.fn(), { initialName: '我的速览' });
    await userEvent.click(await screen.findByRole('radio', { name: '快速扫描' }));
    expect(screen.getByLabelText('名称')).toHaveValue('我的速览');
  });

  it('模板库读取失败：提示降级，空白与内置仍可用', async () => {
    vi.spyOn(adminApi.workflows, 'starters').mockRejectedValue(new Error('boom'));
    const onSubmit = vi.fn();
    renderDialog(onSubmit);
    expect(await screen.findByText('模板库暂时无法读取，仍可使用空白或内置流程。')).toBeInTheDocument();
    expect(screen.getAllByRole('radio')).toHaveLength(2);
    await userEvent.click(screen.getByRole('radio', { name: '标准五段式研究' }));
    await userEvent.type(screen.getByLabelText('名称'), '副本');
    await userEvent.click(screen.getByRole('button', { name: '创建并编辑' }));
    expect(onSubmit).toHaveBeenCalledWith({ name: '副本', description: '', from: 'builtin' });
  });

  it('「或复制已有流程」取消卡片选中；选「不复制」回到空白', async () => {
    vi.spyOn(adminApi.workflows, 'starters').mockResolvedValue({ items: STARTERS });
    const onSubmit = vi.fn();
    renderDialog(onSubmit);
    await screen.findByRole('radio', { name: '快速扫描' });
    const select = screen.getByLabelText('或复制已有流程');
    await userEvent.selectOptions(select, 'wf_x');
    for (const radio of screen.getAllByRole('radio')) expect(radio).not.toBeChecked();
    await userEvent.type(screen.getByLabelText('名称'), '克隆');
    await userEvent.click(screen.getByRole('button', { name: '创建并编辑' }));
    expect(onSubmit).toHaveBeenLastCalledWith({ name: '克隆', description: '', from: { templateId: 'wf_x' } });
    await userEvent.selectOptions(select, '');
    expect(screen.getByRole('radio', { name: '空白流程' })).toBeChecked();
  });

  it('名称仍然必填（起步模板也一样）', async () => {
    vi.spyOn(adminApi.workflows, 'starters').mockResolvedValue({ items: STARTERS });
    const onSubmit = vi.fn();
    renderDialog(onSubmit);
    await screen.findByRole('radio', { name: '快速扫描' });
    await userEvent.click(screen.getByRole('button', { name: '创建并编辑' }));
    expect(onSubmit).not.toHaveBeenCalled();
    await waitFor(() => expect(screen.getByText(/请填写名称/)).toBeInTheDocument());
  });
});
