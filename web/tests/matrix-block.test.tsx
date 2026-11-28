import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';

import { MatrixBlock, cellBackground, formatMatrixValue, matrixCaption } from '@/components/report/blocks/MatrixBlock';
import type { MatrixBlock as MatrixBlockType } from '@/lib/types';

/**
 * `matrix` 块（spec §15.2 / §15.3 / §16.5）。
 *
 * 四条断言对应四个真实故障：
 * 1. 渲染：行/列标签与每个数值都要在（不能只剩一片颜色）；
 * 2. `valueFormat`：同一份数据按 `percent` 与 `price` 必须给出不同的文本
 *    （后端 `MATRIX_FORMATTERS` 是同一组语义，漂移会让表里与文里的数读起来不一致）；
 * 3. `highlight` 用**描边**而不是背景（打印/高对比模式才活得下来）；
 * 4. 窄栏降级成行式列表，且**数值一个不少**。
 */

const matrix = (overrides: Partial<MatrixBlockType> = {}): MatrixBlockType => ({
  type: 'matrix',
  title: '多周期共振矩阵',
  rowLabel: '日线',
  colLabel: '周线',
  rows: ['上行', '下行'],
  cols: ['10 日', '20 日'],
  cells: [
    { row: '上行', col: '10 日', value: 0.031 },
    { row: '上行', col: '20 日', value: -0.012 },
    { row: '下行', col: '10 日', value: null, label: '样本不足' },
    { row: '下行', col: '20 日', value: 0.004, highlight: true },
  ],
  valueFormat: 'percent',
  colorScale: 'diverging',
  footnote: '单元格为首行「后续 20 日均值收益」；样本少于 20 天显示 —。',
  ...overrides,
});

/** jsdom 里 `getBoundingClientRect()` 恒为 0，所以窄栏要靠显式打桩。 */
function stubWidth(width: number): () => void {
  const original = Element.prototype.getBoundingClientRect;
  Element.prototype.getBoundingClientRect = function patched(this: Element) {
    const rect = original.call(this);
    return { ...rect, width, height: rect.height } as DOMRect;
  };
  return () => {
    Element.prototype.getBoundingClientRect = original;
  };
}

describe('MatrixBlock', () => {
  it('渲染行列标签、每个数值与脚注，并带「系统计算｜」标题前缀', () => {
    render(<MatrixBlock block={matrix()} />);

    expect(screen.getByTestId('matrix-block')).toBeInTheDocument();
    // 标题前置「系统计算｜」（复用契约 captionPrefix）。
    expect(screen.getByText(/系统计算｜多周期共振矩阵/)).toBeInTheDocument();
    // 行列标签：既在表头，也在 caption 的"（行：…；列：…）"里。
    expect(screen.getAllByText('10 日').length).toBeGreaterThan(0);
    expect(screen.getAllByText('上行').length).toBeGreaterThan(0);
    // 数值按 percent 格式：比值 × 100，一位小数。
    expect(screen.getByText('3.1%')).toBeInTheDocument();
    expect(screen.getByText('-1.2%')).toBeInTheDocument();
    // `value: null` 的格子显示 label，而不是 0 或空白。
    expect(screen.getByText('样本不足')).toBeInTheDocument();
    expect(screen.getByText(/样本少于 20 天/)).toBeInTheDocument();
  });

  it('valueFormat 决定格式：percent 是比值、price/sharpe/number 是两位小数', () => {
    expect(formatMatrixValue(0.031, 'percent')).toBe('3.1%');
    expect(formatMatrixValue(-0.012, 'percent')).toBe('-1.2%');
    expect(formatMatrixValue(1980, 'price')).toBe('1,980.00');
    expect(formatMatrixValue(1.2345, 'sharpe')).toBe('1.23');
    expect(formatMatrixValue(-3, 'number')).toBe('-3.00');
    // null / NaN 一律 `—`：缺口不是 0。
    expect(formatMatrixValue(null, 'number')).toBe('—');
    expect(formatMatrixValue(Number.NaN, 'percent')).toBe('—');
    // 缺省（老数据没写 valueFormat）按 number 走。
    expect(formatMatrixValue(12, null)).toBe('12.00');
  });

  it('同一份数据换 valueFormat，单元格文本随之改变', () => {
    const { rerender } = render(<MatrixBlock block={matrix({ valueFormat: 'price' })} />);
    expect(screen.getByText('0.03')).toBeInTheDocument();
    rerender(<MatrixBlock block={matrix({ valueFormat: 'percent' })} />);
    expect(screen.getByText('3.1%')).toBeInTheDocument();
    expect(screen.queryByText('0.03')).not.toBeInTheDocument();
  });

  it('highlight 用描边表达，不用背景色（打印与高对比模式可读）', () => {
    render(<MatrixBlock block={matrix()} />);
    const cell = document.querySelector('[data-matrix-cell="下行/20 日"]');
    expect(cell).not.toBeNull();
    expect(cell).toHaveAttribute('data-highlight', 'true');
    // 描边（outline）是关键：背景色会被打印丢掉。
    expect(cell?.className).toContain('outline');
    // 其它格子没有描边。
    const plain = document.querySelector('[data-matrix-cell="上行/10 日"]');
    expect(plain).not.toHaveAttribute('data-highlight');
    expect(plain?.className).not.toContain('outline-2');
  });

  it('色阶只上背景，数值永远是文本（不靠颜色单独传达）', () => {
    const diverging = cellBackground(0.5, { min: -1, max: 1, diverging: true }, 'diverging');
    const negative = cellBackground(-0.5, { min: -1, max: 1, diverging: true }, 'diverging');
    expect(diverging).toContain('var(--accent)');
    expect(negative).toContain('var(--danger)');
    // 缺口不上色（null ≠ 0）。
    expect(cellBackground(null, { min: -1, max: 1, diverging: true }, 'diverging')).toBeNull();
    // 全正数据没有"中点"，diverging 不硬套双极色。
    expect(cellBackground(1, { min: 0, max: 2, diverging: false }, 'diverging')).toBeNull();
    // sequential 单调递增。
    expect(cellBackground(2, { min: 0, max: 2, diverging: false }, 'sequential')).toContain('--accent');
  });

  it('caption 不重复加前缀', () => {
    expect(matrixCaption('参数敏感性')).toBe('系统计算｜参数敏感性');
    expect(matrixCaption('系统计算｜参数敏感性')).toBe('系统计算｜参数敏感性');
  });

  it('窄栏（< 420px）降级为行式列表，且数值仍然可见', () => {
    const restore = stubWidth(360);
    try {
      render(<MatrixBlock block={matrix()} />);
      const figure = screen.getByTestId('matrix-block');
      expect(figure).toHaveAttribute('data-matrix-narrow', 'true');
      // 列表形态（每行一卡），不是 grid 表格。
      expect(screen.getByTestId('matrix-list')).toBeInTheDocument();
      expect(screen.queryByRole('table')).not.toBeInTheDocument();
      // 值一个不少：3.1% / -1.2% / 样本不足 / 0.4%。
      expect(screen.getByText('3.1%')).toBeInTheDocument();
      expect(screen.getByText('-1.2%')).toBeInTheDocument();
      expect(screen.getByText('样本不足')).toBeInTheDocument();
      expect(screen.getByText('0.4%')).toBeInTheDocument();
      // 列名与行名都在卡片里（脱离表头也能读懂）。
      expect(screen.getAllByText('20 日').length).toBeGreaterThan(0);
      expect(screen.getAllByText('下行').length).toBeGreaterThan(0);
    } finally {
      restore();
    }
  });

  it('宽栏（≥ 420px）保持表格形态', () => {
    const restore = stubWidth(640);
    try {
      render(<MatrixBlock block={matrix()} />);
      expect(screen.getByTestId('matrix-block')).not.toHaveAttribute('data-matrix-narrow');
      expect(screen.getByRole('table')).toBeInTheDocument();
      expect(screen.queryByTestId('matrix-list')).not.toBeInTheDocument();
    } finally {
      restore();
    }
  });

  it('量不到宽度时按「宽」处理（不把 0 当窄栏）', () => {
    // jsdom 默认为 0；这里不打算桩，正好验证默认行为。
    render(<MatrixBlock block={matrix()} />);
    expect(screen.getByRole('table')).toBeInTheDocument();
    expect(screen.queryByTestId('matrix-list')).not.toBeInTheDocument();
  });
});
