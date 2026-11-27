'use client';

import { Copy, Printer } from 'lucide-react';
import { useId } from 'react';

import { copyBilling, yuan } from '@/lib/copy.billing';
import { dateTime } from '@/lib/format';
import { notify } from '../ui/Toast';
import type { BillingReceipt } from '@/lib/types';

import { Button } from '../ui/Button';

export interface SubscriptionReceiptProps {
  receipt: BillingReceipt;
  /** 打印时隐藏外层的导航/按钮（`@media print` 里 `[data-print='hide']` 一律不显示）。 */
  className?: string;
}

/** 复制到剪贴板：`navigator.clipboard` 不可用时退回 `execCommand`（老浏览器 / http 源）。 */
async function copyText(text: string): Promise<boolean> {
  try {
    if (navigator.clipboard?.writeText) {
      await navigator.clipboard.writeText(text);
      return true;
    }
  } catch {
    // 落到下面的兜底
  }
  try {
    const area = document.createElement('textarea');
    area.value = text;
    area.setAttribute('readonly', '');
    area.style.position = 'fixed';
    area.style.opacity = '0';
    document.body.appendChild(area);
    area.select();
    const ok = document.execCommand('copy');
    document.body.removeChild(area);
    return ok;
  } catch {
    return false;
  }
}

function Row({ label, children, mono }: { label: string; children: React.ReactNode; mono?: boolean }) {
  return (
    <div className="flex items-baseline justify-between gap-3 border-b border-[var(--border-subtle)]/60 py-1.5 last:border-b-0">
      <dt className="shrink-0 text-[11.5px] text-[var(--text-tertiary)]">{label}</dt>
      <dd className={`min-w-0 break-all text-right text-[12px] text-[var(--text-primary)] ${mono ? 'num font-mono text-[11.5px]' : ''}`}>
        {children}
      </dd>
    </div>
  );
}

/**
 * 订阅凭证（需求「凭证」的落点，§28.2.8 第 2 条）。
 *
 * 三条产品判断：
 *
 * * **只读但可复制**：凭证是凭据，不是表单。整块可一键复制成文本，比让人逐字段抄好；
 * * **可打印**：`window.print()` + 专用 `@media print` 样式，**不引入 PDF 依赖**（D-28-12）。
 *   打印时隐藏按钮与外层导航（`[data-print='hide']`），只留凭证本身；
 * * **校验码说明来源**：它是 `sha256(subscriptionId + periodEnd)` 前 12 位，由公开字段推导，
 *   供客服核对"这张凭证是不是我们发的"，**不带任何权限含义**。
 */
export function SubscriptionReceipt({ receipt, className }: SubscriptionReceiptProps) {
  const headingId = useId();
  const t = copyBilling.receipt;

  const plain = [
    `${t.subscriptionId}: ${receipt.subscriptionId}`,
    `${t.plan}: ${receipt.planName}`,
    `${t.period}: ${receipt.periodStart} → ${receipt.periodEnd}`,
    `${t.amount}: ${yuan(receipt.amountCents)}`,
    `${t.payType}: ${receipt.payType || copyBilling.common.none}`,
    `${t.outTradeNo}: ${receipt.outTradeNo || copyBilling.common.none}`,
    `${t.status}: ${
      copyBilling.subscription.status[
        receipt.status as keyof typeof copyBilling.subscription.status
      ] ?? receipt.status
    }`,
    `${t.issuedAt}: ${receipt.issuedAt}`,
    `${t.checksum}: ${receipt.checksum}`,
  ].join('\n');

  async function handleCopy() {
    if (await copyText(plain)) notify.copied();
    else notify.error(copyBilling.common.loadFailed);
  }

  return (
    <section
      aria-labelledby={headingId}
      className={`rounded-[var(--radius-lg)] border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-4 ${className ?? ''}`}
      data-testid="subscription-receipt"
    >
      <div className="flex flex-wrap items-start justify-between gap-2" data-print="hide">
        <div>
          <h2 id={headingId} className="text-[12.5px] font-semibold tracking-tight text-[var(--text-primary)]">
            {t.title}
          </h2>
          <p className="mt-0.5 text-[11.5px] text-[var(--text-tertiary)]">{t.subtitle}</p>
        </div>
        <div className="flex shrink-0 items-center gap-1.5">
          <Button size="sm" variant="ghost" leadingIcon={<Copy className="size-3.5" aria-hidden="true" />} onClick={handleCopy}>
            {copyBilling.common.copy}
          </Button>
          <Button
            size="sm"
            variant="ghost"
            leadingIcon={<Printer className="size-3.5" aria-hidden="true" />}
            onClick={() => window.print()}
          >
            {t.print}
          </Button>
        </div>
      </div>

      <dl className="mt-2">
        <Row label={t.subscriptionId} mono>
          {receipt.subscriptionId}
        </Row>
        <Row label={t.plan}>{receipt.planName}</Row>
        <Row label={t.period}>
          {dateTime(receipt.periodStart)} → {dateTime(receipt.periodEnd)}
        </Row>
        <Row label={t.amount}>{yuan(receipt.amountCents)}</Row>
        <Row label={t.payType}>{receipt.payType || copyBilling.common.none}</Row>
        <Row label={t.outTradeNo} mono>
          {receipt.outTradeNo || copyBilling.common.none}
        </Row>
        <Row label={t.issuedAt}>{dateTime(receipt.issuedAt)}</Row>
        <Row label={t.status}>
          {copyBilling.subscription.status[receipt.status as keyof typeof copyBilling.subscription.status] ?? receipt.status}
        </Row>
        <Row label={t.checksum} mono>
          {receipt.checksum}
        </Row>
      </dl>
    </section>
  );
}
