'use client';

import { useEffect, useRef, useState } from 'react';

import { billingApi } from '@/lib/billing';
import type { BillingOrder, BillingOrderStatus } from '@/lib/types';

/** 轮询的终止状态：到达即停（已付 / 关单 / 退款都算"不用再问了"）。 */
const TERMINAL: ReadonlySet<BillingOrderStatus> = new Set<BillingOrderStatus>([
  'paid',
  'refunded',
  'closed',
  'expired',
  'failed',
]);

/** 起始间隔 2 s，指数退避到 10 s 封顶；总时长上限 5 分钟（§28.2.8 第 3 条）。 */
const START_MS = 2_000;
const MAX_MS = 10_000;
const TOTAL_MS = 5 * 60 * 1_000;

export interface UseOrderStatusOptions {
  /** 订单号（我方 `outTradeNo`）。空则完全不轮询。 */
  outTradeNo: string | null;
  /** 外部已知的订单状态：一旦进入终止态就停。 */
  status: BillingOrderStatus | null;
  /** 每次拿到新订单时回调（收银台据此切换三态）。 */
  onOrder?: (order: BillingOrder) => void;
  /** 关掉轮询（例如用户已经取消订单）。 */
  enabled?: boolean;
}

export interface UseOrderStatusResult {
  /** 最近一次的订单快照；`null` 表示还没成功取到。 */
  order: BillingOrder | null;
  /** 轮询是否仍在继续（用于显示"正在确认到账…"）。 */
  polling: boolean;
  /** 轮询因超时停止（不是失败，只是不再自动问）。 */
  timedOut: boolean;
  /** 立刻查一次（「我已完成支付」也走它）。 */
  refresh: () => Promise<BillingOrder | null>;
}

/**
 * 订单状态轮询（`useOrderStatus`，§28.2.8 第 3 条）。
 *
 * 四件必须做对的事：
 *
 * 1. **指数退避**：2 s → 4 s → 8 s → 10 s 封顶。秒级狂刷会被限速（`billing.sync` 是 6/min），
 *    用户看到的会是 429 而不是"正在确认"。
 * 2. **到终止态立刻停**：已付/已关单再问下去只是浪费请求。
 * 3. **卸载即清**：`useEffect` 的清理函数 `clearTimeout`，与 `useGenerationStream` 同写法。
 *    不清理会在切页后继续打后端，并且 `setState` 到已卸载组件。
 * 4. **超时只停不清**：5 分钟后停止自动轮询，但保留「我已完成支付」手动入口 ——
 *    用户可能真的晚付了，那时自动轮询已经停了，必须还能手动触发。
 *
 * 注意这里**只读**：它调用 `GET /billing/orders/{id}`，从不 `sync`。
 * 把回跳参数当凭据、或让轮询顺手把订单改已付，都是 D-28-8 明令禁止的。
 */
export function useOrderStatus({
  outTradeNo,
  status,
  onOrder,
  enabled = true,
}: UseOrderStatusOptions): UseOrderStatusResult {
  const [order, setOrder] = useState<BillingOrder | null>(null);
  const [polling, setPolling] = useState(false);
  const [timedOut, setTimedOut] = useState(false);

  const onOrderRef = useRef(onOrder);
  onOrderRef.current = onOrder;
  // 同步的"还要不要继续"开关：state 是异步的，定时器回调里读不到最新值。
  const activeRef = useRef(false);

  const done = status !== null && TERMINAL.has(status);

  const fetchOnce = useRef<() => Promise<BillingOrder | null>>(async () => null);
  fetchOnce.current = async (): Promise<BillingOrder | null> => {
    if (!outTradeNo) return null;
    try {
      const next = await billingApi.orders({ limit: 20 }).then((list) => list.items.find((item) => item.outTradeNo === outTradeNo) ?? null);
      if (next) {
        setOrder(next);
        onOrderRef.current?.(next);
      }
      return next;
    } catch {
      // 轮询失败不该弹错：网络抖一下很常见，下一轮会再试。
      return null;
    }
  };

  useEffect(() => {
    if (!outTradeNo || !enabled || done) {
      activeRef.current = false;
      setPolling(false);
      return;
    }
    activeRef.current = true;
    setPolling(true);
    setTimedOut(false);
    let delay = START_MS;
    let elapsed = 0;
    let timer: ReturnType<typeof setTimeout> | null = null;

    const tick = async () => {
      const next = await fetchOnce.current();
      if (!activeRef.current) return;
      if (next && TERMINAL.has(next.status)) {
        activeRef.current = false;
        setPolling(false);
        return;
      }
      elapsed += delay;
      if (elapsed >= TOTAL_MS) {
        activeRef.current = false;
        setPolling(false);
        setTimedOut(true);
        return;
      }
      delay = Math.min(MAX_MS, delay * 2);
      timer = setTimeout(tick, delay);
    };

    timer = setTimeout(tick, START_MS);
    return () => {
      activeRef.current = false;
      if (timer) clearTimeout(timer);
      setPolling(false);
    };
  }, [outTradeNo, enabled, done]);

  return { order, polling, timedOut, refresh: () => fetchOnce.current() };
}

/** 「剩余支付时限」倒计时（`expiresAt` → 本地 `mm:ss`）。过期返回 `0`。 */
export function useCountdown(expiresAt: string | null): number {
  const remaining = (): number => {
    if (!expiresAt) return 0;
    const end = Date.parse(expiresAt);
    if (!Number.isFinite(end)) return 0;
    return Math.max(0, Math.floor((end - Date.now()) / 1_000));
  };
  const [seconds, setSeconds] = useState(remaining);

  useEffect(() => {
    setSeconds(remaining());
    const timer = setInterval(() => setSeconds(remaining()), 1_000);
    return () => clearInterval(timer);
    // `expiresAt` 变了才重建计时器。
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [expiresAt]);

  return seconds;
}

/** `125` → `02:05`。 */
export function countdownText(seconds: number): string {
  const safe = Math.max(0, Math.floor(seconds));
  const mm = String(Math.floor(safe / 60)).padStart(2, '0');
  const ss = String(safe % 60).padStart(2, '0');
  return `${mm}:${ss}`;
}
