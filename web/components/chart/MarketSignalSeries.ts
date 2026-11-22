import {
  customSeriesDefaultOptions, type CustomData, type CustomSeriesOptions,
  type CustomSeriesWhitespaceData, type ICustomSeriesPaneRenderer,
  type ICustomSeriesPaneView, type PaneRendererCustomData,
  type PriceToCoordinateConverter, type Time,
} from 'lightweight-charts';

interface SignalPoint extends CustomData { value: number }
type CanvasTarget = Parameters<ICustomSeriesPaneRenderer['draw']>[0];

/** 4.2 的原生折线会跨过空点。carrier 保留每根 K 线的逻辑索引。 */
export class MarketSignalSeries
implements ICustomSeriesPaneView<Time, SignalPoint> {
  private frame: PaneRendererCustomData<Time, SignalPoint> | null = null;
  private color = '';

  update(frame: PaneRendererCustomData<Time, SignalPoint>, options: CustomSeriesOptions) {
    this.frame = frame;
    this.color = options.color;
  }

  renderer(): ICustomSeriesPaneRenderer { return this; }

  draw(target: CanvasTarget, toY: PriceToCoordinateConverter) {
    const frame = this.frame;
    if (!frame?.visibleRange) return;
    const { bars, visibleRange } = frame;
    target.useMediaCoordinateSpace(({ context: ctx }) => {
      ctx.strokeStyle = this.color;
      ctx.fillStyle = this.color;
      ctx.lineWidth = 1.5;
      ctx.beginPath();
      for (let i = visibleRange.from; i < visibleRange.to; i++) {
        const point = bars[i]!;
        const y = toY(point.originalData.value);
        if (y === null) continue;
        const connects = i > visibleRange.from
          && bars[i - 1]!.time === point.time - 1;
        if (connects) ctx.lineTo(point.x, y);
        else ctx.moveTo(point.x, y);
        const continues = i + 1 < visibleRange.to
          && bars[i + 1]!.time === point.time + 1;
        if (!connects && !continues) {
          ctx.fillRect(point.x - 1.25, y - 1.25, 2.5, 2.5);
        }
      }
      ctx.stroke();
    });
  }

  priceValueBuilder(point: SignalPoint) { return [point.value]; }
  isWhitespace(point: CustomSeriesWhitespaceData<Time>): point is CustomSeriesWhitespaceData<Time> {
    return !('value' in point);
  }
  defaultOptions() { return customSeriesDefaultOptions; }
  destroy() { this.frame = null; }
}
