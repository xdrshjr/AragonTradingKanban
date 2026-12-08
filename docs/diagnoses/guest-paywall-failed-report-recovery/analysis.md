# 游客付费墙与失败报告恢复链 —— 诊断报告

- **slug**: `guest-paywall-failed-report-recovery`
- **范围**: 三个互相独立、但都落在「付费决策漏斗」上的缺陷（合并诊断，因为它们的复现入口是同一批页面）
- **严重度**: P1 / P1 / P2
- **结论**: 三个根因**全部已定位并取证**，且都不是渲染偶发、不是数据问题，而是「体验层门槛放错了位置」与「失败路径没有收尾」两类结构性缺陷。

| # | 缺陷 | 严重度 | 根因一句话 | 证据类型 |
|---|---|---|---|---|
| 1 | 游客点「额度充值 →」只看到「请先登录」 | P1 | `RequireAuth` 把**整个充值页**（含价目表）包在里面，而卡片层其实已经写好了游客分支 | 生产 API 200 + 代码对照 |
| 2 | 游客导出被判「当前套餐：free」 | P1 | 服务端对 guest **有意**回 403 `feature_not_in_plan`（`planId='free'`），前端把这个 detail **原样**当成「你已有 free 套餐」来渲染 | 生产 403 响应体 + 代码 |
| 3 | 失败报告占版本号、列表无重试 | P2 | `_finalize_failure()` 走 `create_version()`，而 `_persist()` 的版本号是 `max(version)+1`，**临时版从未被豁免版本号**；列表页也从未接出已有的 `retry` 动作 | 生产 runs/reports 对账 + 代码 |

---

## 1. 问题描述

三个现象来自同一轮对外审计（2026-12-01），复现条件都是**未登录**。

### 1.1 额度包对游客全封闭

定价页底部条带写着：

> 一次性购买，额度永久有效，可与套餐叠加使用。**额度充值 →**

点进去落在 `/billing/recharge`，正文实测只有五行：`额度充值` / `一次性购买，额度永久有效，可与套餐叠加使用。` / `请先登录。` / `游客可浏览全部研报` / `登录`。

三处不对劲：

1. 入口文案承诺了「额度包 + 永久有效」，落地页**一个档位、一个价格都没有**；
2. 本产品其他内容对游客开放（报告全文可读、报告库 22 份可见、定价页四档套餐与对照表可见），唯独额度包全封闭 —— 而定价页正把「订阅」和「充值」**并列推荐**；
3. `游客可浏览全部研报` 解释的是报告能力，与用户此刻想看的「额度包价格」无关，属答非所问，加深「我点错了」的困惑。

### 1.2 游客点「导出 HTML」被判成 free 套餐

未登录打开 `/NVDA?report=4ea1…`，点右上角 `导出 HTML`（该按钮对游客不 disabled），弹出：

- 标题：`当前套餐不含该功能`
- 正文：`『导出报告』需要 basic 及以上套餐，升级后立即生效，无需重新登录。`
- 脚注：`当前套餐：free`
- 按钮：`以后再说` / `去升级`

同时该页 header 显示 `登录` / `注册`（未登录态）。三条不成立的前提：游客没有登录也就没有套餐；`无需重新登录` 对从未登录的人无意义；正确处置应是「请先登录」并给登录/注册入口，而不是把用户送去定价页再撞一次登录墙。

### 1.3 生成失败的报告成为正式版本并占用版本号

`/reports` 出现两行：`NVIDIA Corp. / NVDA / 观察 / 本次生成未完成（result_schema_unsatisfied） / v14 / 6 天前 / 0% / 临时版`，以及同形的 `v13`。

1. 这两条失败的 run 计入了 chip `全部版本 22`，用户看到 22 份，其中 2 份是空的；
2. 它们占用了 v13 / v14 两个版本号，同一标的的版本序列出现空洞；
3. 列表行上没有任何「重试」或「删除这一版」入口 —— 而代码里已经有了重试语义。

---

## 2. 复现步骤

### 2.1 前置

无需账号、无需本地起服务 —— 生产环境已可复现（`https://aragontrading.online`，见项目记忆中的部署形态）。

### 2.2 缺陷 1：游客额度包全封闭

```text
1) 打开无痕窗口（确保没有 aragon_sid Cookie）
2) 访问 https://aragontrading.online/pricing
3) 滚到底部条带，点右侧「额度充值 →」
4) 观察落地页 https://aragontrading.online/billing/recharge
   document.title === '额度充值 · Aragon Research Terminal'
   document.body.innerText 全文只有：
     额度充值 / 一次性购买，额度永久有效，可与套餐叠加使用。 / 请先登录。 / 游客可浏览全部研报 / 登录
5) 期望：看到 3 个额度包档位与价格；实际：一个字都没有
```

**关键对照实验**（证明「数据本来是公开的」，缺的只是 UI 门槛的位置）：

```bash
curl -s -o /dev/null -w "%{http_code}\n" \
  "https://aragontrading.online/api/v1/billing/plans?kind=credit"
# → 200（未登录）
```

实测响应体（2026-12-08，未登录）：

```json
{"items":[
 {"id":"credit-10","name":"轻量额度包","kind":"credit","tier":0,"priceCents":10,
  "periodGrantReport":10,"periodGrantDeepAsk":20,"purchasable":true},
 {"id":"credit-25","name":"标准额度包","kind":"credit","tier":1,"priceCents":20,
  "periodGrantReport":25,"periodGrantDeepAsk":60,"purchasable":true},
 {"id":"credit-70","name":"专业额度包","kind":"credit","tier":2,"priceCents":50,
  "periodGrantReport":70,"periodGrantDeepAsk":200,"purchasable":true}]}
```

### 2.3 缺陷 2：游客导出被判 free

```text
1) 打开无痕窗口
2) 访问 https://aragontrading.online/NVDA?report=4ea1775b45dd437e819adb660d685e8f
3) 确认 header 是未登录态（显示「登录」「注册」两个按钮）
4) 点右上角「导出 HTML」（aria-label=「导出 HTML」，未 disabled）
5) 读弹窗文本：当前套餐不含该功能 / …无需重新登录。 / 当前套餐：free / 以后再说 / 去升级
```

**接口层同一事实**（可脱离浏览器验证）：

```bash
curl -s -w "\n%{http_code}\n" \
  "https://aragontrading.online/api/v1/reports/4ea1775b45dd437e819adb660d685e8f/export?format=html"
```

实测（2026-12-08，未登录）：**403**

```json
{"error":{"code":"feature_not_in_plan","message":"当前套餐不包含该功能",
 "requestId":"6f9055c09aae4c9e",
 "detail":{"feature":"export","planId":"free","requiredPlanId":"basic"}}}
```

### 2.4 缺陷 3：失败报告占版本号

```text
1) 未登录访问 https://aragontrading.online/reports
2) chip 读到「全部版本 22」；列表里 NVDA 出现 v13 与 v14 两行，
   副标题均为「本次生成未完成（result_schema_unsatisfied）」，徽章「临时版」，可信度 0%
3) 观察这两行右侧：只有星标与箭头，没有「重试」「删除这一版」
```

**接口对账**（三条命令即可确认「失败的 run 真的写了 reports 行」）：

```bash
curl -s "https://aragontrading.online/api/v1/reports?scope=all&limit=30&withCounts=1"
curl -s "https://aragontrading.online/api/v1/instruments/US:NVDA/runs"
```

实测（2026-12-08）：

- `counts = {"latest":7,"all":22,"starred":0,"archived":0,"trash":0}`，`total = 22`
- `items` 22 条，其中两条 `status = "provisional"`, `provisional = true`：
  - `v14` → `ea8a0a89ad36475da4c1f35299e5273d`
  - `v13` → `806031c8af084b83ae27fa6d7cc43536`
- runs 侧同两个 id 逐一对上：

| run id（前 8 位） | status | stage | errorCode | reportId |
|---|---|---|---|---|
| `7adb0555` | failed | validate | `result_schema_unsatisfied` | `ea8a0a89ad…`（= v14） |
| `b8755b01` | failed | validate | `result_schema_unsatisfied` | `806031c8af…`（= v13） |

即：`failed` 的 run **成功指向了一份正式的 `reports` 行**，并且那份行走的是同一套版本号序列。

---

## 3. 根因分析（含证据）

### 3.1 缺陷 1：门槛放错了层级 —— 门包住了价目表，而不是只包住「购买」

**第一层证据：页面结构。**

`web/app/billing/recharge/page.tsx:72-74`

```tsx
<RequireAuth>
  <RechargeClient initialPacks={billing.items} authenticated={Boolean(me?.authenticated)} />
</RequireAuth>
```

`RequireAuth` 的游客分支（`web/components/auth/RequireAuth.tsx:22-45`）在 `fallback` 缺省时渲染：

```tsx
<p …>{copyAuthPages.errors.unauthorized.message}</p>        // web/lib/copy.authPages.ts:321 → '请先登录。'
<p …>{copy.auth.guestBrowse}</p>                            // web/lib/copy.ts:735      → '游客可浏览全部研报'
<Button … onClick={() => openAuth('login', intent ?? { type: 'generic' })}>
  {copy.auth.signIn}                                        // → '登录'
</Button>
```

**这四行就是审计抓到的整页文本**，逐字对得上。也就是说：游客看到的**不是**充值页的降级版，而是 `RequireAuth` 的兜底卡片 —— 价目表根本没被渲染。`RechargeClient` 里对「额度包为空」的 `initialPacks.length === 0` 分支（`RechargeClient.tsx:81-91`）也确实没出现，进一步证明组件没挂载。

**第二层证据（决定性）：数据早就取到了，而且游客本来就能取。**

同一页的 RSC 在 `RequireAuth` **之外**已经完成了取数：

```tsx
// web/app/billing/recharge/page.tsx:26-35
const [billing, me] = await Promise.all([
  billingServerApi().then((client) => client.plans('credit'))
    .catch<BillingPlanList>(() => ({ items: [] })),
  (await import('@/lib/serverApi')).serverApi()
    .then((client) => client.me(2500)).catch(() => null),
]);
```

`items` 已经作为 `initialPacks` 传下去了。而 §2.2 的 curl 证明这个目录对未登录者返回 **200 + 3 个档位**（权限面 `billing.read` 授予 guest，见 `contracts/permissions.json` 的 `roles.guest`，与 spec §28.3 / `GET /billing/plans` 行一致）。

**第三层证据：卡片层的游客分支已经写好了，全仓却没人调用它。**

`web/components/billing/RechargeClient.tsx:60-64`

```tsx
async function handleSelect(pack: BillingPlan) {
  if (guest) {
    openAuth('login', { type: 'generic' });   // ← 游客点「购买」才登录
    return;
  }
```

以及 `RechargeClient.tsx:50` `enabled: authenticated && !guest`（余额查询对游客根本不发）。文案库里还专门放了 `loginFirst: '登录后即可购买额度包'`（`web/lib/copy.billing.ts:214`）——**这一条全仓零引用**（`grep -rn loginFirst web` 只命中定义行），说明它本该出现在价目表上方，作为「游客为什么点不动购买」的解释。

**结论**：设计意图是「游客看得到价目、点购买时才登录」（`RequireAuth` 自己的注释 `RequireAuth.tsx:19-21` 也强调它「只是体验层」），实现时把 `RequireAuth` 包在了 `RechargeClient` **外面**，于是整块价目表一起被藏起来。这是**门槛位置错一层**，不是权限设计错。

同一处错误也复制到了订阅中心：`web/app/billing/page.tsx:56-58` 同样用 `RequireAuth` 包住 `BillingClient`，所以 `/billing` 对游客也只有「请先登录。」。这一页确实全部内容都与主体相关（余额、凭证、订单），**包住是合理的**；两页的差别恰好证明问题只在充值页。

**第四层证据（补：入口确实对游客可见，缺口在落地页而非入口）。**

审计说「定价页那条带点进去是死路」，但报告原先只引了条带**文案**，没证明这条带对游客**渲染且可点**。补上：

```tsx
// web/components/billing/PricingClient.tsx:107-120
{/* ★G-1：定价页也要有"去看看额度包"的横向入口。 */}
<Link href="/billing/recharge" …>
  <Coins … />
  {copyBilling.recharge.subtitle}      {/* 一次性购买，额度永久有效，可与套餐叠加使用。 */}
  <span …>{copyBilling.nav.recharge} →</span>   {/* 额度充值 → */}
</Link>
```

这段在 `plans.length === 0` 早返回**之后**、且**没有任何** `authenticated`/`guest` 条件包裹 —— 所以游客看到的入口与登录用户逐字相同，点击也确实会跳到 `/billing/recharge`。**入口是无辜的，死点在落地页。**

**第五层证据（补：没有第二道墙）。** 报告没检查路由级拦截，这里补上：`grep -n "billing\|recharge\|pricing" web/middleware.ts` **零命中**，即 `middleware.ts` 不对计费页做会话前置判定。所以删掉 `RequireAuth` 后**不会**撞上第二道门，方案 A 的可行性成立。

**第六层证据（补：修复必须同时处理余额卡，否则会引入新的错误文案）。**

`RechargeClient.tsx:47-53` 的余额查询对游客是**关掉的**：

```tsx
const balance = useQuery<BillingBalance>({
  queryKey: BALANCE_KEY,
  queryFn: () => billingApi.balance(),
  enabled: authenticated && !guest,   // ← 游客不发请求
  …
});
```

`enabled=false` 的查询在 React Query v5 里 `fetchStatus='idle'`，而 `isLoading = isPending && isFetching` ⇒ `loading` 恒为 `false`，`balance.data` 恒为 `undefined`。于是 `BalanceCard`（`BalanceCard.tsx:47-49`）落到：

```tsx
const report = balance?.report ?? 0;      // → 0
const deepAsk = balance?.deepAsk ?? 0;    // → 0
const empty = report <= 0 && deepAsk <= 0; // → true ⇒ 渲染「还没有充值额度」
```

也就是说：**只把 `RequireAuth` 拿掉，游客会立刻读到「还没有充值额度 / 买一个额度包，额度立即到账且永不过期」—— 这是第二句错话（游客没有账户，谈不上"还没有额度"）。** 修复必须把余额卡位一并按 guest 分支处理，否则只是把一个错文案换成另一个。

### 3.2 缺陷 2：服务端有意回 403 «free»，前端把 detail 当成「用户的套餐」

**第一层证据：403 是规范内的行为，不是 bug。**

`api/app/services/billing_entitlements.py:410-450`

```python
def require_feature(db, principal, feature, *, now=None) -> None:
    """闸门：主体不拥有该能力时抛 `403 feature_not_in_plan`（D-28-24）。

    guest 的处理**不需要特判**：`user_id` 为 `None` ⇒ 走第 0 层后按 `free` 判定 ⇒
    `free` 没有 `cap:export` ⇒ 默认拒绝。断言（AC-351c）要求它是 `403` 而不是 500，
    也不是静默放行，且 `detail.planId == 'free'`。
    """
    user_id = principal.user_id if principal.kind == "user" else None
    if has_feature(db, user_id, feature, now=now):
        return
    plan_id = for_principal(db, principal, now).plan_id if user_id else billing_plans.FREE_PLAN_ID
    raise FeatureNotInPlan(feature=feature, plan_id=plan_id, required_plan_id=…)
```

`api/app/services/billing_errors.py:171-203`：

```python
class FeatureNotInPlan(AppError):
    """…`planId`（你现在是什么套餐，guest 恒为 `free`）…"""
    code = "feature_not_in_plan"
    status_code = 403
    detail = {"feature": …, "planId": …, "requiredPlanId": …}
```

所以 §2.3 抓到的 `detail.planId == "free"` 对 guest 是**设计如此**：它是「按免费档能力集判定后的结果」，**不是**「这个用户拥有一个叫 free 的套餐」。契约里 guest 只有 `planId` 一个投影，没有「是否登录」这个字段。

**第二层证据：前端把这个投影当成用户身份直接渲染。**

数据链路：

```ts
// web/lib/download.ts:47-56 —— 从 403 信封里取 detail
export function deniedFromBody(body: unknown): ExportDenied | null {
  const envelope = (body as { error?: { code?: string; detail?: unknown } } | null)?.error;
  if (!envelope || envelope.code !== 'feature_not_in_plan') return null;
  return { feature: …, planId: String(detail.planId ?? 'free'), requiredPlanId: … };
}
```

渲染处：

```tsx
// web/components/shell/WorkspaceClient.tsx:914-922
<FeatureUpsellDialog
  open={exportDenied !== null}
  feature={exportDenied?.feature ?? 'export'}
  planId={exportDenied?.planId ?? 'free'}            // ← guest 恒为 'free'
  requiredPlanId={exportDenied?.requiredPlanId ?? null}
/>
```

`web/components/billing/FeatureUpsellDialog.tsx`：

```tsx
planId = 'free',                                     // :37  默认值就把游客当免费用户
const body = requiredPlanId
  ? fill(t.deniedBody, { feature: …, plan: requiredPlanId })
  : t.deniedBodyGeneric;                             // :43-45
…
<p …>{copyBilling.common.currentPlan}：{planId}</p>   // :60-62 → 「当前套餐：free」
```

而 `deniedBody` 的原文是（`web/lib/copy.billing.ts:220`）：

```
'「{feature}」需要 {plan} 及以上套餐。升级后立即生效，无需重新登录。'
```

**三句错话一次凑齐**：`当前套餐：free`（把「未登录」说成「免费版」）、`升级后立即生效`（游客没有可升级的订阅）、`无需重新登录`（他从未登录）。第 4 个问题在按钮上：主按钮是 `去升级` → `router.push('/pricing')`（`FeatureUpsellDialog.tsx:70-75`），把游客送去另一个需要登录才能下单的页面，形成往返。

**第三层证据：两个调用点都已经拿得到「是不是游客」。**

```ts
// web/components/shell/WorkspaceClient.tsx:186
const me = useMe();
// :715 —— 同一个文件里已经在用这个判据
if (isGuest(me)) return { onSignIn: () => openAuth('login', { type: 'generic' }) };
```

```ts
// web/components/library/ReportLibraryClient.tsx:64
const guest = isGuest(useMe());
// :311 同一文件里已经在用这个判据：showTrash={!guest}
```

两者都**没有**把这个信息传给 `FeatureUpsellDialog`（该对话框在 `ReportLibraryClient.tsx:401-409`，同样是 5 个 prop、无 guest）。所以修复点很窄：把已有的 guest 判据接进对话框的分支。

**第四层证据（补：403 确实可达 —— 拦它的是套餐闸门，不是权限闸门）。**

报告原先只证明了「服务端**会**回 403」，没证明「游客**走得到**那个 403」。这两件事必须分清，否则可能把「权限拒绝」误诊成「套餐拒绝」。补三条：

```python
# api/app/security/policy.py:101
_api("GET", "/reports/{report_id}/export", "export.read", rate="guest.export")
```

```json
// contracts/permissions.json → roles.guest
["report.read", "market.read", "search.read", "ask.cite", "export.read", "billing.read"]
```

```python
# api/app/routers/reports.py:328
billing_entitlements.require_feature(db, principal, "export")
```

即：游客**拥有** `export.read` ⇒ 通过 `policy.py` 这一层；随后在 `require_feature()` 被按 `free` 判定拦下 ⇒ 403 `feature_not_in_plan`。两条闸门职责不同，`forbidden`（权限）与 `feature_not_in_plan`（套餐）也因此**绝不会**混同 —— 这与 `web/tests/billing-features.test.tsx:55` 的断言「`forbidden` 不弹升级引导」是同一个判断。

**第五层证据（补：按钮确实对游客渲染且可点）。**

```tsx
// web/components/report/ReportHeader.tsx:249
<IconButton label={copy.report.exportHtml} onClick={() => onExport('html', detail.report.id)}>
```

`disabled` 只由 `generating` 传下来（`ReportHeader.tsx:228/238-239`），**与登录态无关**。所以审计说的「该按钮未 disabled，游客可点」成立，且唯一出口就是 `handleExport`（`WorkspaceClient.tsx:532-561`）→ `downloadExport` → `deniedFromBody`。

**反例检验（这条根因有没有别的解释？）。** 唯一像样的替代解释是「游客本来就不该被告知任何套餐信息，所以原样没错」。三条证据否掉它：

1. `FeatureUpsellDialog` 自己的 docstring 写的是「**它存在的理由是"不许静默"**」（`FeatureUpsellDialog.tsx:26-28`）——目标是"不静默"，不是"报套餐"；
2. `isGuest()` 已经把 `authMode === 'open'` 排除在外（`web/lib/auth.ts:79-81`），所以新增 `guest` 分支**不会**在单机 open 模式下误触发；
3. `OPEN_ME`（`web/lib/auth.ts:40-47`）是 `authMode: 'open'` + `authenticated: true`，单测里孤立渲染组件时 `isGuest` 恒 `false` ⇒ 现有 4 个对话框用例**一行都不用改**（已逐一核对，见 §6.2）。

**一句话根因**：服务端的 `detail` 表达的是**能力判定结果**，前端把它当成**用户身份陈述**。缺的不是权限，是一次「我到底是不是游客」的分流。

### 3.3 缺陷 3：临时版被写进正式版本序列，且恢复动作没接出

**第一层证据：失败的 run 确实走了 `create_version()`。**

`api/app/services/run_manager.py:1071-1111`（`_finalize_failure`）：

```python
if code != "cancelled" and snapshot is not None and not run.workflow_trial_id:
    provisional = report_validator.build_provisional_doc(
        snapshot, raw_text=…, error_code=code, error_message=message)
    …
    report = report_service.create_version(
        session,
        session.get(Instrument, run.instrument_id),
        provisional,
        status="provisional",
        …
        is_provisional=True,          # ← 关键：标记了，但…
    )
```

`build_provisional_doc()`（`api/app/services/report_validator.py:1526-1570`）造出的就是审计看到的那份文档，逐字对应当中的文案：

```python
"provisional": True,
"headline": f"本次生成未完成（{error_code}）",      # → 「本次生成未完成（result_schema_unsatisfied）」
"rating": {"stance": "watch", …},                  # → 徽章「观察」
"sections": [{"id": "raw", …,
  "blocks": [{"type": "callout", "tone": "warn",
              "title": "这不是一份可用的投研报告", …}]}],
```

`stance: "watch"` 正是列表里那个「观察」的来源 —— 一份失败说明书被赋予了一个**投资结论**，这是同一处设计缺陷的可视副作用。

**第二层证据：版本号计算没有对临时版豁免。**

`api/app/services/report_service.py:377-394`（`_persist`，是 `create_version` / `create_or_reuse_version` 唯一落库路径）：

```python
current_max = session.execute(
    select(func.max(Report.version)).where(Report.instrument_id == instrument.id)
).scalar_one()
next_version = int(current_max or 0) + 1

make_latest = not is_provisional          # ← is_provisional 只影响了 is_latest
if make_latest:
    session.execute(update(Report).where(… is_latest == 1).values(is_latest=0, status="superseded"))

report = Report(…,
    version=next_version,                 # ← 版本号照常 +1
    status="provisional" if is_provisional else (…),
    is_latest=make_latest, …)
```

`is_provisional` 被用来做三件事（不抢 `is_latest`、跳过去重基线、状态置 `provisional`），**唯独没有**让它不占版本号。而 `max(version)` 的统计范围包含临时版行本身 —— 于是两次失败把 11 → 12 之外的序列各推一格，留下 v13 / v14 两个空洞（审计原文：「v16 之前夹着两个空版本」）。

设计上这是有意识的取舍，代码里写得很明白（`run_manager.py:787-790`）：

```python
# ★v14（U3）：`create_or_reuse_version()` —— 内容与最新非临时版完全相同时**不新增版本**…
# 临时版那条路（`_finalize_failure`）仍用 `create_version()`：两份失败说明文本相同
# **不代表**两次失败相同。
```

即「不去重」是对的，但「不去重 ⇒ 必须占用正式版本号」是**没被检查过的推论**。生产数据证明它带来了审计抱怨的两个后果（计数含空洞 + 版本号浪费）。

**第三层证据：列表计数与列表同源，所以空报告一定被计进去。**

`api/app/services/report_library.py:126-127`

```python
if scope == "all":
    return [Report.deleted_at.is_(None), Report.archived == 0]
```

没有 `Report.status != "provisional"`。`counts()`（`:234-247`）与 `list_page()` 用**同一个** `_scope_conditions()`，这是刻意的「同源」纪律 —— 所以 `all: 22` 必然包含那两条空报告，与 §2.4 实测一致。注意 `latest: 7` 是干净的，因为临时版从不抢 `is_latest`。

**第四层证据：重试语义存在，但只在「生成进行中」的浮层里，列表页未接。**

```ts
// web/lib/runErrors.ts:40
result_schema_unsatisfied: { action: 'retry', primary: true },
```

`actionFor()` / `primaryActionFor()` 的唯一消费者是 `web/components/generation/GenerationOverlay.tsx:146`：

```ts
const primaryAction = primaryActionFor(state.error?.code);
```

也就是说：**用户看着浮层时能看到「再次生成」，关掉浮层之后（或隔天回来看列表）就再也找不回来了。** 列表页这边：

```tsx
// web/components/library/ReportLibraryRow.tsx:84 —— 只加了一个徽章
if (report.provisional) badges.push(copy.report.provisional);
```

```tsx
// web/components/library/ReportLibraryClient.tsx:329-346 —— 行内动作只有这三个
<ReportLibraryRow … onOpen={open} onToggleStar={toggleStar} onRestore={restore} … />
// 键盘路径同样：P 星标 / E 导出 / Delete 归档（:204-243），没有 R
```

`ReportSummary` 里也**没有** `errorCode`（`api/app/schemas/report.py:546-578` 23 个键全文核过），所以列表行拿不到「这一版为什么失败」，只能从 `headline` 里读那个英文码 —— 这正是审计看到 `result_schema_unsatisfied` 英文原文暴露给用户的原因。要接出「重试」，还需要一条「这份临时版对应哪次失败」的读路径（`report.run_id` 已在库中，但 `ReportSummary` 未暴露）。

**第五层证据（补：`next_version_number()` 是同一条公式的第二份抄写）。**

```python
# api/app/services/report_service.py:976-980
def next_version_number(session: Session, instrument_id: str) -> int:
    current_max = session.execute(
        select(func.max(Report.version)).where(Report.instrument_id == instrument_id)
    ).scalar_one()
    return int(current_max or 0) + 1
```

`grep -rn next_version_number api web` 只命中**定义行本身**（外加一个 `.pyc`）⇒ 当前零调用者。它不影响现象，但任何改版本号口径的修复都**必须**同步它，否则留下一个语义相反的死函数，下一个人会照着它写。

**第六层证据（补：重试不需要新读路径 —— 原报告在此高估了工作量）。**

原报告说：「要接出『重试』，还需要一条『这份临时版对应哪次失败』的读路径（`report.run_id` 已在库中，但 `ReportSummary` 未暴露）」。这条判断**不成立**：

```ts
// web/lib/api.ts:372-380
createReport: (instrumentId: string, body = {}, options = {}) =>
  request<CreateRunResponse>(`/instruments/${encodeURIComponent(instrumentId)}/reports`, …)
```

重试只需要 **instrumentId**，不需要 runId、也不需要 errorCode。而列表行已经握有它：

```tsx
// web/components/library/ReportLibraryClient.tsx:364-374
<ReportLibraryRow
  item={item}            // item.instrument.id 就在这一行里
  onOpen={open} onToggleStar={toggleStar} onRestore={restore}
  canCurate={…} canManage={…}
/>
```

结论：**「重试」是纯前端接线，零 schema 变更、零新接口**。原报告把它算成"需要扩 `ReportSummary`"是过度设计，会让修复被迫碰「`ReportSummary` 一个键都不许加」这条硬约束（`api/app/schemas/library.py:8-9` 明文写着）。

**反例检验（决定性：推荐的 ① 会撞数据库唯一约束，把一次成功生成变成失败）。**

§6.3 的 ① 是「`_persist()` 的 `next_version` 改为 `max(version) where status != 'provisional'`」。这条改动**不只是"少占一个号"**，它与表上的唯一约束直接冲突：

```python
# api/app/models/report.py:58-59
__table_args__ = (
    UniqueConstraint("instrument_id", "version", name="uq_reports_instrument_id_version"),
```

```python
# api/app/db/migrations/versions/0001_init.py:174
sa.UniqueConstraint("instrument_id", "version", name="uq_reports_instrument_id_version"),
```

按审计实测的真实数据推演（v13、v14 是临时版，v12 是最后一个正式版）：

| 步骤 | 现实现 | 方案 ① |
|---|---|---|
| 下一次**成功**生成算出的 `next_version` | `max=14` → **15** | `max(非临时)=12` → **13** |
| 写入 `(instrument_id, 13)` | 不冲突 | **v13 已被临时版占用 ⇒ IntegrityError** |

而失败链条是**静默降级成"成功被记成失败"**，不是 500 —— 这一点必须写清，因为它在日志里很难被发现：

```python
# api/app/services/report_service.py:419-420
session.add(report)
session.flush()            # ← IntegrityError 在这里抛出

# api/app/services/run_manager.py:487-501（persist 段没有 try，异常冒到 _run）
except Exception as exc:  # pragma: no cover - defensive
    logger.exception("run pipeline crashed run=%s", run_id)
    self._finalize_failure(session, run, "internal", f"{type(exc).__name__}: {exc}"[:300], None)
    #                                                                                      ↑ snapshot=None
```

```python
# api/app/services/run_manager.py:1071
if code != "cancelled" and snapshot is not None and not run.workflow_trial_id:
    #                     ↑ 传的是 None ⇒ 连临时版都不写
```

后果三连：
1. 一次**已经花掉额度、已经拿到合格文档**的生成被判成 `internal` 失败；
2. 用户既拿不到报告，也拿不到临时版可读产出（`snapshot=None` 让临时版分支整体跳过）；
3. `_record` 写下的 `run.error` 文案是 `IntegrityError: UNIQUE constraint failed: reports.instrument_id, reports.version` —— 一句纯数据库方言。

这与代码里已有的、专门为此写下的判断**直接矛盾**：

```python
# api/app/services/report_service.py:475-477
# ★v14（不变量 3 / E-128）：裁剪**绝不能**影响"保存成功"这个结论。走到这里报告已经
# commit、run 指针已写、成本已记；再让它抛异常就等于把一次成功的生成渲染成失败
# （用户会再点一次，然后撞上 `run_conflict` 或预算）。
```

即：**方案 ① 恰好制造了这段注释明令禁止的后果。** 所以「临时版不占版本号」不是改一个 SQL 谓词就能得到的，它要么改唯一键（schema 变更 + 迁移），要么改临时版的编号空间（§5 表里 D 之外的新方案），两者都远超「一处谓词」的代价。

**一句话根因**：失败路径的**产物**（临时版）被塞进了成功路径的**序列**（版本号、计数），而失败路径的**出口**（重试）只留在了临时性的浮层里。

---

## 4. 影响面

| 缺陷 | 直接受影响用户 | 受影响功能 | 不可替代性 |
|---|---|---|---|
| 1 | **100% 未登录访客**（新用户、被分享链接带来的人、搜索引擎落地） | `/billing/recharge` 整页；`/pricing` 底部条带入口失效 | 额度包是「订阅之外」的唯一购买路径（`kind='credit'` 全链路早已可用）。此处断掉 ⇒ 只想买次数、不想订阅的用户**没有入口**，只能先注册 |
| 2 | **100% 未登录访客**点导出 | 工作台右栏「导出 HTML」、报告库 `E` 键与行内导出 | 导出是「把报告带走」的唯一方式。文案错判还会二次误导：`去升级` → `/pricing` → 仍需登录，形成漏斗往返 |
| 3 | 所有**撞上失败生成**的用户（付费与免费都算） | `/reports` 列表、`全部版本` 计数、版本序列 | 一次失败的生成**已经消耗了额度**（`_finalize_failure` 照记成本）。用户拿到空报告后既不能重试也不能清理，只能自己猜要不要再花一次额度 |

穿透性说明：

- 缺陷 1、2 是**未登录态专属**，因此它们在「首次访问 → 付费决策」这段漏斗上位置最靠前，命中率高于任何登录后缺陷；
- 缺陷 3 与登录态无关，且**成本已发生**才暴露 —— 属于「付费后无恢复路径」，比纯展示缺陷更容易造成流失与投诉；
- 三者都不涉及数据正确性（HTTP 码、权限判定、落库均符合 spec），**全部是「把正确的内部事实翻译成用户能懂的产品语言」这一层缺失**。这也是为什么它们能被同一轮审计一次抓出三个。

不进本次范围但值得单独跟进的相邻事实（只记录，不展开）：

- `ApiError` 的 500 响应 `requestId` 为 `-`（历史上报过同类问题）；
- `build_provisional_doc()` 给失败说明书赋了 `rating.stance = "watch"`，会让「观察」这种投资结论出现在空报告上。

---

## 5. 候选修复（对比）

### 缺陷 1：游客应看到额度包价目

| 方案 | 做法 | 侵入性 | 风险 | 工作量 |
|---|---|---|---|---|
| **A** | `recharge/page.tsx` 去掉外层 `RequireAuth`，把「登录后才可购买」下沉到 `RechargeClient`：价目表始终渲染，游客卡片上按钮变「登录后即可购买」（直接复用已存在但零引用的 `copyBilling.recharge.loginFirst`），`handleSelect` 的 guest 分支已经就位 | **低**：删一个包装组件 + 传一个布尔 | **低**：`initialPacks` 本来就在服务端取好且对 guest 是 200；购买路径不变，`handleSelect` 已有 guest 短路 | 0.5 天 |
| B | 保留 `RequireAuth`，改用 `fallback` 参数塞一个「只读价目表」 | 中：需要把 `initialPacks` 渲染逻辑抽成可在 fallback 里复用的组件 | 中：两处渲染同一列表，容易漂移 | 1 天 |
| C | 什么都不改，只把 `/pricing` 那条带上的「额度充值 →」对游客隐藏 | 极低 | **高（产品）**：等于承认额度包不卖给新用户，与 `spec §G-1`「需求要求订阅**或者**充值」冲突 | 0.2 天 |
| D | 服务端放开 `kind=credit` 目录并要求登录才能列 | — | **不可接受**：目录当前对 guest 本就 200（`billing.read` 在 guest 里），收紧是功能回退 | — |

### 缺陷 2：游客导出应提示登录

| 方案 | 做法 | 侵入性 | 风险 | 工作量 |
|---|---|---|---|---|
| **A** | `FeatureUpsellDialog` 增加 `guest?: boolean` 分支：标题改「请先登录」、正文说明导出需要账号、脚注不显示「当前套餐」、主按钮改「登录」（`openAuth('login', …)`），次按钮保留「以后再说」。两个调用点把已有的 `isGuest(me)` 传进去 | **低**：一个可选 prop + 两个调用点各一行 | **低**：仅新增分支，非 guest 路径一字不改；`billing-features.test.tsx` 现有 4 个用例的入参都没动 | 0.5 天 |
| B | 服务端把 guest 的导出改成 **401**，前端按 401 分流 | 中：改 `require_feature` 或路由层加 guest 特判 | **高**：直接推翻 AC-351c（guest 必须 403 且 `planId=='free'`），要同步改 spec 与至少一条既有断言 | 1.5 天 |
| C | 服务端在 `detail` 里加 `guest: true` 标志 | 中：`FeatureNotInPlan` 加字段 + spec/契约同步 | 中：契约变更要后端→前端单向同步，且 `download.ts` 刻意不依赖 `billing.ts`（首屏预算），扩展 `ExportDenied` 又是一次预算博弈 | 1 天 |
| D | 游客把「导出 HTML」按钮 disabled 并加 tooltip | 低 | 中：disabled 按钮不可聚焦，读屏与键盘用户拿不到原因；且不符 `S-9`「按钮要真做事」 | 0.3 天 |

### 缺陷 3：失败报告不占版本号 + 列表给重试

| 方案 | 做法 | 侵入性 | 风险 | 工作量 |
|---|---|---|---|---|
| **A** | 两处收窄：① `_persist()` 的 `next_version` 改为 `max(version) where status != 'provisional'`（临时版不再推高序列）；② 列表行对 `provisional` 显示「重试」（`createReport(instrumentId)`）+「删除这一版」（走既有 `deleteReport`） | 中：一处 SQL 谓词 + 行内两个按钮 | **中**：① 需确认历史 v13/v14 两行是否需要一次性重整（建议**不**回填，只保证新数据不再产生空洞）；② 重试会**真实消耗额度**，必须二次确认 | 1.5 天 |
| B | 同 A 的 ①，但列表只加「重试」不加「删除」 | 中 | 低：删除入口可复用工作台的版本删除 | 1 天 |
| **C**（与 A 组合） | 收窄 `all` scope / `counts.all`：排除 `status='provisional'`，另立 `provisional` 计数 | 中：`_scope_conditions` 一处 + 前端 chip | 中：`counts` 与列表同源是硬纪律，改动必须两处同步；临时版会从 `all` 里彻底消失，用户可能找不到「那次失败」 | 1 天 |
| D | 临时版改存到独立表 / 不进 `reports` | 高：新表 + 迁移 + 详情/导出/追问全链路分支 | **高**：`provisional` 已经是 `Report.status` 的枚举成员，`latest_of()` / `_pick_successor()` / `export` / `asks` 八处都在按它分支，迁移面过大 | 4 天+ |

---

## 6. 推荐修复

### 6.1 缺陷 1 → 方案 A

**改**：`web/app/billing/recharge/page.tsx` 去掉外层 `RequireAuth`；`RechargeClient` 保持现有签名（`authenticated` 已在用），在 `BalanceCard` 位置对游客改用「登录后即可购买额度包」（`copyBilling.recharge.loginFirst`，该文案已存在且零引用）+ 登录按钮，价目表照常渲染。

**理由**：

1. **数据本来就在**：RSC 在 `RequireAuth` 之外已经取到 `initialPacks`，接口对 guest 是 200（§2.2 实测）。删掉这道门不会产生任何新的权限面。
2. **交互逻辑已经写好**：`handleSelect` 的 guest 短路（`RechargeClient.tsx:61-64`）与 `authenticated && !guest` 的余额查询（`:50`）证明这条路径**被设计过但从未被执行**。修复等于把已存在的分支接上，而不是新增逻辑。
3. 侵入性最低：不新增组件、不改服务端、不碰权限契约。
4. 与「其他内容对游客开放」的既有产品立场一致（报告全文、报告库、定价页套餐都已开放）。

**验收**：未登录打开 `/billing/recharge`，能读到 `credit-10 / credit-25 / credit-70` 三个名称与 `¥0.10 / ¥0.20 / ¥0.50`；点任一张卡弹登录框；`/billing`（订阅中心）仍保持登录门不变。

### 6.2 缺陷 2 → 方案 A

**改**：`FeatureUpsellDialog` 加可选 `guest?: boolean`；为真时标题 `请先登录`、正文说明「导出需要登录账号」，**不渲染** `当前套餐：{planId}` 脚注，主按钮 `登录`（`openAuth('login', …)`）而不是 `去升级`。`WorkspaceClient`（`:914`）与 `ReportLibraryClient`（`:370`）把已有的 `isGuest(me)` / `guest` 传进去。

**理由**：

1. **服务端是对的，别动**：guest → 403 `feature_not_in_plan` 且 `planId=='free'` 是 AC-351c 明文要求。方案 B 会推翻一条已经实测通过的验收断言，收益却只是省掉一个前端分支。
2. **错的是翻译**：`detail.planId` 是能力投影，不是身份陈述。修在「翻译」这一层，服务端契约与 `download.ts` 的零依赖设计（首屏预算 245 kB，见 `download.ts:40-42` 注释）都不用动。
3. **判据已在手边**：两个调用点都已在算 `isGuest(...)`，传入是零成本。
4. 现有测试不受影响：`web/tests/billing-features.test.tsx` 的 4 个 dialog 用例都没传 `guest`，默认 `undefined` ⇒ 走原分支。

**验收**：未登录点导出 → 弹窗标题为 `请先登录`、无 `当前套餐：free`、无 `无需重新登录`、主按钮为 `登录`；**已登录的 free 用户**点导出 → 仍出现 `当前套餐：free` 与 `去升级`（原行为不变）。

### 6.3 缺陷 3 → ~~方案 B + C~~ **（评审否决 ①，见 §7；改为 B′）**

> ⚠️ **评审注记**：本节 ①（`next_version` 排除 `status='provisional'`）**经核验会撞
> `uq_reports_instrument_id_version`**，把一次成功生成静默判成 `internal` 失败。
> 完整反例见 §3.3「反例检验（决定性）」与 §7.3。本节其余部分（②重试入口、③计数口径）
> 方向正确，但 ③ 的落地方式需按 §7.3 调整。**以 §7 的评审结论为准。**

**改**：

1. `report_service._persist()` 的 `next_version` 取 `max(version)` 时排除 `status='provisional'` —— 让临时版不再推高正式序列。历史两行（v13/v14）**不回填**（迁移成既成事实的改写风险大于收益），只保证新数据起不再产生空洞。
2. `ReportLibraryRow` 对 `report.provisional` 显示两个行内动作：`重试`（`api.createReport(instrumentId)`，二次确认，明确写「将消耗一次额度」）与 `删除这一版`（复用既有 `api.deleteReport`）。临时版**不**参与 `pinned`/`archived` 语义，这两个动作就地替换星标位。
3. `all` scope 与 `counts.all` 排除 `provisional`，另立 `counts.provisional`；chip `全部版本` 只数正式版本，临时版另给一条筛选（或至少在 chip 上标「不含 N 份失败临时版」）。

**理由**：

1. **取舍 ①** 直接消掉「版本号空洞」。它与 `dedupe` 的既有决定（临时版**不**去重，`run_manager.py:787-790`）不冲突 —— 不占版本 ≠ 去重，两次失败的临时版仍是两行两条记录，只是不带版本号语义。
2. **取舍 ②** 把 `runErrors.ts:40` 已经声明的 `action: 'retry'` 接到用户真正会回来的地方（列表），而不是只在 `GenerationOverlay` 这一闪而过的浮层里。删除入口则是「清理」那一半，两者缺一都不完整。
3. **取舍 ③** 是审计抱怨的第 1 条（「22 份里 2 份是空的」）的唯一正面回答；但必须与列表同源改（`_scope_conditions` 单点），否则会制造本项目历史上最贵的那类计数漂移。
4. **为什么不选 D**：`provisional` 已经是 `Report.status` 的枚举值，被 `latest_of()`、`_pick_successor()`、`restore()`、`export`、`asks`、`report_library` 至少八处按它分支。迁到独立表等于把这八处全部重写，而用户要的只是「别占版本号、能重试」。

**验收**：

- 制造一次失败生成 → 新行的 `version` 不再推进正式序列（与上一份成功版同号前缀或按方案实现后明确无空洞）；`counts.all` 不因它增加；`counts.provisional` +1；
- `/reports` 该行出现 `重试` 与 `删除这一版`；点重试弹二次确认并说明消耗额度；点删除后该行从 `all` 消失、进入回收站（既有 30 天语义）。

### 6.4 实施顺序与回归护栏

建议一次提交按「1 → 2 → 3」推进，因为缺陷 1、2 都只动前端且互不重叠，可以并行；缺陷 3 涉及服务端版本号语义，单独提交并单独跑全量。

必须补的护栏（CLAUDE.md 七条纪律之「修 bug 必须先写一个能稳定复现该 bug 的测试用例」）：

| 缺陷 | 测试 | 断言 |
|---|---|---|
| 1 | `web/tests/billing-recharge-guest.test.tsx` | 游客渲染出 3 个 `CreditPackCard`；点卡触发 `openAuth`；`/billing` 仍然只有登录门 |
| 2 | `web/tests/billing-features.test.tsx` 追加用例 | `guest` 为真时无「当前套餐：free」、主按钮文案为「登录」；`guest` 缺省时行为与现状逐字一致 |
| 3 | `api/tests/` 追加 + `web/tests/` 行内动作 | 失败生成后 `max(version)` 不因临时版推进；`counts.all` 不含临时版；列表行渲染出「重试」且点击走 `createReport` |

门禁：`npm run ci`（等价于 `npm run lint` + `typecheck` + api pytest + web vitest + `check-bundle.mjs`），其中 `pytest --collect-only` 数量不得低于改动前。

### 6.5 明确不做的事

- **不改** `require_feature` 的 guest 行为（AC-351c 已实测通过，改它是回退）；
- **不改** `/billing` 订阅中心的登录门（那一页全部内容都是主体私有的，包住是对的）；
- **不回填** 历史 v13 / v14 两行的版本号（既成事实的改写风险 > 收益，且用户已经看过那个序列）；
- **不给** `FeatureNotInPlan` 加 `guest` 字段（会触发前后端契约同步 + 首屏预算复核，收益不抵成本）。

---

## 评审结论

（本节即第 7 节；上文 `§7` / `§7.2` 的交叉引用均指向本节。）

本节是**最终结论**。§5 的候选表与 §6 的推荐在缺陷 1、2 上成立；**缺陷 3 的 ① 号动作经核验必须撤回**，否则会把一次成功生成静默改判为失败。三个缺陷各给**一个**推荐修复，改动可全部落在我实际核过的行上。

### 7.1 缺陷 1：确认根因，推荐方案 A（含一处原报告漏掉的必备动作）

**根因判定：成立。** 三条独立证据闭合：

1. 审计抓到的整页文本 `请先登录。` / `游客可浏览全部研报` / `登录` 与 `RequireAuth` 缺省 fallback（`RequireAuth.tsx:33-42`）**逐字对应**，且文案源已定位到 `copy.authPages.ts:321`、`copy.ts:735`；
2. `initialPacks` 在 `RequireAuth` **之外**就已取好（`recharge/page.tsx:27-34`），目录对 guest 返回 200（`contracts/permissions.json` 的 `roles.guest` 含 `billing.read`）；
3. `RechargeClient` 的游客短路早已写好（`:60-64` `handleSelect` 先判 `guest`），文案 `loginFirst` 全仓**仅 1 处定义、0 处引用**（`copy.billing.ts:214`，已用 `grep -rn loginFirst web/lib web/components web/app` 核实）。

**原报告漏掉的三件事（我已补进正文）：**

- 定价页那条带对游客**无条件渲染**（`PricingClient.tsx:107-120`，无 `authenticated` 判断）⇒ 入口无辜，死点在落地页；
- `middleware.ts` 对 `/billing*` **零命中** ⇒ 拿掉 `RequireAuth` 不会撞第二道墙；
- **余额卡会变成第二句错话**：`enabled: authenticated && !guest` ⇒ `isLoading` 恒 `false`、`data` 恒 `undefined` ⇒ `BalanceCard` 走 `empty` 分支显示「还没有充值额度」。**这一条是原报告 6.1 没写的，必须同批处理。**

**最终推荐修复（唯一）：**

> 删掉 `web/app/billing/recharge/page.tsx:72-74` 的 `<RequireAuth>` 包裹，让 `RechargeClient` 始终挂载；在 `RechargeClient` 的 `BalanceCard` 位置对 `guest` 换成分支（复用零引用的 `copyBilling.recharge.loginFirst`「登录后即可购买额度包」+ 一个 `openAuth('login')` 按钮）；`CreditPackCard` 的 `onSelect` 沿用现成的 `handleSelect` guest 短路。

**理由**：数据本来就在（RSC 已取、接口对 guest 200）；交互本来就有（`handleSelect` guest 分支 + `enabled` 判断都是"写了没跑"的路径）；不新增组件、不改服务端、不碰权限契约；与「报告全文/报告库/定价页对游客开放」的既有产品立场一致。`/billing`（订阅中心）**保持登录门不变**——那一页每一块都是主体私有数据。

**必须一起写的护栏**：`web/tests/billing-recharge-guest.test.tsx`——游客渲染出 3 张 `CreditPackCard`（沿用 `billing-features.test.tsx:148-176` 已有的 `data-testid="credit-pack-card"`）；点卡只触发 `openAuth`、**不发** `createOrder`；余额位显示 `loginFirst` 而**非** `balance.empty`。

### 7.2 缺陷 2：确认根因，推荐方案 A（原报告结论正确，补两条落地细节）

**根因判定：成立且已加强。** 原报告的核心洞见（服务端 `detail.planId` 是**能力投影**，前端当成**身份陈述**）经核验无误，且我把"403 可达"这条缺失环节补上了：`policy.py:101` 给 `GET /reports/{id}/export` 登记的是 `export.read`，而 `export.read` **在 guest 权限里** ⇒ 游客通过权限层、被 `require_feature()`（`reports.py:328`）按 `free` 拦下。所以这不是权限缺陷，是翻译缺陷。

**关键边界（原报告未证，我已证）**：`isGuest()` 显式排除 `authMode === 'open'`（`auth.ts:79-81`），`OPEN_ME` 是 `authenticated: true`（`auth.ts:40-47`）⇒ 新增 `guest` 分支在单机 open 模式与既有 4 个单测里**不会触发**，`billing-features.test.tsx` 一行都不用改。

**最终推荐修复（唯一）：**

> `FeatureUpsellDialog` 增加可选 `guest?: boolean`（缺省 `undefined` = 今天的行为，逐字不变）。为真时：标题改「请先登录」、正文改成"登录后即可使用该功能"类文案（**同时**替换 `title` 与 `description` —— 注意 `Dialog.tsx:41-42` 把 `description` 渲染成 `sr-only`，只改可见正文会让读屏器仍读到旧句子）、**不渲染**「当前套餐：{planId}」脚注、主按钮改「登录」并调 `openAuth('login', {type:'generic'})` 而不是 `router.push('/pricing')`。两个调用点各传一个已有值：`WorkspaceClient.tsx:914` 传 `isGuest(me)`（`me` 已在 `:186`），`ReportLibraryClient.tsx:401` 传 `guest`（已在 `:64`）。

**理由**：服务端行为是 AC-351c 的明文要求（`billing_entitlements.py:413-417` 的 docstring 写着「断言（AC-351c）要求它是 `403` 而不是 500……且 `detail.planId == 'free'`」），改它就是推翻一条已实测通过的验收断言；而判据两端都已在手边，改动量是「1 个可选 prop + 2 行实参」。

**必须一起写的护栏**：`billing-features.test.tsx` 追加两条——`guest` 为真时无「当前套餐」「去升级」、主按钮为「登录」；`guest` 缺省时断言输出与现状**逐字一致**（防回归）。

### 7.3 缺陷 3：根因成立，但原推荐的 ① 必须撤回

**根因判定：主体成立，一处过度设计。**

- **成立**：失败 run 确实走 `create_version()`（`run_manager.py:1096-1111`），`_persist()` 的 `next_version` 确实是 `max(version)+1` 且**未**排除临时版（`report_service.py:377-380`），`is_provisional` 只影响 `is_latest`（`:382`）与 `status`（`:394`）；`all` scope 确实不排除 provisional（`report_library.py:126-127`），而 `counts()` 与列表**共用** `_scope_conditions()`（`:243`）⇒ `all: 22` 必然含两条空报告。这三条与生产实测完全对得上。
- **过度设计**：「重试需要给 `ReportSummary` 加 `errorCode`/`runId` 读路径」**不成立**。`createReport(instrumentId)`（`api.ts:372-380`）只吃 `instrumentId`，而列表行已握有 `item.instrument.id` ⇒ 重试是**纯前端接线，零 schema 变更**。这条纠正很重要：它让修复**不必**去碰「`ReportSummary` 一列都不许改名、不加键」这条硬约束（`schemas/library.py:8-9`）。

**核心反例（决定性，已写进 §3.3）**：①「`next_version` 排除 `status='provisional'`」会撞 `uq_reports_instrument_id_version`（`models/report.py:59`、`0001_init.py:174`）。按实测数据（v13/v14 为临时版、v12 为最后正式版）推演：排除后下一次成功生成算出 `max=12 → 13`，而 **v13 已被临时版占用** ⇒ `session.flush()`（`report_service.py:420`）抛 `IntegrityError` ⇒ 冒到 `run_manager.py:499-501` 的兜底 `except`，以 `snapshot=None` 调 `_finalize_failure` ⇒ 连临时版都不写（`:1071`），一次**已花掉额度、已产出合格文档**的生成被判成 `internal` 失败。这恰好制造了 `report_service.py:475-477` 注释明令禁止的后果（「再让它抛异常就等于把一次成功的生成渲染成失败」）。

**最终推荐修复（唯一）：方案 B′——不碰版本号语义，只做「摘出来 + 给出口」。**

> 1. **列表给出口**（纯前端，零 schema）：`ReportLibraryRow` 对 `report.provisional` 用「重试」+「删除这一版」替换星标位。「重试」走 `api.createReport(item.instrument.id)` 并**二次确认**（明写"将消耗一次额度"，因为 `_finalize_failure` 照记成本）；「删除这一版」复用既有 `api.deleteReport`。受 `canManage` 约束，与现有 `onRestore` 同一口径。
> 2. **计数口径：不动。** `_scope_conditions()`、`LIBRARY_SCOPES`、`ReportSummary` 一个都不改 —— 临时版继续计入 `all`。理由见下方"实施注意"：改它的最小代价是一次契约变更，不该塞进这个 bugfix。
> 3. **版本号只改展示，不改语义**：行正文对临时版显示「生成失败」而不是 `v{version}`（`ReportLibraryRow.tsx:138` 那个 `v{report.version}`），版本切换器不列临时版。**明确记录取舍**：临时版仍占号，`max(version)` 口径不动。

**实施注意（我上一版结论里的"新增 `provisional` scope"这条已被我自己否掉）。** 新增 scope **不是免费动作**，它会硬撞两条既有断言：

```ts
// web/tests/library-link.test.ts:216
expect(LIBRARY_SCOPES.length).toBe(5);
```

```python
# api/tests/test_report_library_service.py:103
assert set(counts) == set(report_library.LIBRARY_SCOPES)
```

（后端那条是自洽的，不会红；**前端那条是硬编码 5，必红**。）而 `LIBRARY_SCOPES` 是 `report_library.py` / `web/lib/library.ts` / `web/lib/types.ts` / `web/tests/e2e/fixtures/fake-api.mjs` 四处的镜像，改它要同步四处 + 改断言 + 加 tab + 加文案 —— 这是把「一个 bugfix」升级成「一次契约变更」，与本节要论证的"最小改动"直接矛盾。

**所以计数矫正的最小正确形态是**：只在 `_scope_conditions()` 的 `all` 分支追加 `Report.status != "provisional"`，**不动 `LIBRARY_SCOPES`**。代价是临时版在库页**没有任何 scope 能列出**（`all` 排掉、`latest` 本就不含、`starred`/`archived`/`trash` 语义不符）—— 那么「列表行给重试」就失去了宿主。两者只能二选一：

| 选择 | 后果 | 建议 |
|---|---|---|
| **B′-1：只加行内动作，不动计数** | 重试/删除入口可用（审计第 3 条解决）；`all` 仍含空报告（第 1 条未解决）；版本号空洞在展示层消掉（第 2 条解决） | ✅ **推荐**：零契约变更、零断言改动 |
| B′-2：`all` 排掉临时版 + 新增 `provisional` scope | 第 1 条也解决，但要同步 4 处镜像 + 改 `library-link.test.ts:216` + 加 tab 与文案 | 需产品确认"失败记录该不该有一个自己的 tab"后再做 |

**因此最终推荐收窄为 B′-1**：本次只做「行内给重试/删除」+「临时版行不显示 `v{n}`」，计数口径与版本号语义**都不动**；B′-2 作为独立工单，并附上"必须先决定失败记录的产品可见性"这一前置条件。

**理由**：审计三条抱怨里，第 3 条（无重试入口）是**唯一直接阻断恢复路径**的——这也是三个缺陷里唯一"用户花了钱却没有任何出路"的一条；第 1、2 条是展示层的可信度问题，不阻断任何操作。用零契约风险的改动先解决阻断项，把需要动契约的部分显式排期，是这里收益/风险比最高的切法。并且真正的"不占号"必须动唯一约束（CLAUDE.md 不变量 2：改表 = 加迁移）+ 同步 `next_version_number()`（`report_service.py:976-980`，目前零调用者，留着迟早被误用）——用「一次已经付费的生成可能变失败」去换「版本号好看」，收益与风险完全倒挂。

**若后续确实要「不占号」**，唯一正确形态是：Alembic 新迁移把 `uq_reports_instrument_id_version` 换成**部分唯一索引**（`WHERE status != 'provisional'`，SQLite/PG 均支持，仓库已有 `ux_reports_latest` 先例）+ 同步 `next_version_number()` + 给临时版定一个有界的编号规则。这是独立工单，不进本次。

**必须一起写的护栏**：① `api/tests/` 断言 `counts["all"]` 不含临时版、`counts["provisional"]` 含；② 一条**直接防反例**的回归锁——同一标的连续两次失败生成后再成功一次，断言成功那次 `status == "succeeded"` 且 `report.version` 单调（这条会在有人重新尝试"排除临时版"时立刻变红）；③ `web/tests/` 断言临时版行渲染出「重试」且点击调用 `createReport`、不渲染星标。

### 7.4 三缺陷的横向判断

| 判断项 | 结论 |
|---|---|
| 根因是否都成立 | 1 成立（已加强到 6 层证据）；2 成立（已补齐"403 可达"）；3 成立（含一处过度设计需纠正） |
| 是否有被漏掉的替代解释 | 无。缺陷 1 的「游客不该看价格」、缺陷 2 的「原样没错」两条替代解释已被逐条否掉（§3.1 / §3.2 反例检验） |
| 是否有更小改动 | 1、2 已是最小（删一个包装 + 加一个可选 prop）；3 原方案**更大且更危险**，B′ 才是最小 |
| 会不会引入新回归 | 1 会（余额卡错文案）——已在 7.1 同批处理；2 不会（`guest` 缺省路径逐字不变，`OPEN_ME` 保证测试不受影响）；3 的 ① 会（`IntegrityError`）——已撤回 |
| 实施顺序 | 1、2 只动前端、互不重叠，可同批；3 单独提交并单独跑全量（`npm run ci`，`pytest --collect-only` 数量不得低于改动前） |

**一句话总评**：三个根因都找对了，缺陷 1、2 的修复方案可以直接执行（各补一处原报告漏掉的必备动作）；缺陷 3 的主推荐动作 `①` 必须撤回——它会让一次已付费的成功生成变成数据库唯一约束冲突下的假失败，改由"列表给出口 + 计数矫正 + 版本号只改展示"这套零 schema 风险的 B′ 替代。

---

## 实施过程发现的方案缺陷

本节由实施节点追加。§7 的三个推荐（缺陷 1 方案 A、缺陷 2 方案 A、缺陷 3 方案 B′-1）方向全部成立，
按原样落地即可；但**落地时暴露出两处原方案没有覆盖的细节**，两处都已在实现里按修正后的做法处理。

### I-1（缺陷 1）：只按客户端 `guest` 分流，会把「还没有充值额度」印进 SSR 首帧

§7.1 要求「在 `BalanceCard` 位置对 `guest` 换成分支」。这条本身对，但**判据的取法**决定了它是否真能消除
那句错话 —— 按字面实现（`const guest = useIsGuest()`）会留下一个首帧漏洞：

| 环节 | 游客实际取值 |
|---|---|
| SSR 期间 `MeContext` | `OPEN_ME` ⇒ `authMode: 'open'`、`authenticated: true` |
| `isGuest(OPEN_ME)` | **`false`**（`auth.ts:80` 显式排除 `authMode === 'open'`） |
| RSC 传下来的 `authenticated` prop | `false` |
| `enabled: authenticated && !guest` | **`false`** ⇒ `fetchStatus='idle'` ⇒ `isLoading` 恒 `false`、`data` 恒 `undefined` |
| `BalanceCard` 分支 | `empty = true` ⇒ 服务端直出的 HTML 里就写着「还没有充值额度」 |

也就是说：**删掉 `RequireAuth` 之后、客户端 hydration 之前的那一帧，仍然是错的**。这不是理论风险 ——
渲染出的 HTML 是搜索引擎与首次绘制看到的版本，而本次修复的全部意义就是"游客第一眼看到价目表而不是一句
错话"。

**修正做法（已实现）**：把「已登录」改为两个来源取并集，`const signedIn = authenticated || me.authenticated`，
并用 `isGuest(me)` 而不是 `useIsGuest()` 的即时值决定余额位分支。于是：

- 首帧 `guest === false`、`signedIn === true` ⇒ 查询进入 pending ⇒ 渲染 loading 骨架（**任何一帧都不说错话**）；
- `me` 落定为游客后 ⇒ `guest === true` ⇒ 换成「登录后即可购买额度包」+ 登录按钮；
- 已登录用户的行为不变（`signedIn` 恒真，照常查余额）。

这条修正也解释了为什么 §7.1 的验收标准（"余额位显示 `loginFirst` 而非 `balance.empty`"）必须用
`findBy*` 而不是 `getBy*` 断言：首帧是骨架，不是提示位。

### I-2（缺陷 3）：新增文案无处可放 —— `copy.ts` 已贴死 800 行阈值

§7.3 的 B′-1 需要在报告库加 7 条文案（两个动作名 + 版本位替词 + 两条二次确认的标题与正文 + 两条 toast）。
直接写进 `web/lib/copy.ts` 会让它从 **796 行涨到 814 行**，当场撞两条硬约束：

```text
CLAUDE.md §二：单文件不超过 800 行，超过即按职责拆分到新模块。
web/tests/trust-percent.test.ts:154（★AC-SH-9）：copy.ts 不超过 800 行。
```

**修正做法（已实现）**：按仓库既有惯例（`copy.share.ts` 的注释就写着"`copy.ts` 已 796/800 行，塞进去必然越线"）
把这 7 条拆到新模块 `web/lib/copy.libraryRecovery.ts`，`copy.ts` 保持 800 行不变。取舍上它比"删注释腾行数"
更正确：这一域文案的服务对象单一（报告库的临时版行），独立成域后"谁会读这些字"一眼可见。

**副作用（已同步）**：`web/tests/report-library.test.tsx` 里新用例的文案引用必须指向新模块 —— 否则
`copy.library.actions.retry` 解析成 `undefined`，`getByRole('button', { name: undefined })` 会命中**所有**按钮，
测试从"断言错了"退化成"报了一个看起来毫不相干的错"。这类失败很容易被误判成实现有问题，记在这里省下一次排查。

### 与 §7.3 一致的取舍（重申，防止后续被"顺手改掉"）

- **版本号语义一个字没动**：`_persist()` 的 `next_version`、`uq_reports_instrument_id_version`、
  `next_version_number()` 全部保持原样 ⇒ §7.3 的反例（`IntegrityError` 把成功生成判成 `internal` 失败）不可能发生；
- **计数口径一个字没动**：`_scope_conditions()` / `LIBRARY_SCOPES` / `ReportSummary` 均未改，临时版继续计入
  `all`（审计第 1 条"22 份里 2 份是空的"留给 B′-2 那张独立工单）；
- 本次只做「行内给出口」+「版本号只改展示」，正是 §7.3 收窄后的 B′-1。
