'use client';

import { cn } from '@/lib/cn';
import { copyEvidencePro } from '@/lib/copy.evidence.pro';

/**
 * 置信度环 + 档位（spec §15.2）。
 *
 * 0..1 的连续值对读者没有意义（"0.62 算高还是中？"），所以映射成三档，同时**保留
 * 数字本身**：档位是帮助判断的粗刻度，数字是可复核的原始值，两者都要在。
 *
 * `confidenceBasis` 走 `title`（原生 tooltip）+ `aria-description`：这是"依据"，
 * 不是装饰。鼠标悬停能看到、读屏器能听到、键盘聚焦也能触发（`tabIndex=0`），
 * 不需要引入第二套浮层组件。
 *
 * 环复用了 `QuotaRing` 的**形态**（同一个 SVG 圆环、同样的 `strokeDasharray`），
 * 但语义完全不同：额度是"还剩多少"，置信度是"有多确定"。所以这里不 import 它——
 * 把额度环的数据结构塞进置信度会立刻让两边的读法都变味。
 */

export type ConfidenceBand = 'low' | 'medium' | 'high';

/** 0..1 → 三档。阈值取 0.4 / 0.7：与 §7.1 的"证据覆盖 < 40% 不宜给高置信"同口径。 */
export function confidenceBand(value: number): ConfidenceBand {
  if (!Number.isFinite(value) || value < 0.4) return 'low';
  if (value < 0.7) return 'medium';
  return 'high';
}

const BAND: Record<ConfidenceBand, { label: string; tone: string }> = {
  low: { label: copyEvidencePro.confidence.low, tone: 'var(--warn)' },
  medium: { label: copyEvidencePro.confidence.medium, tone: 'var(--info)' },
  high: { label: copyEvidencePro.confidence.high, tone: 'var(--accent)' },
};

export interface ConfidenceMeterProps {
  /** 0..1。越界会被夹到 [0,1]，但**不重算**档位阈值。 */
  value: number;
  /** 置信度依据（后端 `confidenceBasis`）。缺省时不渲染 tooltip 入口。 */
  basis?: string | null;
  size?: number;
  className?: string;
}

export function ConfidenceMeter({ value, basis, size = 56, className }: ConfidenceMeterProps) {
  const clamped = Math.max(0, Math.min(1, Number.isFinite(value) ? value : 0));
  const band = confidenceBand(clamped);
  const { label, tone } = BAND[band];
  const stroke = 4;
  const radius = (size - stroke) / 2;
  const circumference = 2 * Math.PI * radius;
  const percent = Math.round(clamped * 100);
  const description = `置信度 ${percent}%（${label}）${basis ? `：${basis}` : ''}`;

  return (
    <div
      data-testid="confidence-meter"
      data-band={band}
      tabIndex={basis ? 0 : undefined}
      title={basis ?? undefined}
      aria-label={description}
      aria-description={basis ?? undefined}
      className={cn('flex shrink-0 items-center gap-1.5', className)}
    >
      <span className="relative inline-flex items-center justify-center" style={{ width: size, height: size }}>
        <svg width={size} height={size} viewBox={`0 0 ${size} ${size}`} className="-rotate-90" aria-hidden="true">
          <circle cx={size / 2} cy={size / 2} r={radius} fill="none" stroke="var(--bg-surface-3)" strokeWidth={stroke} />
          {/* 没有 transition/animation：增减动画在 `prefers-reduced-motion` 下本来就要关，
              而这里的值在一次渲染内不会变，动画只是噪音。 */}
          <circle
            cx={size / 2}
            cy={size / 2}
            r={radius}
            fill="none"
            stroke={tone}
            strokeWidth={stroke}
            strokeLinecap="round"
            strokeDasharray={`${circumference * clamped} ${circumference}`}
          />
        </svg>
        <span
          aria-hidden="true"
          className="num absolute text-[11px] font-semibold tabular-nums text-[var(--text-primary)]"
        >
          {percent}
        </span>
      </span>
      <span className="flex flex-col leading-tight">
        <span className="text-[9.5px] text-[var(--text-tertiary)]">{copyEvidencePro.confidence.label}</span>
        <span className="text-[11px] font-medium" style={{ color: tone }}>
          {label}
        </span>
      </span>
    </div>
  );
}
