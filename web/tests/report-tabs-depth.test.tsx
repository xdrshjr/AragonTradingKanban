import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it, vi } from 'vitest';

import { ReportPanel } from '@/components/report/ReportPanel';

import { depthDetail } from './depthHarness';

function renderPanel(props: Partial<React.ComponentProps<typeof ReportPanel>> = {}) {
  const detail = depthDetail();
  return render(
    <ReportPanel
      instrumentName="贵州茅台"
      reports={[detail.report]}
      detail={detail}
      onGenerate={() => undefined}
      onSelectVersion={() => undefined}
      onExport={() => undefined}
      {...props}
    />,
  );
}

const rail = () => document.querySelector<HTMLElement>('.report-section-rail');
const tabs = () => {
  const list = rail()?.querySelector('[role="tablist"]');
  if (!list) throw new Error('缺少竖向章节菜单 .report-section-rail [role="tablist"]');
  return Array.from(list.querySelectorAll<HTMLElement>('[role="tab"]'));
};

describe('八章竖向章节菜单（AC-RD-38）', () => {
  it('依次是 全部 + 八章，完整标题是可访问名称（不再有横向页签条）', () => {
    renderPanel();
    expect(document.querySelector('.report-tabs')).toBeNull();
    expect(tabs().map((tab) => tab.getAttribute('aria-label') ?? tab.textContent)).toEqual([
      '全部', '核心逻辑', '资讯与舆情', '基本面', '技术面与回测', '估值', '综合研判与预测', '风险', '催化剂',
    ]);
    expect(rail()).toBeTruthy();
    expect(rail()!.querySelector('[role="tablist"]')).toHaveAttribute('aria-orientation', 'vertical');
    const outlook = screen.getByRole('tab', { name: '综合研判与预测' });
    // ★缺陷 3：**只有一份文本**，且可见文案与可访问名恒等。
    // 过去是 `.tab-full` + `.tab-short` 两段靠容器查询二选一，于是出现「综合研判与预测研判」。
    expect(outlook).toHaveTextContent(/^综合研判与预测$/);
    expect(outlook.querySelector('.tab-full')).toBeNull();
    expect(outlook.querySelector('.tab-short')).toBeNull();
    expect(screen.getByRole('tab', { name: '资讯与舆情' })).toHaveTextContent(/^资讯与舆情$/);
    expect(screen.getByRole('tab', { name: '技术面与回测' })).toHaveTextContent(/^技术面与回测$/);
    expect(screen.getByRole('tab', { name: '基本面' })).toHaveTextContent(/^基本面$/);
  });

  it('键盘：End 落在 catalysts、Home 回到「全部」，↑/↓ 切章且焦点随选中移动', async () => {
    const user = userEvent.setup();
    renderPanel();
    const all = screen.getByRole('tab', { name: '全部' });
    all.focus();
    await user.keyboard('{End}');
    const last = screen.getByRole('tab', { name: '催化剂' });
    expect(last).toHaveAttribute('aria-selected', 'true');
    expect(last).toHaveFocus();
    expect(screen.getByRole('tabpanel')).toHaveAttribute('id', 'report-section-catalysts');
    await user.keyboard('{Home}');
    expect(screen.getByRole('tab', { name: '全部' })).toHaveAttribute('aria-selected', 'true');
    await user.keyboard('{ArrowDown}{ArrowDown}');
    expect(screen.getByRole('tab', { name: '资讯与舆情' })).toHaveAttribute('aria-selected', 'true');
    await user.keyboard('{ArrowUp}');
    expect(screen.getByRole('tab', { name: '核心逻辑' })).toHaveAttribute('aria-selected', 'true');
  });

  it('深链 ?section=outlook：直接落在综合研判，并渲染扇形图与系统表', async () => {
    renderPanel({ initialSection: 'outlook' });
    expect(screen.getByRole('tab', { name: '综合研判与预测' })).toHaveAttribute('aria-selected', 'true');
    expect(screen.getByRole('tabpanel')).toHaveAttribute('id', 'report-section-outlook');
    expect(await screen.findByTestId('band-chart')).toBeInTheDocument();
    expect(screen.getAllByTestId('evidence-badge').length).toBeGreaterThanOrEqual(2);
  });

  it('激活项滚入视野：切换章节后对该 Tab 调 scrollIntoView({block:"nearest"})（竖向）', async () => {
    const user = userEvent.setup();
    const spy = vi.fn();
    Element.prototype.scrollIntoView = spy;
    renderPanel();
    await user.click(screen.getByRole('tab', { name: '催化剂' }));
    await waitFor(() => expect(spy).toHaveBeenCalledWith({ block: 'nearest' }));
    const lastCall = spy.mock.contexts.at(-1) as HTMLElement;
    expect(lastCall.id).toBe('report-tab-catalysts');
  });

  it('a11y 结构契约：tablist 有名称；每个 tab 有名称；激活项的 aria-controls 指向真实存在的 id；只有一个 tabIndex=0；无正 tabIndex', () => {
    renderPanel();
    const list = rail()!.querySelector('[role="tablist"]')!;
    expect(list).toHaveAccessibleName();
    const all = tabs();
    for (const tab of all) {
      expect(tab).toHaveAccessibleName();
      expect(Number(tab.getAttribute('tabindex') ?? '0')).toBeLessThanOrEqual(0);
    }
    const selected = all.filter((tab) => tab.getAttribute('aria-selected') === 'true');
    expect(selected).toHaveLength(1);
    const controls = selected[0]!.getAttribute('aria-controls');
    expect(controls).toBe('report-section-all');
    expect(document.getElementById(controls!)).toBeTruthy();
    // 任意时刻 aria-controls 不悬空（激活项指向真实元素；非激活项不输出）。
    for (const tab of document.querySelectorAll('[role="tab"][aria-controls]')) {
      expect(document.getElementById(tab.getAttribute('aria-controls')!)).toBeTruthy();
    }
    expect(all.filter((tab) => tab.getAttribute('tabindex') === '0')).toHaveLength(1);
    for (const element of document.querySelectorAll('[tabindex]')) {
      expect(Number(element.getAttribute('tabindex'))).toBeLessThanOrEqual(0);
    }
  });
});

describe('老报告（五章、无 quality.quant）向后兼容（AC-RD-36）', () => {
  it('只渲染原五章 Tab，不渲染研判一览条，也不出现角标', () => {
    const detail = depthDetail({ withQuant: false });
    const legacy = {
      ...detail,
      doc: {
        ...detail.doc,
        sections: detail.doc.sections.filter((section) => !['news', 'technicals', 'outlook'].includes(section.id)),
      },
    };
    render(
      <ReportPanel
        instrumentName="贵州茅台"
        reports={[legacy.report]}
        detail={legacy}
        onGenerate={() => undefined}
        onSelectVersion={() => undefined}
        onExport={() => undefined}
      />,
    );
    expect(tabs()).toHaveLength(6);
    expect(screen.queryByTestId('report-digest')).not.toBeInTheDocument();
    expect(screen.queryByTestId('evidence-badge')).not.toBeInTheDocument();
  });
});
