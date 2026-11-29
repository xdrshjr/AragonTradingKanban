import { describe, expect, it } from 'vitest';

import {
  STUDIO_KEYS, studioDefinitions, studioPercentile,
} from '@/lib/indicatorStudio';
import { buildStudioPaneModel, paneReferenceLines } from '@/lib/studioPaneModel';
import type { ChartDetails, StudioKey } from '@/lib/types';

/**
 * C′ 修复的复现／验证脚手架（诊断归档件，不参与 `npm test`）。
 *
 * 归档位置在 `docs/` 下，而 `web/vitest.config.ts` 的 `include` 只收
 * `tests/**`，所以默认 runner 不会收集它。要执行先复制：
 *
 *     python -c "import shutil; shutil.copy('docs/diagnoses/studio-pane-model-divergence/repro_studio_divergence.test.ts','web/tests/repro_studio_divergence.test.ts')"
 *     cd web
 *     npx vitest run tests/repro_studio_divergence.test.ts --reporter=verbose
 *
 * 修复前本文件断言的是**缺陷本身**（4 条全绿 = 缺陷存在）；修复后这些断言全部
 * 失败，因此这里改为断言**修复后的口径**，四绿即代表缺陷不再出现。
 */

const COUNT = 240;

type Series = Array<number | null>;

function chart(
  overrides: Partial<Record<StudioKey, Series>> = {},
  barsUsed?: number,
): ChartDetails {
  const series = Object.fromEntries(STUDIO_KEYS.map(key => [
    key, overrides[key] ?? Array.from({ length: COUNT }, () => null),
  ])) as Record<StudioKey, Series>;
  return {
    indicatorStudio: {
      version: 'indicator-studio/v1',
      weightsVersion: 'indicator-studio/v1',
      definitions: studioDefinitions(null),
      series,
      ...(barsUsed === undefined ? {} : { barsUsed }),
    },
  } as unknown as ChartDetails;
}

/** 单调递增 0..239：任意两个不同的 120 根窗口必然给出不同分位。 */
const RAMP: Series = Array.from({ length: COUNT }, (_, i) => i);

describe('VERIFY：三副图呈现模型已对齐渲染真源', () => {
  it('D1 分位窗口截至该根 → caption 与面板同源，无前视泄漏', () => {
    const CURSOR = 200;
    // 渲染真源口径（`IndicatorStudioPanel.tsx:75` `values.slice(0, index + 1)`）：
    // 窗口 = 下标 81..200，200 是窗内最大值 → 100 分位。
    const asOf = studioPercentile(
      RAMP.slice(0, CURSOR + 1), RAMP[CURSOR] ?? null);
    expect(asOf).toBe(100);

    const model = buildStudioPaneModel(
      chart({ panicIndex: RAMP }), 'panicIndex', [CURSOR])!;
    // 修复前 caption 是「分位 68」：窗口被换成末 120 根（下标 120..239），
    // 用该根之后的数据给当期打分。
    expect(model.caption).toContain(`分位 ${Math.round(asOf!)}`);
    expect(model.caption).not.toContain('分位 68');
  });

  it('D1b 早期光标：两侧都不报分位（对齐后端 low<0 → None）', () => {
    const CURSOR = 50;
    expect(studioPercentile(RAMP.slice(0, CURSOR + 1), RAMP[CURSOR] ?? null))
      .toBeNull();
    const model = buildStudioPaneModel(
      chart({ panicIndex: RAMP }), 'panicIndex', [CURSOR])!;
    // 修复前这里照报「分位 0」——为一个不存在的窗口编造读数。
    expect(model.caption).not.toContain('分位');
  });

  it('D2 经典三件参考线不再有模型侧平行定义', () => {
    // 修复前模型给 rsi14 的 30/70，渲染侧 `levels` 表也给 30/70，
    // 而 `readSlot` 的 50 无人消费——三份定义彼此不一致。
    expect(paneReferenceLines('rsi14')).toEqual([]);
    expect(paneReferenceLines('kdjK')).toEqual([]);
    expect(paneReferenceLines('macd')).toEqual([]);
  });

  it('D4 未给观察区间不再谎报 null_series', () => {
    const model = buildStudioPaneModel(
      chart({ panicIndex: RAMP }, RAMP.length), 'panicIndex', [])!;
    // 修复前：`[].every(...) === true` → 恒为 'null_series'。
    expect(model.emptyReason).toBeNull();
    expect(model.points).toEqual([]);
    expect(model.caption).not.toContain('当前区间无有效读数');
  });
});
