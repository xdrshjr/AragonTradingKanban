/**
 * 数字接地（grounding）的**客户端唯一判定层**（spec §19.3.2 / D2 / AC-49 / AC-50）。
 *
 * 为什么单独一个纯模块，而不是在三个组件里各写一遍：
 *
 * 1. **三态判定的优先级只能有一个实现**（★V6-P2-8）。`skipped === 'insufficient_sample'`
 *    必须压过任何漂亮的 `factMissing === 0`：一份只有 3 个数字的报告会同时命中"样本不足"
 *    与"已核验 3/3"，显示哪一条完全取决于 `if` 的先后 —— 而后者是**虚假的安心**。把顺序
 *    写死在一个函数里，组件就只能照抄结果。
 * 2. **样本只解析一次**。`quality.grounding.samples` 是"扁平数组 + blockId"，若每个块渲染时
 *    都 `samples.filter(...)`，300 块的报告就是 O(块数 × 样本数)，而且每次 re-render 都重来。
 *    `indexSamples()` 用 `WeakMap` 按 quality 对象缓存索引：同一份载荷永远只解析一次。
 * 3. **纯函数**：没有 React、没有 `window`、不发请求 —— RSC 与客户端都可用，测试不用渲染。
 *
 * 纪律：这里**不改数、不猜值**。缺数据就是 `absent`（组件据此不渲染徽标），绝不退化成"0 个未接地"。
 */

import { parseBlockId } from './blocks';
import { copy, fill } from './copy';
import { degradeCodeLabel } from './copy.trust';
import type { GroundingQuality, GroundingSample } from './types';

/**
 * 三态（严格优先级，见 `trustState()`）。
 *
 * `total` 一律是 `factClaims`（分母），`missing` 是 `factMissing`，`ok = total - missing`。
 * `'absent'` 与"全部接地"是两件事：早期报告没有 `grounding` 就是 `absent`。
 *
 * ★A6 新增 `'legacy'`：有 `grounding` 但**没有口径版本**（`rules`）的报告是上一代判据算的，
 * 它的 `factClaims/factMissing` 与本代不可比（实测同一份 doc+snapshot：323/141 vs 270/103）。
 * 对这类版本，"已核验 84%"就是一个**假的可比性**，所以只陈述"早期版本"，不给百分比。
 */
export type TrustState =
  | { kind: 'absent' }
  | { kind: 'legacy'; rules: string | null }
  | { kind: 'insufficient'; factClaims: number }
  | { kind: 'verified'; ok: number; total: number }
  | { kind: 'missing'; missing: number; total: number };

/**
 * 已核验阈值 —— 与后端 `report_validator.GROUNDED_THRESHOLD` 同一个数（0.9）。
 *
 * 两处必须一致：后端用它决定 `degraded` 与否，前端用它决定徽标说"已核验 48/51"
 * 还是琥珀色提示。前端自己发明一个阈值，就会出现"报告没被判降级、徽标却在报警"。
 */
export const GROUNDED_THRESHOLD = 0.9;

/**
 * 未接地的**引用次数**（`factMissing`）与**不同数值个数**（`distinctMissing`）。
 *
 * 面板必须把两者分开说：同一处 `-0.25` 被 8 个块引用时，读者需要知道"8 次"而不是
 * "8 个错误"。旧载荷没有 `distinctMissing`，退化为引用次数（不猜、不夸大）。
 */
export function missingCounts(quality?: GroundingQuality | null): { references: number; distinct: number } {
  if (!quality) return { references: 0, distinct: 0 };
  const references = Math.max(0, quality.factMissing ?? 0);
  const distinct =
    typeof quality.distinctMissing === 'number' && quality.distinctMissing > 0
      ? quality.distinctMissing
      : references;
  return { references, distinct };
}

/** 索引缓存：key 是 `quality` 对象本身（载荷是不可变快照，同一份 JSON 只有一个对象）。 */
const indexCache = new WeakMap<GroundingQuality, Map<string, GroundingSample[]>>();

/**
 * 样本的**覆盖程度**（★R3-1）。两个分母都来自载荷，前端不自己数：
 *
 * `samples` 是后端按 `blockId` 去重的（`MAX_SAMPLES` 个块），所以 `samples.length` 是
 * **块数**，把它当"数值个数"或"引用次数"用都会说错话 —— 实测过两个方向：
 *
 * | 报告 | 不同数值 | 有缺口的块 | 已列样本 | 覆盖到的数值 | 旧文案 | 真值 |
 * | --- | --- | --- | --- | --- | --- | --- |
 * | v11 | 9 | 6 | 6 | 3 | 另有 3 个数值未展开 | **6** |
 * | v6 | 44 | 20 | 20 | 14 | 另有 24 个数值未展开 | **30** |
 * | v3 | 3 | 1 | 1 | 1 | 另有 2 个数值未展开 | **0**（三个数就在同一个样本块里）|
 *
 * 返回 `null` 表示**这一代载荷没有这个事实**（旧报告）：调用方什么都不说，
 * 而不是用块数近似值数 —— 那正是要修的错。
 */
export function sampleCoverage(quality?: GroundingQuality | null): {
  /** 真有未接地数字的块总数（截断判据）；旧载荷为 `null`。 */
  blocks: number | null;
  /** 已列样本漏掉的不同数值个数；旧载荷为 `null`。 */
  uncoveredValues: number | null;
} {
  if (!quality) return { blocks: null, uncoveredValues: null };
  const blocks = asCount(quality.sampledBlocks);
  const covered = asCount(quality.sampledValues);
  if (blocks === null && covered === null) return { blocks: null, uncoveredValues: null };
  return {
    blocks,
    // 只有"值级"分母也在时才能算差：`distinctMissing` 本身可能是旧载荷的退化值。
    uncoveredValues:
      covered === null || typeof quality.distinctMissing !== 'number'
        ? null
        : Math.max(0, quality.distinctMissing - covered),
  };
}

/** 载荷里的计数只有"有限非负整数"才算事实；`undefined` / `NaN` / `-1` 一律 `null`。 */
function asCount(value: number | undefined): number | null {
  return typeof value === 'number' && Number.isFinite(value) && value >= 0 ? Math.trunc(value) : null;
}

/**
 * 把 `quality.samples` 按 `blockId` 分组。**同一份 `quality` 只解析一次**（`WeakMap` 缓存）。
 *
 * 返回的 `Map` 与其中的数组是**共享只读**的：调用方只能读，不要 push/sort —— 那会污染
 * 同一份载荷的所有读者。
 */
export function indexSamples(quality?: GroundingQuality | null): Map<string, GroundingSample[]> {
  if (!quality) return new Map<string, GroundingSample[]>();

  const cached = indexCache.get(quality);
  if (cached) return cached;

  const index = new Map<string, GroundingSample[]>();
  const samples = Array.isArray(quality.samples) ? quality.samples : [];
  for (const sample of samples) {
    // 防御：样本来自落库的 JSON，早期/半残数据可能出现空 blockId；它无处可挂，直接丢。
    const blockId = typeof sample?.blockId === 'string' ? sample.blockId : '';
    if (!blockId) continue;
    const bucket = index.get(blockId);
    if (bucket) bucket.push(sample);
    else index.set(blockId, [sample]);
  }

  indexCache.set(quality, index);
  return index;
}

/**
 * 某个块有几条失配样本。单点查询用（`BlockFootnote` 每次都问同一个块）。
 *
 * 需要遍历很多块时请先 `indexSamples()` 再查表 —— 这里为了"没有索引也能用"保持了线性扫描。
 */
export function blockSampleCount(
  quality: GroundingQuality | null | undefined,
  blockId: string,
): number {
  if (!quality || !blockId) return 0;
  const samples = Array.isArray(quality.samples) ? quality.samples : [];
  let count = 0;
  for (const sample of samples) {
    if (sample?.blockId === blockId) count += 1;
  }
  return count;
}

/**
 * 三态判定的**唯一实现**，优先级写死（AC-50 / ★V6-P2-8 / ★A6）：
 *
 * 1. 没有 `grounding` → `absent`（"不渲染徽标"，而不是"0 个未接地"）；
 * 2. `rules` 缺席 → `legacy`（上一代判据算的，**不给可比百分比**）；
 * 3. `skipped === 'insufficient_sample'` → `insufficient`（**压过**任何 `factMissing === 0`）；
 * 4. `ratio >= 0.9` → `verified`（文案里仍然给 `ok/total`，所以"48/51"是可见的）；
 * 5. 其余 → `missing`。
 *
 * 注意 3 在 4 **之前**：样本不足的报告宁可说"数字太少，未评估"，也不给一个 1.0 的假安心。
 * 注意 2 在 3、4 之前：口径都不同，任何比较（包括"样本不足"这个结论）都不成立。
 */
export function trustState(quality?: GroundingQuality | null): TrustState {
  if (!quality) return { kind: 'absent' };

  if (!quality.rules) {
    return { kind: 'legacy', rules: quality.rules ?? null };
  }

  if (quality.skipped === 'insufficient_sample') {
    return { kind: 'insufficient', factClaims: quality.factClaims };
  }

  const total = quality.factClaims;
  const ok = Math.max(0, total - quality.factMissing);
  // 阈值判据与后端同源（AC-50 分支②）：48/51 = 0.94 → 「已核验 48/51」。
  // 未接地的 3 个数字不会因此消失 —— 展开面板、块脚注与表格圆点照常标出它们。
  const ratio = total > 0 ? ok / total : 1;
  if (ratio >= GROUNDED_THRESHOLD) return { kind: 'verified', ok, total };
  // ★A4：徽标说**不同数值**的个数（"43 个数字未找到依据"），面板再说"出现 141 次"。
  return { kind: 'missing', missing: missingCounts(quality).distinct, total };
}

/**
 * 三态对应的一行中文（文案全部来自 `copy.trust`，组件不自己拼句子）。
 *
 * `absent` 返回 `null`：调用方必须据此**不渲染**，而不是渲染一句"暂无数据"。
 */
export function trustText(state: TrustState): string | null {
  switch (state.kind) {
    case 'absent':
      return null;
    case 'legacy':
      return copy.trust.legacy;
    case 'insufficient':
      return copy.trust.insufficient;
    case 'verified':
      return fill(copy.trust.verified, { ok: state.ok, total: state.total });
    case 'missing':
      return fill(copy.trust.missing, { count: state.missing });
  }
}

/**
 * 深链 href：`?report=&section=&block=` —— 与 `app/[symbol]/page.tsx` 读取的三个参数同名，
 * 所以"复制链接/在新标签打开"落地后仍然停在同一个数字上（§19.5.7 路由契约）。
 *
 * `section` 由块 id 派生（`lib/blocks.ts` 的单一派生规则），不在调用方重复拼 `#`。
 *
 * ★A5：**只有能解析成块 id 的定位才带 `section`**。`summary` / `headline` / `riskList` /
 * `keyMetrics` 是顶层容器名，把其中一个当成章节 id 写进 URL，落地时 `setActiveSection('summary')`
 * 会把正文过滤成空（R-E7 的失败模式在深链上重演）。
 */
export function jumpHref(reportId: string, blockId: string): string {
  const params = new URLSearchParams();
  if (reportId) params.set('report', reportId);
  const parsed = blockId ? parseBlockId(blockId) : null;
  if (parsed) params.set('section', parsed.sectionId);
  if (blockId) params.set('block', blockId);
  const query = params.toString();
  return query ? `?${query}` : '';
}

/**
 * 一条样本的可访问名：`原值 28.4 · …可比公司平均 28.4×…`。
 *
 * 样本行同时显示"原值"和"出处片段"，所以可访问名必须**两样都有** —— 只念 `28.4` 的读屏
 * 用户不知道它出现在哪句话里（AC-36 的"不只靠颜色/形状"）。
 */
export function sampleLabel(sample: GroundingSample): string {
  const raw = fill(copy.trust.sampleRaw, { raw: sample.raw });
  const text = (typeof sample.text === 'string' ? sample.text : '').trim();
  return text ? `${raw} · ${text}` : raw;
}

/**
 * 把 `1,672.00` / `1672.0` / `+12.3%` 归一到可比较的形态。
 *
 * 客户端只拿到"未接地的样本"（`samples`），没有"该块全部数字"——所以结构化组件
 * （`metrics` / `table`）只能做一件事：**把与样本首尾数字一致的格子标出来**。
 * 归一化放在这里而不是在每个组件里各写一遍，否则 `1672.0` 与 `1,672.00` 会被判成两个数。
 */
export function normalizeNumberToken(value: unknown): string {
  const text = String(value ?? '')
    .replace(/[,，\s]/g, '')
    .replace(/[%％]/g, '')
    .replace(/[−–—]/g, '-')
    .replace(/^\+/, '');
  const numeric = Number.parseFloat(text);
  if (!Number.isFinite(numeric)) return text;
  return String(numeric);
}

/**
 * 某个块里**已确认未接地**的数字集合（归一化后）。
 *
 * 语义边界必须说清楚：`samples` 有 20 个块的上限（`MAX_SAMPLES`），所以"不在这个集合里"
 * 不等于"一定接地"。因此调用方只能把它用于**标注缺失**（AC-49），绝不能反过来把
 * 其余格子渲染成"已核验"的盾牌 —— 那是 R-22 想避免的过度承诺。
 */
export function ungroundedValues(
  quality: GroundingQuality | null | undefined,
  blockId: string | null | undefined,
): Set<string> {
  const out = new Set<string>();
  if (!quality || !blockId) return out;
  const bucket = indexSamples(quality).get(blockId);
  if (!bucket) return out;
  for (const sample of bucket) out.add(normalizeNumberToken(sample.raw));
  return out;
}

/**
 * 一个接地比率在界面上**唯一**的文字形态（缺陷 3 / spec §3.3.2 / AC-TR-1~5b）。
 *
 * 为什么必须只有一个实现：过去三处各写一遍取整（报告头 `.toFixed(0)`、
 * 报告库行与首页 `Math.round`），于是 601/602 在三处都印成 `100%`，
 * 而同一屏的「降级」徽标又说这份报告被退让过 —— 读者无从判断能不能信。
 *
 * 规则写死，调用方**不许**再加 `Math.round`：
 *
 * 0. **先问 `trustState()`**：`absent` / `legacy` / `insufficient` 一律 `—`。
 *    这三种印百分比都是**新的**「100% + 不可信」矛盾，正是本轮要消灭的病。
 * 1. `verified` / `missing` 两态用 `trustState` 已算好的 `ok` / `total`：
 *    `ok === total` 才是 `100%`；否则四舍五入到 0 位得 100 时**保留 1 位小数**
 *    （601/602 ⇒ `99.8%`），其余取整（43/51 ⇒ `84%`）。
 * 2. `quality` 缺失但 `ratio` 有限（早期载荷只有列字段）⇒ 只按 `ratio` 走同一套取整
 *    （恰好 `>= 1` 才是 `100%`；`0.9983` ⇒ `99.8%`）。
 * 3. 两者都没有 ⇒ `—`（"不知道" ≠ "零可信"）。
 */
export function groundingPercentLabel(
  quality: GroundingQuality | null | undefined,
  ratio: number | null | undefined,
): string {
  const state = trustState(quality);

  if (state.kind === 'verified') {
    return percentOf(state.ok, state.total);
  }
  if (state.kind === 'missing') {
    // ★评审修正：`state.missing` 是**不同数值个数**（`missingCounts().distinct`），
    // 而 `state.total` 是**引用次数**（`factClaims`）。两者分母不同，直接相减会把
    // 「1 个数值、被引用 44 次」算成 (602-1)/602，与 `已核验 ok/total` 的口径打架。
    // `ok` 只能由引用次数差值得到，所以这里必须读 `factMissing`。
    const missingReferences = Math.max(0, quality?.factMissing ?? 0);
    return percentOf(Math.max(0, state.total - missingReferences), state.total);
  }
  // `absent` / `legacy` / `insufficient`：这三种态不该有百分比（先问 `trustState`）。
  if (state.kind !== 'absent') return NO_GROUNDING_LABEL;

  if (typeof ratio !== 'number' || !Number.isFinite(ratio)) return NO_GROUNDING_LABEL;
  if (ratio >= 1) return '100%';
  return percentOf(ratio * 100, 100);
}

/** 分母缺失时界面上表示"不知道"的那一个字符（全站统一，别换破折号种类）。 */
export const NO_GROUNDING_LABEL = '—';

/**
 * `ok / total` → 百分比文字。四舍五入到 0 位得到 100 时退回 1 位小数，
 * 这样「差一个数字」不会被抹成一个漂亮的满分。
 */
function percentOf(ok: number, total: number): string {
  if (!(total > 0)) return NO_GROUNDING_LABEL;
  const exact = (ok / total) * 100;
  const rounded = Math.round(exact);
  if (rounded >= 100 && exact < 100) return `${(Math.floor(exact * 10) / 10).toFixed(1)}%`;
  return `${rounded}%`;
}

/**
 * 成因码 → 一行可读的 `title`（缺陷 3 / spec §3.3.3 / AC-TR-11）。
 *
 * 列表行（首页「最近生成的研报」）没有浮层容器，只能出 `title`，但**不能**因此退回
 * 「接地率 100%」那种错话：这条路径同样只谈成因。
 * 空数组 / 缺席 ⇒ `unknown`（中性真话，不猜"因为是早期报告"）。
 */
export function degradeTitle(
  reasons: readonly string[] | null | undefined,
  unknown: string,
): string {
  if (!reasons || reasons.length === 0) return unknown;
  // 未知码原样显示（后端新增、前端未镜像）——宁可难看，不可静默。
  // 查表统一走 `degradeCodeLabel()`，调用方不需要（也不允许）自带第二份码表。
  return reasons.map((code) => degradeCodeLabel(code)).join('、');
}
