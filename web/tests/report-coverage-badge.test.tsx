import { render } from '@testing-library/react';
import { describe, expect, it } from 'vitest';

import { ReportPanel } from '@/components/report/ReportPanel';
import type { ProfessionalCoverage } from '@/lib/types';

import { depthDetail } from './depthHarness';

/**
 * 覆盖度徽标（Bug B）：可见文本、`title` 与报告 JSON 的覆盖/缺章数据必须互相一致。
 *
 * 线上形状：`professionalCoverage={sectionsExpected:12, sectionsPresent:12, missing:['macro','peers'],
 * blocksExpected:24, blocksPresent:24, score:1.0}`，徽标可见文本却是「覆盖 100%」，
 * `title` 同节点写「覆盖 12/12 章 · 缺：宏观与市场背景、同业对比与相对估值」。
 */

function renderWithCoverage(coverage: ProfessionalCoverage) {
  const detail = depthDetail();
  detail.report.quality.professionalCoverage = coverage;
  return render(
    <ReportPanel
      instrumentName="贵州茅台"
      reports={[detail.report]}
      detail={detail}
      onGenerate={() => undefined}
      onSelectVersion={() => undefined}
      onExport={() => undefined}
    />,
  );
}

const titledBadge = () => {
  const title = `覆盖 `;
  const badge = [...document.querySelectorAll('span[title]')]
    .find((el) => (el.getAttribute('title') ?? '').startsWith(title));
  expect(badge).toBeTruthy();
  return badge as HTMLSpanElement;
};

describe('覆盖度徽标 — 可见文本 / title / JSON 同源', () => {
  it('缺章时：可见文本是章节口径，title 带同一组数，且不出现「100%」', () => {
    renderWithCoverage({
      sectionsExpected: 12,
      sectionsPresent: 9,
      missing: ['flows', 'macro', 'peers'],
      blocksExpected: 24,
      blocksPresent: 20,
      score: 0.8333,
    });
    const badge = titledBadge();
    expect(badge.textContent).toBe('覆盖 9/12 章');
    expect(badge.textContent).not.toContain('100%');
    const title = badge.getAttribute('title') ?? '';
    expect(title).toContain('覆盖 9/12 章');
    expect(title).toContain('块覆盖 83%（20/24）');
    expect(title).toContain('缺：资金面与市场情绪');
    expect(title).toContain('宏观与市场背景');
    expect(title).toContain('同业对比与相对估值');
    // 缺章 ⇒ 警示色（warn）
    expect(badge.className).toContain('warn');
  });

  it('无缺章时：可见文本与 title 一致，满分才显示 100%', () => {
    renderWithCoverage({
      sectionsExpected: 12,
      sectionsPresent: 12,
      missing: [],
      blocksExpected: 24,
      blocksPresent: 24,
      score: 1.0,
    });
    const badge = titledBadge();
    expect(badge.textContent).toBe('覆盖 12/12 章');
    expect(badge.getAttribute('title')).toBe('覆盖 12/12 章 · 块覆盖 100%（24/24）');
    expect(badge.className).not.toContain('warn');
  });
});
