import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';

import { CalibrationCurve } from '@/components/report/blocks/CalibrationCurve';
import { ConsistencyPanel } from '@/components/report/blocks/ConsistencyPanel';
import { CostElasticity } from '@/components/report/blocks/CostElasticity';
import { IntervalCoverage } from '@/components/report/blocks/IntervalCoverage';
import { RobustnessMeter, dsrTone, pboTone } from '@/components/report/blocks/RobustnessMeter';
import { StrengthMeter } from '@/components/report/blocks/StrengthMeter';
import type { ChartPayload } from '@/lib/types';

/**
 * 分析深度六渲染器（spec §5.4 / AC-D-14）。
 *
 * 两条硬规矩，每个用例都守着其中一条：
 *
 * 1. **空态必须露出 `reason` 原文**，禁止空白、禁止 `--`、禁止 0 占位；
 * 2. **语义相反的量不能同色**（DSR 越高越好、PBO 越低越好），判读函数单独测。
 */

function chart(payload: Partial<ChartPayload> & Pick<ChartPayload, 'kind' | 'series'>): ChartPayload {
  return { title: '测试图', xAxis: { type: 'category', labels: [] }, ...payload };
}

describe('可靠性曲线', () => {
  it('按预测/实际两条序列画点', () => {
    const payload = chart({
      kind: 'reliability',
      xAxis: { type: 'category', labels: ['1', '2'] },
      series: [
        { name: '预测概率', data: [0.2, 0.8] },
        { name: '实际频率', data: [0.25, 0.75] },
      ],
    });
    render(<CalibrationCurve chart={payload} />);
    expect(screen.getByRole('img')).toBeInTheDocument();
  });

  it('缺序列时给出可读空态', () => {
    render(<CalibrationCurve chart={chart({ kind: 'reliability', series: [] })} />);
    expect(screen.getByText('没有可用的校准点')).toBeInTheDocument();
  });
});

describe('区间覆盖率', () => {
  it('逐层展示名义与实际', () => {
    const payload = chart({
      kind: 'coverage',
      xAxis: { type: 'category', labels: ['90%'] },
      series: [
        { name: '名义', data: [90] },
        { name: '实际', data: [62] },
      ],
    });
    render(<IntervalCoverage chart={payload} />);
    expect(screen.getByText(/实际 62.0%/)).toBeInTheDocument();
    expect(screen.getByText(/名义 90.0%/)).toBeInTheDocument();
  });

  it('缺数据时给出可读空态', () => {
    render(<IntervalCoverage chart={chart({ kind: 'coverage', series: [] })} />);
    expect(screen.getByText('没有可用的覆盖率数据')).toBeInTheDocument();
  });
});

describe('成本弹性', () => {
  it('横轴标签还原成本倍数', () => {
    const payload = chart({
      kind: 'elasticity',
      xAxis: { type: 'category', labels: ['0.5x', '1x', '2x'] },
      series: [{ name: '年化收益', data: [9, 6, -2] }],
    });
    render(<CostElasticity chart={payload} />);
    expect(screen.getByRole('img')).toBeInTheDocument();
    expect(screen.getByText('0.5x')).toBeInTheDocument();
  });

  it('缺数据时给出可读空态', () => {
    render(<CostElasticity chart={chart({ kind: 'elasticity', series: [] })} />);
    expect(screen.getByText('没有可用的成本弹性数据')).toBeInTheDocument();
  });
});

describe('过拟合双读数', () => {
  it('DSR 与 PBO 的判读方向相反', () => {
    expect(dsrTone(0.95)).toBe('pos');
    expect(dsrTone(0.3)).toBe('neg');
    expect(pboTone(0.1)).toBe('pos');
    expect(pboTone(0.8)).toBe('neg');
  });

  it('不可得时渲染 reason 原文而不是 0', () => {
    render(
      <RobustnessMeter available={false} reason="回测预算不足（剩余 3s）" />,
    );
    expect(screen.getByText('回测预算不足（剩余 3s）')).toBeInTheDocument();
    expect(screen.queryByText('0%')).not.toBeInTheDocument();
  });

  it('可得时给出双读数与试参组数', () => {
    render(<RobustnessMeter available dsr={0.93} pbo={0.18} trials={25} basis="样本外拼接" />);
    expect(screen.getByText('93%')).toBeInTheDocument();
    expect(screen.getByText('18%')).toBeInTheDocument();
    expect(screen.getByText(/试参 25 组/)).toBeInTheDocument();
  });
});

describe('一致性审计', () => {
  it('无矛盾时显示已通过条数', () => {
    render(<ConsistencyPanel available checked={['C-1', 'C-2', 'C-3']} passed={[]} />);
    expect(screen.getByText('已通过 3 项一致性检查')).toBeInTheDocument();
  });

  it('有矛盾时逐条列出并标等级', () => {
    render(
      <ConsistencyPanel
        available
        checked={['C-1']}
        findings={[{ kind: 'EXEC_VS_SCENARIO', risk: 'P0', text: '悲观情景概率 62%' }]}
      />,
    );
    expect(screen.getByText('严重')).toBeInTheDocument();
    expect(screen.getByText('悲观情景概率 62%')).toBeInTheDocument();
  });

  it('未执行时绝不能显得像通过', () => {
    render(<ConsistencyPanel available={false} reason="量化事实缺位，一致性检查未执行" />);
    expect(screen.getByText('一致性检查未执行')).toBeInTheDocument();
    expect(screen.queryByText(/已通过/)).not.toBeInTheDocument();
  });
});

describe('可信度色阶', () => {
  it('anecdotal 必须附带具体缺口', () => {
    render(<StrengthMeter grade="anecdotal" score={-1} gaps={['事件样本 n=2 < 5']} />);
    expect(screen.getByText('样本不足')).toBeInTheDocument();
    expect(screen.getByText('· 事件样本 n=2 < 5')).toBeInTheDocument();
  });

  it('strong 显示四级刻度的满格', () => {
    render(<StrengthMeter grade="strong" score={3} />);
    expect(screen.getByText('强')).toBeInTheDocument();
    expect(screen.getByText('得分 3')).toBeInTheDocument();
  });
});
