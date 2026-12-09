/**
 * Hand-mirrored mirror of `api/app/schemas/*` (spec §4).
 *
 * No code generation on purpose: the toolchain risk is not worth it, and a
 * contract test (`tests/contract.test.ts`) fails if the two drift apart on the
 * fields that actually cross the wire.
 */

export type Market = 'CN' | 'HK' | 'US';
export type Stance = 'buy' | 'hold' | 'sell' | 'watch';
export type Severity = 'low' | 'medium' | 'high';
export type Tone = 'info' | 'warn' | 'insight';
export type MetricTone = 'pos' | 'neg' | 'neutral';
/** ★机构级 §15.2：`equity` 是"上轴权益 + 下轴回撤"的双轴图，见 `blocks/EquityChart`。 */
/**
 * 图表类型（镜像 `schemas/report.py::ChartKind`，方向单一：后端 → 前端）。
 *
 * ★本轮（spec §6.1 / R-14）新增四值：`calibration` / `reliability` 走可靠性曲线，
 * `coverage` 走区间覆盖率，`elasticity` 走成本弹性。**它们不是新块类型** ——
 * `ChartBlock.type` 恒为 `'chart'`，分派点在 `chart.kind`。
 */
export type ChartKind =
  | 'line'
  | 'bar'
  | 'area'
  | 'scatter'
  | 'waterfall'
  | 'band'
  | 'equity'
  | 'calibration'
  | 'reliability'
  | 'elasticity'
  | 'coverage';
/** ★机构级 §15.2：`chart.variant` 只描述"这张图想表达什么"，不改变渲染技术。 */
export type ChartVariant = 'forecast' | 'scenario' | 'drawdown';
export type ReportStatus = 'ready' | 'degraded' | 'provisional' | 'superseded';
export type RunStatus =
  | 'queued'
  | 'running'
  | 'cancelling'
  | 'succeeded'
  | 'failed'
  | 'cancelled'
  | 'timeout'
  | 'budget_exceeded';

export interface Instrument {
  id: string;
  symbol: string;
  name: string;
  market: Market;
  exchange?: string | null;
  currency: string;
  sector?: string | null;
  tz: string;
  createdAt?: string | null;
  updatedAt?: string | null;
}

export interface SymbolSearchHit {
  symbol: string;
  name: string;
  market: Market;
  currency: string;
  score: number;
  existing: boolean;
}

export interface ResolveResponse {
  instrument: Instrument;
  created: boolean;
  needsConfirm: boolean;
  candidates: SymbolSearchHit[];
}

export interface Quote {
  instrumentId: string;
  last?: number | null;
  changePct?: number | null;
  prevClose?: number | null;
  dayHigh?: number | null;
  dayLow?: number | null;
  volume?: number | null;
  updatedAt: string;
  source?: string | null;
  /** ★§6.1 #17：这次回答来自缓存而不是实时源（原本塞在 `source` 字符串里）。 */
  cached?: boolean;
}

export interface Bar {
  ts: number;
  o: number;
  h: number;
  l: number;
  c: number;
  v: number;
  amount?: number | null;
}

export type IndicatorSeries = (number | null)[];

export interface Indicators {
  ma5: IndicatorSeries;
  ma10: IndicatorSeries;
  ma20: IndicatorSeries;
  ma60: IndicatorSeries;
  bollUpper: IndicatorSeries;
  bollLower: IndicatorSeries;
  macd: IndicatorSeries;
  macdSignal: IndicatorSeries;
  rsi14: IndicatorSeries;
  ema12?: IndicatorSeries;
  ema26?: IndicatorSeries;
  bollMiddle?: IndicatorSeries;
  macdHistogram?: IndicatorSeries;
  kdjK?: IndicatorSeries;
  kdjD?: IndicatorSeries;
  kdjJ?: IndicatorSeries;
  atr14?: IndicatorSeries;
  volumeMa5?: IndicatorSeries;
  volumeMa10?: IndicatorSeries;
}

export type BarsProfile = 'standard' | 'chart';

/** Mirror of the backend chart/v1 contract; dates are trading dates. */
export interface BarStats {
  ts: number;
  periodStart: string;
  periodEnd: string;
  leadingPartial: boolean;
  previousClose: number | null;
  change: number | null;
  changePct: number | null;
  amplitudePct: number | null;
}

export type MarketSignalKey = 'downside20' | 'psy12' | 'drawdown60'
  | 'cmf20' | 'relativeVolume20' | 'efficiency10';

export interface MarketSignals {
  version: 'market-signals/v1';
  series: Record<MarketSignalKey, (number | null)[]>;
}

/**
 * 15 条统计线；与 `api/app/schemas/bars.py::StudioKey` 逐字对齐。
 * 前 6 条是复用项（与 `MarketSignalKey` 同值同精度），后 9 条为新增。
 */
export type StudioKey =
  | 'panicIndex' | 'sentimentIndex' | 'sentimentSpread'
  | 'volatilityPercentile' | 'tailRisk25' | 'divergence20'
  | 'rangePosition20' | 'adx14' | 'atrPercent20'
  | 'downside20' | 'psy12' | 'drawdown60'
  | 'cmf20' | 'relativeVolume20' | 'efficiency10';

/**
 * 单位枚举，与 `api/app/schemas/bars.py::StudioDefinitionOut.unit` 逐字对齐。
 * 显示后缀由 `studioSuffix()` 单点换算，前端不另造一套取值。
 */
export type StudioUnit = 'percent' | 'multiple' | 'ratio' | 'index';

export interface StudioDefinition {
  key: StudioKey;
  /** 完整显示名，可含窗口数字，如「尾部风险（25 根）」。 */
  label: string;
  /** 对外短名，保证不含 0-9；报告数字门禁与图例都用它。 */
  short: string;
  unit: StudioUnit;
  group: '风险与情绪' | '量价与趋势';
  min: number | null;
  max: number | null;
  reference?: number | null;
  origin: 'market-signals/v1' | 'indicator-studio/v1';
  needed: number;
}

export interface IndicatorStudio {
  version: 'indicator-studio/v1';
  weightsVersion: string;
  definitions: StudioDefinition[];
  series: Record<StudioKey, (number | null)[]>;
  /**
   * 未裁切时参与计算的根数（与快照 `barsUsed` 同义，spec §16.1）。
   *
   * 只用它做「需要 N 根」文案：`series` 已按 `range` 裁切，**任何减法都是错的**。
   * 旧服务不返回时回落为序列长度。
   */
  barsUsed?: number;
}

export interface ChartDetails {
  marketSignals?: MarketSignals | null;
  /** 旧服务可能整体缺省；缺省时新副图位禁用而不是清空。 */
  indicatorStudio?: IndicatorStudio | null;
  version: 'chart/v1';
  stats: BarStats[];
  calculationBarsCount: number;
  warmupBarsCount: number;
  historyLimited: boolean;
  volumeUnit: 'share' | 'lot' | 'unit' | 'unknown';
  volumeUnitSize: number | null;
  amountCurrency: string;
  effectiveAdjust: 'none' | 'qfq' | 'hfq' | 'auto' | 'synthetic';
  returnBasis: 'adjacent_close';
  indicatorConvention: 'aragon-chart-v1';
}

export interface BarsMeta {
  source: string;
  barsCount: number;
  fromTs?: number | null;
  toTs?: number | null;
  adjust: string;
  timeframe: string;
  cached: boolean;
  /** 只表示"最新一根落后于应有会话"；原因走 `reasonCode`（★§R-7）。 */
  stale: boolean;
  /**
   * `ok / uncovered / provider_fallback / mixed_source / legacy_generation / divergent_source`。
   * 一个回答只带一个码，调用方不必匹配中文文案就能分辨"缓存没覆盖 / 序列曾经混源 /
   * 报价在别处"。
   */
  reasonCode?: string;
  /**
   * 只放用户语言。provider id、错误分类枚举与上游原文**不在**这里，
   * 它们走 `providerIssues`（页脚折叠成「技术详情」）。
   */
  warnings: string[];
  /** 被跳过的数据源：谁、为什么、原文不截断。旧响应没有这个字段。 */
  providerIssues?: ProviderIssue[];
}

/** 链上被跳过的数据源。`detail` 是上游原文，只进折叠区，不进正文。 */
export interface ProviderIssue {
  provider: string;
  kind: string;
  detail?: string;
  retryable?: boolean;
}

/* ── chart view (the window the chart is showing) ─────────────────────────── */

export type ChartTimeframe = '1d' | '1w' | '1m';
export type ChartRange = '1m' | '3m' | '6m' | '1y' | '3y';
export type ChartAdjust = 'qfq' | 'none' | 'hfq';

/**
 * ★PCD-3：图表当前的口径。它由 `WorkspaceClient` 拥有（因为要写进 URL，还要让左栏
 * 的**选中行**跟着它走），所以 `PricePanel` 既能受控也能自己管（`price-panel.test.tsx`
 * 就是不带这套 props 直接渲染的）。
 */
export interface ChartView {
  timeframe: ChartTimeframe;
  range: ChartRange;
  adjust: ChartAdjust;
}

export interface BarsResponse {
  instrument: Instrument;
  bars: Bar[];
  indicators: Partial<Indicators>;
  meta: BarsMeta;
  chart?: ChartDetails | null;
}

/* ── report document (aragon.research.report/v1) ─────────────────────────── */

export interface SourceRef {
  id: string;
  title: string;
  publisher: string;
  publishedAt?: string | null;
  url?: string | null;
  retrievedAt?: string | null;
}

export interface Metric {
  label: string;
  value: string;
  deltaPct?: number | null;
  /**
   * ★方案 E：`tone` 已从 `report_doc.schema.json` 的 `$defs.metric` 移除，后端
   * `Metric` 里保留它只为**兼容读取**存量文档（`StrictModel` 是 `extra="forbid"`，
   * 直接删会让历史报告反序列化当场失败）。新文档不再写它，界面也不再读它——
   * 指标卡的语义色改由 `polarity` 决定，见 `MetricsBlock.tsx::polarityClass`。
   */
  tone?: MetricTone | null;
  /**
   * ★V4-P1-1: which direction is *good* for this metric. Optional — an unlabelled
   * metric is grey on purpose, never guessed green (AC-42).
   */
  polarity?: 'bullish' | 'bearish' | 'neutral' | null;
  sourceRefs?: string[];
}

export interface Rating {
  stance: Stance;
  conviction: number;
  horizon: string;
  targetPrice?: number | null;
  upsidePct?: number | null;
}

export interface BulletItem {
  text: string;
  sourceRefs?: string[];
}

export interface TableColumn {
  key: string;
  label: string;
  align?: 'left' | 'right' | 'center' | null;
}

export interface ChartSeries {
  name: string;
  data: (number | null)[];
}

export interface ChartPayload {
  kind: ChartKind;
  title: string;
  xAxis: { type: 'category' | 'time' | 'value'; labels?: string[] | null };
  series: ChartSeries[];
  unit?: string | null;
  note?: string | null;
  /** ★机构级 §15.2：`null` 与缺省同义（schema 的 enum 里显式含 `null`）。 */
  variant?: ChartVariant | null;
}

export interface TimelineEvent {
  date: string;
  title: string;
  detail?: string | null;
  sourceRefs?: string[];
}

export interface Peer {
  name: string;
  symbol: string;
  pe?: number | null;
  pb?: number | null;
  growthPct?: number | null;
  note?: string | null;
}

export interface Scenario {
  name: 'bear' | 'base' | 'bull';
  targetPrice: number;
  probability: number;
  assumptions: string;
}

export interface ParagraphBlock {
  type: 'paragraph';
  text: string;
}

export interface HeadingBlock {
  type: 'heading';
  level: 2 | 3 | 4;
  text: string;
}

export interface BulletsBlock {
  type: 'bullets';
  items: BulletItem[];
}

export interface CalloutBlock {
  type: 'callout';
  tone: Tone;
  title: string;
  text: string;
}

export interface MetricsBlock {
  type: 'metrics';
  items: Metric[];
}

export interface TableBlock {
  type: 'table';
  columns: TableColumn[];
  rows: Record<string, string | number | null>[];
  caption?: string | null;
}

export interface ChartBlock {
  type: 'chart';
  chart: ChartPayload;
}

export interface QuoteBlock {
  type: 'quote';
  text: string;
  attribution: string;
  sourceRefs: string[];
}

export interface TimelineBlock {
  type: 'timeline';
  events: TimelineEvent[];
}

export interface ComparablesBlock {
  type: 'comparables';
  peers: Peer[];
}

export interface ScenarioBlock {
  type: 'scenario';
  scenarios: Scenario[];
}

export interface DividerBlock {
  type: 'divider';
}

/* ── ★机构级（spec §14.1 / §15.2）：两个新块型 ────────────────────────────── */

/** `matrix` 的数值语义，决定格式化的唯一依据（与后端 `MATRIX_FORMATTERS` 同组）。 */
export type MatrixValueFormat = 'number' | 'percent' | 'sharpe' | 'price';

/** 配色序列：`diverging` 以 0 为中点的双极色阶，`sequential` 单调递增。 */
export type MatrixColorScale = 'diverging' | 'sequential';

/** 一个矩阵单元格。`row` / `col` 必须能在同块的 `rows` / `cols` 里找到。 */
export interface MatrixCell {
  row: string;
  col: string;
  /** `null` = 无数据（缺口），**不是 0**。 */
  value?: number | null;
  /** 有值时的替代文本（例如「样本不足」）；无值时它就是唯一内容。 */
  label?: string;
  /** 当前假设所在格。前端用**描边**表达，不用背景色（打印与高对比模式下才看得见）。 */
  highlight?: boolean;
}

/**
 * 矩阵热力块（镜像 `api/app/schemas/report.py::MatrixBlock`）。
 *
 * 字段全部扁平：`valueFormat` / `colorScale` 是块级键，不是 `cells` 里的。
 */
export interface MatrixBlock {
  type: 'matrix';
  title: string;
  rowLabel?: string | null;
  colLabel?: string | null;
  rows: string[];
  cols: string[];
  cells: MatrixCell[];
  valueFormat?: MatrixValueFormat | null;
  colorScale?: MatrixColorScale | null;
  footnote?: string | null;
}

/**
 * 首屏结论块（镜像 `api/app/schemas/report.py::ExecSummaryBlock`）。
 *
 * `reasons` / `risks` **各恰好 3 条**由后端构造器保证（`common.exec_summary`），
 * 前端不做二次校验——少一条就少显示一条，而不是补一句"数据缺失"。
 */
export interface ExecSummaryBlock {
  type: 'execSummary';
  rating: string;
  targetPrice?: number | null;
  horizonDays: number;
  upside?: number | null;
  /** 0..1；界面按 低/中/高 三档呈现，见 `ConfidenceMeter`。 */
  confidence: number;
  confidenceBasis: string;
  reasons: string[];
  risks: string[];
  asOf: string;
  depthLevel: 0 | 1 | 2;
}

export type Block =
  | ParagraphBlock
  | HeadingBlock
  | BulletsBlock
  | CalloutBlock
  | MetricsBlock
  | TableBlock
  | ChartBlock
  | QuoteBlock
  | TimelineBlock
  | ComparablesBlock
  | ScenarioBlock
  | DividerBlock
  | MatrixBlock
  | ExecSummaryBlock;

export type BlockType = Block['type'];

export const BLOCK_TYPES: readonly BlockType[] = [
  'paragraph',
  'heading',
  'bullets',
  'callout',
  'metrics',
  'table',
  'chart',
  'quote',
  'timeline',
  'comparables',
  'scenario',
  'divider',
  'matrix',
  'execSummary',
] as const;

export interface Section {
  id: string;
  title: string;
  blocks: Block[];
}

export interface Risk {
  title: string;
  severity: Severity;
  trigger: string;
  mitigant?: string | null;
  sourceRefs?: string[];
}

export interface ReportDoc {
  schema: 'aragon.research.report/v1';
  provisional?: boolean;
  instrument: { symbol: string; name: string; market: Market; currency: string };
  asOf: string;
  headline: string;
  rating: Rating;
  summary: string;
  keyMetrics: Metric[];
  sections: Section[];
  risks: Risk[];
  sources: SourceRef[];
  disclaimer: string;
}

export interface ReportQuality {
  groundedRatio: number;
  missingSections: string[];
  prunedBlocks: number;
  /** Prose numerals that could not be traced into the snapshot (§16 verdict 4). */
  ungroundedCount?: number;
  source: 'aragon' | 'mock' | 'aragon-text';
  /**
   * ★v6 G1: the locatable half of `groundedRatio`. Absent on reports generated
   * before v5 — and an absent key means "don't render the badge", never "0 issues".
   */
  grounding?: GroundingQuality | null;
  /** ★v6 G4: the engine that produced this version. No `model`/`provider` here. */
  engine?: EngineInfo | null;
  /** ★v7 H4: 三态成本。老报告没有这个键 → 界面按「早期版本」渲染，不回填。 */
  cost?: QualityCost | null;
  /** ★v7 H5: 当次提示词的版本与指纹。**不进**引擎指纹（裁决 H-5）。 */
  prompt?: QualityPrompt | null;
  /**
   * ★v9（K5）：抢救记录。`undefined` = 没走抢救（老报告也没有这个键，**不回填**）。
   * 三个计数器互不重叠：未知块归 `prunedBlocks`，这里只数 salvage 自己丢的东西。
   */
  salvage?: QualitySalvage | null;
  /**
   * ★v12（S3 / §22.6.3）：**格式收敛**记录。`undefined` = 没收敛，或这是老报告
   * （v1–v12 的 `quality` 按纪律**不回填**）。读法写死为 `(q.clamp ?? {count: 0})`。
   */
  clamp?: QualityClamp | null;
  /**
   * ★v16（研究流程图 §3.6.5）：按哪个流程研究、遵循度如何。`undefined` = 旧报告 / 流程关闭
   * （**不回填**，界面不显示这一行）。镜像 `schemas/report.py::WorkflowQuality`。
   */
  workflow?: QualityWorkflow | null;
  /**
   * ★研报深度化（§4.5）：量化与资讯证据的质量记录。`undefined` = 老报告（五章，**不回填**）。
   * 读法写死为 `(q.quant ?? null)`；镜像 `schemas/report.py::QuantQuality`。
   */
  quant?: ReportQualityQuant | null;
  /**
   * ★机构级（§13.2 / PR-P0-2）：0/1/2。**缺省 `null` 表示历史报告**，读取侧按 1 处理
   * （`effective_depth_level()`）。绝不给它默认 2 —— 那会让历史报告被当作 level 2 校验。
   */
  depthLevel?: number | null;
  /** ★机构级（§13.2 / AC-PR-41）：12 章覆盖度记分板。`null` = 本轮未启用（level 0/1）。 */
  professionalCoverage?: ProfessionalCoverage | null;
  /**
   * ★本轮（缺陷 3 / spec §3.3.4）：降级成因的稳定码表，镜像
   * `api/app/schemas/report.py::ReportQuality.degradeReasons` 与 `contracts/report_quality.json`。
   *
   * **键缺席 = 不是降级**（或这是老报告，按纪律不回填）。界面读法写死为
   * 「成因缺席 ⇒ `DegradeBadge` 的中性句」，**不得**把它解释成"早期报告"。
   */
  degradeReasons?: string[] | null;
}

/**
 * 12 章覆盖度记分板（镜像 `api/app/schemas/report.py::ProfessionalCoverage`）。
 *
 * `score` 的定义只有一个：`blocksPresent / blocksExpected`。`missing` 与页面上实际
 * 降级的章**必须一致**——覆盖度不能撒谎（§17.3 第 7 条）。
 */
export interface ProfessionalCoverage {
  sectionsExpected: number;
  sectionsPresent: number;
  /** 缺内容的章 id 列表（`SectionStatusDots` 的灰点直接来自它）。 */
  missing: string[];
  blocksExpected: number;
  blocksPresent: number;
  score: number;
  /**
   * ★本轮（spec R-7）：6 个增强模块的可用性。**与 `missing` 并列**，不混进去 ——
   * `missing` 是章节 id 集合，模块名放进去会被后端过滤掉。
   *
   * 全部可选：旧报告没有它们，界面不渲染这一行（不需要数据迁移）。
   */
  modulesExpected?: number;
  modulesAvailable?: number;
  /** 模块名 + `reason`（已 sanitize，≤120 字），前端原样展示。 */
  modulesMissing?: { module: string; reason: string }[];
}

export type QuantStatus = 'ok' | 'partial' | 'unavailable';
export type InterpretationOrigin = 'model' | 'fallback';

/** 研判一览条的一个维度（后端由 `facts.fusion.dims` 派生，前端**不重算**）。 */
export interface QuantDigestDim {
  id: string;
  label: string;
  /** `null` ⇒ 数据不足。 */
  score: number | null;
  direction?: string | null;
  available?: boolean;
  /** 点击后跳转的章节 id。 */
  section?: string | null;
  reason?: string | null;
  /**
   * ★本轮（spec R-1）：该维度是否由**代理量**派生（估值维度用价格位置代替 PE 分位）。
   * 为 `true` 时必须显示 `proxy` 徽标，不允许用颜色暗示一个没有数据支撑的确定性。
   */
  proxy?: boolean;
}

/** `quality.quant.digest`（≤ 1 KB）。字段全部可缺省：旧版本或降级时按缺失渲染。 */
export interface QuantDigest {
  score?: number | null;
  label?: string | null;
  /** 百分数（85 表示 85%）。 */
  coverage?: number | null;
  dispersion?: number | null;
  band80?: { p10?: number | null; p90?: number | null; text?: string | null } | null;
  dims?: QuantDigestDim[];
}

export interface QuantRatingConflict {
  kind: 'direction' | 'conviction' | 'target';
  stance?: string;
  lean?: string;
  score?: number | null;
}

/** `quality.quant` —— 与后端 `QuantQuality` 同形；除 `version/status` 外全部可缺省。 */
export interface ReportQualityQuant {
  version: string;
  status: QuantStatus;
  computedMs?: number;
  inputs?: { bars?: number; lastBar?: string; adjust?: string; source?: string } | null;
  news?: { source?: string | null; demo?: boolean; fetched?: number; kept?: number; flagged?: number; fusion?: boolean } | null;
  backtest?: { strategies?: number; trials?: number; minBars?: number; grade?: string | null } | null;
  forecast?: { paths?: number; seed?: number; horizons?: number[] } | null;
  composite?: { score?: number | null; coverage?: number | null; dispersion?: number | null; stanceLean?: string | null } | null;
  /** 每个模型解读块是模型原文还是系统回退文案。 */
  interpretation?: Record<string, InterpretationOrigin> | null;
  ratingConflict?: QuantRatingConflict | null;
  digest?: QuantDigest | null;
  levels?: { kind: string; price: number; touches?: number | null }[] | null;
}

export type WorkflowAdherence = 'full' | 'partial' | 'none' | 'unreported';

/** `quality.workflow` —— 与后端 `WorkflowQuality` 同形（生产者 / 响应模型 / 本类型三处同时落地）。 */
export interface QualityWorkflow {
  templateId?: string | null;
  templateName: string;
  version?: number | null;
  versionId?: string | null;
  hash?: string | null;
  /**
   * `published | builtin-code`；迭代 2 追加 4 个试运行来源（§10.3.2.3）——生产者
   * `workflow_runtime.quality_payload` / 响应模型 `WorkflowQuality.source` / 本类型三处同提交。
   */
  source: 'published' | 'builtin-code' | 'trial-draft' | 'trial-version' | 'trial-builtin' | 'trial-fallback';
  fallbackReason?: string | null;
  steps?: { total: number; started: number; done: number; skipped: number } | null;
  gates?: { total: number; done: number } | null;
  adherence: WorkflowAdherence;
  markersSeen?: number;
  unknownMarkers?: number;
}

/** `quality.clamp` —— 与 `report_validator.clamp_doc()` 的落地计数同形（★v12 S3）。 */
export interface QualityClamp {
  count: number;
  /** 被截短的字段路径，如 `["summary", "heading|段落"]`。 */
  fields: string[];
}

/** `quality.salvage` —— 与 `report_validator.SalvageReport.as_payload()` 同形。 */
export interface QualitySalvage {
  used: boolean;
  droppedKeys: number;
  droppedSections: number;
  droppedBlocks: number;
  /** ★v12（S3 / V11-P2-2）：被裁掉的未知块数。过去 `as_payload()` 漏发它 ⇒ 写进了一个前端读不到的地方。 */
  prunedBlocks?: number;
  /** ★v12（S3）：抢救过程中顺便收敛了几处超长字段（与 `dropped*` 不重叠：那些是丢了，这个是被截短）。 */
  clamped?: number;
  /** ★v12（S4）：从模型正文还原的方式（`json` / `json_repaired`）。缺省 ⇒ 没走 L1.5。 */
  how?: string | null;
  reasons: string[];
}

/** `quality.cost` —— 与 `agent/cost_model.py::CostResolution.as_payload()` 同形。 */
export interface QualityCost {
  source: CostSource;
  reportedUsd?: number | null;
  estimatedUsd?: number | null;
  usd?: number | null;
  priceVersion?: string | null;
}

/** `quality.prompt` —— `{version, sha1, bytes}`。 */
export interface QualityPrompt {
  version?: number | null;
  sha1: string;
  bytes: number;
}

/** One un-traceable number, with the coordinates needed to jump to it. */
export interface GroundingSample {
  /** `blockId` from the single derivation rule (`lib/blocks.ts`). */
  blockId: string;
  path: string;
  raw: string;
  text: string;
}

/** Mirrors `api/app/services/numeric_claims.py::GroundingReport.as_payload()`. */
export interface GroundingQuality {
  factClaims: number;
  factMissing: number;
  /** Every un-traceable number; `samples` only carries the first 20 blocks. */
  totalMissing: number;
  /**
   * ★A4: distinct values behind `factMissing` (which counts **references**).
   * Absent on payloads written before `claims-v3` — fall back to `factMissing`.
   */
  distinctMissing?: number;
  /** Distinct values in the denominator (references vs values, again). */
  distinctClaims?: number;
  /**
   * ★R3-1: `samples` is deduped by `blockId`, so `samples.length` counts **blocks**,
   * not references. These two are the exact denominators the panel needs: how many
   * blocks actually carry an ungrounded number, and how many distinct values the
   * emitted samples cover. Absent on older payloads → the panel states nothing about
   * coverage rather than guessing (see `TrustBadge`).
   */
  sampledBlocks?: number;
  sampledValues?: number;
  projectionClaims: number;
  derivedClaims: number;
  identifierClaims: number;
  /** `'insufficient_sample'` wins over a pretty 1.0 (★V6-P2-8). */
  skipped: string | null;
  samples: GroundingSample[];
  /**
   * ★A6: the rules version that produced these numbers (`claims-v3`).
   * Absent = an earlier rules generation: the counts are **not comparable**
   * with a current one, so the UI must not show a percentage (`TrustState.legacy`).
   */
  rules?: string | null;
  /** ★A6: input fingerprints — they make the verdict mechanically re-computable. */
  docHash?: string | null;
  snapshotHash?: string | null;
}

/** Mirrors `QualityEngineOut` — four fields, on purpose (★V6-P1-3). */
export interface EngineInfo {
  fingerprint: string;
  cliVersion?: string | null;
  allowTools: string[];
  schemaBytes: number;
  /** ★v7：**当次交给 CLI 的那份** schema 的 sha1（`workspace/schema.json`）。 */
  schemaSha1?: string | null;
}

/** ★v7（AC-70）：当前 schema 的实测预算与深度余量。`headroom` 当前 = 1。 */
export interface EngineSchemaBudget {
  bytes: number;
  depth: number;
  nodes: number;
  maxBytes: number;
  maxDepth: number;
  maxNodes: number;
  headroom: number;
  ok: boolean;
}

/** ★v7：这次 spawn 的显式预算（镜像 `EngineLimitsOut`）。 */
export interface EngineLimits {
  retryMax: number;
  repairTurns: number;
  maxOutputTokens: number;
  valueBytes: number;
  schemaBytes: number;
}

/** ★v7（H3.5）：最近一次失败。只读、不据此降级。 */
export interface EngineLastFailure {
  code: string;
  hint: string;
  at?: string | null;
  /** 同一指纹在同一标的最近 N 条 run 里出现的次数（`>= 3` 才换更强措辞）。 */
  count: number;
  /** ★v8：服务端判定好的"该换更强措辞了吗"——阈值不在前端各写一份。 */
  alert?: boolean;
}

/** `GET /capabilities.engine` — a new object, not a field on `aragon`. */
export interface EngineCapability {
  fingerprint?: string | null;
  drift: boolean;
  schemaBytes: number;
  allowTools: string[];
  /** ★v7：`lean` / `full`。出问题时能追到"是不是体位导致的"（R-32）。 */
  posture?: string | null;
  schemaSha1?: string | null;
  schema?: EngineSchemaBudget | null;
  limits?: EngineLimits | null;
  priceVersion?: string | null;
  lastFailure?: EngineLastFailure | null;
}

/** ★v6 G4: "these two versions came from different engines". Never changes a delta. */
export interface Comparability {
  /** `null` means "at least one side has no fingerprint" — we do not guess. */
  same: boolean | null;
  changed: string[];
  deltaUnaffected: boolean;
  note: string;
}

export type BudgetState = 'ok' | 'near' | 'exceeded' | 'unlimited';

export interface CostBudget {
  monthlyUsd: number;
  /** `null` when the budget is unlimited (`monthlyUsd === 0`). */
  remainingUsd: number | null;
  resetAt: string | null;
  state: BudgetState;
}

export interface CostModelRow {
  model: string;
  usd: number;
  runs: number;
}

/** Mirrors `api/app/schemas/cost.py::CostSummary`. */
export interface CostSummary {
  window: string;
  from: string;
  to: string;
  /** Known spend only — unknown runs are counted separately, never as $0.00. */
  spentUsd: number;
  /** ★v7：按 token × 单价估算的部分，单独一列，绝不并进 `spentUsd`。 */
  estimatedUsd: number;
  /** ★v7：两数相加的合计，界面上的「含估算」。 */
  spentIncludingEstimatedUsd: number;
  knownRuns: number;
  /** ★v7：三态各计一次（`reported + estimated + unknown == 行数`）。 */
  reportedRuns: number;
  estimatedRuns: number;
  unknownRuns: number;
  byKind: Record<string, number>;
  byModel: CostModelRow[];
  budget: CostBudget;
  /** ★v7：估算用的价格表版本。 */
  priceVersion?: string | null;
  /** Ledger rows lost to a savepoint (report still landed) — R-26. */
  ledgerGap: number;
}

/** 成本三态。`estimated` 与 `reported` 永不同义（H-6）。 */
export type CostSource = 'reported' | 'estimated' | 'unknown';

export interface CostEntry {
  id: number;
  kind: string;
  refId: string;
  symbol?: string | null;
  reportId?: string | null;
  model?: string | null;
  usd?: number | null;
  known: boolean;
  /** ★v7：估算值与来源三态（`usd` / `usdEst` 互斥，AC-86）。 */
  usdEst?: number | null;
  source: CostSource;
  createdAt: string;
}

export interface CostEntriesResponse {
  items: CostEntry[];
  total: number;
}

export interface EstimateResponse {
  estimatedUsd: number | null;
  reason?: 'no_history' | 'no_price' | null;
  basis?: {
    samples: number;
    medianTokens: number;
    model: string;
    priceVersion?: string | null;
  } | null;
}

/** Mirrors `api/app/schemas/blocks.py::BlockHit`. */
export interface BlockHit {
  blockId: string;
  sectionId: string;
  sectionTitle: string;
  kind: string;
  overlapDays: number;
  matchKind: string;
  text: string;
}

/** Mirrors `api/app/schemas/blocks.py::BlockRangeResponse`. */
export interface BlockRangeResponse {
  reportId: string;
  range: { from: string; to: string };
  items: BlockHit[];
  total: number;
  truncated: boolean;
  asOf: string;
  reason?: string | null;
}

export interface ReportSummary {
  id: string;
  instrumentId: string;
  version: number;
  status: ReportStatus;
  title: string;
  headline: string;
  stance?: Stance | null;
  asOf: string;
  generatedAt: string;
  isLatest: boolean;
  pinned: boolean;
  archived: boolean;
  provisional: boolean;
  groundedRatio?: number | null;
  quality: ReportQuality;
  provider?: string | null;
  model?: string | null;
  costUsd?: number | null;
  costKnown: boolean;
  tokensIn?: number | null;
  tokensOut?: number | null;
  durationMs?: number | null;
  docBytes: number;
  /**
   * ★X6（§24.3.9(c)）：三个**按请求者视角**由服务端算好的追加键。
   * 全部可选：`AUTH_MODE=open` 或旧后端不下发——此时界面按"未知 ⇒ 不收窄"处理
   * （`!== false`），绝不在前端自行推断谁是作者。
   */
  author?: string | null;
  canManage?: boolean;
  canCurate?: boolean;
}

export interface ReportDetail {
  report: ReportSummary;
  doc: ReportDoc;
  /**
   * ★v14（U4 / §23.5.4）：`'ok' | 'corrupt'`。默认 `'ok'` ⇒ 老后端缺这个键时按"正常"处理
   * （向后兼容），而损坏的 doc 仍然可读（12 种块渲染器一行不用改）。
   */
  integrity?: 'ok' | 'corrupt';
}

export interface ReportListResponse {
  items: ReportSummary[];
  total: number;
}

/* ── 报告库（★v14 U1 / §23.4.3）───────────────────────────────────────────── */

/** 五个 scope。`latest` 服务首页/命令面板；库页 4 个 tab（默认 `all`）。 */
export type LibraryScope = 'latest' | 'all' | 'starred' | 'archived' | 'trash';

export interface LibraryInstrument {
  id: string;
  symbol: string;
  name: string;
  market: Market;
  currency: string;
}

export interface ReportLibraryItem {
  report: ReportSummary;
  instrument: LibraryInstrument;
  /** `null` = 早期版本（`doc_sha1` 不回填）。**不是**"内容不同"。 */
  docSha1?: string | null;
  integrity: 'ok' | 'corrupt';
  /** 非删除行恒 `null`；`scope=trash` 里非空（回收站要显示"删除于 X / 还剩 N 天"）。 */
  deletedAt?: string | null;
}

export interface ActiveRunItem {
  runId: string;
  instrumentId: string;
  symbol: string;
  name: string;
  stage?: string | null;
  pct: number;
  startedAt: string;
}

export interface LibraryResponse {
  items: ReportLibraryItem[];
  nextCursor?: string | null;
  total: number;
  /** 键 = 5 个 scope 名（**不含** `q` / `instrumentId` 的过滤）；服务端不下发中文标签。 */
  counts: Partial<Record<LibraryScope, number>>;
  active: ActiveRunItem[];
}

/* ── runs / capabilities ─────────────────────────────────────────────────── */

export type RunStageId = 'resolve' | 'snapshot' | 'prepare' | 'research' | 'validate' | 'persist';

export interface RunUsage {
  inputTokens?: number | null;
  outputTokens?: number | null;
  totalTokens?: number | null;
  turns?: number | null;
  toolCalls?: number | null;
}

export interface RunOut {
  id: string;
  instrumentId: string;
  status: RunStatus;
  stage?: string | null;
  pct: number;
  startedAt: string;
  finishedAt?: string | null;
  exitCode?: number | null;
  errorCode?: string | null;
  errorMessage?: string | null;
  reportId?: string | null;
  costUsd?: number | null;
  costKnown: boolean;
  usage: RunUsage;
  /** ★v7（§20.5.1）：8 个新字段。`hint` 由服务端按码下发，前端不拼文案（H-12）。 */
  retryCount: number;
  structuredAttempts?: number | null;
  agentProvider?: string | null;
  agentModel?: string | null;
  costSource?: CostSource | null;
  costUsdEst?: number | null;
  failureFingerprint?: string | null;
  hint?: string | null;
  /** ★v16：冻结绑定的流程名与版本，如「标准五段式研究 v3」；对所有用户公开。`null` = 未使用流程。 */
  workflowLabel?: string | null;
  /** ★v16：遵循度；仅拥有者/管理员可见，其余为 `null`。 */
  workflowAdherence?: WorkflowAdherence | null;
}

/**
 * ★v16（研究流程图 §5.3）：`run.workflow` 事件载荷。**不含**管理员的 prompt / checklist 正文。
 * 前端遇到未知 `kind` 一律忽略（向前兼容）。
 */
export interface WorkflowPlanItem {
  key: string;
  kind: 'step' | 'gate';
  title: string;
  role?: string | null;
  level: number;
  sections?: string[];
  upstream: string[];
}

export interface WorkflowPlanEvent {
  kind: 'plan';
  templateName: string;
  version: number | null;
  hash?: string | null;
  fallback: boolean;
  total: number;
  items: WorkflowPlanItem[];
}

export type WorkflowStepState = 'start' | 'done' | 'skip';

export interface WorkflowStepEvent {
  kind: 'step';
  key: string;
  state: WorkflowStepState;
  note?: string | null;
  doneCount: number;
  total: number;
}

export type RunWorkflowEvent = WorkflowPlanEvent | WorkflowStepEvent;

export interface CreateRunResponse {
  runId: string;
  status: string;
  instrumentId: string;
  /** ★v6: may be `null` — "无法预估" is an answer, never a fake 0. */
  estimateUsd?: number | null;
  /**
   * ★v14（§23.5.3）：这次请求**请求了**去重，不是结论。
   * 最终结论只有一个来源：`run.done.deduped`。
   */
  dedupe?: boolean;
  /** ★X4（§24.5.5）：202 体追加，让芯片不必再请求一次 `/auth/me`。 */
  quota?: { remaining: number | null; resetAt?: string | null } | null;
}

export interface AragonCapability {
  available: boolean;
  version?: string | null;
  core?: string | null;
  versionOk: boolean;
  provider?: string | null;
  model?: string | null;
  hasApiKey: boolean;
  ajv: boolean;
  canStructured: boolean;
  hasSubmitResult: boolean;
  extraAllowTools: string[];
  resolvedBinary?: string | null;
  degradedReason?: string | null;
  /** ★v7（V8-P1-2）：`exec` 的 `system` 事件里的 `model.baseUrl`；没有就为空。 */
  baseUrl?: string | null;
  /** ★v7（H8）：`aragon doctor` 的摘要。**只 warn 不降级**——`ok` 之外的值不是故障。 */
  doctor?: string | null;
  /** ★v7：目标模型是否在 `aragon models` 的名单里。`null` = 没测（自检关闭）。 */
  modelKnown?: boolean | null;
  /* ── ★v9（K1/K2）：五个新字段。V10-P1-1：它们也必须在 `schemas/capabilities.py` 里
     声明，否则 pydantic 会静默丢弃（这是同一个坑的第三次）。─────────────── */
  /** 只 host[:port]，**永不**回显 path/query。 */
  baseUrlHost?: string | null;
  /** `keySource != "none"` —— 合并事实（`.env` 的 key 也算）。 */
  keyPresent?: boolean;
  /** `env | cli_profile | none`（唯一取值域，不设配置项）。 */
  keySource?: 'env' | 'cli_profile' | 'none';
  /** 探针的唯一真源：这个端点**此刻**是通的吗。 */
  verified?: boolean;
  verifiedAt?: string | null;
  /**
   * ★v12（S1 / AC-112）：本进程能不能 spawn 子进程。
   *
   * 它与 `runtime.loopOk` 是**同一个** `preflight.spawn_capability()` 的两个消费点，
   * 所以 `loopOk === false` ⟺ `degradedReason === 'event_loop_unsupported'`。
   * `fullyCapable` **不在 wire 上**（那只是 `degradedReason === null` 的另一种写法，
   * 多发一个就是第二个真源）。
   */
  loopOk?: boolean;
  loopReason?: string | null;
  errors: string[];
}

/** ★v9（K2）：`GET/POST /agent/probe` 的形状（§21.5.1）。 */
export interface ProbeOutcome {
  ok: boolean;
  code: string | null;
  message?: string | null;
  ms: number;
  turns?: number | null;
  tokensIn?: number | null;
  tokensOut?: number | null;
  structureAttempts?: number | null;
  engine: { provider?: string | null; model?: string | null; baseUrlHost?: string | null };
  cli?: string | null;
  probedAt?: string | null;
}

export interface ProbeStatus {
  last: ProbeOutcome | null;
  verified: boolean;
  verifiedAt: string | null;
  staleReason: 'never' | 'expired' | 'identity_changed' | 'failed' | null;
  probeCostHintUsd?: number | null;
  probeTtlSec: number;
}

export interface Capabilities {
  aragon: AragonCapability;
  /**
   * ★A1′：`'unknown'` = 「探测没有回来」，**不是**「示例模式」。
   *
   * 首屏 SSR 拉 `/capabilities` 会撞上 8 秒上限（`api.ts:107`）；过去那种情况被伪造成
   * `'mock'` + `degradedReason:'aragon_unavailable'`，横幅于是逐字显示「示例模式 ·
   * 未安装 aragon CLI」，而真实引擎一直是好的。现在如实记"未知"，由客户端重取一次。
   */
  agentMode: 'real' | 'mock' | 'unknown';
  dataProviders: { id: string; available: boolean }[];
  features: Record<string, boolean> & {
    /** Older APIs omit this; only true enables mine history and context. */
    askConversation?: boolean;
  };
  limits: Record<string, unknown>;
  /** ★v6 G4: a new top-level object (model/provider stay in `aragon`). */
  engine?: EngineCapability | null;
  /**
   * ★v12（S1 / S7 / §22.5.1）：**进程级事实**——"这个进程现在能做什么"。
   *
   * 为什么与 `aragon` 分开：两者可以矛盾（引擎完全正常，但这个 `--reload` 起的进程
   * spawn 不了子进程）。混在一起会让"降级原因"读起来自相矛盾。
   */
  runtime?: RuntimeCapability | null;
  /** ★X6（§24.3.9(g)）：非 `engine.probe` 主体拿到的是脱敏的同形状响应。 */
  redacted?: boolean;
}

/** `capabilities.runtime` —— 与 `api/app/schemas/capabilities.py::RuntimeCapabilityOut` 同形。 */
export interface RuntimeCapability {
  /** 实际运行中的事件循环类名（诊断用，如 `_WindowsSelectorEventLoop`）。 */
  eventLoop?: string | null;
  /** 本进程能不能 spawn 子进程。`false` ⇒ 任何生成都做不成（唯一判据是 `preflight.spawn_capability()`）。 */
  loopOk: boolean;
  /** 不能时的机器前缀：`event_loop_selector:…` / `event_loop_policy:…`。 */
  loopReason?: string | null;
  /** `ARAGON_MAX_DURATION_MS/1000 + agent_hard_deadline_grace_sec`。 */
  hardDeadlineSec: number;
  /** 由 `agent_attempts` 派生（`>1` ⇒ `retry_only`，`=1` ⇒ `off`），**不是配置项**。 */
  sessionSave: 'retry_only' | 'off' | string;
  /** CLI 会话目录体积（MB，只读测量）。超阈值只提示，永不自动删。 */
  sessionDirMb?: number | null;
}

export interface WatchlistEntry {
  instrument: Instrument;
  sortOrder: number;
  pinned: boolean;
  addedAt: string;
}

/** ★X6（§24.5.5）：`scope` 说明这份列表是"我的"还是"平台精选"（guest 看到的）。 */
export interface WatchlistResponse {
  items: WatchlistEntry[];
  scope?: 'personal' | 'featured';
}

export interface ApiErrorBody {
  error: {
    code: string;
    message: string;
    requestId: string;
    detail: Record<string, unknown>;
  };
}

/* ── ask / search / diff / schedule (mirrors api/app/schemas/*) ──────────── */

export type AskMode = 'cite' | 'deep';
export interface AskRequest {
  question: string;
  mode?: AskMode;
  contextAskIds?: string[];
}
export type AskStatus = 'queued' | 'running' | 'cancelling' | 'done' | 'failed' | 'cancelled';
export type MetricToneDirection = 'up' | 'down' | 'neutral';

export interface Citation {
  sourceId: string;
  title?: string | null;
  publisher?: string | null;
}

export interface AskHit {
  /** `f"{sectionId}#{index}"` — the single derivation rule (see `lib/blocks.ts`). */
  blockId: string;
  sectionId: string;
  sectionTitle: string;
  blockType: string;
  score: number;
  excerpt: string;
  citations: string[];
}

export interface AskAnswer {
  answerText?: string | null;
  hits: AskHit[];
  citations: Citation[];
  hint?: string | null;
}

export interface AskOut {
  id: string;
  reportId: string;
  question: string;
  /** Absent on older APIs; new APIs return the effective context ids. */
  contextAskIds?: string[];
  mode: AskMode;
  status: AskStatus;
  grounded: boolean;
  confidence?: number | null;
  citationsDropped: number;
  answer: AskAnswer;
  costUsd?: number | null;
  costKnown: boolean;
  tokensIn?: number | null;
  tokensOut?: number | null;
  latencyMs?: number | null;
  errorCode?: string | null;
  errorMessage?: string | null;
  createdAt: string;
  finishedAt?: string | null;
}

export interface AskQueuedResponse {
  id: string;
  askId: string;
  status: AskStatus;
  streamUrl: string;
  contextAskIds?: string[];
}

export interface AskListResponse {
  items: AskOut[];
  total: number;
}

export interface InstrumentHit {
  symbol: string;
  name: string;
  market: Market;
  currency: string;
  score: number;
  existing: boolean;
}

export interface ReportHit {
  reportId: string;
  symbol: string;
  title: string;
  sectionId: string;
  sectionTitle: string;
  blockId: string;
  snippet: string;
  score: number;
}

export interface SearchResponse {
  query: string;
  instruments: InstrumentHit[];
  reports: ReportHit[];
  tookMs: number;
  degraded: boolean;
}

export interface MetricDelta {
  label: string;
  before?: number | null;
  after?: number | null;
  deltaPct?: number | null;
  direction: 'up' | 'down' | 'flat';
  polarity: 'bullish' | 'bearish' | 'neutral';
  /** Server-decided colour — the client never re-derives "PE 上升是坏事". */
  tone: MetricToneDirection;
}

export interface BlockChange {
  sectionId: string;
  blockType: string;
  change: 'added' | 'removed' | 'modified';
  blockIdA?: string | null;
  blockIdB?: string | null;
}

export interface RatingChange {
  from: { stance?: Stance | null; target?: string | null };
  to: { stance?: Stance | null; target?: string | null };
}

export interface DiffResult {
  a: string;
  b: string;
  statusChanged?: { from?: string | null; to?: string | null } | null;
  ratingChanged?: RatingChange | null;
  metricsDelta: MetricDelta[];
  sectionsAdded: string[];
  sectionsRemoved: string[];
  blocksChanged: BlockChange[];
  summary: string;
  /** ★v6 G4: appended key. The server never renames `a`/`b`/`summary`. */
  comparability?: Comparability | null;
}

export interface ScheduleOut {
  id: string;
  instrumentId: string;
  symbol?: string | null;
  cron: string;
  enabled: boolean;
  minAgeHours: number;
  nextRunAt: string;
  lastRunId?: string | null;
  failureCount: number;
  createdAt: string;
  updatedAt: string;
}

export interface ScheduleListResponse {
  items: ScheduleOut[];
  total: number;
}

export interface ScheduleCreate {
  instrumentId: string;
  cron: string;
  enabled?: boolean;
  minAgeHours?: number;
}

export interface HealthResponse {
  status: string;
  version: string;
  db: string;
  uptimeSec: number;
  /** 部署期写下的版本指纹（`VERSION`）；`null` = 不知道，不要编造。 */
  commit?: string | null;
  build?: string | null;
}

/* ── 用户与权限（★X6 / spec §24.5）──────────────────────────────────────────── */

/** 数据库角色。`guest` 不是角色，是"没有有效会话"。 */
export type Role = 'user' | 'admin' | 'root';

export interface AuthUser {
  id: string;
  username: string;
  displayName: string | null;
  role: Role;
  status: 'active';
  createdAt: string;
  lastLoginAt: string | null;
  mustChangePassword: boolean;
  passwordIsDefault: boolean;
  /** ★Y3：账号是否已有恢复码（只追加，§25.5.1）。缺省按"未设置"。 */
  hasRecoveryKey?: boolean;
}

export type QuotaResource = 'report' | 'deep_ask';

export interface QuotaBucket {
  /** `null` = 不限。 */
  limit: number | null;
  usedToday: number;
  bonus: number;
  /** `null` = 不限。 */
  remaining: number | null;
  resetAt: string;
  pendingRequest: { id: string; createdAt: string } | null;
}

export interface QuotaStatus {
  report: QuotaBucket;
  deepAsk: QuotaBucket;
  tz: string;
}

export interface Me {
  authMode: 'enforced' | 'open';
  authenticated: boolean;
  user: AuthUser | null;
  /** 服务端展开后的权限串——**体验层**用，不是授权依据。 */
  permissions: string[];
  quota: QuotaStatus | null;
}

export type RegistrationMode = 'open' | 'invite' | 'closed';

export interface AuthConfig {
  authMode: 'enforced' | 'open';
  registrationMode: RegistrationMode;
  registrationOpen: boolean;
  passwordPolicy: { min: number; max: number; minClasses: number };
  usernamePolicy: { min: number; max: number; pattern: string };
  captchaKind: 'captcha';
  forceRootPasswordChange: boolean;
  /** ★Y3：站点是否开放自助找回（恢复码）。缺省 true（旧后端无此键时不隐藏入口失败，由服务端 403 兜底）。 */
  recoveryEnabled?: boolean;
}

/** `POST /auth/register` 的 201 体：`Me` + 一次性恢复码（★Y3；关闭自助找回时为 null）。 */
export interface RegisterResult extends Me {
  recoveryKey?: string | null;
}

/** `POST /auth/recover`、`POST /auth/recovery-key` 的成功体：**新**恢复码，只出现这一次。 */
export interface RecoveryKeyResult {
  recoveryKey: string;
  setAt: string;
}

export interface RecoverBody {
  username: string;
  recoveryKey: string;
  newPassword: string;
  captchaId: string;
  captchaAnswer: string;
}

export interface DeleteAccountBody {
  password: string;
  confirm: string;
}

export interface CaptchaChallenge {
  challengeId: string;
  /** `data:image/png;base64,…` */
  image: string;
  width: number;
  height: number;
  expiresIn: number;
}

export interface LoginBody {
  username: string;
  password: string;
  remember?: boolean;
  captchaId?: string;
  captchaAnswer?: string;
}

export interface RegisterBody {
  username: string;
  password: string;
  captchaId?: string;
  captchaAnswer?: string;
  inviteCode?: string;
  displayName?: string;
  /** 蜜罐：人类看不见，必须保持空串。 */
  website?: string;
  /** 验证码**签发**的时刻（ms）——服务端据此判"过快"。 */
  issuedAt?: number;
}

export interface SessionOut {
  id: string;
  current: boolean;
  createdAt: string;
  lastSeenAt: string | null;
  ip: string | null;
  userAgent: string | null;
}

export interface QuotaLedgerItem {
  id: string;
  at: string;
  resource: QuotaResource;
  delta: number;
  reason: string;
  source: 'daily' | 'bonus' | string;
  refId: string | null;
  note: string | null;
}

export interface QuotaLedgerResponse {
  items: QuotaLedgerItem[];
  nextCursor?: string | null;
}

export type QuotaRequestStatus = 'pending' | 'approved' | 'rejected';

export interface QuotaRequestOut {
  id: string;
  resource: QuotaResource;
  amount: number;
  reason: string;
  status: QuotaRequestStatus;
  note?: string | null;
  createdAt: string;
  resolvedAt?: string | null;
}

/* ── 管理后台（M52 使用；形状按 §24.5.3，前端只读不推断）───────────────────── */

export interface AdminQuotaLite {
  report: Pick<QuotaBucket, 'limit' | 'usedToday' | 'bonus' | 'remaining'>;
}

export interface AdminUser {
  id: string;
  username: string;
  displayName: string | null;
  role: Role;
  status: 'active' | 'disabled' | 'deleted';
  createdAt: string;
  lastLoginAt: string | null;
  quota?: AdminQuotaLite;
  locked: boolean;
  invitedBy?: string | null;
}

export interface AdminUserDetail extends AdminUser {
  quotaStatus?: QuotaStatus;
  failedLogins?: number;
  lockedUntil?: string | null;
  disabledReason?: string | null;
  sessions?: SessionOut[];
  /** 形状按后端 `AdminRunRow`（M50）：时间是 `startedAt`，`symbol` 在标的被清理后可能为空。 */
  recentRuns?: {
    id: string;
    instrumentId?: string;
    symbol: string | null;
    status: string;
    startedAt: string;
    finishedAt?: string | null;
    costUsd?: number | null;
  }[];
}

export interface AdminUserListResponse {
  items: AdminUser[];
  total: number;
  nextCursor?: string | null;
}

export interface AdminUserQuery {
  q?: string;
  role?: Role;
  status?: 'active' | 'disabled';
  /** ★Y2(c)：仅返回处于锁定期的 active 用户。 */
  locked?: boolean;
  limit?: number;
  before?: string | null;
}

export interface AdminCreateUserBody {
  username: string;
  role?: 'user' | 'admin';
  password?: string;
  displayName?: string;
  bonusCredits?: number;
}

export interface AdminPatchUserBody {
  displayName?: string | null;
  role?: Role;
  status?: 'active' | 'disabled';
  disabledReason?: string;
}

export interface AdminQuotaBody {
  resource?: QuotaResource;
  grant?: number;
  dailyLimit?: number | null;
  note?: string;
}

export interface InviteOut {
  id: string;
  code: string;
  maxUses: number;
  usedCount: number;
  expiresAt: string | null;
  bonusCredits: number;
  note?: string | null;
  disabledAt?: string | null;
  createdAt: string;
  createdBy?: string | null;
  /** 服务端推出的状态（撤销 > 过期 > 用尽 > 可用）；缺省时前端按字段推。 */
  status?: 'active' | 'exhausted' | 'expired' | 'revoked';
}

export interface InviteCreateBody {
  maxUses: number;
  expiresInDays: number | null;
  bonusCredits: number;
  note?: string;
}

export interface AdminQuotaRequest extends QuotaRequestOut {
  /** 申请人；账号被清理的极端情形下为空。 */
  user: { id: string; username: string; displayName?: string | null } | null;
  userRuns7d: number;
  granted?: number | null;
  resolvedBy?: string | null;
  /** 处理说明（拒绝理由 / 备注）。后端字段名是 `resolutionNote`。 */
  resolutionNote?: string | null;
}

export interface AuditRow {
  id: string | number;
  at: string;
  actorName: string | null;
  actorRole: string | null;
  action: string;
  targetName: string | null;
  /** 已按 /24（IPv6 /48）截断；后端字段名是 `ip`。 */
  ip?: string | null;
  /** 旧写法（规格早期叫 `ipPrefix`），保留为可选以免读旧夹具时出错。 */
  ipPrefix?: string | null;
  targetType?: string | null;
  requestId?: string | null;
  detail?: Record<string, unknown> | null;
}

export interface AuditQuery {
  action?: string;
  actor?: string;
  target?: string;
  from?: string;
  to?: string;
  limit?: number;
  before?: string | null;
}

export interface AdminBulkQuotaBody {
  userIds: string[];
  /** −50..50，非 0（与后端 `GRANT_MIN/MAX` 同值）。 */
  grant: number;
  note?: string;
}

export interface AdminBulkQuotaResult {
  applied: number;
  skipped: number;
  batchId: string;
}

/** 概览"安全事件（24 h）"（§25.3.5c）。失败类是**尝试次数**（Σ detail.count），不是行数。 */
export interface AdminSecurity24h {
  loginFailures: number;
  loginFailureBursts: number;
  loginFailuresCapped: boolean;
  lockouts: number;
  recoveryFailures: number;
  recoveries: number;
  selfDeletes: number;
  exports: number;
}

export interface AdminSettings {
  registrationMode: RegistrationMode;
  /** ★Y3：严格布尔（后端对 1/"true"/null 回 422 invalid_setting）。 */
  authRecoveryEnabled?: boolean;
  /** ★§27：微信内置浏览器拦截（严格布尔；后端对 1/"true"/null 回 422 invalid_setting）。 */
  wechatBlockEnabled?: boolean;
  defaultDailyReport: number;
  defaultDailyDeepAsk: number;
  signupBonus: number;
  siteDailyCap: number;
}

/**
 * `GET /api/v1/site/guard` 的出参（★§27 / v2；镜像 `api/app/schemas/site.py::SiteGuardOut`）。
 *
 * 放在这里而不是 `lib/siteGuard.ts`：项目纪律是「后端 schema → `web/lib/types.ts` 镜像」
 * （`CLAUDE.md:32-34`）。把一个 HTTP 契约类型藏进 `server-only` 模块，等于让下一个想在
 * 客户端用同一个形状的人只能复制一份。
 */
export interface SiteGuard {
  /** 生效值：库里的开关 AND 未被运维强制放行（§27.3.11）。拦截页与放行页只认它。 */
  wechatBlockEnabled: boolean;
  /** 服务端建议的缓存秒数（端点给 5）；前端在 [1,60] 内夹紧。 */
  ttlSec: number;
  /** 运维兜底（`WECHAT_GUARD_FORCE_ALLOW`）是否把有效值压成了 false；只用于排障。 */
  forcedAllow: boolean;
}

export interface AdminOverview {
  users: { total: number; byRole: Record<string, number>; active7d: number; disabled: number; locked: number };
  signups: { day: string; count: number }[];
  runs: { today: number; succeeded: number; failed: number; successRate: number | null };
  runsDaily: { day: string; count: number }[];
  quota: { consumedToday: number; refundedToday: number };
  topUsers7d: { userId: string; username: string | null; runs: number }[];
  pendingQuotaRequests: number;
  recentAudit: AuditRow[];
  security24h?: AdminSecurity24h;
}

// ════════════════════════════════════════════════════════════════════════════
// 用户订阅与支付（docs/plans/user-subscription-payment/spec.md §28）
//
// 单一真源是 `api/app/schemas/billing.py` 与 `billing_admin.py`；这里逐字段镜像，
// 方向永远是**后端 → 前端**（CLAUDE.md 架构不变量 3）。
//
// 三条表示约定与后端逐字一致：
//   * 金额一律 `*Cents` 的**整数分** —— 绝不用浮点（D-28-1：价格表里就有 0.1/0.2/0.5）；
//   * 时间一律 ISO-8601 UTC 文本，展示时才本地化（P2-9 的时区三口径）；
//   * `null` 只表示「未知 / 不适用」，**不用 0 冒充**（例如 `daysLeft` 无订阅时是 null）。
// ════════════════════════════════════════════════════════════════════════════

/** `mock` = 模拟支付（出厂默认）；`zpay` = 真实网关。 */
export type BillingProvider = 'mock' | 'zpay';

/**
 * 商品类型（镜像 `models.billing.PLAN_KINDS`，D-28-20）：
 * `plan` = 订阅套餐（定价页），`credit` = 一次性额度包（充值页）。
 * 一张表两类商品，下单时 `order.kind` 必须与它匹配（D-28-21 的资损口）。
 */
export type BillingPlanKind = 'plan' | 'credit';

/** 订单类型：`subscribe`/`renew` 买周期，`credit` 买额度包（不建订阅）。 */
export type BillingOrderKind = 'subscribe' | 'renew' | 'credit';

export type BillingOrderStatus =
  | 'created'
  | 'pending'
  | 'paid'
  | 'failed'
  | 'expired'
  | 'refunded'
  | 'closed';

export type BillingSubscriptionStatus = 'pending' | 'active' | 'expired' | 'cancelled' | 'superseded';

/** 镜像 `PlanOut`。`purchasable` 由服务端判定（`free` 永不可买）。 */
export interface BillingPlan {
  id: string;
  name: string;
  kind: BillingPlanKind;
  tier: number;
  priceCents: number;
  periodDays: number;
  /** `-1` 不限 / `0` 禁用 / `N` 每日 N 次。 */
  dailyReportLimit: number;
  dailyDeepAskLimit: number;
  periodGrantReport: number;
  periodGrantDeepAsk: number;
  features: string[];
  purchasable: boolean;
}

export interface BillingPlanList {
  items: BillingPlan[];
}

/** 镜像 `BalanceReasonOut`：充值明细的一条（按 `reason` + `resource` 聚合）。 */
export interface BillingBalanceReason {
  reason: string;
  resource: 'report' | 'deep_ask';
  amount: number;
  lastAt: string | null;
}

/**
 * 镜像 `BalanceOut`（`GET /billing/balance`）。
 *
 * **为什么需要它**：`BillingEntitlement` 里没有任何 bonus 字段，
 * 所以"充值完能看见东西"只能靠这条独立接口 —— 否则余额卡只能显示硬编码的 0。
 * 两个数字都是 `source='bonus'` 池（跨天保留），`byReason` 是明细入口的数据源。
 */
export interface BillingBalance {
  report: number;
  deepAsk: number;
  byReason: BillingBalanceReason[];
}

/**
 * 镜像 `FeatureNotInPlan` 的 `detail`（403 `feature_not_in_plan`）。
 *
 * 前端靠 `requiredPlanId` 指路而不是硬编码"升到基础版"：管理员新建一档含该能力的
 * 套餐后，升级目标会自动跟着变。
 */
export interface BillingFeatureDeniedDetail {
  feature: string;
  planId: string;
  requiredPlanId: string | null;
}

/** 镜像 `EntitlementOut`：`/billing/me` 与支付成功后的响应。 */
export interface BillingEntitlement {
  planId: string;
  planName: string;
  tier: number;
  /** `free` | `purchase` | `admin_grant` */
  source: string;
  /** `active` | `expired` | `cancelled` | `none` */
  status: string;
  subscriptionId: string | null;
  periodStart: string | null;
  periodEnd: string | null;
  daysLeft: number | null;
  dailyReportLimit: number;
  dailyDeepAskLimit: number;
  features: string[];
  /** 到期提醒阈值（`daysLeft <= expiryWarnDays` 时显示 amber 提示条）。 */
  expiryWarnDays: number;
  ordersEnabled: boolean;
  provider: BillingProvider;
}

/** 镜像 `OrderOut`。`applied` = 权益是否已发放。 */
export interface BillingOrder {
  id: string;
  outTradeNo: string;
  planId: string;
  planName: string;
  kind: BillingOrderKind;
  amountCents: number;
  paidCents: number | null;
  status: BillingOrderStatus;
  provider: BillingProvider;
  payType: string;
  createdAt: string;
  paidAt: string | null;
  expiresAt: string;
  applied: boolean;
}

export interface BillingOrderList {
  items: BillingOrder[];
  nextCursor: string | null;
}

/**
 * 镜像 `OrderCreatedOut`：下单响应把**三种支付呈现方式**一次性给全（§28.2.8 收银台三态）。
 * 收银台按 `img` → `qrCode` → `payUrl` 优先级取用；`submitFields` 非空时走整页跳转。
 */
export interface BillingOrderCreated {
  orderId: string;
  outTradeNo: string;
  amountCents: number;
  payType: string;
  mode: BillingProvider;
  reused: boolean;
  payUrl: string | null;
  img: string | null;
  qrCode: string | null;
  submitUrl: string | null;
  submitFields: Record<string, string> | null;
}

/** 镜像 `ReceiptOut`：订阅凭证（可复制 + 可打印）。 */
export interface BillingReceipt {
  subscriptionId: string;
  planId: string;
  planName: string;
  status: string;
  source: string;
  periodStart: string;
  periodEnd: string;
  amountCents: number;
  payType: string;
  outTradeNo: string;
  issuedAt: string;
  /** `sha256(subscriptionId + periodEnd)` 前 12 位，供客服核对。 */
  checksum: string;
}

export interface BillingCreateOrderBody {
  planId: string;
  kind?: BillingOrderKind;
  payType?: 'alipay' | 'wxpay';
}

// ── 后台（镜像 `schemas/billing_admin.py`）──────────────────────────────────

export interface AdminBillingPlan {
  id: string;
  name: string;
  kind: BillingPlanKind;
  tier: number;
  priceCents: number;
  periodDays: number;
  dailyReportLimit: number;
  dailyDeepAskLimit: number;
  periodGrantReport: number;
  periodGrantDeepAsk: number;
  features: string[];
  isActive: boolean;
  sortOrder: number;
  createdAt: string;
  updatedAt: string;
}

export interface AdminBillingPlanList {
  items: AdminBillingPlan[];
}

export interface AdminBillingPlanBody {
  name: string;
  kind?: BillingPlanKind;
  tier: number;
  priceCents: number;
  periodDays?: number;
  dailyReportLimit?: number;
  dailyDeepAskLimit?: number;
  periodGrantReport?: number;
  periodGrantDeepAsk?: number;
  features?: string[];
  isActive?: boolean;
  sortOrder?: number;
}

export interface AdminBillingPlanPatch {
  name?: string;
  tier?: number;
  priceCents?: number;
  periodDays?: number;
  dailyReportLimit?: number;
  dailyDeepAskLimit?: number;
  periodGrantReport?: number;
  periodGrantDeepAsk?: number;
  features?: string[];
  isActive?: boolean;
  sortOrder?: number;
}

export interface AdminBillingSubscription {
  id: string;
  userId: string;
  username: string;
  planId: string;
  planName: string;
  status: BillingSubscriptionStatus;
  source: string;
  periodStart: string;
  periodEnd: string;
  orderId: string | null;
  note: string | null;
  createdAt: string;
}

export interface AdminBillingSubscriptionList {
  items: AdminBillingSubscription[];
  nextCursor: string | null;
}

export interface AdminBillingSubscriptionBody {
  userId: string;
  planId: string;
  days?: number;
  note?: string;
}

export interface AdminBillingSubscriptionPatch {
  planId?: string;
  periodEnd?: string;
  status?: BillingSubscriptionStatus;
  note?: string;
}

export interface AdminBillingOrder {
  id: string;
  outTradeNo: string;
  userId: string;
  username: string;
  planId: string;
  planName: string;
  kind: BillingOrderKind;
  amountCents: number;
  paidCents: number | null;
  status: BillingOrderStatus;
  provider: BillingProvider;
  payType: string;
  providerTradeNo: string | null;
  createdAt: string;
  paidAt: string | null;
  applied: boolean;
}

export interface AdminBillingOrderList {
  items: AdminBillingOrder[];
  nextCursor: string | null;
}

/** 镜像 `PlanRevenueOut`：按套餐的收入分解（D-28-26）。 */
export interface AdminBillingPlanRevenue {
  planId: string;
  planName: string;
  paidCount: number;
  refundedCount: number;
  netCents: number;
}

export interface AdminBillingOverview {
  todayCents: number;
  monthCents: number;
  activeSubscriptions: number;
  byPlan: { planId: string; count: number }[];
  /** `gross` 含已退款的单（它曾经是收入）；`net = gross - refunded`。 */
  grossCents: number;
  refundedCents: number;
  netCents: number;
  revenueByPlan: AdminBillingPlanRevenue[];
  pendingOrders: number;
  payingUsers: number;
  totalUsers: number;
  /** 付费用户 / 总用户（0–1）。总用户为 0 时是 0。 */
  conversion: number;
  series: { date: string; cents: number }[];
}

/**
 * 镜像 `AdminBillingSettingsOut`。**没有** `zpayKey` 字段 —— 密钥只能写不能读（D-28-9）。
 */
export interface AdminBillingSettings {
  billingProvider: BillingProvider;
  billingOrdersEnabled: boolean;
  zpayPayAlipay: boolean;
  zpayPayWxpay: boolean;
  zpayGateway: string;
  zpayPid: string;
  zpayKeySet: boolean;
  /** `"****" + 末 4 位`；未设置时为空串。 */
  zpayKeyMasked: string;
  /** 真实支付还缺哪些配置（空数组 = 可以下真单）。 */
  missing: string[];
}

/**
 * 镜像 `AdminBillingSettingsPatch`。
 * **`zpayKey` 留空 = 保持不变**（不是清空）—— 这是服务端的语义，前端占位文案必须一致。
 */
export interface AdminBillingSettingsPatch {
  billingProvider?: BillingProvider;
  billingOrdersEnabled?: boolean;
  zpayPayAlipay?: boolean;
  zpayPayWxpay?: boolean;
  zpayGateway?: string;
  zpayPid?: string;
  zpayKey?: string;
}

/* ── Agent 竞技台（镜像 api/app/schemas/arena.py，agent-arena spec §5，INV-3）───── */

/** 赛季状态（与 `models.arena.SEASON_STATUSES` 同值域）。 */
export type ArenaSeasonStatus = 'scheduled' | 'running' | 'paused' | 'settled' | 'archived';

/** 解说种类（与 `models.arena.COMMENTARY_KINDS` 同值域）。 */
export type ArenaCommentaryKind =
  | 'season_open'
  | 'market_closed'
  | 'trade'
  | 'risk'
  | 'leaderboard'
  | 'rank_change'
  | 'season_settle'
  | 'engine_stalled'
  | 'stale_freeze'
  | 'order_expired';

export interface ArenaSeasonSummary {
  id: string;
  slug: string;
  name: string;
  status: ArenaSeasonStatus;
  timeframe: string;
  startsAt: number;
  endsAt: number;
  nextBarTs: number | null;
  initialCapital: number;
  baseCurrency: string;
  benchmarkKind: string;
  benchmarkSymbol: string | null;
  agentsCount: number;
  symbolsCount: number;
  commentarySeq: number;
  progress: number;
  isCurrent: boolean;
}

export interface ArenaSymbol {
  symbol: string;
  name: string | null;
  market: string;
  enabled: boolean;
}

export interface ArenaSeasonDetail extends ArenaSeasonSummary {
  feeProfile: Record<string, number | string>;
  scoring: Record<string, number>;
  universe: ArenaSymbol[];
  dataNote: string;
}

export interface ArenaLeaderboardRow {
  rank: number;
  agentId: string;
  name: string;
  persona: string;
  avatarColor: string | null;
  equity: number;
  cumReturn: number;
  sharpe: number | null;
  maxDd: number;
  score: number;
  breakdown: Record<string, number | null>;
  tradeCount: number;
}

export interface ArenaLeaderboard {
  seasonId: string;
  barTs: number | null;
  rows: ArenaLeaderboardRow[];
  degraded: boolean;
}

export interface ArenaEquityPoint {
  barTs: number;
  equity: number;
  cash: number;
  positionsValue: number;
  drawdown: number | null;
  staleSymbols: string[];
}

export interface ArenaEquitySeries {
  agentId: string;
  points: ArenaEquityPoint[];
  benchmark: { barTs: number; value: number }[];
}

export interface ArenaComparePoint {
  barTs: number;
  value: number | null;
  equity: number | null;
}

export interface ArenaCompareSeries {
  agentId: string;
  name: string;
  avatarColor: string | null;
  points: ArenaComparePoint[];
}

export interface ArenaEquityCompare {
  seasonId: string;
  initialCapital: number;
  series: ArenaCompareSeries[];
}

export interface ArenaPositionRow {
  symbol: string;
  name: string | null;
  qty: number;
  avgCost: number;
  last: number | null;
  weight: number;
  unrealizedPct: number | null;
  sellableQty: number;
}

export interface ArenaPositions {
  agentId: string;
  cash: number;
  equity: number;
  rows: ArenaPositionRow[];
}

export interface ArenaTrade {
  orderId: string;
  symbol: string;
  side: string;
  qty: number;
  status: string;
  price: number | null;
  gross: number | null;
  commission: number | null;
  stampTax: number | null;
  transferFee: number | null;
  slippageCost: number | null;
  barTs: number;
  rejectReason: string | null;
}

export interface ArenaDecision {
  symbol: string;
  action: string;
  targetWeight: number | null;
  confidence: number | null;
  reason: string | null;
  cites: string[];
  source: string;
  model: string | null;
  dataCutoffTs: number;
  degradedReason: string | null;
}

export interface ArenaCitation {
  kind: string;
  report_id?: string;
  section?: string;
  symbol?: string;
  ts?: number;
}

export interface ArenaCommentary {
  seq: number;
  kind: ArenaCommentaryKind;
  agentId: string | null;
  agentName: string | null;
  text: string;
  citations: ArenaCitation[];
  ts: number;
}

export interface ArenaCommentaryPage {
  rows: ArenaCommentary[];
  lastSeq: number;
}

export interface ArenaBar {
  ts: number;
  o: number;
  h: number;
  l: number;
  c: number;
  v: number;
}

export interface ArenaTradeMarker {
  barTs: number;
  side: string;
  qty: number;
  price: number;
  agentId: string;
}

export interface ArenaBarsResponse {
  symbol: string;
  timeframe: string;
  adjust: string;
  bars: ArenaBar[];
  markers: ArenaTradeMarker[];
}

export interface ArenaAgentProfile {
  id: string;
  seasonId: string;
  name: string;
  persona: string;
  avatarColor: string | null;
  model: string;
  systemPrompt: string | null;
  params: Record<string, unknown>;
  seed: number;
  status: string;
  rank: number | null;
  equity: number;
  cash: number;
  cumReturn: number;
  sharpe: number | null;
  maxDd: number;
  tradeCount: number;
  winRate: number | null;
  /** 换手率：累计成交额 ÷ 平均权益（spec §13.2，服务端算好，前端只展示）。 */
  turnover: number | null;
  /** 费率：每交易一元付多少费；无成交时为 null（显示"—"）。 */
  feeRate: number | null;
  /** 成本拖累：费用吃掉几个点收益；本金非正时为 null。 */
  feeDrag: number | null;
}

export interface ArenaSettlementSummary {
  seasonId: string;
  settledAt: number;
  winnerAgentId: string | null;
  rows: Record<string, unknown>[];
}

export interface ArenaEventsToken {
  token: string;
  expiresIn: number;
  boundId: string;
}

export interface ArenaHealth {
  seasonsRunning: number;
  ticksTotal: number;
  ticksFailed: number;
  ticksStalled: number;
  lastTickTs: number | null;
  lastTickDurationMs: number | null;
  avgDurationMs: number | null;
  degradedRatio: number;
  commentaryDegradedRatio: number;
  tokenBudget: number;
  tokensUsed: number;
  /**
   * 演示赛季的起点回填天数（C6 / `ARENA_SEED_BACKFILL_DAYS`）。
   *
   * 运维用它回答"排行榜的起点为什么在 20 天前"；0 = 未回填（旧行为，首日结构性零成交）。
   */
  seedBackfillDays: number;
  seasons: Record<string, unknown>[];
  /** spec §13.8 的八项指标，按赛季一条。 */
  metrics?: ArenaSeasonHealthMetrics[];
}

/** 单个赛季的八项健康指标（spec §13.8 / AC-A34）。 */
export interface ArenaSeasonHealthMetrics {
  seasonId: string;
  lastTick: {
    barTs: number | null;
    durationMs: number | null;
    agents: number | null;
    degraded: number | null;
    status: string | null;
  };
  durationP50: number | null;
  durationP95: number | null;
  degradedRatio: number;
  /** R-18：解说走模板的比例，> 0.5 时后台出黄条。 */
  commentaryDegradedRatio: number;
  /** R3-09：全池差集口径的缺 bar 率。 */
  missingBarRatio: number;
  stalledTicks: number;
  tokenBudget: { used: number; limit: number; ratio: number | null };
  frozenSymbols: number;
  commentaryAlert: boolean;
  windowTicks: number;
}

/* ── 迭代 2 新接口（spec §15.4）────────────────────────────────────────────── */

/** 收益归因四分解：服务端已断言自洽，前端只展示（INV-3）。 */
export interface ArenaAttribution {
  agentId: string;
  barTs: number;
  initial: number;
  realized: number;
  unrealized: number;
  fees: number;
  cashDrag: number;
  equity: number;
  /** 服务端已断言 四分解之和 ≈ equity - initial。 */
  checkOk: boolean;
}

export interface ArenaReplayPosition {
  symbol: string;
  qty: number;
  avgCost: number;
  lastPrice: number;
  marketValue: number;
}

export interface ArenaReplayFill {
  barTs: number;
  symbol: string;
  side: string;
  qty: number;
  price: number;
  gross: number;
  fees: number;
  forced: number;
}

export interface ArenaReplayRow {
  agentId: string;
  name: string;
  equity: number;
  cash: number;
  rank: number | null;
  score: number | null;
  positions: ArenaReplayPosition[];
  fills: ArenaReplayFill[];
}

export interface ArenaReplayFrame {
  barTs: number;
  rows: ArenaReplayRow[];
  /** 恒为 `'replay'`：持仓由成交重放得出（R3-05）。 */
  positionsSource: string;
}

export interface ArenaSeasonResult {
  seasonId: string;
  settledAt: number;
  winnerAgentId: string | null;
  feesTotal: number;
  proceedsTotal: number;
  settlementPrice: Record<string, { price: number; ts: number; source: string }>;
  rows: Record<string, unknown>[];
  isFinal: boolean;
}

export interface ArenaAllTimeRow {
  agentId: string;
  name: string;
  persona: string;
  seasons: number;
  bestRank: number;
  avgScore: number;
  totalReturn: number;
  lastSettledAt: number;
}

export interface ArenaAllTimeBoard {
  rows: ArenaAllTimeRow[];
  /** 参与汇总的赛季数；`< 3` 时前端显示"样本不足"（spec §21）。 */
  sampleSeasons: number;
}

export interface ArenaSeasonCreateBody {
  name: string;
  slug?: string;
  startsAt: number;
  endsAt: number;
  initialCapital?: number;
  baseCurrency?: string;
  benchmarkKind?: 'equal_weight' | 'symbol';
  benchmarkSymbol?: string | null;
  feeProfile?: Record<string, number | string>;
  scoring?: { return: number; sharpe: number; maxdd: number };
  params?: Record<string, unknown>;
  /** 口径三列（spec §13.4）：后端 `ArenaSeasonCreate` 早就支持，前端类型此前没跟上。 */
  allowShort?: boolean;
  decisionTiming?: 'next_open' | 'close';
  staleDaysLimit?: number;
}

export interface ArenaSeasonPatchBody {
  name?: string;
  commentaryEnabled?: boolean;
  endsAt?: number;
  scoring?: { return: number; sharpe: number; maxdd: number };
  feeProfile?: Record<string, number | string>;
  params?: Record<string, unknown>;
  /** 口径三列：只在 `scheduled` 可改（否则 409 `arena_season_param_locked`）。 */
  allowShort?: boolean;
  decisionTiming?: 'next_open' | 'close';
  staleDaysLimit?: number;
  /** 开赛前四列（spec §3.5）：非 `scheduled` 携带任一 ⇒ 409 `arena_season_field_locked`。 */
  startsAt?: number;
  initialCapital?: number;
  benchmarkKind?: 'equal_weight' | 'symbol';
  benchmarkSymbol?: string | null;
}

export interface ArenaSymbolsBody {
  symbols: { symbol: string; market?: string; weightHint?: number | null }[];
}

/** 批量导入的逐行拒绝（spec §13.7：带行号，便于运营定位）。 */
export interface ArenaSymbolImportReject {
  line: number;
  reason: string;
}

export interface ArenaSymbolsImportResult {
  accepted: string[];
  rejected: ArenaSymbolImportReject[];
}

/** 参数校验的成本估算（AC-A32）。 */
export interface ArenaParamsEstimate {
  affectedTicks: number;
  avgTokensPerDecision: number;
  estimatedTokens: number;
  agents: number;
}

export interface ArenaParamsValidateResult {
  normalized: Record<string, unknown>;
  warnings: string[];
  estimate: ArenaParamsEstimate;
}

export interface ArenaPreviewRow {
  agentId: string;
  name: string;
  equity: number;
  rank: number;
}

export interface ArenaPreviewResult {
  rows: ArenaPreviewRow[];
  /** 恒为 `'rules'`：预览不调 LLM。 */
  decisionsSource: string;
  note: string;
  ticks: number;
}

export interface ArenaAgentPatchBody {
  name?: string;
  persona?: 'macro' | 'trend' | 'contrarian' | 'risk';
  model?: string;
  avatarColor?: string | null;
  systemPrompt?: string | null;
  maxPositionPct?: number;
  status?: 'active' | 'disabled' | 'retired';
}

/* ── 竞技台后台（`GET /admin/arena/seasons` 的载荷比观众侧多两个内嵌集合）────── */

/** 后台赛季行：比 `ArenaSeasonSummary` 多 `feeProfile` / `scoring` / `params` / `agents` / `universe`。 */
export interface ArenaAdminAgent {
  id: string;
  name: string;
  persona: string;
  model: string;
  status: string;
  /** ★v2（V-02）：后端 `_agent_payload` 一直在发，前端类型此前漏了。 */
  avatarColor: string;
  /** ★v2（V-02）：同上（选手的确定性随机种子）。 */
  seed: number;
  /** 选手参数（`max_position_pct` / `strategy` …）。风险上限的**唯一真源**。 */
  params: Record<string, unknown>;
  /** 扁平自 `params.max_position_pct`，缺省 0.25。仅为"缺 params 时"的兜底。 */
  maxPositionPct: number;
}

/** 开赛前检查的一项（spec §3.3 / §5.1）。`checks` 顺序由服务端固定，前端不排序。 */
export interface ArenaReadinessCheck {
  key: 'universe' | 'agents' | 'startsAt' | 'dataEnd';
  ok: boolean;
  /** `universe`/`agents` 恒为整数；`dataEnd` 在池内没有 bar 时为 `null`。 */
  value: number | null;
  limit: number | null;
  hint: string;
}

export interface ArenaReadiness {
  seasonId: string;
  /** `universe.ok and agents.ok` —— `startsAt` / `dataEnd` 只提示不拦。 */
  ready: boolean;
  checks: ArenaReadinessCheck[];
}

/** 播种演示赛季的请求（全部可选，幂等键是 `slug`）。 */
export interface ArenaSeedDemoRequest {
  name?: string;
  slug?: string;
  days?: number;
  backfillDays?: number;
  symbols?: string[];
}

export interface ArenaSeedDemoResult {
  season: ArenaAdminSeason;
  /** `false` = slug 命中既有赛季（重复点击不污染生产）。 */
  created: boolean;
  /** 默认池里解析不到 `instruments` 的裸代码（正常结果，不是失败）。 */
  skippedSymbols: string[];
  backfillDays: number;
}

export interface ArenaAdminSeason extends ArenaSeasonSummary {
  feeProfile: Record<string, number | string>;
  scoring: Record<string, number>;
  params: Record<string, unknown>;
  agents: ArenaAdminAgent[];
  universe: ArenaSymbol[];
  /** 口径三列（列是唯一真源，不进 `params`）：`allowShort` 后端发的是 `0/1`。 */
  allowShort: number;
  decisionTiming: string;
  staleDaysLimit: number;
  /** `1` = 可比口径（`decision_timing == 'next_open'`），由服务端派生。 */
  comparable: number;
}
