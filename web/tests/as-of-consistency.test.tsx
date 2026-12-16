import { render, screen, within } from '@testing-library/react';
import { describe, expect, it } from 'vitest';

import { ReportPanel } from '@/components/report/ReportPanel';
import type { ExecSummaryBlock, ReportDetail } from '@/lib/types';

import { depthDetail } from './depthHarness';

/**
 * 回归：同一份报告的「数据时点」曾经出现两种格式与两个时间。
 *
 * 缺陷现场（NVDA 报告）：
 * - 报告头摘要：`数据时点 2026/12/11 04:00`（`dateTime(doc.asOf, timezone)`，仪器时区）
 * - 正文结论卡：`数据时点 2026-12-11T09:00:49Z`（直接打印 `block.asOf` 原始 UTC 串）
 *
 * 二者来自同一个 `asOf`（`2026-12-11T09:00:49Z`）。这里断言同一页面所有
 * 「数据时点」都是同一时区、同一格式、同一时间值，且不回显 ISO/UTC 原串。
 */

const AS_OF = '2026-12-11T09:00:49Z';
const INSTRUMENT_TIMEZONE = 'America/New_York';
/** 2026-12-11T09:00:49Z 在纽约是 04:00（UTC−5）。 */
const EXPECTED_DISPLAY = '2026/12/11 04:00';

function execSummary(asOf: string): ExecSummaryBlock {
  return {
    type: 'execSummary',
    rating: 'buy',
    targetPrice: 1980,
    horizonDays: 90,
    upside: 0.123,
    confidence: 0.62,
    confidenceBasis: '证据覆盖 9/12 章。',
    reasons: ['理由一', '理由二', '理由三'],
    risks: ['风险一', '风险二', '风险三'],
    asOf,
    depthLevel: 2,
  };
}

function detailWithSummaryBlock(): ReportDetail {
  const base = depthDetail();
  return {
    ...base,
    report: { ...base.report, asOf: AS_OF },
    doc: {
      ...base.doc,
      asOf: AS_OF,
      sections: base.doc.sections.map((section) =>
        section.id === 'thesis'
          ? { ...section, blocks: [...section.blocks, execSummary(AS_OF)] }
          : section,
      ),
    },
  };
}

describe('数据时点一致性（同一报告页）', () => {
  it('报告头与结论卡的「数据时点」同一时区、同一格式、同一时间值，且不回显 ISO 原串', async () => {
    const detail = detailWithSummaryBlock();
    render(
      <ReportPanel
        instrumentName="英伟达"
        instrumentSymbol="NVDA"
        timezone={INSTRUMENT_TIMEZONE}
        reports={[detail.report]}
        detail={detail}
        onGenerate={() => undefined}
        onSelectVersion={() => undefined}
        onExport={() => undefined}
      />,
    );

    // 结论卡是 next/dynamic 的 async chunk，首帧是占位符 —— 用 findBy 等它到位。
    const card = await screen.findByTestId('exec-summary-card');
    const cardText = card.textContent ?? '';
    expect(cardText).toContain(`数据时点 ${EXPECTED_DISPLAY}`);
    expect(cardText).not.toContain(AS_OF);

    // 报告头（摘要开头）用同一个格式化入口与同一个时区。
    const header = screen.getByText(/^数据时点 /, { selector: 'p' });
    expect(header.textContent).toContain(`数据时点 ${EXPECTED_DISPLAY}`);
    expect(header.textContent).not.toContain(AS_OF);

    // 整页层面：所有「数据时点 X」的取值集合只有一个 —— 不允许两种写法并存。
    const pageText = document.body.textContent ?? '';
    const shown = Array.from(pageText.matchAll(/数据时点\s*(\S+(?:\s+\d{2}:\d{2})?)/g)).map((m) => m[1]);
    expect(new Set(shown)).toEqual(new Set([EXPECTED_DISPLAY]));
    expect(pageText).not.toContain('09:00:49');

    // 结论卡里的深度档位仍在（口径信息没有因为修缺陷被删掉）。
    expect(within(card).getByText('深度 L2')).toBeInTheDocument();
  });
});
