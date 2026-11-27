import { describe, expect, it } from 'vitest';

import { countdownText } from '@/components/billing/OrderStatusPoller';
import { billingErrorText, gatewayMissingText, copyBilling } from '@/lib/copy.billing';
import { ORDER_STATUS_TONES, SUBSCRIPTION_STATUS_TONES } from '@/lib/billingAdmin';
import { PERMISSION_CONTRACT_VERSION, GUEST_PERMISSIONS, roleHas, permissionsForRole } from '@/lib/permissions';
import type { BillingOrderStatus, BillingSubscriptionStatus } from '@/lib/types';

/**
 * 计费流程的纯逻辑断言（`spec §28.2.8` / §28.4.3）。
 *
 * 这里测的是"不依赖 DOM 也能判定对错"的部分：
 *
 * * **错误码 → 人话**：后端返回稳定码，前端映射；漏掉一个码就会退化成"操作失败"。
 * * **状态色板覆盖完整**：新增一个状态却忘了配色，界面上会渲染成 `undefined`。
 * * **倒计时格式**：`02:05` 这种形态被用户在收银台上盯着看，不能出现 `2:5`。
 * * **权限矩阵的三条负向断言**（AC-328c 的前端一侧）：与
 *   `api/tests/test_contract_permissions.py` 双向守着同一份 JSON。
 */

describe('错误码映射：漏一个码就退化成"操作失败"', () => {
  const errorCodes = Object.keys(copyBilling.errors).filter((code) => code !== 'default');

  it.each(errorCodes)('%s 有中文文案', (code) => {
    const text = billingErrorText(code);
    expect(text).toBeTruthy();
    expect(text).not.toBe(copyBilling.errors.default);
  });

  it('未知码退化为兜底文案，而不是把原始码暴露给用户', () => {
    expect(billingErrorText('some_unmapped_code')).toBe(copyBilling.errors.default);
    expect(billingErrorText(null)).toBe(copyBilling.errors.default);
  });

  it('网关缺配置时把缺失项拼进提示（用户要看到"缺哪一项"）', () => {
    const text = billingErrorText('billing_gateway_incomplete', ['zpayPid', 'zpayKey']);
    expect(text).toContain('商户 ID');
    expect(text).toContain('商户密钥');
  });

  it('模拟支付被拒有专门文案（P0 护栏的用户侧反馈）', () => {
    expect(billingErrorText('mock_pay_forbidden')).toBe(copyBilling.errors.mock_pay_forbidden);
  });

  it('缺失项翻译成可读名称，未知项原样显示', () => {
    expect(gatewayMissingText(['zpayPid', 'publicBaseUrl'])).toContain('商户 ID');
    expect(gatewayMissingText(['zpayPid', 'publicBaseUrl'])).toContain('站点公开地址');
    expect(gatewayMissingText(['somethingElse'])).toBe('somethingElse');
  });
});

describe('状态色板：每个状态都有配色（否则渲染成 undefined）', () => {
  const orderStatuses: BillingOrderStatus[] = [
    'created',
    'pending',
    'paid',
    'failed',
    'expired',
    'refunded',
    'closed',
  ];
  const subscriptionStatuses: BillingSubscriptionStatus[] = [
    'pending',
    'active',
    'expired',
    'cancelled',
    'superseded',
  ];

  it.each(orderStatuses)('订单状态 %s 有中文标签与色板', (status) => {
    expect(copyBilling.orders.statusLabel[status]).toBeTruthy();
    expect(ORDER_STATUS_TONES[status]).toBeTruthy();
  });

  it.each(subscriptionStatuses)('订阅状态 %s 有中文标签与色板', (status) => {
    expect(copyBilling.subscription.status[status]).toBeTruthy();
    expect(SUBSCRIPTION_STATUS_TONES[status]).toBeTruthy();
  });

  it('已支付用 accent（正向），失败用 danger —— 语义不能反', () => {
    expect(ORDER_STATUS_TONES.paid).toBe('accent');
    expect(ORDER_STATUS_TONES.failed).toBe('danger');
  });
});

describe('倒计时：收银台上被盯着看的数字', () => {
  it.each([
    [0, '00:00'],
    [5, '00:05'],
    [65, '01:05'],
    [125, '02:05'],
    [1800, '30:00'],
  ])('%s 秒 → %s', (seconds, expected) => {
    expect(countdownText(seconds)).toBe(expected);
  });

  it('负数夹到 0（过期不该显示 -00:05）', () => {
    expect(countdownText(-30)).toBe('00:00');
  });
});

describe('权限矩阵的计费部分（AC-328c 的前端一侧）', () => {
  it('契约版本仍是 1（只增词表，不改结构）', () => {
    expect(PERMISSION_CONTRACT_VERSION).toBe(1);
  });

  it('guest 可看定价页，但不能下单', () => {
    expect(GUEST_PERMISSIONS).toContain('billing.read');
    expect(GUEST_PERMISSIONS).not.toContain('billing.subscribe');
  });

  it('user 能下单，admin 能管计费，但都拿不到网关配置权限', () => {
    expect(roleHas('user', 'billing.subscribe')).toBe(true);
    expect(roleHas('admin', 'admin.billing.manage')).toBe(true);
    expect(roleHas('admin', 'billing.gateway.manage')).toBe(false);
    expect(roleHas('root', 'billing.gateway.manage')).toBe(true);
  });

  it('service（API 令牌）三个计费权限全无 —— 令牌泄露不能拿来买东西或改网关', () => {
    for (const permission of [
      'billing.subscribe',
      'admin.billing.manage',
      'billing.gateway.manage',
    ]) {
      expect(roleHas('service', permission)).toBe(false);
    }
  });

  it('前端展开与后端一致：root 是 admin 的超集，admin 是 user 的超集', () => {
    const guest = new Set(permissionsForRole('guest'));
    const user = new Set(permissionsForRole('user'));
    const admin = new Set(permissionsForRole('admin'));
    const root = new Set(permissionsForRole('root'));
    for (const item of guest) expect(user.has(item)).toBe(true);
    for (const item of user) expect(admin.has(item)).toBe(true);
    for (const item of admin) expect(root.has(item)).toBe(true);
  });
});

describe('模拟支付文案（D-28-2 的可见证据，附录 D 一字不许改）', () => {
  it('横幅与按钮是两段**不同**的文案：一个是告知，一个是动作', () => {
    expect(copyBilling.mock.banner).not.toBe(copyBilling.mock.confirm);
  });

  it('横幅明确说"不会产生任何真实扣款"', () => {
    expect(copyBilling.mock.banner).toContain('不会产生任何真实扣款');
  });

  it('按钮明确说"不扣款"', () => {
    expect(copyBilling.mock.confirm).toContain('不扣款');
  });

  it('取消确认说清"不退款"（这是唯一一次用户会混淆取消与退款的机会）', () => {
    expect(copyBilling.subscription.cancelConfirm).toContain('不退款');
  });
});
