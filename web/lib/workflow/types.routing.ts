/**
 * 模板库与市场路由的类型（镜像 `api/app/schemas/workflow_routing.py`，spec §10.5.1）。
 * 单独成文件：`types.ts` 镜像核心文档 / 草稿 / 版本，迭代 2 的增量不挤进去。
 */

export type RoutingMarket = 'CN' | 'HK' | 'US';

export interface StarterSummary {
  id: string;
  name: string;
  description: string;
  scenario: string;
  stepCount: number;
  gateCount: number;
  /** 按层级排列的步骤 / 检查点 key（`S1`、`G1`…），用于 56×36 的纯 SVG 缩略图。 */
  levels: string[][];
}

export interface RouteTarget {
  templateId: string;
  name: string;
  version: number | null;
}

export type RouteSource = 'route' | 'default' | 'builtin-code';

/** 此刻一次生成会冻结到的流程（服务端算出的值，不是存储的配置）。 */
export interface EffectiveRoute {
  templateId: string | null;
  name: string;
  version: number | null;
  source: RouteSource;
}

export interface RoutingView {
  enabled: boolean;
  default: RouteTarget | null;
  routes: Record<RoutingMarket, RouteTarget | null>;
  effective: Record<RoutingMarket, EffectiveRoute>;
}

/** `PUT /admin/workflows/routing`：只出现的键被改，`null` = 清除。 */
export type RoutingChanges = Partial<Record<RoutingMarket, string | null>>;
