'use client';

/**
 * 「降级」面板的内容（缺陷 3 / spec §3.3.3 / AC-TR-7~10）。
 *
 * 与 `DegradeBadge` 分开的理由有三：
 *
 * 1. **单文件 ≤ 800 行、单方法 ≤ 50 行**（`CLAUDE.md` §二）：徽标的两种形态 + 面板
 *    挤在一处必然越过 50 行的方法阈值；
 * 2. 面板只在用户**真的点开**时才需要（`DegradeBadge` 把它放在按需加载的分支里），
 *    拆成独立模块让"没点开就不下载"成为结构事实；
 * 3. 解释性长句与阈值句住在 `lib/copy.trust.panel.ts`，**首屏不带它们**（评审 R-1）。
 */

import { copy } from '@/lib/copy';
import { degradeCodeLabel } from '@/lib/copy.trust';
import { degradeExplain, degradeSeparates, degradeThreshold } from '@/lib/copy.trust.panel';

export interface DegradePanelProps {
  reasons?: readonly string[] | null;
  /** 已核验那一行的文字；`null` ⇒ 整行不出现（不写 "0/0"）。 */
  verified: string | null;
}

/** 成因清单 + 三行固定说明（分离口径 / 阈值 / 已核验）。 */
export function DegradePanel({ reasons, verified }: DegradePanelProps) {
  const list = reasons ?? [];

  return (
    <div className="max-w-[320px] space-y-2 p-2 text-[11.5px] leading-relaxed text-[var(--text-secondary)]">
      {list.length > 0 ? (
        <ul className="space-y-1.5">
          {list.map((code, index) => {
            // 未知码原样显示原始 code（后端新增、前端未镜像）：宁可难看，不可静默。
            const label = degradeCodeLabel(code);
            const explain = degradeExplain(code);
            return (
              <li key={`${code}-${index}`}>
                <span className="font-medium text-[var(--text-primary)]">{label}</span>
                {explain ? (
                  <span className="block text-[var(--text-tertiary)]">{explain}</span>
                ) : null}
              </li>
            );
          })}
        </ul>
      ) : (
        // 评审 R-05：成因缺席只说"未记录具体原因"，**不**替后端猜"因为是早期报告"。
        <p>{copy.trust.degrade.unknown}</p>
      )}
      <div className="border-t border-[var(--border-subtle)] pt-1.5 text-[var(--text-tertiary)]">
        <p>{degradeSeparates}</p>
        <p>{degradeThreshold}</p>
        {verified ? <p>{verified}</p> : null}
      </div>
    </div>
  );
}
