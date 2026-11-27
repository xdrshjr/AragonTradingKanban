import { describe, expect, it } from 'vitest';

import {
  CAPTION_PREFIX,
  DEPTH_SECTION_IDS,
  EVIDENCE_CONTRACT,
  isEvidenceBlock,
  isEvidenceMetrics,
  resolveDimensionTarget,
  sectionOfBlockId,
  sectionShortLabel,
  stripCaptionPrefix,
} from '@/lib/evidence';
import type { Block } from '@/lib/types';

const table = (caption: string): Block => ({
  type: 'table',
  caption,
  columns: [{ key: 'a', label: 'A' }],
  rows: [{ a: 1 }],
});

describe('lib/evidence 读 contracts/report_evidence.json', () => {
  it('保留词来自契约：前缀、三个深度章与短标签', () => {
    expect(CAPTION_PREFIX).toBe('系统计算｜');
    expect([...DEPTH_SECTION_IDS]).toEqual(['news', 'technicals', 'outlook']);
    expect(sectionShortLabel('news')).toBe('资讯');
    expect(sectionShortLabel('technicals')).toBe('技术');
    expect(sectionShortLabel('outlook')).toBe('研判');
    // 既有五章没有短标：标题本就 ≤ 4 字。
    expect(sectionShortLabel('thesis')).toBeNull();
  });

  it('所有系统表 caption 都以保留前缀开头', () => {
    for (const caption of Object.values(EVIDENCE_CONTRACT.captions)) {
      expect(caption.startsWith(CAPTION_PREFIX)).toBe(true);
    }
  });

  it('isEvidenceBlock：只认带前缀的表；模型写的表与解读 callout 不带角标', () => {
    expect(isEvidenceBlock(table(`${CAPTION_PREFIX}技术评分卡｜来源 [S4]`), 'technicals')).toBe(true);
    expect(isEvidenceBlock(table('普通表'), 'technicals')).toBe(false);
    // 识别限定在深度章：别的章里同名前缀不算（防止模型伪造）。
    expect(isEvidenceBlock(table(`${CAPTION_PREFIX}x`), 'thesis')).toBe(false);
    expect(isEvidenceBlock({ type: 'callout', tone: 'insight', title: '技术面解读', text: 'x' }, 'technicals')).toBe(false);
  });

  it('图表：深度章内一律是系统图；band 恒是系统图', () => {
    const chart = (kind: 'line' | 'band'): Block => ({
      type: 'chart',
      chart: { kind, title: 't', xAxis: { type: 'category', labels: [] }, series: [] },
    });
    expect(isEvidenceBlock(chart('line'), 'technicals')).toBe(true);
    expect(isEvidenceBlock(chart('line'), 'fundamentals')).toBe(false);
    expect(isEvidenceBlock(chart('band'), 'fundamentals')).toBe(true);
  });

  it('指标卡：标签落在契约白名单内才算系统指标', () => {
    const labels = EVIDENCE_CONTRACT.metricsLabels.news!;
    expect(isEvidenceMetrics(labels.map((label) => ({ label, value: '1' })), 'news')).toBe(true);
    expect(isEvidenceMetrics([{ label: '营业收入', value: '1' }], 'news')).toBe(false);
    expect(isEvidenceMetrics(labels.map((label) => ({ label, value: '1' })), 'fundamentals')).toBe(false);
  });

  it('stripCaptionPrefix / sectionOfBlockId', () => {
    expect(stripCaptionPrefix(`${CAPTION_PREFIX}事件分布`)).toBe('事件分布');
    expect(stripCaptionPrefix('无前缀')).toBe('无前缀');
    expect(sectionOfBlockId('news#3')).toBe('news');
    expect(sectionOfBlockId('keyMetrics')).toBeNull();
  });

  it('resolveDimensionTarget：优先定位到依据表，找不到则只切章节', () => {
    const sections = [
      { id: 'technicals', blocks: [table('x'), table(`${EVIDENCE_CONTRACT.captions.scorecard}｜来源`)] },
      { id: 'fundamentals', blocks: [] },
    ];
    expect(resolveDimensionTarget({ id: 'technicals' }, sections)).toEqual({ sectionId: 'technicals', blockId: 'technicals#1' });
    expect(resolveDimensionTarget({ id: 'fundamentals' }, sections)).toEqual({ sectionId: 'fundamentals', blockId: null });
    expect(resolveDimensionTarget({ id: 'news' }, sections)).toBeNull();
  });
});
