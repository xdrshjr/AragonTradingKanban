import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it, vi } from 'vitest';

import { ReportDigest } from '@/components/report/ReportDigest';
import { ReportPanel } from '@/components/report/ReportPanel';

import { DIGEST, depthDetail } from './depthHarness';

describe('研判一览条（M86）', () => {
  it('展示综合评分、证据覆盖、分歧度与 3 月 80% 区间（中性漂移，不展示上涨概率）', () => {
    render(<ReportDigest digest={DIGEST} />);
    const region = screen.getByRole('region', { name: '研判一览' });
    expect(region).toHaveTextContent('综合评分');
    expect(region).toHaveTextContent('+0.81');
    expect(region).toHaveTextContent('偏多');
    expect(region).toHaveTextContent('证据覆盖');
    expect(region).toHaveTextContent('85%');
    expect(region).toHaveTextContent('分歧度');
    expect(region).toHaveTextContent('0.48');
    expect(region).toHaveTextContent('1,590–1,870');
    expect(region).toHaveTextContent('中性漂移');
    expect(region).not.toHaveTextContent('上涨概率');
  });

  it('维度 chip 在 role=list 里，可访问名称是「维度 + 评分 + 方向」', () => {
    render(<ReportDigest digest={DIGEST} />);
    const list = screen.getByRole('list', { name: '量化研判维度' });
    expect(within(list).getAllByRole('listitem')).toHaveLength(4);
    expect(within(list).getByRole('button', { name: /技术 \+0\.79 偏多/ })).toBeInTheDocument();
    expect(within(list).getByRole('button', { name: /基本面 \+1\.20 偏多/ })).toBeInTheDocument();
  });

  it('数据不足的维度：虚线框 + 原因，不是按钮，不伪装成中性', () => {
    render(<ReportDigest digest={DIGEST} />);
    const item = screen.getByText('估值 数据不足').closest('li')!;
    expect(item).toHaveAttribute('data-available', 'false');
    expect(item).toHaveAttribute('title', '估值：数据不足（缺少 PE 分位）');
    expect(within(item).queryByRole('button')).toBeNull();
    expect(item.className).toContain('border-dashed');
  });

  it('chip 点击回调带上该维度', async () => {
    const user = userEvent.setup();
    const onSelect = vi.fn();
    render(<ReportDigest digest={DIGEST} onSelectDimension={onSelect} />);
    await user.click(screen.getByRole('button', { name: /技术 \+0\.79/ }));
    expect(onSelect).toHaveBeenCalledWith(expect.objectContaining({ id: 'technicals' }));
  });
});

describe('ReportPanel 挂载研判一览条', () => {
  const panel = (withQuant: boolean) => {
    const detail = depthDetail({ withQuant });
    return (
      <ReportPanel
        instrumentName="贵州茅台"
        reports={[detail.report]}
        detail={detail}
        onGenerate={() => undefined}
        onSelectVersion={() => undefined}
        onExport={() => undefined}
      />
    );
  };

  it('没有 quality.quant 时不渲染，也不留空位', () => {
    render(panel(false));
    expect(screen.queryByTestId('report-digest')).not.toBeInTheDocument();
  });

  it('有 digest 时懒加载渲染；点「技术」chip 定位到技术评分卡所在章节与块', async () => {
    const user = userEvent.setup();
    render(panel(true));
    expect(await screen.findByTestId('report-digest')).toBeInTheDocument();
    // 先切到别的章节，再点 chip：应当切回技术面章节。
    await user.click(screen.getByRole('tab', { name: '风险' }));
    await user.click(screen.getByRole('button', { name: /技术 \+0\.79/ }));
    await waitFor(() =>
      expect(screen.getByRole('tab', { name: '技术面与回测' })).toHaveAttribute('aria-selected', 'true'),
    );
  });
});
