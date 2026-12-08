import { readFileSync, readdirSync } from 'node:fs';
import { resolve } from 'node:path';

import { describe, expect, it } from 'vitest';

import { copyShare } from '@/lib/copy.share';
import { landingFeatures } from '@/lib/copy.landing';
import { degradeThreshold } from '@/lib/copy.trust.panel';
import { GROUNDED_THRESHOLD, groundingPercentLabel } from '@/lib/grounding';
import type { GroundingQuality } from '@/lib/types';

/**
 * 缺陷 3 · L1：接地下比率在界面上**只有一个**文字形态（spec §3.3.2 / AC-TR-1~6）。
 *
 * 这组用例守的是线上那份报告的矛盾：
 * 601/602 被三处各自 `Math.round` 成 `100%`，于是同一屏上「100%」与「降级」并列。
 * 三条判据：
 *
 * 1. **取整规则**（AC-TR-1~5b）：差一个数字不许抹成满分；三种"不该有百分比"的态一律 `—`。
 * 2. **唯一实现**（AC-TR-6）：`web/components/` 全目录不得再出现接地百分比的手写取整。
 * 3. **阈值同源**（AC-TR-10 的一半）：界面上第一次说出「低于 90%」的阈值。
 */

const ROOT = process.cwd();
const source = (relative: string) => readFileSync(resolve(ROOT, relative), 'utf8');

/**
 * 一份形状完整、只关心三件事（分母 / 未接地 / 口径）的 grounding 载荷。
 *
 * 为什么不用字面量：`GroundingQuality` 有 12 个字段，逐个写在每条断言里会让
 * 「这条用例在测什么」被噪音淹没；这里只暴露与取整有关的入参。
 */
function grounding(
  factClaims: number,
  factMissing: number,
  extra: Partial<GroundingQuality> = {},
): GroundingQuality {
  return {
    factClaims,
    factMissing,
    totalMissing: factMissing,
    distinctMissing: factMissing,
    distinctClaims: factClaims,
    sampledBlocks: 0,
    sampledValues: 0,
    projectionClaims: 0,
    derivedClaims: 0,
    identifierClaims: 0,
    skipped: null,
    samples: [],
    rules: 'claims-v3',
    ...extra,
  };
}

describe('groundingPercentLabel · 取整规则（AC-TR-1~5b）', () => {
  it('★AC-TR-1：601/602 是 99.8%，不是 100%', () => {
    expect(groundingPercentLabel(grounding(602, 1), 0.9983)).toBe('99.8%');
  });

  it('★AC-TR-2：真的是满分才是 100%', () => {
    expect(groundingPercentLabel(grounding(602, 0), 1)).toBe('100%');
  });

  it('★AC-TR-3：43/51 取整成 84%', () => {
    expect(groundingPercentLabel(grounding(51, 8), 43 / 51)).toBe('84%');
  });

  it('★AC-TR-4：没有数据是「—」，不是 0%', () => {
    expect(groundingPercentLabel(undefined, null)).toBe('—');
    expect(groundingPercentLabel(null, undefined)).toBe('—');
  });

  it('★AC-TR-5：早期载荷只有列字段时按同一套取整', () => {
    expect(groundingPercentLabel(undefined, 0.9983)).toBe('99.8%');
    expect(groundingPercentLabel(undefined, 1)).toBe('100%');
    expect(groundingPercentLabel(undefined, 0.87)).toBe('87%');
  });

  it('★AC-TR-5b：legacy（无口径）与 insufficient（样本不足）一律「—」', () => {
    // `rules` 缺席 ⇒ legacy：口径不同，不给可比百分比。
    expect(groundingPercentLabel(grounding(602, 0, { rules: null }), 1)).toBe('—');
    // 样本不足压过任何漂亮的 1.0。
    expect(
      groundingPercentLabel(grounding(602, 0, { skipped: 'insufficient_sample' }), 1),
    ).toBe('—');
  });

  it('★AC-TR-1b：missing 态必须用引用次数做差，不能用「不同数值个数」', () => {
    // 评审发现：trustState().missing 是「不同数值个数」，而 total 是引用次数 —— 分母不同。
    // 44 次引用只对应 1 个不同数值时，用它做差会算出 (51-1)/51 = 98%，
    // 与同一行的「已核验 7/51」自相矛盾。这条用例钉住“分母唯一”。
    const oneValueManyReferences = grounding(51, 44, { distinctMissing: 1 });
    expect(groundingPercentLabel(oneValueManyReferences, 7 / 51)).toBe('14%');
    // 两种数一致时不回退既有行为：43/51 ⇒ 84%。
    expect(groundingPercentLabel(grounding(51, 8), 43 / 51)).toBe('84%');
  });
});

describe('唯一实现守卫（AC-TR-6）', () => {
  /**
   * 遍历 `web/components/` **全目录**（不是白名单子集）：审计抱怨的正是"三处并排"，
   * 只守其中两处等于把第三处留在那里。
   *
   * 豁免只有一个，且**具名列出**：`web/components/chart/` 里取整的是行情价格，不是接地率。
   */
  const COMPONENTS = resolve(ROOT, 'components');
  const EXEMPT_DIRS = [resolve(COMPONENTS, 'chart')];

  function walk(dir: string, out: string[] = []): string[] {
    for (const entry of readdirSync(dir, { withFileTypes: true })) {
      const full = resolve(dir, entry.name);
      if (entry.isDirectory()) {
        if (EXEMPT_DIRS.some((exempt) => full === exempt)) continue;
        walk(full, out);
      } else if (entry.name.endsWith('.tsx') || entry.name.endsWith('.ts')) {
        out.push(full);
      }
    }
    return out;
  }

  it('★AC-TR-6：没有任何组件自己把接地率四舍五入成百分比', () => {
    const offenders: string[] = [];
    for (const file of walk(COMPONENTS)) {
      const text = readFileSync(file, 'utf8');
      // 只认"接地相关"的取整：`groundedRatio` 参与的四舍五入或 toFixed(0)。
      if (/Math\.round\([^)]*groundedRatio/.test(text)) {
        offenders.push(`${file}: Math.round(groundedRatio)`);
      }
      if (/groundedRatio[^;\n]*toFixed\(0\)/.test(text)) offenders.push(`${file}: toFixed(0)`);
      if (/\.toFixed\(0\)[^;\n]*groundedRatio/.test(text)) offenders.push(`${file}: toFixed(0)`);
    }
    expect(offenders).toEqual([]);
  });

  it('★AC-TR-6 正控：遍历确实扫到了组件（否则上面的空数组只是空转）', () => {
    const files = walk(COMPONENTS);
    expect(files.length).toBeGreaterThan(50);
    expect(files.some((file) => file.endsWith('ReportHeader.tsx'))).toBe(true);
  });

  it('★AC-TR-6 豁免诚实性：被豁免的 chart 目录本来就不谈接地率', () => {
    for (const file of walk(resolve(COMPONENTS, 'chart'))) {
      expect(readFileSync(file, 'utf8')).not.toContain('groundedRatio');
    }
  });
});

describe('阈值文案（AC-TR-10 的另一半）', () => {
  it('★AC-TR-10：界面文案里写出的阈值与 GROUNDED_THRESHOLD 同源（90%）', () => {
    expect(GROUNDED_THRESHOLD).toBe(0.9);
    // 阈值句随面板按需加载（评审 R-1），所以它在 `copy.trust.panel.ts` 里。
    expect(degradeThreshold).toContain('90%');
    expect(degradeThreshold).toContain('0.9');
  });
});

describe('承诺 ↔ 入口（AC-SH-7 / AC-SH-9 / AC-SH-10）', () => {
  it('★AC-SH-7：落地页承诺「分享」⇒ 分享按钮必须有含「分享」的可访问名', () => {
    expect(landingFeatures.reuse.body).toContain('分享');
    expect(copyShare.ariaLabel).toContain('分享');
  });

  it('★AC-SH-9：copy.ts 不超过 800 行（CLAUDE.md §二 阈值）', () => {
    const lines = source('lib/copy.ts').split('\n').length;
    expect(lines).toBeLessThanOrEqual(800);
  });

  it('★AC-SH-10：新文案模块存在，且 page.tsx 里不再硬编码那句承诺', () => {
    expect(source('lib/copy.landing.ts')).toContain('刷新与分享都不变');
    expect(source('lib/copy.share.ts')).toContain('ariaLabel');
    expect(source('app/page.tsx')).not.toContain('刷新与分享都不变');
  });
});
