/**
 * 定价页「常见问题」FAQ 文案（迭代二 · 商业收费转化）。
 *
 * 为什么独立成模块：`web/lib/copy.ts` 已 788/800 行（AC-SH-9 守卫不允许再长），
 * 新增文案按既有拆法放进 `copy.*.ts`（同 `copy.legal.ts` / `copy.billing.ts`）。
 *
 * 三条与既有真源绑定的规则，避免 FAQ 变成第三套承诺：
 *
 * 1. AI 免责声明直接复用 `copyLegal.disclaimer`（与页脚、注册勾选同一句话）；
 * 2. 额度充值的定义直接复用 `copyBilling.recharge.subtitle`（两条商品线的边界）；
 * 3. 不自动续费 / 取消不退款 / 额度规则与 `copyBilling` 和《服务条款》逐条一致，
 *    `web/tests/pricing-faq.test.tsx` 逐句对照两个模块，文案漂移会直接失败。
 */

import { copyBilling } from './copy.billing';
import { copyLegal } from './copy.legal';

export interface PricingFaqLink {
  /** 站内链接（必须是真实存在的页面入口）。 */
  href: string;
  label: string;
}

export interface PricingFaqItem {
  /** 锚点 id（同时是 `<details>` 的 id，供深链与读屏定位；文档内唯一）。 */
  id: string;
  question: string;
  /** 主回答（一段完整的话，折叠摘要之外的正文靠它说清规则）。 */
  answer: string;
  /** 可选要点清单，逐条核对规则比长段落更好读。 */
  points?: string[];
  /** 可选延伸阅读链接。 */
  links?: PricingFaqLink[];
}

export interface PricingFaqCopy {
  /** 区块标题（`<h2>`，同时作为 `aria-labelledby` 的文本）。 */
  title: string;
  /** 区块导语，说明这些问答覆盖哪些付费疑虑。 */
  intro: string;
  items: PricingFaqItem[];
}

export const copyPricingFaq: PricingFaqCopy = {
  title: '常见问题',
  intro: '关于额度消耗、失败退还、续费与取消、AI 内容与数据来源的说明。',
  items: [
    {
      id: 'faq-quota',
      question: '额度怎么计算？生成报告和追问分别消耗什么？',
      answer:
        '每次成功生成一份投研报告消耗 1 次报告额度，每次「深度追问」消耗 1 次深度追问额度；「引用检索」直接检索报告原文，不调用模型，也不消耗额度。',
      points: [
        '每日额度按自然日重置，以账号额度显示的重置时间为准；重置前未用完的每日额度不累积。',
        '充值额度（额度包）长期有效、跨天保留，在每日额度用完后自动继续抵扣。',
        '每日报告额度与每日深度追问额度分开计算，互不占用；各套餐的每日额度与周期赠送以本页套餐卡和套餐对照表为准。',
      ],
      links: [{ href: '/billing/recharge', label: copyBilling.nav.recharge }],
    },
    {
      id: 'faq-failed-refund',
      question: '生成失败会扣额度吗？失败是否退款？',
      answer:
        '不会。报告生成失败、超时、取消或因预算限制中止，以及深度追问失败或取消时，系统会自动退还本次占用的额度；只有成功完成的生成才会保留额度扣减。',
      points: [
        '这里的「退还」指退还次数额度，不是现金退款；已支付订单的资金退款仍按服务条款与下方取消规则处理。',
        '额度对账是幂等的，页面刷新或重新进入后会自动补记退还，无需联系客服。',
      ],
    },
    {
      id: 'faq-auto-renew',
      question: '套餐会自动续费吗？到期后怎么处理？',
      answer:
        '付费套餐不自动续费，也不会自动扣款。到期前会通过站内方式提醒；到期后未续费，额度与权益按页面规则回落为免费版，如需继续使用请手动续费。',
      points: [
        '续费是独立的支付动作，需要你在订阅中心或定价页主动下单并完成支付。',
        '免费版默认启用，到期后仍可继续使用免费版的每日额度。',
      ],
      links: [{ href: '/billing', label: copyBilling.nav.billing }],
    },
    {
      id: 'faq-cancel-refund',
      question: '取消订阅或更换套餐会退款吗？',
      answer:
        '取消订阅后立即失去当前套餐权益，且不退款；已支付的套餐费用不支持按剩余天数折算退还，法律另有规定或购买页面明确承诺的除外。',
      points: [
        '更换为不同套餐：新套餐立即生效并按新周期重新起算，原套餐的剩余周期不再保留，已支付费用不退款。',
        '续费同一套餐：新周期在原到期时间上顺延，不会丢失剩余天数。',
      ],
      links: [{ href: '/legal/terms', label: copyLegal.footer.terms }],
    },
    {
      id: 'faq-credit-pack',
      question: '订阅套餐和额度充值（额度包）有什么区别？',
      answer: `订阅套餐买的是「每个周期内的每日额度与周期赠送」；额度充值则是：${copyBilling.recharge.subtitle}`,
      points: [
        '额度包只增加可用次数（报告与深度追问），不改变当前套餐的权益；导出等能力仍按当前套餐判定。',
        '额度包与套餐可叠加使用：每日额度用完后自动消耗充值余额，余额可在订阅中心查看明细。',
        '额度包是独立商品，不创建订阅，也不会到期自动续费。',
      ],
      links: [{ href: '/billing', label: copyBilling.nav.billing }],
    },
    {
      id: 'faq-ai-disclaimer',
      question: 'AI 生成的内容可以当作投资建议吗？',
      answer: `${copyLegal.disclaimer}报告由模型结合第三方数据自动生成，可能存在错误、遗漏或过时信息，不构成投资建议、要约或推荐，也不构成证券投资咨询。`,
      points: [
        '报告中的结论与引用编号用于辅助核对，请在决策前核对原始披露文件。',
        '涉及财务、法律或税务决策时，请咨询持牌专业人士；依据本服务内容作出的投资决策及其后果由你自行承担。',
      ],
      links: [{ href: '/legal/terms', label: copyLegal.footer.terms }],
    },
    {
      id: 'faq-data-sources',
      question: '数据从哪里来？准确性和及时性有保证吗？',
      answer:
        '行情、公告与新闻来自第三方数据源，页面与报告会标注数据来源与数据时点；第三方数据可能存在延迟、缺失、调整或停止提供，本服务不保证其准确性、及时性与完整性。',
      points: [
        '报告中的引用编号（如 [S1]）可点开查看来源清单，方便你回到原始材料核对。',
        '若使用演示或合成数据源，页面会明确标注，该类数据只用于演示。',
        '数据源中断时报告可能不完整，请结合原始披露文件判断。',
      ],
      links: [{ href: '/legal/privacy', label: copyLegal.footer.privacy }],
    },
    {
      id: 'faq-free-plan',
      question: '免费版能做什么？如何开始使用付费套餐？',
      answer:
        '免费版默认启用，登录后即可按每日额度生成报告与深度追问；付费套餐可提升每日额度、提供周期赠送，并解锁导出等权益，具体以本页套餐卡与套餐对照表为准。',
      points: [
        '未登录的游客可以浏览公开报告，但生成报告与深度追问需要先登录。',
        '在定价页选择套餐并完成支付后权益立即生效，可在订阅中心查看当前套餐、订单与订阅凭证。',
      ],
      links: [{ href: '/billing', label: copyBilling.nav.billing }],
    },
  ],
};
