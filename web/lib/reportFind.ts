'use client';

/**
 * 报告内查找 —— 纯 DOM 层实现（WP reading）。**不碰浏览器的 Ctrl/Cmd+F**：
 * 我们只读报告正文的文本节点，把命中画出来并提供上一个/下一个导航。
 *
 * 为什么不是把报告重写成带高亮的数据结构：正文由 12 种判别联合块渲染
 * （`ReportRenderer`），让每个块自己懂高亮等于给 12 个组件各加一条分支。
 *
 * 高亮有两条路径（`createFindHighlighter` 自动选择）：
 *
 * 1. **CSS Custom Highlight API**（`CSS.highlights` + `Highlight`，Chrome 105+ /
 *    Safari 17.2+ / Firefox 140+）：零 DOM 变更，Range 会跟着 DOM 走。
 * 2. **`<mark>` 回退**（老浏览器与 jsdom）：把命中包进
 *    `mark[data-report-find-hit]`，`clear()` 原样拆回文本节点。
 *
 * 跳过区：`<script>/<style>/<svg>`、表单控件、`data-print="hide"` 的工具栏与浮层
 * （否则查找会把控制条自己也算进去）、以及已有的命中标记。
 *
 * 边界：命中只在**单个文本节点内**成立（跨行内标签的短语不算命中）——
 * 这样 Range 始终落在同一个 Text 上，高亮与还原都不会破坏结构。
 */

export const FIND_HIT_ATTR = 'data-report-find-hit';
export const FIND_ACTIVE_ATTR = 'data-report-find-active';
export const FIND_HIT_SELECTOR = `mark[${FIND_HIT_ATTR}]`;
/** 命中上限：报告很长时避免一次建出上万个 Range，UI 上显示 "n+"。 */
export const MAX_FIND_MATCHES = 500;

const HIGHLIGHT_BASE = 'report-find';
const HIGHLIGHT_ACTIVE = 'report-find-active';

/** 不参与查找的子树。 */
const SKIP_ANCESTOR_SELECTOR = [
  'script',
  'style',
  'noscript',
  'svg',
  'textarea',
  'input',
  'select',
  'option',
  `mark[${FIND_HIT_ATTR}]`,
  '[data-print="hide"]',
].join(', ');

export interface FindMatch {
  /** 命中在文档顺序里的 0 基下标。 */
  index: number;
  /** 命中所属的块 id（`ReportRenderer` 的 `data-block-id`）；不在块内为 `null`。 */
  blockId: string | null;
  /** 命中的显示文本。 */
  text: string;
  /** 命中所在的文本节点与节点内区间（`[start, end)`）。 */
  node: Text;
  start: number;
  end: number;
}

export interface FindOutcome {
  /** 归一化后的查询串；空串表示没有查询。 */
  query: string;
  matches: FindMatch[];
  /** 命中数超过上限时为 true（UI 显示 "n+"）。 */
  truncated: boolean;
}

/** 归一化查询：只 trim（含 NBSP）。不折叠内部空格——找的是原文。 */
export function normalizeFindQuery(raw: string): string {
  return raw.replace(/\u00a0/g, ' ').trim();
}

function isFindableText(node: Text): boolean {
  if (!node.nodeValue || !node.nodeValue.trim()) return false;
  const parent = node.parentElement;
  if (!parent) return false;
  return parent.closest(SKIP_ANCESTOR_SELECTOR) === null;
}

/** 按文档顺序收集可查找的文本节点。 */
export function collectFindableTextNodes(root: Node): Text[] {
  if (typeof document === 'undefined') return [];
  const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT, {
    acceptNode: (node) =>
      node.nodeType === Node.TEXT_NODE && isFindableText(node as Text)
        ? NodeFilter.FILTER_ACCEPT
        : NodeFilter.FILTER_REJECT,
  });
  const nodes: Text[] = [];
  for (let current = walker.nextNode(); current; current = walker.nextNode()) {
    nodes.push(current as Text);
  }
  return nodes;
}

function blockIdOfNode(node: Node): string | null {
  const element = node.nodeType === Node.ELEMENT_NODE
    ? (node as Element)
    : node.parentElement;
  return element?.closest<HTMLElement>('[data-block-id]')?.getAttribute('data-block-id') ?? null;
}

/**
 * 在容器里找命中（不改 DOM）。大小写不敏感；命中不重叠；只匹配单个文本节点内。
 *
 * @param limit 命中上限，超过即 `truncated: true`。
 */
export function findMatches(
  root: Node | null,
  rawQuery: string,
  limit: number = MAX_FIND_MATCHES,
): FindOutcome {
  const query = normalizeFindQuery(rawQuery);
  if (!root || !query) return { query, matches: [], truncated: false };
  const needle = query.toLowerCase();
  const safeLimit = Math.max(1, Math.floor(limit));
  const matches: FindMatch[] = [];
  let truncated = false;
  for (const node of collectFindableTextNodes(root)) {
    const raw = node.nodeValue ?? '';
    const haystack = raw.toLowerCase();
    let from = 0;
    while (from <= haystack.length - needle.length) {
      const at = haystack.indexOf(needle, from);
      if (at < 0) break;
      if (matches.length >= safeLimit) {
        truncated = true;
        break;
      }
      matches.push({
        index: matches.length,
        blockId: blockIdOfNode(node),
        text: raw.slice(at, at + needle.length),
        node,
        start: at,
        end: at + needle.length,
      });
      from = at + needle.length;
    }
    if (truncated) break;
  }
  return { query, matches, truncated };
}

/** 只数命中（不建 Range，不画高亮）。 */
export function countFindMatches(root: Node | null, rawQuery: string): number {
  return findMatches(root, rawQuery).matches.length;
}

/* ── 高亮引擎 ─────────────────────────────────────────────────────────────── */

export interface FindHighlighter {
  readonly kind: 'native' | 'mark';
  /** 重画命中；`activeIndex` 越界时只画基础命中。同一份 `matches` 重复调用只更新 active。 */
  render(matches: FindMatch[], activeIndex?: number): void;
  /** 把第 `index` 个命中滚进视野（`null` 目标返回 false）。 */
  scrollTo(matches: FindMatch[], index: number, behavior?: ScrollBehavior): boolean;
  clear(): void;
}

interface HighlightRegistryLike {
  set(name: string, value: object): void;
  delete(name: string): void;
}

interface HighlightCtor {
  new (...ranges: Range[]): object;
}

interface HighlightGlobal {
  CSS?: { highlights?: HighlightRegistryLike };
  Highlight?: HighlightCtor;
}

/** 探测 CSS Custom Highlight API；不支持时返回 null（走 `<mark>` 回退）。 */
function resolveNativeHighlights(): { registry: HighlightRegistryLike; ctor: HighlightCtor } | null {
  const scope = globalThis as unknown as HighlightGlobal;
  const registry = scope.CSS?.highlights;
  const ctor = scope.Highlight;
  if (!registry || typeof ctor !== 'function') return null;
  if (typeof registry.set !== 'function' || typeof registry.delete !== 'function') return null;
  return { registry, ctor };
}

function buildRange(match: FindMatch): Range | null {
  const doc = match.node.ownerDocument;
  if (!doc) return null;
  const range = doc.createRange();
  range.setStart(match.node, match.start);
  range.setEnd(match.node, match.end);
  return range;
}

function elementOfNode(node: Node): HTMLElement | null {
  return node.nodeType === Node.ELEMENT_NODE
    ? (node as HTMLElement)
    : node.parentElement;
}

function createNativeEngine(
  native: { registry: HighlightRegistryLike; ctor: HighlightCtor },
): FindHighlighter {
  let lastMatches: FindMatch[] | null = null;
  let lastActive = -2;
  const ranges = new Map<number, Range>();

  const ensureRanges = (matches: FindMatch[]): Range[] => {
    if (lastMatches !== matches) {
      ranges.clear();
      lastMatches = matches;
      lastActive = -2;
    }
    const out: Range[] = [];
    for (const match of matches) {
      let range = ranges.get(match.index);
      if (!range) {
        const built = buildRange(match);
        if (!built) continue;
        ranges.set(match.index, built);
        range = built;
      }
      out.push(range);
    }
    return out;
  };

  const deleteHighlights = () => {
    native.registry.delete(HIGHLIGHT_BASE);
    native.registry.delete(HIGHLIGHT_ACTIVE);
  };

  return {
    kind: 'native',
    render(matches, activeIndex = -1) {
      if (matches.length === 0) {
        deleteHighlights();
        lastMatches = null;
        lastActive = -2;
        return;
      }
      if (lastMatches === matches && lastActive === activeIndex) return;
      const all = ensureRanges(matches);
      native.registry.set(HIGHLIGHT_BASE, new native.ctor(...all));
      const active = matches[activeIndex];
      const activeRange = active ? ranges.get(active.index) : undefined;
      if (activeRange) native.registry.set(HIGHLIGHT_ACTIVE, new native.ctor(activeRange));
      else native.registry.delete(HIGHLIGHT_ACTIVE);
      lastActive = activeIndex;
    },
    scrollTo(matches, index, behavior = 'smooth') {
      const match = matches[index];
      if (!match) return false;
      const target = elementOfNode(match.node);
      if (!target) return false;
      target.scrollIntoView({ block: 'center', inline: 'nearest', behavior });
      return true;
    },
    clear() {
      deleteHighlights();
      ranges.clear();
      lastMatches = null;
      lastActive = -2;
    },
  };
}

/* ── `<mark>` 回退引擎：React 安全卸载 ─────────────────────────────────────── */

/**
 * 一次「拆分组」：一个 React 拥有的文本节点在某一轮高亮里被 `splitText` 拆成
 * 多段，其中命中段被包进 `<mark>`。
 *
 * **为什么需要整组记账**：React 只持有拆分前的那个文本节点（`original`）。版本
 * 切换等原地更新时，React 只改写它持有的节点（`original.textContent = 新文本`），
 * 拆出来的其余分段与 `<mark>` 留在 DOM 里。此时若逐段 `unwrap` 再 `normalize()`，
 * 旧分段会被并进 React 的文本节点并永久可见（旧正文片段拼回新段落）。
 *
 * 所以卸载时按组处理：永远**丢弃**拆出来的分段（`createdNodes`）与 `<mark>`，
 * 只保留 React 持有的 `original`；内容未被改写过时把 `original` 恢复成拆分前的
 * 完整原文（严格还原，但不调用 `normalize()` 去合并任何相邻文本节点 —— React 的
 * 相邻文本子节点可能是各自独立跟踪的，合并同样会破坏协调）。
 */
interface SplitGroup {
  /** React 持有的原始文本节点（`splitText` 之前 `findMatches` 找到的那个）。 */
  original: Text;
  /** 拆分前的完整原文。 */
  originalValue: string;
  /** 本轮拆分完成时 `original` 应有的值（用于识别外部改写）。 */
  expectedValue: string;
  /** React 是否在拆分之后重写过 `original`（内容变更 ⇒ 分段是陈旧副本）。 */
  mutated: boolean;
  /** `splitText` 产生的新节点（不含 `original`）。 */
  createdNodes: Text[];
  /** 本组创建的全部 `<mark>`。 */
  marks: HTMLElement[];
  /** 我们在 `original` 上装的写拦截属性名（卸载时删掉）。 */
  instrumentedProps: string[];
}

const GROUP_BY_MARK = new WeakMap<Element, SplitGroup>();

const TEXT_VALUE_PROPS = ['nodeValue', 'textContent', 'data'] as const;
type TextValueProp = (typeof TEXT_VALUE_PROPS)[number];

function protoDescriptor(node: object, prop: TextValueProp): PropertyDescriptor | undefined {
  let current: object | null = Object.getPrototypeOf(node);
  while (current) {
    const desc = Object.getOwnPropertyDescriptor(current, prop);
    if (desc) return desc;
    current = Object.getPrototypeOf(current);
  }
  return undefined;
}

/**
 * 在 React 持有的文本节点上装一个写拦截器：React 更新内容时（`textContent` /
 * `nodeValue` / `data` 赋值）把 `group.mutated` 置真。
 *
 * 为什么不能只比较节点值：新文本可能恰好等于「拆分后留在原节点里的前缀」
 * （旧文『清香龙头渠道重构。直营占比提升。』拆成前缀『清香龙头渠道重构。』，
 * 更新后新文也是『清香龙头渠道重构。』）—— 值相等，但内容确实变了，陈旧分段
 * 必须丢弃而不是拼回去。
 */
function instrumentTextNode(node: Text, group: SplitGroup): void {
  for (const prop of TEXT_VALUE_PROPS) {
    const desc = protoDescriptor(node, prop);
    if (!desc || typeof desc.get !== 'function' || typeof desc.set !== 'function') continue;
    try {
      Object.defineProperty(node, prop, {
        configurable: true,
        enumerable: desc.enumerable ?? true,
        get(this: Text) { return desc.get!.call(this); },
        set(this: Text, value: unknown) {
          group.mutated = true;
          desc.set!.call(this, value);
        },
      });
      group.instrumentedProps.push(prop);
    } catch {
      // 不可扩展的环境：退回 restoreSplitGroup 里的值比较。
    }
  }
}

function releaseTextNode(group: SplitGroup): void {
  const target = group.original as unknown as Record<string, unknown>;
  for (const prop of group.instrumentedProps) {
    try {
      delete target[prop];
    } catch {
      // 忽略：属性是 configurable 的，删不掉也不影响后续读取。
    }
  }
  group.instrumentedProps.length = 0;
}

/** 把一组拆分整体还原到 React 的形态：只留 `original`，绝不 `normalize()`。 */
function restoreSplitGroup(group: SplitGroup): void {
  const { original, createdNodes, marks } = group;
  const changed = group.mutated
    || (original.isConnected && original.nodeValue !== group.expectedValue);

  // `match.start === 0` 时 `original` 本身被包进了 `<mark>`：先把它摘出来。
  if (original.parentNode && marks.includes(original.parentNode as HTMLElement)) {
    const mark = original.parentNode as HTMLElement;
    mark.parentNode?.insertBefore(original, mark);
  }
  // 拆出来的分段（含 mark 内的命中段）都不是 React 持有的节点：内容变过就是
  // 陈旧副本，没变也只是我们造出来的副产物 —— 一律丢弃，绝不并回 React 的文本节点。
  for (const node of createdNodes) {
    if (node !== original && node.parentNode) node.parentNode.removeChild(node);
  }
  for (const mark of marks) {
    if (mark.parentNode) mark.parentNode.removeChild(mark);
  }
  if (!original.isConnected) return;
  releaseTextNode(group);
  // 内容没被改过：恢复拆分前的完整原文。改过则保留 React 写入的新文本。
  if (!changed) original.nodeValue = group.originalValue;
}

/** 无元数据的遗留 `<mark>`（理论上不存在）：只拆壳，不合并文本节点。 */
function unwrapMark(mark: HTMLElement): void {
  const parent = mark.parentNode;
  if (!parent) return;
  while (mark.firstChild) parent.insertBefore(mark.firstChild, mark);
  parent.removeChild(mark);
}

/**
 * 把单个文本节点里的 `[start, end)` 包进 `<mark>`。拆分产生的新节点（除
 * `original` 外）全部记进 `group.createdNodes`，供整体卸载时丢弃。
 */
function wrapMatchInMark(match: FindMatch, doc: Document, group: SplitGroup): HTMLElement | null {
  const original = match.node;
  if (!original.isConnected) return null;
  let target: Text = original;
  if (match.start > 0) {
    target = target.splitText(match.start);
    group.createdNodes.push(target);
  }
  const span = match.end - match.start;
  if (span > 0 && span < target.length) {
    const tail = target.splitText(span);
    group.createdNodes.push(tail);
  }
  const parent = target.parentNode;
  if (!parent) return null;
  const mark = doc.createElement('mark');
  mark.className = 'report-find-hit';
  mark.setAttribute(FIND_HIT_ATTR, '');
  mark.setAttribute('data-report-find-index', String(match.index));
  parent.insertBefore(mark, target);
  mark.appendChild(target);
  group.marks.push(mark);
  GROUP_BY_MARK.set(mark, group);
  return mark;
}

function createMarkEngine(root: Node): FindHighlighter {
  const doc = root.ownerDocument ?? (root as Document);
  let marks: HTMLElement[] = [];
  let groups: SplitGroup[] = [];
  let lastMatches: FindMatch[] | null = null;

  /** 兜底：按组安全还原容器里残留的命中标记（例如换高亮器实例后遗留的旧 marks）。 */
  const restoreStrayMarks = (): void => {
    if (typeof (root as ParentNode).querySelectorAll !== 'function') return;
    const stray = Array.from(
      (root as ParentNode).querySelectorAll<HTMLElement>(FIND_HIT_SELECTOR),
    );
    const strayGroups = new Set<SplitGroup>();
    const unknown: HTMLElement[] = [];
    for (const mark of stray) {
      const group = GROUP_BY_MARK.get(mark);
      if (group) strayGroups.add(group);
      else if (mark.isConnected) unknown.push(mark);
    }
    for (const group of strayGroups) restoreSplitGroup(group);
    for (const mark of unknown) unwrapMark(mark);
  };

  const clear = () => {
    for (const group of groups) restoreSplitGroup(group);
    groups = [];
    marks = [];
    lastMatches = null;
    restoreStrayMarks();
  };

  const paintActive = (activeIndex: number) => {
    marks.forEach((mark, index) => {
      if (index === activeIndex) mark.setAttribute(FIND_ACTIVE_ATTR, 'true');
      else mark.removeAttribute(FIND_ACTIVE_ATTR);
    });
  };

  return {
    kind: 'mark',
    render(matches, activeIndex = -1) {
      if (lastMatches === matches) {
        paintActive(activeIndex);
        return;
      }
      clear();
      if (matches.length === 0) return;
      const byNode = new Map<Text, FindMatch[]>();
      for (const match of matches) {
        const list = byNode.get(match.node);
        if (list) list.push(match);
        else byNode.set(match.node, [match]);
      }
      const created: HTMLElement[] = [];
      const nextGroups: SplitGroup[] = [];
      for (const [node, list] of byNode) {
        if (!node.isConnected) continue;
        const group: SplitGroup = {
          original: node,
          originalValue: node.nodeValue ?? '',
          expectedValue: '',
          mutated: false,
          createdNodes: [],
          marks: [],
          instrumentedProps: [],
        };
        instrumentTextNode(node, group);
        // 倒序拆：splitText 会改变同一节点后续偏移的坐标系。
        for (let i = list.length - 1; i >= 0; i -= 1) {
          const match = list[i]!;
          const mark = wrapMatchInMark(match, doc, group);
          if (mark) created[match.index] = mark;
        }
        group.expectedValue = node.nodeValue ?? '';
        if (group.marks.length > 0 || group.createdNodes.length > 0) {
          nextGroups.push(group);
        } else {
          releaseTextNode(group);
        }
      }
      marks = created;
      groups = nextGroups;
      lastMatches = matches;
      paintActive(activeIndex);
    },
    scrollTo(matches, index, behavior = 'smooth') {
      const mark = marks[index];
      if (!mark) return false;
      mark.scrollIntoView({ block: 'center', inline: 'nearest', behavior });
      return true;
    },
    clear,
  };
}

/**
 * 在容器上建一个高亮器。容器或其内容被替换（切章 / 换视图）时调用方应 `clear()`
 * 并重建 —— `reportFind` 不持有任何全局状态。
 */
export function createFindHighlighter(root: Node): FindHighlighter {
  const native = resolveNativeHighlights();
  return native ? createNativeEngine(native) : createMarkEngine(root);
}

/**
 * 清掉容器里**所有**查找高亮（`<mark>` 与原生高亮注册表）。
 * 用于组件卸载 / 查找关闭时的兜底清理。
 *
 * 按拆分组安全还原（见 `restoreSplitGroup`）：React 在拆分之后改写过原文本节点时，
 * 拆出来的分段是陈旧副本，必须丢弃而不是并回段落 —— 否则旧正文片段会被永久拼回
 * React 的文本节点。
 */
export function clearFindHighlights(root: Node | null): void {
  const native = resolveNativeHighlights();
  if (native) {
    native.registry.delete(HIGHLIGHT_BASE);
    native.registry.delete(HIGHLIGHT_ACTIVE);
  }
  if (!root || typeof (root as ParentNode).querySelectorAll !== 'function') return;
  const marks = Array.from(
    (root as ParentNode).querySelectorAll<HTMLElement>(FIND_HIT_SELECTOR),
  );
  const groups = new Set<SplitGroup>();
  const unknown: HTMLElement[] = [];
  for (const mark of marks) {
    const group = GROUP_BY_MARK.get(mark);
    if (group) groups.add(group);
    else unknown.push(mark);
  }
  for (const group of groups) restoreSplitGroup(group);
  for (const mark of unknown) unwrapMark(mark);
}
