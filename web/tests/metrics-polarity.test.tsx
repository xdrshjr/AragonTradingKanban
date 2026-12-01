/**
 * 方案 E 的前端护栏：指标卡的语义色只看 `polarity`，且与对比视图**同一套映射**。
 *
 * 背景（`docs/diagnoses/report-schema-polarity-enum/analysis.md` §7.6）：同一张指标卡上
 * 曾经并存 `tone`（pos/neg）与 `polarity`（bullish/bearish）两套词表，指标卡读前者、
 * 对比视图读后者，于是同一份文档在两处可以给出**不同颜色**。契约收窄后 `tone` 已从
 * schema 移除，本文件钉住"只剩一个真源"这件事，防止下一次有人把 `tone` 读回来。
 */
import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';

import { MetricGrid, MetricRow } from '@/components/report/blocks/MetricsBlock';
import type { Metric } from '@/lib/types';

/** 后端 `report_diff.py::POLARITY_TONE` 的颜色语义：bullish=涨色，bearish=跌色。 */
const UP = 'var(--chart-up)';
const DOWN = 'var(--chart-down)';
const FLAT = 'var(--text-primary)';

function valueClass(label: string): string {
  const cell = screen.getByText(label).parentElement?.querySelector('.num');
  return cell?.className ?? '';
}

describe('指标卡的语义色只由 polarity 决定', () => {
  it('bullish 用涨色、bearish 用跌色、缺省用中性色', () => {
    const items: Metric[] = [
      { label: '营收同比', value: '+15.2%', polarity: 'bullish' },
      { label: 'PE(TTM)', value: '24.1×', polarity: 'bearish' },
      { label: '经营现金流', value: '582 亿' },
    ];
    render(<MetricGrid items={items} />);

    expect(valueClass('营收同比')).toContain(UP);
    expect(valueClass('PE(TTM)')).toContain(DOWN);
    // AC-42：没有标注就不猜颜色——错色比无色更伤可信度
    expect(valueClass('经营现金流')).toContain(FLAT);
  });

  it('刻意写入的 tone 不再影响颜色（契约收窄后它只是被忽略的存量字段）', () => {
    const items: Metric[] = [
      // 存量文档的形态：tone 说"值不好"，polarity 说"越低越好"
      { label: 'PE(TTM)', value: '24.1×', tone: 'neg', polarity: 'bearish' },
      // 有人把 tone 写成与 polarity 相反的值：颜色必须仍然跟着 polarity
      { label: '营收同比', value: '+15.2%', tone: 'neg', polarity: 'bullish' },
    ];
    render(<MetricGrid items={items} />);

    expect(valueClass('PE(TTM)')).toContain(DOWN);
    expect(valueClass('营收同比')).toContain(UP);
  });

  it('MetricRow 与 MetricGrid 对同一个 polarity 给出同色', () => {
    render(<MetricRow metric={{ label: '毛利率', value: '91.3%', polarity: 'bearish' }} />);
    expect(screen.getByText('91.3%').className).toContain(DOWN);
  });

  it('未知 polarity 值回落中性色而不是崩溃', () => {
    // 护栏在服务端会把非法值改成 neutral；前端仍需对脏数据保持不崩
    const items = [{ label: '脏数据', value: '1', polarity: 'neg' }] as unknown as Metric[];
    render(<MetricGrid items={items} />);
    expect(valueClass('脏数据')).toContain(FLAT);
  });
});
