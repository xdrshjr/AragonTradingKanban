import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';

import { BandChart, parseBand } from '@/components/report/blocks/BandChart';
import { ChartView } from '@/components/report/blocks/ChartBlock';
import type { ChartPayload } from '@/lib/types';

import { bandPayload } from './depthHarness';

/** jsdom 没有 PointerEvent，`fireEvent.pointerMove` 会丢掉坐标；用带坐标的 MouseEvent 触发同名原生事件。 */
function pointer(element: Element, type: 'pointermove' | 'pointerout', clientX = 0) {
  fireEvent(element, new MouseEvent(type, { bubbles: true, clientX }));
}

function stubRect(element: Element) {
  element.getBoundingClientRect = () =>
    ({ left: 0, top: 0, width: 620, height: 240, right: 620, bottom: 240, x: 0, y: 0, toJSON: () => ({}) }) as DOMRect;
}

describe('BandChart（价格扇形图）', () => {
  it('画出两层带状区间、P50 与历史收盘，并写出可读的 aria-label', () => {
    const chart = bandPayload();
    render(<BandChart chart={chart} labels={chart.xAxis.labels ?? []} />);
    expect(screen.getByTestId('band-outer')).toBeInTheDocument();
    expect(screen.getByTestId('band-inner')).toBeInTheDocument();
    expect(screen.getByTestId('band-median')).toBeInTheDocument();
    expect(screen.getByTestId('band-close')).toBeInTheDocument();
    expect(
      screen.getByRole('img', { name: '价格扇形图：6 个月中位 103.00，90% 区间 94.00 至 114.00' }),
    ).toBeInTheDocument();
  });

  it('衔接点：只有 P50 与历史收盘同值，其余分位在该点收拢，扇形从一个点张开', () => {
    const model = parseBand(bandPayload());
    expect(model?.nowIndex).toBe(2);
    expect(model?.nowPrice).toBe(102);
    for (const name of ['P5', 'P25', 'P50', 'P75', 'P95'] as const) expect(model?.series[name][2]).toBe(102);
  });

  it('悬停显示该点 P5…P95 与相对现价的涨跌幅；历史段显示收盘', () => {
    const chart = bandPayload();
    render(<BandChart chart={chart} labels={chart.xAxis.labels ?? []} />);
    const svg = screen.getByRole('img');
    stubRect(svg);
    // 默认读数：最后一个未来节点。
    expect(screen.getByTestId('band-readout')).toHaveTextContent('P95 114.00');
    pointer(svg, 'pointermove', 590);
    expect(screen.getByTestId('band-crosshair')).toBeInTheDocument();
    expect(screen.getByTestId('band-readout')).toHaveTextContent('T+15');
    expect(screen.getByTestId('band-readout')).toHaveTextContent('+11.8%');
    pointer(svg, 'pointermove', 48);
    expect(screen.getByTestId('band-readout')).toHaveTextContent('历史收盘 100.00');
    pointer(svg, 'pointerout'); // React 的 onPointerLeave 由 pointerout（relatedTarget 为空）合成
    expect(screen.queryByTestId('band-crosshair')).not.toBeInTheDocument();
  });

  it('空数据与全 null 不崩，退化为说明文字', () => {
    const empty: ChartPayload = { kind: 'band', title: 't', xAxis: { type: 'category', labels: [] }, series: [] };
    render(<BandChart chart={empty} labels={[]} />);
    expect(screen.getByText('扇形图没有可用数据')).toBeInTheDocument();
    const nulls: ChartPayload = {
      kind: 'band',
      title: 't',
      xAxis: { type: 'category', labels: ['a', 'b'] },
      series: [{ name: 'P50', data: [null, null] }],
    };
    expect(parseBand(nulls)).toBeNull();
  });

  it('经 ChartView（懒加载）渲染 band，并带「系统计算」角标；可切到数据表作为无障碍替代', async () => {
    render(<ChartView chart={bandPayload()} sectionId="outlook" />);
    expect(await screen.findByTestId('band-chart')).toBeInTheDocument();
    expect(screen.getByTestId('evidence-badge')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: '看数据' }));
    expect(screen.getByRole('table')).toBeInTheDocument();
    expect(screen.getByRole('columnheader', { name: 'P50' })).toBeInTheDocument();
  });

  it('未知 kind 仍走数据表降级（向后兼容）', () => {
    const unknown = { ...bandPayload(), kind: 'future-kind' } as unknown as ChartPayload;
    render(<ChartView chart={unknown} />);
    expect(screen.getByRole('table')).toBeInTheDocument();
  });
});

describe('ChartView 柱状图零基线与 null 日', () => {
  const bars = (data: (number | null)[]): ChartPayload => ({
    kind: 'bar',
    title: '情绪趋势',
    xAxis: { type: 'category', labels: data.map((_, index) => `d${index}`) },
    series: [{ name: '情绪', data }],
  });

  it('数据跨零：以 0 为基线，正负分色，null 日不画柱', () => {
    const { container } = render(<ChartView chart={bars([0.4, null, -0.3, 0.2])} />);
    expect(screen.getByTestId('zero-baseline')).toBeInTheDocument();
    const rects = container.querySelectorAll('svg rect');
    expect(rects).toHaveLength(3);
    expect(Array.from(rects).map((rect) => rect.getAttribute('fill'))).toEqual([
      'var(--chart-up)', 'var(--chart-down)', 'var(--chart-up)',
    ]);
  });

  it('全为正数：不画零基线（沿用原有柱状图）', () => {
    render(<ChartView chart={bars([1, 2, 3])} />);
    expect(screen.queryByTestId('zero-baseline')).not.toBeInTheDocument();
  });

  it('折线遇到 null 断开成多段，不连线', () => {
    const line: ChartPayload = {
      kind: 'line',
      title: 'l',
      xAxis: { type: 'category', labels: ['a', 'b', 'c', 'd', 'e'] },
      series: [{ name: 's', data: [1, 2, null, 4, 5] }],
    };
    const { container } = render(<ChartView chart={line} />);
    expect(container.querySelectorAll('svg path[stroke]')).toHaveLength(2);
  });
});
