/**
 * 报告库的纯函数（spec §23.6.3）：scope 常量、游标编解码、按日分组、行链接。
 *
 * 三条纪律，每一条都是"不制造第二真源"的具体化：
 *
 * 1. **这里没有 `relativeTime`**。那份唯一实现在 `web/lib/format.ts:relativeTime()`，
 *    首页、库页与工作台（`ReportPanel` / `VersionSwitcher`）都 import 它——★P1-9：
 *    第二份实现会让同一份报告在两个页面显示不同的话（一档是 `<7d`、一档是 `<30d`）。
 * 2. **`encodeCursor` / `decodeCursor` 是纯函数**，因为它们要能被单测（AC-143 的同型守卫）。
 *    服务端只做正则校验、**不做任何时间解析**（★P1-3）：`Z` → `+00:00` 的一次归一化就会
 *    让 `generated_at < ?` 整段漏行，所以游标里的时间是**原样文本**。
 * 3. **`libraryHref()` 100% 带 `?report=`**（AC-143）。不带它，点 v12 进去看到的是 v13
 *    —— 那是 U-0b 的原话。
 */

import type { Instrument, LibraryScope, ReportLibraryItem } from './types';
import { copy } from './copy';

/** 五个 scope 的名字（与 `api/app/services/report_library.py::LIBRARY_SCOPES` 同序）。 */
export const LIBRARY_SCOPES = ['latest', 'all', 'starred', 'archived', 'trash'] as const;

/**
 * 库页的 4 个 tab（**5 个 scope ≠ 5 个 tab**，★P1-6）。
 *
 * `latest` 不是 tab：它回答"这个标的默认打开哪一份"，服务首页、命令面板与工作台首屏；
 * 库页要回答"我做过哪些报告、有哪些版本"，答案必须包含 superseded 版本 ⇒ 默认 `all`。
 */
export const SCOPE_TABS = ['all', 'starred', 'archived', 'trash'] as const;

export type ScopeTab = (typeof SCOPE_TABS)[number];

export const DEFAULT_LIBRARY_SCOPE: ScopeTab = 'all';

export function isScopeTab(value: string | null | undefined): value is ScopeTab {
  return typeof value === 'string' && (SCOPE_TABS as readonly string[]).includes(value);
}

export function scopeLabel(scope: LibraryScope): string {
  return copy.library.scopes[scope];
}

/* ── 游标 ────────────────────────────────────────────────────────────────── */

/** 与服务端**同一个**正则：三段式、秒级、`Z` 结尾、32 位小写 hex。 */
const CURSOR_RE = /^(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z)\|([0-9a-f]{32})$/;

export interface Cursor {
  at: string;
  id: string;
}

/**
 * `"{generated_at}|{id}"`，并**编码**（`|` 必须变成 `%7C`）。
 *
 * 不做 URL 编码的后果不是 400，而是某些代理把 `|` 处理成别的东西之后
 * `generated_at < ?` 的比较对象变了——那正是 R-76 说的"翻页静默丢行"。
 */
export function encodeCursor(at: string, id: string): string {
  return encodeURIComponent(`${at}|${id}`);
}

/** 解不开就返回 `null`（调用方据此回到第一页），**绝不**猜一个时间。 */
export function decodeCursor(raw: string | null | undefined): Cursor | null {
  if (!raw) return null;
  let decoded = raw;
  try {
    decoded = decodeURIComponent(raw);
  } catch {
    return null;
  }
  const match = CURSOR_RE.exec(decoded);
  const at = match?.[1];
  const id = match?.[2];
  if (!at || !id) return null;
  return { at, id };
}

/* ── 行链接 ─────────────────────────────────────────────────────────────── */

/**
 * `/{symbol}?report={id}` —— **用 symbol 不用 instrumentId**。
 *
 * `app/[symbol]` 两种都认（`routers/reports.py` 的 `_instrument()` 先按 id 再按 symbol），
 * 但 symbol 是可读、可分享的那一个。
 */
export function libraryHref(symbol: string, reportId: string): string {
  return `/${encodeURIComponent(symbol)}?report=${encodeURIComponent(reportId)}`;
}

/**
 * 内部复合主键 `市场:symbol`（`CN:600519.SH`）→ 人读 symbol（`600519.SH`）。
 *
 * 只在**手上只有 id、没有 instrument 对象**的调用点使用；有对象时一律读 `symbol`，
 * 因为那才是后端的权威字段。没有 `:` 时原样返回（旧数据 / 裸 symbol 不要被切断）。
 */
function symbolFromInstrumentId(id: string): string {
  const separator = id.indexOf(':');
  return separator === -1 ? id : id.slice(separator + 1);
}

/**
 * 标的页的**唯一规范 href**：`/{symbol}`。
 *
 * 缺陷背景：同一个标的一度有两种 URL —— 站内链接用 `/600519.SH`，落地页搜索却用
 * `/CN%3A600519.SH`（把内部复合主键 `市场:symbol` 百分号编码后当路径）。两者渲染同一份
 * 报告，却让分享/收藏/缓存/统计把同一个标的拆成两条，而且后者用户完全不可读、不可手输。
 *
 * 为什么规范形是 `symbol` 而不是 `id`，三条硬依据：
 *
 * 1. `symbol` 是**表级唯一**（`api/app/models/instrument.py:20`），`id` 只是内部复合键；
 * 2. 后端 `_load` 对裸 symbol 有兜底（`routers/instruments.py` 的 `symbol == id.upper()`），
 *    所以 `/600519.SH` 在整条服务端读路径上都成立，**不需要任何后端改动**；
 * 3. `libraryHref` 早已是 symbol 口径，`ActiveRunsStrip` / `RecentReports` / 落地页
 *    「最近标的」也都取 symbol —— symbol 已是事实上的多数派，这里只是把剩下的出口补齐。
 *
 * Args:
 *   instrument: 完整 `Instrument`，或**只有内部主键**的 `{ id }`（此时按 `市场:symbol`
 *     规则派生 symbol）。
 *
 * Returns:
 *   `/{symbol}`，symbol 已百分号编码。
 *
 * 已知残留（明确接受）：历史分享出去的 `/CN%3A…` 仍可访问、不做重定向。重定向属于独立的
 * 规范化工程（要处理 `instrumentResolution` 的 missing/failed 三分与 Suspense 边界），
 * 而"新增链接全部规范"已经能止血。
 */
export function instrumentHref(instrument: { id: string; symbol?: string | null }): string {
  const symbol = instrument.symbol?.trim() || symbolFromInstrumentId(instrument.id);
  return `/${encodeURIComponent(symbol)}`;
}

/* ── 左栏「已生成」来源（R1：左栏成员必须包含生成历史）──────────────────── */

/**
 * 左栏一行的标的形状。
 *
 * 只要这三个字段：渲染只需要 `name` / `symbol`，跳转只用 `id`（`app/[symbol]` 两种都认）。
 * 完整的 `Instrument` 满足它，所以既有调用点一行都不用改；而「已生成」那一组的标的是
 * `GET /reports?scope=latest` 回来的 `LibraryInstrument`（没有 `tz` / `exchange` / `sector`），
 * 硬要完整的 `Instrument` 只会逼实现处编造那三个字段。
 */
export type RailInstrument = Pick<Instrument, 'id' | 'symbol' | 'name'>;

/**
 * 这一行为什么在左栏里。**只有一个产出点**（`orderRailEntries`），渲染侧只按它分组，
 * 不自己判断"谁该排前面"。
 */
export type RailOrigin = 'starred' | 'generated' | 'current';

/** 左栏「已生成」组的一行：某个标的 + 它最新一版报告的生成时间。 */
export interface GeneratedRailInstrument {
  instrument: RailInstrument;
  /** ISO 时间；取自 `scope=latest` 那一行的 `report.generatedAt`，用于组内倒序。 */
  generatedAt: string;
}

/** `orderRailEntries` 的输出：有序、已去重、每行带来源。 */
export interface RailEntry {
  instrument: RailInstrument;
  origin: RailOrigin;
}

/**
 * `GET /reports?scope=latest` 的响应 → 左栏「已生成」组。
 *
 * `scope=latest` 每个标的只回一行，所以按 `instrument.id` 去重是**防御性**的（服务端
 * 语义变化时左栏不会出现两行同名标的）。顺序保持服务端的 `generated_at desc`，
 * 去重只跳过重复项、不重排。
 *
 * Args:
 *   response: 报告库响应（只有 `items` 被读取）。
 *   limit: 最多返回多少个标的；左栏本身是滚动列表，超出部分不会带来更多信息。
 *
 * Returns:
 *   按最近生成倒序、按标的去重的行。
 */
export function toGeneratedRailInstruments(
  response: { items: ReportLibraryItem[] },
  limit = 50,
): GeneratedRailInstrument[] {
  const seen = new Set<string>();
  const out: GeneratedRailInstrument[] = [];
  for (const item of response.items) {
    const instrumentId = item.instrument.id;
    if (seen.has(instrumentId)) continue;
    seen.add(instrumentId);
    out.push({ instrument: item.instrument, generatedAt: item.report.generatedAt });
    if (out.length >= limit) break;
  }
  return out;
}

/** `orderRailEntries` 的输入。三个来源各自是一段，顺序由本函数决定。 */
export interface RailSources {
  /** 自选里的行（标星 = 自选，方案 B′ 的裁定）。 */
  starred: { instrument: RailInstrument; addedAt: string }[];
  /** 有报告的标的，服务端已按最近生成倒序。 */
  generated: GeneratedRailInstrument[];
  /** 当前打开的标的。 */
  current: RailInstrument | null;
}

/**
 * 左栏的**唯一**排序与去重实现：标星 → 已生成 → 当前标的。
 *
 * 为什么要把它做成纯函数：`analysis.md` §八 的验收锚点 4 是"点 ★ 之后该行排到标星组
 * 第一"，这条只能在排序逻辑上验证，而它原来埋在 `WorkspaceClient` 的 `useMemo` 里、
 * 拿不到单测。抽出来之后渲染层就只负责分组，不负责排序（职责分离也是 §三 C 的病根：
 * 旧代码把"在不在自选里"当成排序判据，却没有一层负责真正的顺序）。
 *
 * 三条规则，每条都对应一个已复现的缺陷：
 *
 * 1. **标星段按 `addedAt` 倒序**。旧行为靠 `sort_order asc` 且 `reorder()` 的前端入口
 *    `api.reorderWatchlist` 零调用者，于是新标星项的 `sort_order` 最大 ⇒ 必然沉到组尾
 *    （analysis §三 C′）。
 * 2. **当前标的排最后**。旧代码 `push(instrument)` 把它钉在第一位，于是折叠态第一位
 *    永远是它，"标星始终最上方"失效（§三 D）。
 * 3. **去重按 id、先到先得**。于是每个标的只出现一次，且 `origin` 与数组位置一致，
 *    `SymbolRail` 不会渲染出空分组。
 *
 * Args:
 *   sources: 三个来源。
 *
 * Returns:
 *   有序、去重后的行；`current` 为 `null` 时只有前两段。
 */
export function orderRailEntries({ starred, generated, current }: RailSources): RailEntry[] {
  const seen = new Set<string>();
  const out: RailEntry[] = [];
  const push = (instrument: RailInstrument, origin: RailOrigin) => {
    if (seen.has(instrument.id)) return;
    seen.add(instrument.id);
    out.push({ instrument, origin });
  };

  const byRecency = [...starred].sort((left, right) =>
    right.addedAt.localeCompare(left.addedAt),
  );
  for (const entry of byRecency) push(entry.instrument, 'starred');
  for (const entry of generated) push(entry.instrument, 'generated');
  if (current) push(current, 'current');
  return out;
}

/* ── 按日分组 ───────────────────────────────────────────────────────────── */

export interface DayGroup {
  key: string;
  label: string;
  items: ReportLibraryItem[];
}

const DAY = 86_400_000;

function startOfDay(value: Date): number {
  return new Date(value.getFullYear(), value.getMonth(), value.getDate()).getTime();
}

function dayLabel(then: number, now: number): string {
  const diffDays = Math.round((startOfDay(new Date(now)) - startOfDay(new Date(then))) / DAY);
  if (diffDays <= 0) return copy.library.groups.today;
  if (diffDays === 1) return copy.library.groups.yesterday;
  if (diffDays < 7) return copy.library.groups.thisWeek;
  const date = new Date(then);
  const sameYear = date.getFullYear() === new Date(now).getFullYear();
  return sameYear
    ? `${date.getMonth() + 1} 月 ${date.getDate()} 日`
    : `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, '0')}-${String(date.getDate()).padStart(2, '0')}`;
}

/**
 * 按**本地自然日**分组，保持输入顺序（服务端已按 `generated_at desc, id desc` 排好）。
 *
 * `now` 是参数而不是 `Date.now()`：分组要能被单测固定住，"今天"这个词才不是运气。
 */
export function groupByDay(items: ReportLibraryItem[], now: number = Date.now()): DayGroup[] {
  const groups: DayGroup[] = [];
  for (const item of items) {
    const then = new Date(item.report.generatedAt).getTime();
    const key = Number.isNaN(then) ? 'unknown' : String(startOfDay(new Date(then)));
    const existing = groups[groups.length - 1];
    if (existing && existing.key === key) {
      existing.items.push(item);
      continue;
    }
    groups.push({
      key,
      label: Number.isNaN(then) ? copy.library.groups.unknown : dayLabel(then, now),
      items: [item],
    });
  }
  return groups;
}

/* ── 回收站 ─────────────────────────────────────────────────────────────── */

/** "还剩 N 天" —— 唯一实现在这里（服务端只给 `deletedAt`，不算天数）。 */
export function daysLeftInTrash(deletedAt: string | null | undefined, retentionDays: number, now = Date.now()): number {
  if (!deletedAt) return retentionDays;
  const then = new Date(deletedAt).getTime();
  if (Number.isNaN(then)) return retentionDays;
  const elapsed = Math.floor((now - then) / DAY);
  return Math.max(0, retentionDays - elapsed);
}
