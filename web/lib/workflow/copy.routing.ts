/**
 * 模板库与市场路由的中文文案（H-12：服务端只给码与参数，人话在前端）。
 * 公共约定同 `copy.workflow.ts`；占位符用 `fillText`。
 */

import type { RouteSource, RoutingMarket } from './types.routing';

export const MARKET_LABELS: Record<RoutingMarket, string> = { CN: 'A 股', HK: '港股', US: '美股' };

export const copyRouting = {
  gallery: {
    label: '从模板库开始',
    hint: '起步模板由应用提供、不可修改；创建后得到一份可自由编辑的草稿副本。',
    blank: '空白流程',
    blankHint: '只有开始与结束',
    builtin: '标准五段式研究',
    builtinHint: '内置流程的可编辑副本',
    scenario: '适合：{text}',
    steps: '{n} 步',
    gates: '{n} 个检查点',
    noGates: '无检查点',
    thumbLabel: '{name}，{steps} 步',
    unavailable: '模板库暂时无法读取，仍可使用空白或内置流程。',
    cloneLabel: '或复制已有流程',
    cloneNone: '不复制',
  },
  list: {
    effectiveColumn: '生效于',
    effectiveNone: '—',
    routedBadge: '{market}路由',
  },
  card: {
    title: '默认与路由',
    subtitle: '全站默认之上，可按市场指向不同的已发布流程；没有设置路由的市场跟随默认。',
    defaultLine: '全站默认：{name} {version}',
    noDefault: '未设置默认流程（回退到内置的标准五段式研究）',
    followDefault: '跟随默认',
    marketLabel: '{market}使用的流程',
    effective: '当前生效：{name} {version}（{source}）',
    sources: { route: '路由', default: '默认', 'builtin-code': '内置' } satisfies Record<RouteSource, string>,
    noVersion: '内置',
    versionLabel: 'v{n}',
    save: '保存路由',
    revert: '撤销修改',
    saved: '路由已保存（立即生效，已在飞的生成不受影响）',
    dirty: '有未保存的路由修改',
    loading: '正在读取路由…',
    unavailable: '暂时无法读取路由配置。',
    disabledNote: '自定义研究流程已关闭，路由暂不生效。',
    nothingToPick: '还没有可用于路由的已发布流程（内置流程请用“跟随默认”）。',
  },
} as const;
