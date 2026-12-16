/**
 * 计费域的全部文案（spec §28.2.8 / 附录 D）。
 *
 * 集中管理是既有约定（`copy.ts` / `copy.admin.ts` / `copy.chart.ts` 都是这个模式）：
 * 一处改文案，全站跟着变，不会出现"定价页叫基础版、收银台叫 basic"这种漂移。
 *
 * ★附录 D 点名"一字不许改"的三段：模拟支付横幅、确认按钮、到期提醒。它们的措辞是
 * D-28-2（默认模拟支付）的可见证据，改动必须同步走查截图。
 */

import type { AdminBillingSettings } from './types';

/** 分 → `¥0.10` 形态的字符串。**不经过浮点**：`0.1 + 0.2 != 0.3`（D-28-1）。 */
export function yuan(cents: number | null | undefined): string {
  const value = typeof cents === 'number' && Number.isFinite(cents) ? Math.trunc(cents) : 0;
  const sign = value < 0 ? '-' : '';
  const abs = Math.abs(value);
  return `${sign}¥${Math.floor(abs / 100)}.${String(abs % 100).padStart(2, '0')}`;
}

/** 单纯的分 → `0.10`（不带货币符号，用于输入框回填）。 */
export function centsToYuanText(cents: number): string {
  const value = Math.trunc(cents);
  return `${Math.floor(value / 100)}.${String(Math.abs(value % 100)).padStart(2, '0')}`;
}

/** `"0.10"` → `10`。解析失败返回 `null`（调用方决定怎么提示，不静默当 0）。 */
export function yuanTextToCents(text: string): number | null {
  const trimmed = text.trim();
  if (!/^\d{1,9}(\.\d{0,2})?$/.test(trimmed)) return null;
  const [whole, fraction = ''] = trimmed.split('.');
  return Number(whole) * 100 + Number((fraction + '00').slice(0, 2));
}

export const copyBilling = {
  title: '订阅与计费',
  pricingTitle: '选择套餐',
  /**
   * ★定价页缺陷 5：「四档可选」与免费版的「当前默认」互斥——免费版是**默认启用**的一档，
   * 不参与"可选"。文案改成"多档"并把免费版单独说明，与卡底控件说的是同一件事。
   */
  pricingSubtitle: '付费套餐可随时升降级，免费版默认启用；不自动续费，到期前会提醒。',
  billingTitle: '订阅中心',
  billingSubtitle: '查看当前套餐、凭证与全部订单。',

  nav: {
    pricing: '定价',
    billing: '订阅中心',
    recharge: '额度充值',
    adminBilling: '计费',
    adminBillingSubtitle: '套餐、订阅、订单与支付网关',
  },

  common: {
    loading: '加载中…',
    retry: '重试',
    cancel: '取消',
    confirm: '确认',
    save: '保存',
    saved: '已保存',
    copy: '复制',
    copied: '已复制到剪贴板',
    close: '关闭',
    back: '返回',
    none: '—',
    unlimited: '不限量',
    free: '免费',
    perMonth: '/ {days} 天',
    recommended: '推荐',
    currentPlan: '当前套餐',
    loadFailed: '读取失败',
    requestId: '排障编号',
  },

  plan: {
    /**
     * ★定价页缺陷 5：免费版是**默认启用**的一档，不是"可选但已选"。原文「当前默认」
     * 与页头「四档可选」互斥，且它渲染在禁用的 `<Button>` 里，读起来像"你选了它"。
     */
    defaultPlan: '免费版默认启用',
    subscribeNow: '立即订阅',
    upgrade: '升级',
    renew: '续费',
    changePlan: '更换套餐',
    notPurchasable: '不可购买',
    continueToPay: '前往支付',
    perCycle: '/ 周期',
    dailyReport: '每日报告',
    dailyDeepAsk: '每日深度追问',
    periodGrant: '周期赠送',
    features: '权益',
    compareTitle: '套餐对照',
    column: {
      feature: '项目',
      price: '价格',
      dailyReport: '每日报告',
      /** ★定价页缺陷 5：与卡片区 `plan.dailyDeepAsk` 同一名词，否则同页像两个额度。 */
      dailyDeepAsk: '每日深度追问',
      periodGrant: '周期赠送',
      period: '周期',
    },
  },

  checkout: {
    title: '收银台',
    subtitle: '请在有效期内完成支付。',
    orderSummary: '订单摘要',
    plan: '套餐',
    amount: '金额',
    outTradeNo: '订单号',
    expiresIn: '剩余支付时限',
    expiresSoon: '即将过期',
    payMethod: '支付方式',
    alipay: '支付宝',
    wxpay: '微信支付',
    loading: '正在获取支付信息…',
    /** 回源失败后的降级说明（D-28-25：不让用户面对"什么都没有"）。 */
    healingFallback: '当前无法自动取回支付信息，可点「我已完成支付」重试确认',
    qrHint: '请使用对应 App 扫码完成支付',
    copyPayLink: '复制支付链接',
    submitHint: '正在跳转支付…',
    wechatHint: '微信内无法直接扫码，请点「打开支付页面」完成支付',
    openPayPage: '打开支付页面',
    ivePaid: '我已完成支付',
    checking: '正在确认到账…',
    confirmed: '支付成功，权益已生效',
    notYet: '尚未确认到账，可稍后再点一次',
    cancelOrder: '取消订单',
    cancelled: '订单已取消',
    expired: '订单已过期，请重新下单',
    retryNew: '重新下单',
    goToBilling: '去订阅中心',
    backToPricing: '返回定价页',
    /** ★收银台 404：订单号不存在/不属于当前账号，文案必须是订单语境而不是标的语境。 */
    notFoundTitle: '订单不存在',
    notFoundBody: '这个订单号不存在、已失效，或者不属于当前账号。请回订阅中心重新下单。',
  },

  /**
   * ★D-28-2 的可见证据：模拟支付**绝不能**被误认为真支付（附录 D 一字不许改）。
   */
  mock: {
    banner: '模拟支付模式 — 不会产生任何真实扣款，点击下方按钮即可完成订阅',
    confirm: '模拟支付（不扣款）',
    confirmHint: '当前为模拟支付通道，点击即刻生效，不涉及任何资金往来。',
  },

  subscription: {
    status: {
      active: '生效中',
      expired: '已到期',
      cancelled: '已取消',
      pending: '待生效',
      superseded: '已更换',
      none: '免费版',
    },
    source: {
      free: '免费版',
      purchase: '自助订阅',
      admin_grant: '管理员授予',
    },
    period: '周期',
    daysLeft: '剩余 {n} 天',
    /** 表头专用：`daysLeft` 带占位符，直接去掉占位符会渲染出「剩余  天」。 */
    daysLeftLabel: '剩余天数',
    unlimitedDays: '长期有效',
    renew: '续费',
    change: '升级 / 更换套餐',
    cancel: '取消订阅',
    expiresWarn: '套餐将于 {n} 天后到期',
    expiresToday: '套餐今日到期',
    noSubscription: '当前为免费版，订阅后立即提升额度',
    viewPlans: '查看套餐',
    /** 取消确认（附录 D 一字不许改）。 */
    cancelConfirm: '取消后立即失去当前套餐权益，且不退款。确认取消？',
    cancelTitle: '确认取消订阅',
    cancelled: '订阅已取消',
  },

  /**
   * 额度充值（`/billing/recharge`）。与定价页文案**分开**：两条商品线的语义不同
   * （订阅买「每天 N 次、持续 30 天」，额度包买「一次性 N 次、永久有效」），
   * 共用一套文案必然串味（R-28-19）。
   */
  recharge: {
    title: '额度充值',
    subtitle: '一次性购买，额度永久有效，可与套餐叠加使用。',
    packsTitle: '选择额度包',
    pack: {
      grantReport: '报告次数',
      grantDeepAsk: '深度追问',
      forever: '永久有效',
      stackable: '可与套餐叠加',
      buy: '立即购买',
      buying: '正在下单…',
      times: '{n} 次',
    },
    balance: {
      title: '当前余额',
      report: '报告余额',
      deepAsk: '追问余额',
      empty: '还没有充值额度',
      emptyBody: '买一个额度包，额度立即到账且永不过期',
      details: '查看明细',
      detailsTitle: '充值明细',
      reason: '来源',
      amount: '数量',
      lastAt: '最近一次',
      reasonLabel: {
        credit_purchase: '额度包充值',
        admin_revoke: '退款撤销',
        admin_grant: '管理员赠送',
      },
    },
    empty: '暂无可购买的额度包',
    emptyBody: '管理员可在后台「计费 → 套餐」新建 kind 为 credit 的商品',
    loginFirst: '登录后即可购买额度包',
    login: '登录',
  },

  /** 能力闸门（403 `feature_not_in_plan` 的升级引导，§28.10.3.5 (c)）。 */
  feature: {
    deniedTitle: '当前套餐不含该功能',
    deniedBody: '「{feature}」需要 {plan} 及以上套餐。升级后立即生效，无需重新登录。',
    deniedBodyGeneric: '当前套餐不包含该功能，升级后立即生效。',
    upgrade: '去升级',
    later: '以后再说',
    nameLabel: {
      export: '导出报告',
      concurrency: '并发生成',
    },
    exportDenied: '导出需要基础版及以上套餐',
    /** ★审计缺陷 2：游客分支的标题/正文/主按钮（游客没有套餐，谈"升级"全是错话）。 */
    guestTitle: '请先登录',
    guestBody: '「{feature}」需要登录账号后才能使用。登录或注册后即可继续。',
    guestAction: '登录',
  },

  receipt: {
    title: '订阅凭证',
    subtitle: '这张凭证可复制、可打印，供对账与客服核验。',
    subscriptionId: '订阅号',
    plan: '套餐',
    period: '周期',
    amount: '金额',
    payType: '支付方式',
    outTradeNo: '订单号',
    issuedAt: '签发时间',
    status: '状态',
    checksum: '校验码',
    print: '打印 / 存为 PDF',
    noReceipt: '支付成功后即可查看凭证',
  },

  orders: {
    title: '订单历史',
    empty: '还没有订单',
    emptyBody: '订阅任一套餐后，订单会出现在这里',
    createdAt: '出单时间',
    kind: '类型',
    plan: '套餐',
    amount: '金额',
    status: '状态',
    actions: '操作',
    viewReceipt: '查看凭证',
    continuePay: '继续支付',
    sync: '查单',
    loadMore: '加载更多',
    kindLabel: {
      subscribe: '订阅',
      renew: '续费',
      credit: '充值',
    },
    statusLabel: {
      created: '待支付',
      pending: '待支付',
      paid: '已支付',
      failed: '支付失败',
      expired: '已过期',
      refunded: '已退款',
      closed: '已关闭',
    },
  },

  result: {
    title: '支付结果',
    success: '支付成功，权益已生效',
    pending: '尚未确认到账',
    pendingBody: '若已付款，请稍等片刻或点击「查单」主动确认。',
    failed: '订单未完成',
    missing: '缺少订单号，无法显示结果',
    sync: '查单',
    goBilling: '去订阅中心',
    viewReceipt: '查看凭证',
  },

  errors: {
    billing_disabled: '计费功能暂时关闭，请联系管理员',
    billing_gateway_incomplete: '支付网关尚未配置完整，请联系管理员',
    plan_not_found: '套餐不存在或已下架',
    plan_not_purchasable: '该套餐不可购买',
    mock_pay_forbidden: '当前已启用真实支付，模拟支付不可用',
    order_not_found: '订单不存在',
    order_not_payable: '该订单当前不可支付',
    order_expired: '订单已过期，请重新下单',
    nothing_to_renew: '当前没有可续费的订阅',
    payment_gateway_error: '支付网关暂时不可用，请稍后重试',
    payment_amount_mismatch: '支付金额与订单不一致，已暂停处理',
    subscription_conflict: '该用户已有生效中的订阅',
    subscription_not_found: '订阅不存在',
    plan_id_taken: '套餐标识已被占用',
    free_plan_locked: '免费版是保留套餐，不可修改价格或下架',
    invalid_setting: '设置值不合法',
    feature_not_in_plan: '当前套餐不包含该功能',
    forbidden: '没有权限执行该操作',
    default: '操作失败，请稍后重试',
  },
} as const;

/** 后台计费页的文案（与用户侧分开，避免一个文件无限长大）。 */
export const copyBillingAdmin = {
  title: '计费管理',
  subtitle: '套餐目录、用户订阅、订单对账与支付网关配置。',

  tabs: {
    overview: '概览',
    plans: '套餐',
    subscriptions: '订阅',
    orders: '订单',
    gateway: '网关设置',
  },

  overview: {
    todayRevenue: '今日收入',
    monthRevenue: '本月收入',
    gross: '毛收入',
    refunded: '已退款',
    net: '净收入',
    revenueByPlan: '按套餐收入',
    revenueByPlanEmpty: '还没有已结算的订单',
    paidCount: '已付单数',
    refundedCount: '退款单数',
    activeSubscriptions: '生效订阅',
    conversion: '付费转化率',
    pendingOrders: '待支付订单',
    payingUsers: '付费用户',
    totalUsers: '总用户',
    byPlan: '按套餐分层',
    series: '近 14 天收入',
    noRevenue: '暂无收入',
  },

  plans: {
    title: '套餐目录',
    create: '新建套餐',
    edit: '编辑',
    delete: '下架',
    name: '名称',
    id: '标识',
    tier: '层级',
    price: '价格（元）',
    periodDays: '周期（天）',
    dailyReport: '每日报告',
    dailyDeepAsk: '每日追问',
    grantReport: '周期赠送报告',
    grantDeepAsk: '周期赠送追问',
    features: '权益要点（每行一条）',
    kind: '类型',
    kindLabel: {
      plan: '订阅套餐',
      credit: '额度包',
    },
    kindHint: '额度包不设每日额度（daily 一律为 0），只发一次性次数',
    featuresHint: '能力记号：cap:export / cap:concurrency:2 —— 只有带 cap: 前缀的项参与授权判定',
    isActive: '上架',
    sortOrder: '排序',
    freeLocked: '免费版不可修改价格、名称或下架',
    deleteConfirm: '下架后新用户不可购买，已有订阅与凭证不受影响。确认下架？',
    deleteTitle: '确认下架套餐',
    deleteHint: '恒为软下架：历史订单与订阅凭证的快照一字不变。',
    createTitle: '新建套餐',
    editTitle: '编辑套餐',
    idHint: '由服务端按名称自动生成，不可手改',
    unlimitedHint: '-1 = 不限量，0 = 禁用',
  },

  subscriptions: {
    title: '用户订阅',
    create: '开卡',
    edit: '编辑',
    cancel: '取消',
    user: '用户',
    userId: '用户 ID',
    plan: '套餐',
    status: '状态',
    source: '来源',
    period: '周期',
    note: '备注',
    createdAt: '创建时间',
    filterStatus: '状态筛选',
    filterPlan: '套餐筛选',
    search: '搜索用户或套餐',
    createTitle: '为用户开卡',
    editTitle: '编辑订阅',
    days: '天数',
    daysHint: '留空则使用套餐默认周期',
    periodEnd: '到期时间（ISO）',
    revive: '复活',
    cancelConfirm: '取消后该用户立即失去套餐权益。确认取消？',
    cancelTitle: '确认取消订阅',
    created: '订阅已创建',
    updated: '订阅已更新',
    cancelled: '订阅已取消',
  },

  orders: {
    title: '全部订单',
    user: '用户',
    plan: '套餐',
    kind: '类型',
    amount: '金额',
    paidAmount: '实收',
    status: '状态',
    provider: '通道',
    outTradeNo: '订单号',
    createdAt: '出单时间',
    paidAt: '支付时间',
    applied: '权益',
    appliedYes: '已发放',
    appliedNo: '未发放',
    markPaid: '标记已支付',
    markPaidConfirm: '这是对账兜底操作：会立即向该用户发放权益。确认标记为已支付？',
    markPaidTitle: '确认标记已支付',
    refund: '标记已退款',
    refundConfirm: '只做标记与撤销权益，不会真正打款（钱需在商户后台手工退）。确认退款？',
    refundTitle: '确认标记退款',
    filterStatus: '状态筛选',
    search: '搜索订单号或用户',
    markedPaid: '已标记为已支付',
    refunded: '已标记退款',
  },

  gateway: {
    title: '支付网关',
    subtitle: '默认使用模拟支付；配置完整后可切换真实 Zpay 网关。',
    provider: '支付通道',
    providerMock: '模拟支付',
    providerZpay: 'Zpay 真实网关',
    ordersEnabled: '允许下单',
    ordersEnabledHint: '关闭后所有新订单被拒绝（紧急熔断）',
    gateway: '网关地址',
    gatewayHint: '例如 https://zpayz.cn',
    pid: '商户 ID',
    pidHint: '在 Zpay 商户后台获取',
    key: '商户密钥',
    keyHint: '已设置（{mask}）· 留空则保持不变',
    keyUnset: '未设置',
    keyWriteOnly: '密钥只能写入，不会回显',
    alipay: '支付宝',
    wxpay: '微信支付',
    payMethods: '支付方式',
    missing: '还缺这些配置，补齐后才能切换到真实支付：{list}',
    incomplete: '未配置商户参数，无法切换到真实支付',
    rootOnly: '仅根管理员可修改支付网关配置',
    saved: '网关设置已保存',
  },
} as const;

/** 把后端错误码翻成人话（`ApiError.code`）。 */
export function billingErrorText(code: string | null | undefined, missing: string[] = []): string {
  const table = copyBilling.errors as Record<string, string>;
  if (code && table[code]) {
    if (code === 'billing_gateway_incomplete' && missing.length) {
      // ★必须用 `gatewayMissingText` 翻译，而不是直接 `join` 原始字段键：
      // 管理员看到"缺少：zpayPid"得再去猜这是哪一项，而正确说法是"缺少：商户 ID"。
      // 这条是实施期测试抓到的真实缺陷（原始键名对人毫无意义）。
      return `${table[code]}（缺少：${gatewayMissingText(missing)}）`;
    }
    return table[code];
  }
  return copyBilling.errors.default;
}

/** 网关缺失项的中文名（后台 `missing` 列表直接可读）。 */
export const GATEWAY_FIELD_LABELS: Record<string, keyof AdminBillingSettings | string> = {
  zpayPid: '商户 ID',
  zpayKey: '商户密钥',
  publicBaseUrl: '站点公开地址（PUBLIC_BASE_URL）',
};

export function gatewayMissingText(missing: string[]): string {
  return missing.map((item) => GATEWAY_FIELD_LABELS[item] ?? item).join('、');
}
