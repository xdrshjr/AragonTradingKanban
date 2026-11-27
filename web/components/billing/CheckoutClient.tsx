'use client';

import { ArrowLeft, CheckCircle2, Copy, Loader2, QrCode, RefreshCw, Smartphone } from 'lucide-react';
import Link from 'next/link';
import { useRouter } from 'next/navigation';
import { useEffect, useMemo, useState } from 'react';

import { billingApi, takeCheckoutParams } from '@/lib/billing';
import { cn } from '@/lib/cn';
import { billingErrorText, copyBilling, yuan } from '@/lib/copy.billing';
import { dateTime } from '@/lib/format';
import type { BillingOrder, BillingOrderCreated } from '@/lib/types';

import { Badge } from '../ui/Badge';
import { Button } from '../ui/Button';
import { Segmented } from '../ui/Tabs';
import { notify } from '../ui/Toast';
import { MockPayNotice } from './MockPayNotice';
import { countdownText, useCountdown, useOrderStatus } from './OrderStatusPoller';

export interface CheckoutClientProps {
  outTradeNo: string;
  /** 服务端直出的订单快照（拿不到时为 `null`，客户端会自己取）。 */
  initialOrder: BillingOrder | null;
  /** 服务端直出的下单响应（含 `payUrl` / `img` / `submitFields`）；刷新过页面时为 `null`。 */
  initialCreated: BillingOrderCreated | null;
}

type PayType = 'alipay' | 'wxpay';

/**
 * 收银台主体（`spec §28.2.8` 第 3 条）。
 *
 * **三态呈现**（P1-13），按网关返回的字段优先级取用，任何时候都同时给出「我已完成支付」：
 *
 * | 网关返回 | 呈现 |
 * | --- | --- |
 * | 有 `img` | `<img>` 直显二维码（零依赖，仓库禁止引二维码库，但展示远端图片不需要库） |
 * | 无 `img`、有 `qrCode` | 同上（兼容网关版本差异） |
 * | 只有 `payUrl` | 可点击链接 + 「复制支付链接」 |
 * | 移动端 / 微信内置 | 自提交表单跳 `submit.php`（微信内跳转会被拦，§27 说明微信是真实流量） |
 *
 * **mock 模式不可能被误认为真支付**：顶部固定 amber 横幅 + 按钮文案「模拟支付（不扣款）」
 * + `warning` 配色。这三条是 D-28-2 的可见证据，也是需求"默认模拟支付"的落地形态。
 *
 * 页面**只读**：轮询打 `GET /billing/orders/{id}`，从不 `sync`。
 * 唯一会改状态的是用户的两次显式点击（「模拟支付」/「我已完成支付」），
 * 因为回跳参数可以被伪造（D-28-8）。
 */
export function CheckoutClient({ outTradeNo, initialOrder, initialCreated }: CheckoutClientProps) {
  const router = useRouter();
  const t = copyBilling.checkout;
  const [order, setOrder] = useState<BillingOrder | null>(initialOrder);
  const [payType, setPayType] = useState<PayType>((initialOrder?.payType as PayType) ?? 'alipay');
  const [busy, setBusy] = useState(false);
  // 支付参数是**一次性**的：下单后由 `PricingClient` / `BillingClient` 暂存进
  // `sessionStorage`，本页挂载时取回并立即删除（`takeCheckoutParams`）。
  // 为什么不靠 RSC：RSC 跑在**下一次请求**里，那时下单响应早已丢失，收银台会退化成
  // 「只有一个我已完成支付按钮」——真实支付下用户根本无码可扫（评审 I-28-5）。
  const [created, setCreated] = useState<BillingOrderCreated | null>(initialCreated);

  // ★D-28-25（G-6）：参数丢了就回源。
  //
  // `sessionStorage` 一旦为空（新标签页打开支付链接 / 隐私模式禁用 storage），
  // 真实支付下收银台只剩「我已完成支付」，**用户根本看不到二维码**。
  // `GET /billing/orders/{id}/pay-params` 是只读幂等的回源接口（不建单、不改状态），
  // 这里在拿到订单后自动补一次；失败则安静降级（下面仍显示订单号 + 我已完成支付）。
  const [healing, setHealing] = useState(false);

  useEffect(() => {
    if (initialCreated) return;
    const stashed = takeCheckoutParams(outTradeNo);
    if (stashed) {
      setCreated(stashed);
      return;
    }
    const orderId = initialOrder?.id ?? order?.id;
    if (!orderId) return;
    const currentStatus = initialOrder?.status;
    if (currentStatus && currentStatus !== 'created' && currentStatus !== 'pending') return;
    let cancelled = false;
    setHealing(true);
    billingApi
      .payParams(orderId)
      .then((params) => {
        if (!cancelled) setCreated(params);
      })
      .catch(() => {
        // 静默降级：403/422 说明这单本来就不该展示支付参数，
        // 网络错误则由用户点「我已完成支付」重试。这里不该弹错误横幅。
      })
      .finally(() => {
        if (!cancelled) setHealing(false);
      });
    return () => {
      cancelled = true;
    };
  }, [initialCreated, outTradeNo, initialOrder?.id, initialOrder?.status, order?.id]);

  const status = order?.status ?? null;
  const { polling, refresh } = useOrderStatus({
    outTradeNo,
    status,
    onOrder: setOrder,
  });
  const seconds = useCountdown(order?.expiresAt ?? null);

  // 状态一变到 `paid` 就跳订阅中心：用户不该在收银台上等一个已经完成的动作。
  useEffect(() => {
    if (status === 'paid') {
      notify.success(t.confirmed);
      router.replace('/billing');
    }
  }, [status, router, t.confirmed]);

  const isMock = (order?.provider ?? created?.mode ?? 'mock') === 'mock';
  const isPaid = status === 'paid';
  const isExpired = status === 'expired' || (seconds === 0 && status !== 'paid');
  const isClosed = status === 'closed' || status === 'refunded' || status === 'failed';

  // 二维码来源归一：`img` 优先，其次 `qrCode`（网关版本差异，spec §28.2.8-3 第 2 行）。
  // 少了这一步，网关只回 `qr_code` 时收银台就是一片空白。
  const qrSrc = useMemo(() => created?.img ?? created?.qrCode ?? null, [created]);

  // 移动端 / 微信内置：只有 zpay 且拿到 `submitFields` 时才有整页跳转模式。
  const submitMode = useMemo(() => {
    if (isMock || !created?.submitUrl || !created.submitFields) return null;
    return created;
  }, [created, isMock]);

  async function handleMockPay() {
    if (!order || busy) return;
    setBusy(true);
    try {
      await billingApi.mockPay(order.id);
      // 服务端已把权益发好；这里主动取一次，让订阅中心立刻是新的。
      await refresh();
    } catch (error) {
      const code = (error as { code?: string }).code ?? null;
      notify.error(billingErrorText(code));
    } finally {
      setBusy(false);
    }
  }

  async function handleSync() {
    if (!order || busy) return;
    setBusy(true);
    try {
      const next = await billingApi.sync(order.id);
      setOrder(next);
      if (next.status !== 'paid') notify.info(t.notYet);
    } catch (error) {
      const code = (error as { code?: string }).code ?? null;
      notify.error(billingErrorText(code));
    } finally {
      setBusy(false);
    }
  }

  async function handleCancel() {
    if (!order || busy) return;
    setBusy(true);
    try {
      await billingApi.cancelOrder(order.id);
      notify.success(t.cancelled);
      router.replace('/billing');
    } catch (error) {
      const code = (error as { code?: string }).code ?? null;
      notify.error(billingErrorText(code));
    } finally {
      setBusy(false);
    }
  }

  async function handleCopyLink() {
    const link = created?.payUrl ?? qrSrc ?? '';
    if (!link) return;
    try {
      await navigator.clipboard.writeText(link);
      notify.copied();
    } catch {
      notify.error(copyBilling.common.loadFailed);
    }
  }

  return (
    <div className="mx-auto w-full max-w-[880px]">
      <div className="mb-3 flex items-center justify-between gap-3">
        <Link
          href="/billing"
          className="inline-flex items-center gap-1.5 text-[12px] text-[var(--text-secondary)] transition-colors hover:text-[var(--text-primary)]"
        >
          <ArrowLeft className="size-3.5" aria-hidden="true" />
          {copyBilling.common.back}
        </Link>
        <Badge tone={isMock ? 'warn' : 'info'}>{isMock ? t.payMethod : 'Zpay'}</Badge>
      </div>

      {isMock ? <MockPayNotice className="mb-3" /> : null}

      <div className="grid gap-3 lg:grid-cols-[minmax(0,1fr)_minmax(0,1.1fr)]">
        {/* 左：订单摘要 */}
        <section
          aria-labelledby="checkout-summary"
          className="rounded-[var(--radius-lg)] border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-4"
        >
          <h1 id="checkout-summary" className="text-[13px] font-semibold tracking-tight text-[var(--text-primary)]">
            {t.orderSummary}
          </h1>
          <dl className="mt-3 space-y-2 text-[12px]">
            <div className="flex items-baseline justify-between gap-2">
              <dt className="text-[var(--text-tertiary)]">{t.plan}</dt>
              <dd className="text-[var(--text-primary)]">{order?.planName ?? copyBilling.common.none}</dd>
            </div>
            <div className="flex items-baseline justify-between gap-2">
              <dt className="text-[var(--text-tertiary)]">{t.amount}</dt>
              <dd className="num text-[16px] font-semibold text-[var(--text-primary)]">
                {order ? yuan(order.amountCents) : copyBilling.common.none}
              </dd>
            </div>
            <div className="flex items-baseline justify-between gap-2">
              <dt className="text-[var(--text-tertiary)]">{t.outTradeNo}</dt>
              <dd className="num break-all text-right font-mono text-[11px] text-[var(--text-secondary)]">
                {outTradeNo}
              </dd>
            </div>
            <div className="flex items-baseline justify-between gap-2">
              <dt className="text-[var(--text-tertiary)]">{t.expiresIn}</dt>
              <dd
                className={cn(
                  'num',
                  isExpired ? 'text-[var(--danger)]' : seconds <= 300 ? 'text-[var(--warn)]' : 'text-[var(--text-primary)]',
                )}
              >
                {isExpired ? t.expired : countdownText(seconds)}
              </dd>
            </div>
            {order ? (
              <div className="flex items-baseline justify-between gap-2">
                <dt className="text-[var(--text-tertiary)]">{copyBilling.orders.createdAt}</dt>
                <dd className="text-[var(--text-secondary)]">{dateTime(order.createdAt)}</dd>
              </div>
            ) : null}
          </dl>
        </section>

        {/* 右：支付区（三态） */}
        <section
          aria-labelledby="checkout-pay"
          className="rounded-[var(--radius-lg)] border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-4"
        >
          <h2 id="checkout-pay" className="text-[13px] font-semibold tracking-tight text-[var(--text-primary)]">
            {t.payMethod}
          </h2>

          {isPaid ? (
            <div className="mt-4 flex items-center gap-2 rounded-[var(--radius-sm)] border border-[var(--accent)]/35 bg-[var(--accent-weak)] px-3 py-2 text-[12px] text-[var(--accent)]">
              <CheckCircle2 className="size-4 shrink-0" aria-hidden="true" />
              {t.confirmed}
            </div>
          ) : isExpired || isClosed ? (
            <div className="mt-4 space-y-2">
              <p className="text-[12px] text-[var(--text-secondary)]">{isExpired ? t.expired : t.notYet}</p>
              <Link
                href="/pricing"
                className="inline-flex h-8 items-center rounded-[var(--radius-sm)] bg-[var(--accent)] px-3 text-[13px] font-medium text-[var(--accent-text)]"
              >
                {t.retryNew}
              </Link>
            </div>
          ) : (
            <>
              {!isMock ? (
                <div className="mt-3">
                  <Segmented
                    value={payType}
                    onChange={(next) => setPayType(next)}
                    ariaLabel={t.payMethod}
                    options={[
                      { value: 'alipay', label: t.alipay },
                      { value: 'wxpay', label: t.wxpay },
                    ]}
                  />
                </div>
              ) : null}

              {/* 三态之一：二维码图片（零依赖） */}
              {!isMock && qrSrc ? (
                <div className="mt-3 flex flex-col items-center gap-2">
                  {/* eslint-disable-next-line @next/next/no-img-element */}
                  <img
                    src={qrSrc}
                    alt={t.qrHint}
                    width={200}
                    height={200}
                    className="size-[200px] rounded-[var(--radius-sm)] border border-[var(--border-subtle)] bg-white object-contain p-1"
                  />
                  <p className="text-[11.5px] text-[var(--text-tertiary)]">{t.qrHint}</p>
                </div>
              ) : null}

              {/* 三态之二：只有支付链接 */}
              {!isMock && !qrSrc && created?.payUrl ? (
                <div className="mt-3 space-y-2">
                  <a
                    href={created.payUrl}
                    target="_blank"
                    rel="noreferrer"
                    className="flex items-center gap-1.5 break-all rounded-[var(--radius-sm)] border border-[var(--border-strong)] bg-[var(--bg-surface-2)] px-2.5 py-2 text-[11.5px] text-[var(--accent)] hover:underline"
                  >
                    <QrCode className="size-3.5 shrink-0" aria-hidden="true" />
                    {created.payUrl}
                  </a>
                  <Button size="sm" variant="ghost" leadingIcon={<Copy className="size-3.5" aria-hidden="true" />} onClick={handleCopyLink}>
                    {t.copyPayLink}
                  </Button>
                </div>
              ) : null}

              {/* 三态之三：整页跳转（移动端 / 微信内置）。用原生 form，不需要 JS 提交。 */}
              {submitMode ? (
                <form method="post" action={submitMode.submitUrl ?? ''} className="mt-3">
                  {Object.entries(submitMode.submitFields ?? {}).map(([key, value]) => (
                    <input key={key} type="hidden" name={key} value={value} />
                  ))}
                  <p className="mb-1.5 flex items-start gap-1.5 text-[11.5px] text-[var(--text-tertiary)]">
                    <Smartphone className="mt-0.5 size-3.5 shrink-0" aria-hidden="true" />
                    {t.wechatHint}
                  </p>
                  <Button type="submit" variant="primary" block leadingIcon={<Loader2 className="size-3.5" aria-hidden="true" />}>
                    {t.openPayPage}
                  </Button>
                </form>
              ) : null}

              {/* 支付参数缺失时：`healing` 期间说明「正在向网关重新取一次」，
                  失败后落到同一句提示（用户仍可用下面的「我已完成支付」）。 */}
              {!isMock && !created ? (
                <p className="mt-3 flex items-center gap-1.5 text-[11.5px] text-[var(--text-tertiary)]">
                  {healing ? <Loader2 className="size-3.5 animate-spin" aria-hidden="true" /> : null}
                  {healing ? t.loading : t.healingFallback}
                </p>
              ) : null}

              {/* 主按钮：mock 与真实支付是**不同文案 + 不同配色**（D-28-2 的可见证据）。 */}
              <div className="mt-4 space-y-2">
                {isMock ? (
                  <Button variant="warning" block loading={busy} onClick={handleMockPay}>
                    {copyBilling.mock.confirm}
                  </Button>
                ) : (
                  <Button
                    variant="secondary"
                    block
                    loading={busy || polling}
                    leadingIcon={polling ? <Loader2 className="size-3.5 animate-spin" aria-hidden="true" /> : <RefreshCw className="size-3.5" aria-hidden="true" />}
                    onClick={handleSync}
                  >
                    {polling ? t.checking : t.ivePaid}
                  </Button>
                )}
                {isMock ? (
                  <p className="text-center text-[11px] text-[var(--text-tertiary)]">{copyBilling.mock.confirmHint}</p>
                ) : null}
              </div>

              <div className="mt-3 flex items-center justify-between border-t border-[var(--border-subtle)] pt-2">
                <Button size="sm" variant="ghost" onClick={handleCopyLink}>
                  {t.copyPayLink}
                </Button>
                <Button size="sm" variant="ghost" onClick={handleCancel} disabled={busy}>
                  {t.cancelOrder}
                </Button>
              </div>
            </>
          )}
        </section>
      </div>
    </div>
  );
}
