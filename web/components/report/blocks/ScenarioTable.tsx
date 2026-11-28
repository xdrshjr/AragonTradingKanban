'use client';

import { Fragment, useState } from 'react';

import { cn } from '@/lib/cn';
import { num } from '@/lib/format';
import type { Scenario } from '@/lib/types';

/**
 * 三情景表（`scenario` 块，spec §15.2 / §7.1）。
 *
 * 与 `MiscBlocks.ScenarioTable` 的区别只有两处，但两处都是本轮评审要的：
 *
 * 1. **概率显示为条形**（宽度 = prob）。三张卡并列时，0.25/0.50/0.25 与
 *    0.46/0.31/0.23 在数字上要读一会儿，在条上是一眼。条只是冗余编码：
 *    百分数永远在旁边，色盲与黑白打印都能读。
 * 2. **`invalidators` 行内折叠**。证伪条件占两三行正文，全铺开会把"三情景一览"
 *    变成"三情景长文"；折叠后默认只露"证伪条件（N）"，点开才展开。
 *
 * ★契约现状（诚实说明）：`scenario` 块的 schema 目前**只有**
 * `name / targetPrice / probability / assumptions`（`report_doc.schema.json::$defs.scenario`
 * 是 `additionalProperties: false`），所以 `invalidators` 现在还传不过来。
 * 本组件接受一个**显式的可选 prop**（按情景名索引），而不是去块里读一个不存在的
 * 字段：这样后端哪天真把 `invalidators` 加进块里，只要调用点把它传进来即可，
 * 渲染层一行不用改；而在那之前，折叠区只是不出现，不会伪造内容。
 */

const TONE: Record<string, { label: string; bar: string; text: string }> = {
  bear: { label: '悲观', bar: 'bg-[var(--chart-down)]', text: 'text-[var(--chart-down)]' },
  base: { label: '中性', bar: 'bg-[var(--accent)]', text: 'text-[var(--accent)]' },
  bull: { label: '乐观', bar: 'bg-[var(--chart-up)]', text: 'text-[var(--chart-up)]' },
};

export interface ScenarioTableProps {
  scenarios: Scenario[];
  /**
   * 情景名 → 证伪条件。**刻意不从 `Scenario` 里读**：那个类型里没有这个字段
   * （schema `additionalProperties: false`），凭空读它就是在撒谎。
   */
  invalidators?: Partial<Record<Scenario['name'], readonly string[]>> | null;
}

export function ScenarioTable({ scenarios, invalidators }: ScenarioTableProps) {
  const [open, setOpen] = useState<Scenario['name'] | null>(null);

  return (
    <div
      data-testid="scenario-table"
      className="overflow-hidden rounded-[var(--radius-md)] border border-[var(--border-subtle)]"
    >
      <table className="w-full border-collapse text-[11.5px]">
        <caption className="sr-only">三情景：概率、目标价与证伪条件</caption>
        <thead>
          <tr className="bg-[var(--bg-surface-2)] text-[10px] text-[var(--text-tertiary)]">
            <th scope="col" className="px-2 py-1 text-left font-medium">情景</th>
            <th scope="col" className="w-[38%] px-2 py-1 text-left font-medium">概率</th>
            <th scope="col" className="px-2 py-1 text-right font-medium">目标价</th>
            <th scope="col" className="px-2 py-1 text-right font-medium">证伪</th>
          </tr>
        </thead>
        <tbody>
          {scenarios.map((scenario) => {
            const tone = TONE[scenario.name] ?? TONE.base!;
            const items = invalidators?.[scenario.name] ?? [];
            const expanded = open === scenario.name;
            const probText = `${(scenario.probability * 100).toFixed(0)}%`;
            return (
              <Fragment key={scenario.name}>
                <tr className="border-t border-[var(--border-subtle)] align-top">
                  <th scope="row" className={cn('px-2 py-1.5 text-left font-medium', tone.text)}>
                    {tone.label}
                  </th>
                  <td className="px-2 py-1.5">
                    <span className="flex items-center gap-1.5">
                      <span
                        aria-hidden="true"
                        className="h-[5px] min-w-[2px] flex-1 overflow-hidden rounded-full bg-[var(--bg-surface-3)]"
                      >
                        <span
                          data-testid={`scenario-bar-${scenario.name}`}
                          data-prob={scenario.probability}
                          className={cn('block h-full rounded-full', tone.bar)}
                          style={{ width: `${Math.round(Math.max(0, Math.min(1, scenario.probability)) * 10_000) / 100}%` }}
                        />
                      </span>
                      {/* 数字永远在：条只是帮助扫视，不是唯一编码。 */}
                      <span className="num shrink-0 tabular-nums text-[10.5px] text-[var(--text-secondary)]">
                        {probText}
                      </span>
                    </span>
                  </td>
                  <td className="num px-2 py-1.5 text-right tabular-nums text-[var(--text-primary)]">
                    {num(scenario.targetPrice, 2)}
                  </td>
                  <td className="px-2 py-1.5 text-right">
                    {items.length > 0 ? (
                      <button
                        type="button"
                        aria-expanded={expanded}
                        onClick={() => setOpen(expanded ? null : scenario.name)}
                        className="rounded px-1 py-0.5 text-[10.5px] text-[var(--text-tertiary)] transition-colors duration-[var(--dur-fast)] hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)] motion-reduce:transition-none"
                      >
                        {expanded ? '收起' : `证伪条件（${items.length}）`}
                      </button>
                    ) : (
                      <span className="text-[10.5px] text-[var(--text-tertiary)]">—</span>
                    )}
                  </td>
                </tr>
                <tr className="border-0">
                  <td colSpan={4} className="px-2 pb-1.5 text-[10.5px] leading-snug text-[var(--text-tertiary)]">
                    {scenario.assumptions}
                  </td>
                </tr>
                {expanded && items.length > 0 ? (
                  <tr data-testid={`scenario-invalidators-${scenario.name}`}>
                    <td colSpan={4} className="px-2 pb-2">
                      <ul className="m-0 list-disc space-y-0.5 pl-4 text-[10.5px] leading-snug text-[var(--text-secondary)]">
                        {items.map((item) => (
                          <li key={item}>{item}</li>
                        ))}
                      </ul>
                    </td>
                  </tr>
                ) : null}
              </Fragment>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}
