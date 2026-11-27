/** Download helpers. The export endpoints answer with `Content-Disposition`. */

export function triggerDownload(url: string, filename: string): void {
  if (typeof document === 'undefined') return;
  const anchor = document.createElement('a');
  anchor.href = url;
  anchor.download = filename;
  anchor.rel = 'noopener noreferrer';
  anchor.style.display = 'none';
  document.body.appendChild(anchor);
  anchor.click();
  document.body.removeChild(anchor);
}

export function exportFilenameHint(title: string, version: number, format: 'html' | 'md'): string {
  const safe = (title || 'report').replace(/[^\w\u4e00-\u9fa5.-]+/g, '-').slice(0, 60);
  return `${safe}-v${version}.${format}`;
}

/** 被套餐闸门拦下时的升级引导信息（`spec §28.10.3.5` (c)）。 */
export interface ExportDenied {
  feature: string;
  planId: string;
  requiredPlanId: string | null;
}

/** `downloadExport()` 的结果。三态互斥：`started` / `denied` / `error`。 */
export interface ExportOutcome {
  /** 是否已开始下载。 */
  started: boolean;
  /** 被套餐闸门拦下时的 `detail`（用于开 `FeatureUpsellDialog`）。 */
  denied: ExportDenied | null;
  /** 其它失败（网络 / 404 / 500）的人话提示；成功时为 `null`。 */
  error: string | null;
}

/**
 * 从 403 响应体里取出套餐闸门的 `detail`；不是套餐拒绝则返回 `null`。
 *
 * **刻意不 import `lib/billing.ts`**：那个模块带着整个计费客户端（`makeRequest` 等），
 * 而本文件被 `WorkspaceClient`（**首屏 chunk**）间接引用 —— 引过去会顶破
 * `check-bundle.mjs` 的 245 kB 预算（实测 +1.8 kB）。这里只需要读两个字段。
 *
 * @param body 响应体（已 `json()` 过的 unknown）。
 * @returns 套餐拒绝的 detail；其它情形（权限拒绝 / 脏 body）一律 `null`。
 */
export function deniedFromBody(body: unknown): ExportDenied | null {
  const envelope = (body as { error?: { code?: string; detail?: unknown } } | null)?.error;
  if (!envelope || envelope.code !== 'feature_not_in_plan') return null;
  const detail = (envelope.detail ?? {}) as Record<string, unknown>;
  return {
    feature: String(detail.feature ?? ''),
    planId: String(detail.planId ?? 'free'),
    requiredPlanId: detail.requiredPlanId ? String(detail.requiredPlanId) : null,
  };
}

/**
 * 带**能力闸门**的导出下载（`spec §28.10.3.5` (c) / P2-6）。
 *
 * ## 为什么不能直接用 `<a download>` 指向导出地址
 *
 * 导出是**浏览器下载**语义：后端回 403 `feature_not_in_plan` 时，浏览器只会
 * 静默什么都不发生 —— 没有下载、没有错误、没有提示。用户点一下、世界毫无变化，
 * 这是最坏的失败形态（P2-6 明令："不接受让 403 静默"）。
 *
 * 所以这里先 `fetch` 成 blob（**一次请求**，不重复打后端），据状态码分流：
 *
 * * 200 → 用 object URL 触发下载；
 * * 403 且 `feature_not_in_plan` → 返回 `denied`，调用方开升级引导；
 * * 其它 → 返回 `error` 人话提示。
 *
 * @param url 导出地址（`api.exportUrl()` 的产物，已含 `format`）。
 * @param filename 建议的文件名（`exportFilenameHint()`）。
 * @returns 三态结果，见 `ExportOutcome`。
 */
export async function downloadExport(url: string, filename: string): Promise<ExportOutcome> {
  if (typeof document === 'undefined') {
    return { started: false, denied: null, error: null };
  }
  let response: Response;
  try {
    response = await fetch(url, { credentials: 'include' });
  } catch {
    return { started: false, denied: null, error: '网络异常，导出失败' };
  }
  if (response.status === 403) {
    // 读一次 body 才能分辨"套餐不含该能力"与"没有权限"—— 两者的处置完全不同。
    let body: unknown = null;
    try {
      body = await response.json();
    } catch {
      body = null;
    }
    const denied = deniedFromBody(body);
    if (denied) return { started: false, denied, error: null };
    return { started: false, denied: null, error: '没有导出该报告的权限' };
  }
  if (!response.ok) {
    return {
      started: false,
      denied: null,
      error: response.status === 404 ? '报告不存在或已被删除' : `导出失败（HTTP ${response.status}）`,
    };
  }
  const blob = await response.blob();
  const objectUrl = URL.createObjectURL(blob);
  try {
    triggerDownload(objectUrl, filename);
  } finally {
    // 立刻回收：object URL 会把整个文件钉在内存里直到页面关闭。
    setTimeout(() => URL.revokeObjectURL(objectUrl), 0);
  }
  return { started: true, denied: null, error: null };
}
