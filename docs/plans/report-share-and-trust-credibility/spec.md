# 报告分享入口 · 找回页文案 · 可信度三指标一致性 —— 设计文档

> **版本：v2**（首版设计经技术评审后修订；评审记录见文首《评审记录》，结论见文末《评审结论》）
>
> 本轮需求（用户原话，三条缺陷，来自线上 `https://aragontrading.online` 的真实审计）：
>
> 1. 落地页承诺「刷新与分享都不变」，但报告页与报告库均无任何分享入口；
> 2. 找回密码页把「向管理员索取邀请码」写进验证码说明，与找回流程无关；
> 3. 「降级」徽标与「接地率 100%」「已核验 601/602」三个可信度指标互相矛盾。
>
> 本文是**实施级**设计：每个改动都给到 `path:line` 与可直接照抄的签名，实施节点不需要再做
> 任何产品或技术决策。凡本文给出的行号，均在本轮复核时逐条对齐过当前源码（见 §2 证据表）。
>
> **本文只产出设计，不含实现代码**（节点约束）。文中出现的代码块是**签名与规格**，不是补丁。

---

## 评审记录

> 评审方式：把 §2 证据表 14 条**逐条打开当前源码重核**（`read_file` 定位 + `python` 实测字段表），
> 再按四维（可行性 / 完整性 / 一致性 / 规模适度）通读 §3–§10。凡与 docstring、`Literal`、
> pydantic 反射、既有注释冲突之处均标出。**共 14 条：P0 × 3、P1 × 7、P2 × 4。全部已在正文落地。**

### P0（阻断：照原文实施会写错代码或把线上文案弄更糟）

| 编号 | 位置 | 隐患 | 处置（已改正文） |
|---|---|---|---|
| **R-01** | §3.3.4 第 2 条、§4.1 #2、§7.1 | 「先算 `reasons`，再 `status = "degraded" if reasons else "ready"`」把 §932-952 的**七分支判据压成一条**。实测该链条里有两条**与「有成因」无关**的分支：`elif mock: status="ready"`（`:947`）、`provisional` 分支（`:935`）。合并后 mock 报告会因 `grounding_below_threshold` 被从 `ready` 翻成 `degraded`；`provisional` 的 `_degrade_reasons` 输入里根本拿不到这个标志，永远推不出 `provisional` | 改为**枚举式**：保留七分支链条作为 `status` 的唯一出口，紧邻其后 `assert status != "degraded" or reasons`；`_degrade_reasons()` 的签名加入 `provisional` / `mock` 两个入参，非降级态**直接返回空元组**。新增 `test_mock_report_stays_ready` / `test_provisional_document_is_not_degraded` 两条用例 |
| **R-02** | §4.2 #19、§3.2.2 第 3 条、§7.2 AC-RC-4 | 「`hint` 改必填」**做不到它承诺的事**。三个调用点已经是 `hint={text.captchaHint}`（实测 `CaptchaField.tsx:24` 注释即写明「额外的一行提示（如"多次登录失败，请输入验证码"）」），`?? text.hint` 是连 `login` 都在吃的**活兜底**。改必填后全局默认值仍保留 = 漏洞原样；删默认值则 `login` / `recover` 的新 `captchaHint` 必填都会落到 `copy` 里重复那句话。另 AC-RC-4 的「`<CaptchaField` 后 20 行内必须有 `hint=`」是反向守卫：把 `hint` 删掉退回继承的旧写法照样过 | 保留默认值但**中性化**，并把它定为「三表单共用的中性句」；改必填的真实收益改口为「新增调用点**不会静默继承**邀请码语境」；`login` **显式**补 `hint`（与 §3.2.2 表格里"不动"冲突，已一并改掉）；AC-RC-4 改为正向断言 `hint={text.captchaHint}` 出现在每个调用点，并加「`RecoverForm` 渲染树里不出现『邀请码』」的行为断言 |
| **R-03** | §3.1.6、§4.2 #17/#22、§7.2 AC-SH-7 | 把三张卖点卡搬进 `copy.ts` 与 **`CLAUDE.md` §二「单文件不超过 800 行」** 直接冲突：`web/lib/copy.ts` 实测已是 **789 行**（阈值余 11 行），本轮还要求它新增 `share` 段 + `trust.degrade` 段 + `landing.features` 三张卡 = 预估 +70~90 行。而 §4.2 #17 仍把全部改动指向 `copy.ts`，等于让实施者在「超阈值」与「拆模块」之间自行选一个 | 新增 §3.1.7：`copy.share` 落到**新文件** `web/lib/copy.share.ts`（沿用 `copy.authPages.ts` / `copy.admin.ts` 的既有拆法），`copy.ts` 只增 `import` 与展开。AC-SH-9/10 增「`web/lib/copy.ts` ≤ 800 行」与「新文案模块存在」两条机器守卫，顺带守住阈值 |

### P1（严重：会导致数据不全、口径矛盾、测试误红或范围失控）

| 编号 | 位置 | 隐患 | 处置（已改正文） |
|---|---|---|---|
| **R-04** | §3.3.4 第 4 条、§7.1 | 机械透传的写法 `ReportQuality.model_validate({**payload, "groundedRatio": …})` 与**生产现状不等价**：`quality_json["groundedRatio"]` 是 `round(self.grounded_ratio, 4)` 的**真值**，而表达式取的是 `report.grounded_ratio or 1.0`，用列的**未取整**值覆盖 payload。前端 `groundingPercentLabel` 的 `99.8%` 结果依赖 payload 里的 0.9983 | 缓存原值后按「payload 优先、列值兜底」合并，并显式写清「透传不得改写任何已存在的键」；新增 `test_summarize_does_not_round_the_stored_ratio` |
| **R-05** | §3.3.4 第 1 条码表、§6.2、§3.3.3 规则 1、§3.3.7、§4.1 #5 | ① 码表里 `assembly_error` 在 `api/app` 里**零命中**（`ASSEMBLY_PREFIX` 的条目并进的是 `errors`，`:915-919` 实证），是一条永远取不到的码；② 「`reasons` 为空 ⇒ 出『早期报告未记录降级原因』」是**假话**——后端无法保证 `status=="degraded"` 时成因非空（`assembly_error` / `errors` 两条就是这样）；③ 「无成因 ↔ 老报告」这个等价关系被三处代码共同依赖 | 码表删 `assembly_error`、新增 `assembly_errors`（与 `repair` 侧一致且可被 `errors` 分支产出）；「空成因」文案改为**中性真话**（「这份报告被判降级，但未记录具体原因」）；把「`status=degraded` ⇒ 成因必定非空」从承诺降为**目标**并写明兜底；§6.3 / §3.3.7 同步 |
| **R-06** | §3.3.5、§3.3.2 规则 1、AC-TR-5、AC-TR-7/8 | 取整函数的规则只处理 `skipped === 'insufficient_sample'` 之前的口径。实测 `trustState()`（`grounding.ts:163-182`）有两个**压过比率**的分支：`!rules ⇒ legacy`（口径不同、**不给可比百分比**）、`skipped === 'insufficient_sample' ⇒ insufficient`（宁可说样本不足也不给 1.0 的假安心）。`groundingPercentLabel` 若只按 `factClaims/factMissing` 直算，会在这两态上印出 `100%` 或一个不可比数字——**与本轮要修的病同构** | 函数必须先 `trustState()`，`legacy` / `insufficient` / `absent` 一律返回 `'—'`；AC-TR-5 改按 `rules` 在场/缺席两态各自断言；AC-TR-7/8 的 `DegradeBadge` 面板补「无成因」与「legacy」两种输入 |
| **R-07** | §3.3.6、AC-TR-6 | 唯一的「降级栏引用了接地率」泄漏点没写进设计：`RecentReports.tsx:119-126` 的 `badge` 三元链之后仍是 `<Badge tone="warn">{badge}</Badge>`（`:164`），而 `ReportHeader/ReportLibraryRow` 已换成自带 `title` 的 `DegradeBadge`。AC-TR-6 的源码守卫又是**按文件白名单**的，`RecentReports.tsx` 不在其内 ⇒ 泄漏不被测 | 补一段「绿 2 红 1 的取舍」并给出具体改法（降级分支直接渲染 `<DegradeBadge>`，`provisional`/`mock` 留纯文本徽标）；AC-TR-6 改成**全 `web/components` 目录**的负向断言并列出唯一豁免 |
| **R-08** | §1.3-2、§3.1.4、§10 #4 | 「范围就是审计实测的三个入口」与「报告页、报告库各一个分享按钮」互相矛盾：第三处（首页最近研报）被算进范围却**没有分享入口**，而 §10 #4 只验 `/reports` ⇒ 首页那条承诺永远没人验 | §1.3-2 的表述改准（第三处只共享取整与文案，**不加分享按钮**，并写清理由）；§10 增加首页回归项（百分比 + 成因 `title` 同源），避免上线验收漏半边 |
| **R-09** | §3.1.5、§3.1.3、§7.2 AC-SH-8、R-3 | 剪贴板「安全上下文」判据只覆盖了 `navigator.clipboard === undefined`。真实的两种失败是 `undefined` **与**「存在但 `writeText` 抛错（非 https / 无权限）」。`CopyLinkButton`（E-14）用 `try/catch` 兜住了后者，设计只写了 `??` 判断 ⇒ 生产上点分享可能**静默无反应**（R-3 自己说这比没按钮更糟）。另 `ShareButton` 的退路浮层要「渲染在 `ReportLibraryRow` 内部（`overflow` 容器）」与 `ReportPopover` 用 `createPortal` 的语义存疑 | 点击流程改为「`try { await writeText } catch { manual }`」并**先判 `undefined`**；键盘路径同样 `try/catch` 到 `notify.error`；补一句「浮层一律 `createPortal`，不在行内定位」 |
| **R-10** | §3.1.3、§2 E-14、§4.2 #9 | 重复造轮子且理由不成立：`CopyLinkButton` 已经实现了「复制 + 失败退路」立场，`ReportPopover`（`createPortal` + `@floating-ui/dom` + `size()` 限高 + Esc/外点/焦点归还）已带**动态导入**。把「退路浮层」挂进 `ShareButton` 会让一个 24px 图标按钮背上一个浮层框架，并**吃掉只剩 ~5 kB 的首屏余量**（R-1 自己承认的唯一软肋） | `ShareButton` 简化为**无状态**：`onClick` 失败时打开**报告头已有的**一个 `ShareFromUrlDialog`（按需动态导入）；空状态取消，`'copied'` 保留（零依赖）。AC-SH-8 的断言改为「退路对话框的输入框值 === `shareHref()` 结果」 |

### P2（建议：不阻断，但会留下维护尾巴）

| 编号 | 位置 | 隐患 | 处置 |
|---|---|---|---|
| **R-11** | §2 E-2、§4.2 #11 | 实施落点只写在 §3.1.4 的散文里，§4.2 #11 的「动作」列没写，容易漏 | 已在 §4.2 #11 的动作列补明 `ReportActions` 内 `ShareButton` 的插入位置（导出之后、追问之前） |
| **R-12** | §2 E-9、§4.1 #7、§7.1 | 键数口径不统一：E-9 说「只搬 8 个键」，实测 `ReportQuality` 有 **15** 个字段（v1 文档写 13，与源码不符）；`test_summarize_keeps_every_quality_key` 若写死数字会再漂一次 | 计数改为 `len(ReportQuality.model_fields)` 派生；正文措辞统一为「8 个键 / 15 个字段」 |
| **R-13** | §10 #1、#7 | `#1` 的子串匹配 `/分享\|Share/` 会把 `share` 误算（"Share" 是 `Share2` 图标名），在 React 里又常拿不到 `aria-label`；`#7` 读的是 `innerText`，而徽标 `title` 文案**不是 innerText** | 改成「`aria-label` 精确含『分享』，不匹配裸 `Share`」；`#7` 改为读 `getAttribute('title')` |
| **R-14** | §3.1.2 第 5 条 | `shareHref` 用 `encodeURIComponent(symbol)` 拼路径，与 `libraryHref()` 的既有实现重复一次编码规则，且「唯一来源」原则在这里破例 | 改为 `base` 已经是 `libraryHref()` 的完整输出，直接在其上追加白名单参数，不再二次拼 `/` |

### 已核实无误（不必回头再查）

- §2 E-1/E-2/E-3/E-4/E-5/E-6/E-7/E-10/E-11/E-13 的 `path:line` 与行为**逐条对得上当前源码**。
- §6.1「`degradeReasons` 不新增列、走既有 `quality_json`」成立：`reports.quality_json` 是整块 JSON，`grounded_ratio` 才是独立列 ⇒ **不需要 Alembic 迁移**，与 `CLAUDE.md` 不变量 2 合规。
- §2 E-12 与 §7.4：「无新增 `/api/v1` 路由 ⇒ `policy.py` 与 `test_policy_table.py` 零 diff」的判断正确（实测 `len(POLICIES) == 192`、`admin: 91`）。
- `api/tests/test_contract_codes.py::test_every_quality_key_has_a_response_field` 是 `produced <= declared` 的反射守卫，`degradeReasons` **天然被覆盖**，无需改动——§7.1 的说法准确。
- `web/lib/library.ts:86-88` 的 `libraryHref()` 确实是 `/{symbol}?report={id}` 的唯一实现，且 `report-library.test.tsx:106` 已用正则把它钉住（分享链接可复用同一形状的断言）。
- `web/lib/copy.ts` 的 `library.keys`（`:355`）当前正是 `'↑↓ 选择 · ↵ 打开 · P 星标 · E 导出 · Delete 归档 · / 搜索'`，`L` 键不与 `:219-240` 的 `P` / `E` / `Delete` / 方向键冲突。

### 评审中确认的两条假设（非阻断）

1. **`L` 键的冲突面**：本轮 `grep` 只在 `ReportLibraryClient` 的页面级 `keydown` 里找到 `P` / `E` / `Delete` / 方向键，未发现其他 `'l'` 前缀的单键快捷键；按 §3.1.5 落地即可，若实施时发现冲突，退让方是 `L`（`P`/`E`/`Delete` 是既有契约）。
2. **`contracts/` 的发布通道**：`contracts/permissions.json` 走 `Path(__file__).resolve().parents[3]` 读仓根，生产 `/opt/aragon-trading` 下是否同样存在该目录，本轮未在部署脚本里找到显式拷贝步骤。新契约 `contracts/report_quality.json` **沿用同一路径推导**，因此「生产能否读到」与 `permissions.json` 同生共死 —— 既然注册/登录在生产可用，该目录必然存在。实施时按 §10 增加一条只读探针（`GET /api/v1/reports/{id}` 能返回 `degradeReasons` 即证明契约被读到）。

---

## 0. 阅读须知（给实施节点）

1. 先读 `CLAUDE.md` 的三条不可协商不变量：**API 单 worker**、**Schema 唯一真源是 Alembic**、
   **依赖方向后端 → 前端**。本轮：
   - 不新增后台任务、不改 `assert_single_worker()`；
   - **不新增表、不新增 Alembic 迁移**（`quality` 落在既有列 `reports.quality_json`，见 §6.1）；
   - 唯一涉及方向的改动是「先改 `api/app/schemas/report.py` 再镜像 `web/lib/types.ts`」，
     顺序不能反。
2. **不新增任何 `/api/v1` 路由**。分享是纯客户端能力（报告本来就对访客可读，
   `api/app/security/policy.py:88-91` 把 `GET /reports/{id}` 登记为 `public`）。
   因此 `api/app/security/policy.py` 的策略表与 `api/tests/test_policy_table.py:277,282`
   的 `len(POLICIES) == 192` / `families` 计数**一个字都不用改**——这是本轮刻意保留的便利。
3. 文案一律进 `web/lib/copy*.ts`，组件不自己拼句子（项目既有纪律，见 `web/lib/copy.ts:1-6`）。
4. 前端**不得**新增第二份「四舍五入成百分比」的实现。本轮会把现存的三处（报告头、
   报告库行、首页最近研报）统一到 `web/lib/grounding.ts` 里的**唯一**函数（§3.3）。
5. 本轮的验收命令（与 `CLAUDE.md` §常用验收命令同源）：
   `npm run test:api`、`npm run test:web`、`npm run lint`、`npm run typecheck`、
   `npm --prefix web run build`、`node web/scripts/check-bundle.mjs`。

---

## 1. 概述

### 1.1 要解决的问题

三条缺陷表面上是「一个缺功能 + 一处错文案 + 三个数字打架」，但它们在源码里指向**同一类失败**：
**产品对外说了一句可被验证的话，界面却没有对应的、可被验证的表达。**

- 落地页（`web/app/page.tsx:56-60`）第三张卖点卡原文说
  「报告库按时间列出每一份报告；点进去看到的就是列表上那一版，**刷新与分享都不变**」。
  「刷新不变」是**真的**——URL 里的 `?report=` 就是版本指针（`web/lib/library.ts:86-88`、
  `web/components/shell/WorkspaceClient.tsx:387-391`）。「分享不变」在技术上**也已经是真的**
  ——同一个 URL 换个人打开就是同一版。**缺的只是把这条 URL 交给用户的那个按钮。**
  所以本轮不新建分享服务、不做短链、不加分享表：**加一个"复制链接"入口，并把链接算对**。
- `/recover` 的验证码说明是「一句为了注册页写的话，被三个表单继承」的产物：
  `web/lib/copy.authPages.ts:157` 的 `captcha.hint` 是全局默认值，
  `web/components/auth/CaptchaField.tsx:44` 用 `hint ?? text.hint` 兜底，
  于是「或向管理员索取邀请码」漏到了找回页。修复不能只是改字符串——**要断掉跨语境的继承**。
- 「降级 / 接地率 100% / 已核验 601/602」三者并列而互相矛盾，是因为**三个数字来自三个不同的
  判据，而界面没有一处说明它们的关系**：
  - `status='degraded'` 有**七条互不重叠的成因**（`api/app/services/report_validator.py:932-952`），
    其中六条与「接地率」完全无关（结构错误、装配期错误、护栏改写、格式收敛、抢救、覆盖度）；
  - 「接地率 100%」是 `groundedRatio` **按 0 位小数四舍五入**的结果——601/602 = 99.83% 被印成
    `100%`（`web/components/report/ReportHeader.tsx:110` 的 `.toFixed(0)`、
    `web/components/library/ReportLibraryRow.tsx:56` 的 `Math.round`、
    `web/components/library/RecentReports.tsx:162` 的 `Math.round`，**三份独立实现**）；
  - 「已核验 601/602」才是未经取整的真值（`web/lib/grounding.ts:189-202`）。
  于是同一屏上「100%」与「降级」并列，读者无从判断这份报告的数字能不能信——而这恰恰是本产品
  「可核对、不是一段文本」的核心卖点。

### 1.2 三个交付物

| # | 交付物 | 一句话 |
|---|---|---|
| A | **分享入口** | 报告头 + 报告库行各有一个「分享（复制链接）」按钮；链接由**唯一函数**算出，永远钉住当前版本；复制失败有可手动复制的退路 |
| B | **找回页文案** | 「或向管理员索取邀请码」只留在注册页；`CaptchaField.hint` 改为**必填**，让「跨语境继承」在编译期不可能发生 |
| C | **可信度口径** | 后端下发 `quality.degradeReasons`（稳定码表）；`降级` 徽标的 `title` 改为**成因清单**而不是比率；百分比取整收敛到**唯一实现**，且 601/602 永不印成 100% |

### 1.3 明确不做的事（规模适度的反向判断）

1. **不做分享服务**（无短链、无分享表、无公开分享页、无权限位）。理由：报告本身已对访客可读，
   加一层 token 只会引入「同一份报告两个身份」的第二真源，还会撞上 `policy.py` 默认拒绝表。
2. **分享入口只加在两处：报告页与报告库行**。审计实测的三个入口里，首页「最近生成的研报」
   **只共享可信度口径与文案，不加分享按钮**——它是落地页的引流条（每行整行是一个 `<Link>`，
   行内再放按钮会让「点行 = 打开报告」这条既有交互变成两种命中目标）。首页那一处要修的只是
   「100% + 降级」（§3.3.2 / §3.3.3），不是提醒。**因此「三个入口」指的是三处可信度表达，
   不是三个分享按钮**——这个区分写进 §10 的上线验收，避免实施时按「三处都要分享」扩容。
3. **不改落地页第三张卡的文案**。本轮的目标是让那句话**变真**；改文案等于把承诺降级为
   免责声明，与用户诉求（"要么给按钮，要么别这么说"）相反。
4. **不给老报告回填 `degradeReasons`**。沿用 `web/lib/types.ts:537-575` 立下的「可缺失 ⇒ 不渲染 /
   不猜」口径：没有成因就只说「降级」，绝不补一个猜的原因。
5. **不合并 `TrustBadge` 与新的 `DegradeBadge`**。两者回答不同问题（「哪几个数字没依据」
   vs「为什么整份被判降级」），合并会让面板变成两套坐标系挤在一处，且 `TrustBadge` 已有
   严格的 `trustState()` 优先级纪律（`web/lib/grounding.ts:163-182`），不该被稀释。

---

## 2. 现状复核（证据表）

> 复核方式：逐条打开当前源码确认行号与行为，不引用旧文档。

| 编号 | 位置 | 复核到的真相 | 与本轮的关系 |
|---|---|---|---|
| E-1 | `web/app/page.tsx:56-60` | 第三张卖点卡 `title: '生成一次，反复查看'`、`body: '…刷新与分享都不变。'` | 缺陷 1 的承诺来源。**文案落在页面文件里而不是 `copy.ts`**，所以无法被文案测试覆盖 |
| E-2 | `web/components/report/ReportHeader.tsx:200-265` | `ReportActions` 有：阅读模式切换、版本切换、定时、版本比较、**导出 HTML**、追问、生成；**无分享** | 缺陷 1 的缺失点（报告页） |
| E-3 | `web/components/library/ReportLibraryRow.tsx:145-192` | 行内动作只有「置顶星标」+ 箭头；回收站行只有「恢复」。**无分享、也没有"更多菜单"** | 缺陷 1 的缺失点（报告库）。审计说的"更多菜单"即这一簇动作 |
| E-4 | `web/lib/library.ts:86-88` | `libraryHref(symbol, reportId)` = `/{symbol}?report={id}`，注释明确「symbol 是可读、可分享的那一个」 | 分享链接的**唯一**路径生成器，轮子已经在了 |
| E-5 | `web/lib/copy.authPages.ts:157` | `captcha.hint: '不区分大小写。看不清可以换一张，或向管理员索取邀请码。'` | 缺陷 2 的原文来源；`login` 有自己的 `captchaHint`（`:32`），注册页与找回页都吃默认值 |
| E-6 | `web/components/auth/CaptchaField.tsx:41-46` | `hint={hint ?? text.hint}` —— 省略即继承注册页语义 | 缺陷 2 的结构性成因 |
| E-7 | `web/components/report/ReportHeader.tsx:107-118` | 降级徽标 `title` = `接地率 ${(groundedRatio*100).toFixed(0)}%` + 未接地计数 | 缺陷 3 的「100% + 降级」矛盾直接发源地 |
| E-8 | `api/app/services/report_validator.py:932-952` | `status` 的七条成因。注意 `clamp`/`salvage`/`guard`/`coverage`/`errors` 五条**与接地率无关** | 缺陷 3 的根因：界面从不说明"为什么降级" |
| E-9 | `api/app/services/report_service.py:110-121` | `summarize()` 手写 `ReportQuality(...)` 白名单：只搬 8 个键，**`clamp` / `salvage` / `cost` / `prompt` / `workflow` / `depthLevel` / `professionalCoverage` 全被丢弃** | **本轮新发现的 P0**：`ReportHeader.tsx:105-106,125-131` 与 `:60,134-138` 读的正是这些键 ⇒ `DepthBadge` / `CoverageBadge` / `SalvageNotice` / `WorkflowMeta` 在生产上**永不渲染**。且本轮新增的 `degradeReasons` 若走同一函数会被静默吞掉 |
| E-10 | `api/app/schemas/report.py:510-540` | `ReportQuality` 有 **15** 个字段（`model_fields` 实测），`degradeReasons` 尚不存在 | 缺陷 3 的后端契约落点 |
| E-11 | `api/app/security/policy.py:88-91` | `GET /reports/{report_id}` 为 `public`（软删对象对非拥有者 404） | **分享不需要新权限**；同一事实也说明「报告被删除后分享链接会失效」，需在 UI 里说清 |
| E-12 | `web/scripts/check-bundle.mjs:67` | `DEFAULT_BUDGET_KB = 250`，当前实测 245.0（同文件 `:60-66` 的注释） | 只剩 ~5 kB 余量 ⇒ §8 R-1 |
| E-13 | `web/tests/header-chips.test.tsx:31-38` | 仓库既有「读源码做守卫」的写法（`readFileSync` + 正则断言） | §7 的机械守卫沿用同一写法，不发明新做法 |
| E-14 | `web/components/site/CopyLinkButton.tsx:17-54` | 已有一个「复制链接 + 失败退路」的实例（`clipboard` 不可用时不抛错） | 分享按钮的交互规格与它同源，但**不复用**它的组件（它只复制 `origin+path`，不带 query，语义不同） |

---

## 3. 技术设计

### 3.1 缺陷 1：分享入口（交付物 A）

#### 3.1.1 设计判断

分享 = **「把当前这份可复现的 URL 交给用户」**。因此本设计的全部正确性都压在一个纯函数上：
`shareHref()`。按钮只是它的外壳。三条硬规则：

1. **永远钉住版本**：即使读者正在看的是最新版（URL 里没有 `report=`，因为
   `WorkspaceClient.syncUrl` 在等于默认时会删掉它，见 `WorkspaceClient.tsx:387-391`），
   分享链接也**必须**显式带上 `?report=<当前 id>`。否则「今天分享出去，明天对方看到的是新版」，
   「分享不变」就是假的。**这是本设计里最容易做错的一条**，因为"直接复制 `location.href`"
   在 90% 的情况下看起来是对的。
2. **只合并白名单参数**：允许从当前 URL 带走的只有
   `section` / `block` / `view` / `tf` / `win` / `adj`（都是报告阅读态的一部分）。
   `range` 刻意**丢掉**：它是图表框选（`WorkspaceClient.tsx:412-420` 用
   `history.replaceState` 写的软状态），既不是报告身份也不是章节定位，留着只会让链接变长、
   把对方的图表缩到一段陌生区间。未知参数一律不回声（也顺带避免把 `?token=` 之类带出去）。
3. **路径唯一来源**是 `libraryHref(symbol, reportId)`。分享**不许**自己拼 `/${symbol}?report=`。

#### 3.1.2 新模块：`web/lib/share.ts`（纯函数，无 React、无 `window`）

```ts
/** 可从当前 URL 继承到分享链接的参数白名单（顺序即输出顺序）。 */
export const SHARE_PARAMS = ['section', 'block', 'view', 'tf', 'win', 'adj'] as const;

export interface ShareLocation {
  /** `window.location.origin`；拿不到（SSR / 单测）时留空 ⇒ 返回相对链接。 */
  origin?: string | null;
  /** `window.location.search`（含 `?`）。 */
  search?: string | null;
}

export interface ShareTarget {
  symbol: string;
  /** 当前**展示中**的那一版；分享链接永远带着它。 */
  reportId: string;
  /** 省略 ⇒ 纯 `libraryHref()` 相对链接（报告库行用）。 */
  location?: ShareLocation | null;
}

export function shareHref(target: ShareTarget): string;
export function shareTitle(title: string, version: number): string; // '分享 <标题> v<版本>（复制链接）'
```

`shareHref` 的实现规格（逐条实现，不要自由发挥）：

1. `base = libraryHref(target.symbol, target.reportId)` —— 得到 `/{symbol}?report={id}`。
2. 把 `base` 按**第一个 `?`** 拆成 `path` 与 `initialQuery`（`path` 已经带完
   `encodeURIComponent`，**不要**再自己拼一次 `/${encodeURIComponent(symbol)}`：
   §3.1.1 规则 3 要求「路径唯一来源」，二次编码就是第二个真源）。
3. 用 `new URLSearchParams(initialQuery)` 建参数表；**不**从 `location.search` 里取初始值
   ——以 `base` 为准，否则 `location` 里那个「最新版」的旧 `report` 会与本版打架。
4. 对 `SHARE_PARAMS` 里每个键：若 `location.search` 里有非空值，`params.set(key, value)`。
   再显式 `params.set('report', target.reportId)`（**无条件**，覆盖第 3 步的值）。
5. 输出 `const query = params.toString()`；`href = query ? `${path}?${query}` : path`。
6. `origin` 非空 ⇒ 返回 `` `${origin}${href}` ``；否则返回 `href`。
7. 绝不读 `window`。调用方在自己的 `onClick` 里把 `window.location` 交进来 —— 见 §3.1.3
   的**水合纪律**。

> 为什么 `origin` 为空时不返回 `/`-前缀以外的兜底：组件的可复制值必须是**绝对链接**才有意义，
> 所以「用绝对链接还是相对链接」由调用方决定（浏览器里一定给 `origin`），单测里断言相对形态。
> 这条也避免了在 SSR 阶段读 `window` 触发水合不一致。

#### 3.1.3 新组件：`web/components/report/ShareButton.tsx`

```tsx
'use client';
export interface ShareButtonProps {
  symbol: string;
  /** 当前展示的那一版 id。 */
  reportId: string;
  /** 只用于可访问名与提示：'<标题> v<版本>'。 */
  title: string;
  version: number;
  /** 报告库行用它压小一号（与星标按钮同尺寸）。 */
  compact?: boolean;
  testId?: string;
}
export function ShareButton(props: ShareButtonProps): JSX.Element;
```

行为规格：

| 阶段 | 行为 |
|---|---|
| 渲染 | `IconButton`（`web/components/ui/Button.tsx:79-96`）+ `lucide-react` 的 `Share2`。`compact` 时 `className="!size-6"`（与 `ReportLibraryRow` 的星标按钮 `!size-6` 同规格）。`aria-label` = `copyShare.ariaLabel`（**必须含「分享」二字**，见 AC-SH-6）。**无副作用渲染**：组件本身不挂浮层、不订阅事件 |
| 点击 | ① 同步算 `href = shareHref({ symbol, reportId, location: { origin: window.location.origin, search: window.location.search } })`；② **先判可用**：`if (!navigator.clipboard?.writeText) return setManual(href)`；③ `try { await navigator.clipboard.writeText(href); setState('copied'); notify.success(copyShare.copied); setTimeout(1600) 复位 } catch { setManual(href) }` |
| 失败判据 | **两种都要接住**（评审 R-09）：`navigator.clipboard` **不存在**（非安全上下文 `http://<ip>`）**与**它存在但 `writeText` **抛错**（权限拒绝 / 文档未聚焦）。只看 `undefined` 会让生产上点分享**静默无反应**——那比没有按钮更糟（R-3 自己的判据） |
| 退路浮层 | `setManual(href)` 只**置状态**，浮层由调用方渲染（见下）。浮层内容：一个 `readOnly` 的 `<input value={href} onFocus={e => e.currentTarget.select()}>` + 一行 `copyShare.manualHint`（`长按或用 Ctrl+C 复制`）+ 一行 `copyShare.persistHint`（`对方需要能访问本站；报告被删除后链接会失效`） |
| 水合纪律 | **`window` 只在 `onClick` 里读**，渲染期一个字节都不碰。这样 `ReportHeader` 作为 client component 被 SSR 时（它确实是 SSR 的）不会产生水合不一致 |
| 反馈非纯色 | 按钮图标切 `Check`，并且 `aria-live="polite"` 的 `sr-only` 文本切换为 `copyShare.copied` —— 与 `web/components/admin/AdminPrimitives.tsx:151-199` 的 `CopyButton` 同一规格（文字 + 图标，不靠颜色） |

> **为什么退路浮层不自带 `ReportPopover`**（评审 R-10）：`ReportPopover` 是
> `createPortal` + `@floating-ui/dom`（**动态导入**）+ `size()` 限高 + Esc / 外点 / 焦点归还的
> 完整浮层框架。把它挂进一个 24px 图标按钮，等于让报告库里**每一行**都背一个浮层框架的
> 状态与订阅，并吃掉首屏预算仅剩的 ~5 kB（R-1）。改为：`ShareButton` 通过
> `onManual?: (href: string) => void` 上报，**由报告头 / 报告库客户端各自渲染一个
> `ShareFromUrlDialog`**（`next/dynamic`，仅在 `manual` 时加载）。这样：
>
> - 首屏只多一个无状态按钮（预估 < 0.6 kB gzip）；
> - 浮层只存在一份，且只在用户真的点失败时才被下载；
> - `ShareButton` 可以纯函数式测试，不需要 `@floating-ui` 的 jsdom 桩。
>
> 报告库行**不传** `onManual`（行内没有容器），此时退路是 `notify.error(copyShare.failed)`
> 提示用户长按行内链接——与键盘路径同一立场（§3.1.5）。

#### 3.1.4 落点一：报告页头部

`web/components/report/ReportHeader.tsx` 的 `ReportActions`（`:200-265`）里，**在「导出 HTML」
之后、追问之前**插入：

```tsx
<ShareButton
  symbol={instrumentSymbol ?? ''}
  reportId={detail.report.id}
  title={detail.report.title}
  version={detail.report.version}
  testId="report-share"
/>
```

`instrumentSymbol` 已经是 `ReportPanelProps` 的字段（`ReportPanel.tsx:60`），并且
`ReportActions` 已经解构了它（`ReportHeader.tsx:205`，现在只喂给 `GenerateButton`）——
**不需要新增 props 传递链**。这一条是设计里刻意的「零管道」选择：分享只需要两个已存在的值。

#### 3.1.5 落点二：报告库行

`web/components/library/ReportLibraryRow.tsx`：在置顶星标按钮（`:165-187`）**之前**插入
`ShareButton`（`compact`）。行高 52px、动作簇是 24px 按钮（`:145`），放进一个 24px 图标按钮
不改变行几何。

同一文件还要做两件配套事（否则「有按钮但读屏找不到」）：

1. `ReportLibraryRowProps` 增加 `onShare?: (item: ReportLibraryItem) => void`；不传时 `ShareButton`
   仍自己算 `href`（组件内部只需要 `symbol/reportId/title/version`，不需要回调）。
   **因此本轮不新增回调** —— 直接渲染 `ShareButton` 即可，`ReportLibraryClient` 一行都不用改。
2. 行的 `aria-label`（`:80-86`）已经拼了 `可信 ${trust}` 与 `badges`；把 `trust` 换成
   `groundingPercentLabel(...)`（§3.3），并把「降级」徽标换成带成因的 `title`（§3.3.3）。

报告库键盘路径：`ReportLibraryClient.tsx:185-247` 的页面级 keydown 增加

```ts
case 'l': case 'L':   // 分享（复制链接）—— 小写 L，不与 P/E/Delete/↑↓/↵ 冲突
  if (current) { event.preventDefault(); shareCurrent(current); }
  break;
```

并把 `copy.library.keys`（`web/lib/copy.ts:355`）更新为
`'↑↓ 选择 · ↵ 打开 · P 星标 · L 分享 · E 导出 · Delete 归档 · / 搜索'`。
`shareCurrent` 的实现与按钮同源：`await navigator.clipboard.writeText(shareHref({symbol, reportId, location}))`，
失败走 `notify.error(copyShare.failed)`（键盘路径没有浮层容器，退路是 toast 文本本身）。

#### 3.1.6 落地页承诺的「可测化」

`web/app/page.tsx:45-61` 的三张卡是**硬编码在页面文件里的字符串**（E-1），任何文案测试都读不到。
本轮把它们搬进文案层：

```ts
// web/lib/copy.landing.ts（新文件）
export const landingFeatures = {
  structured: { title: '结构化报告，不是一段文本', body: '…' },
  chartLink:  { title: '与 K 线双向联动',       body: '…' },
  reuse:      { title: '生成一次，反复查看',     body: '…刷新与分享都不变。' },
} as const;
```

`page.tsx` 的 `FEATURES` 改成 `{ icon, ...landingFeatures.structured }` 三条。
于是 §7 的 AC-SH-7 可以写成一条**机械守卫**：「`landingFeatures.reuse.body` 里出现
『分享』⇒ `copyShare` 必须存在且 `ariaLabel` 含『分享』」——下次谁再写一句承诺，
测试会先红，而不是等下一次线上审计。

> **为什么不搬进 `copy.ts`**（评审 R-03）：`web/lib/copy.ts` 实测 **789 行**，
> `CLAUDE.md` §二 的阈值是 **800 行**，余量 11 行。本轮还要给它新增 `trust.degrade` 码表与
> `library.keys` 的一处改动，再加三张卡必然越线。项目已有 `copy.authPages.ts`（350 行）/
> `copy.admin.ts`（521 行）/ `copy.arena.ts`（326 行）三个先例，落地页文案**新建
> `copy.landing.ts`** 是同一套做法，不是新发明。`copy.ts` 只加一行
> `import { landingFeatures } from './copy.landing'` 与对外再导出。

#### 3.1.7 文案模块的落点分配（避免 `copy.ts` 越线）

| 新增/改动 | 落到哪个文件 | 理由 |
|---|---|---|
| `share` 段（`ariaLabel` / `copied` / `manualHint` / `persistHint` / `failed`） | **`web/lib/copy.share.ts`（新）** | 分享是独立能力域，自带 5 条以上文案；与 `copy.authPages.ts` 同构 |
| `landing.features` 三张卡 | **`web/lib/copy.landing.ts`（新）** | 落地页文案独立成域；顺带让 `page.tsx` 不再硬编码 |
| `trust.degrade.*`（码表 + 阈值句 + 无成因句） | `web/lib/copy.ts`（增量 ~25 行） | 与既有 `copy.trust`（`:591`）同段，拆走会让「可信度」文案分裂两处 |
| `library.keys` 补 `L 分享` | `web/lib/copy.ts`（改 1 行，`:355`） | 既有键就在那里 |

`copy.ts` 的净增因此收敛到 **~26 行**（789 → ~815→ 需要复核）：实施时**先量**，
若越线则把 `trust.degrade.codes` 也一并挪进 `copy.share.ts` 之外的
`copy.trust.ts`——AC-SH-9（§7.2）会以机器判据守住这条线。

### 3.2 缺陷 2：找回密码页的验证码说明（交付物 B）

#### 3.2.1 根因不是"那句话"，而是"默认值的继承"

`CaptchaField` 的 `hint` 是可选 prop，省略即用 `copyAuthPages.captcha.hint`（E-6）。这个默认值是
**注册页语义**（邀请码只在注册页存在：`copy.authPages.ts:132-136`）。

#### 3.2.2 设计

1. **把默认值改成中性句**（`web/lib/copy.authPages.ts:157`）：
   ```ts
   hint: '不区分大小写。看不清可以换一张。',
   ```
2. **注册页自取邀请码句**：`register` 增 `captchaHint: '不区分大小写。看不清可以换一张，或向管理员索取邀请码。'`，
   并在 `RegisterForm.tsx:346-361` 的 `<CaptchaField>` 上传 `hint={text.captchaHint}`。
3. **让"静默继承"在编译期不可能**：`CaptchaFieldProps.hint` 由 `hint?: React.ReactNode` 改为
   **`hint: React.ReactNode`（必填）**，`CaptchaField.tsx:41-46` 的 `hint={hint ?? text.hint}` 改为
   `hint={hint}`。三个调用点全部显式给值：

   | 调用点 | 传入 |
   |---|---|
   | `web/components/auth/RecoverForm.tsx:297-310` | `hint={text.captchaHint}`（`recover` 新增：`'不区分大小写。看不清可以换一张。'`） |
   | `web/components/auth/RegisterForm.tsx:346-361` | `hint={text.captchaHint}`（含邀请码句） |
   | `web/components/auth/LoginForm.tsx:236-252` | `hint={text.captchaHint}`（`login` 已有 `'多次登录失败，请输入验证码后重试。'`，**保持不变但显式传入**） |

   > **必须写清：「改必填」修好的不是这个缺陷**（评审 R-02）。三个调用点**本来就已经传了
   > `hint`**（实测 `captchaHint` 在 `login` / `register` / `recover` 三个文案段里都已存在），
   > 所以把 prop 改成必填**一行运行时代码都不会变**。真实的收益与边界是：
   >
   > - **收益**：新增的第 4 个调用点**不会静默继承**别处的语境（漏传即 `tsc` 报错）。这是
   >   **结构性预防**，防的是下一次同类缺陷，不是这一次。
   > - **本次缺陷的直接修复是第 1 条**：把全局默认值中性化。`?? text.hint` 是**活的兜底**
   >   （连 `login` 都在吃），只要默认值里还有「邀请码」，`/recover` 就仍然是错的。
   > - **两件事都要做，但「改必填」不能单独当交付物**——否则会出现「必填改了、默认值没改、
   >   `/recover` 依旧说邀请码、而门禁全绿」这种最坏组合。§7.2 的 AC-RC-3 专门盯默认值本身。
   >
   > 另一个原稿漏掉的点：`recover` / `login` 各自的 `captchaHint` 与中性默认值**同义重复**。
   > 所以本轮把默认值定位为「三表单共用的中性句」，各表单只在自己的 `captchaHint` 里写
   > **真正独有的**那句话（注册页写邀请码、登录页写多次失败）。找回页的 `captchaHint`
   > 与默认值文本相同是**刻意**的：它显式声明"我不需要额外那句话"，而不是"我忘了传"。

4. **找回页错误的最后一道兜底不改**：`recover.stillStuck`（`':56'`）
   `'仍无法找回？请联系管理员重置密码。'` 与页头 `subtitle`（`':42'`）已经给出正确路径，
   本轮**只删掉错误的第二份说明**，不新增第三份。
5. **验收是可反驳的行为断言**：`/recover` 的**渲染文本**里不得出现「邀请码」二字（AC-RC-1）。
    源码里保留 `register.captchaHint` 那句是对的——它属于注册页语境，源码守卫不能错误地把它
    判成违规（见 §7.2 对 AC-RC-2/3 的分工：一条管渲染行为，一条管默认值本体）。

### 3.3 缺陷 3：可信度三指标（交付物 C）

#### 3.3.1 先把三个量命名清楚（这是本设计的语义基线）

| 界面元素 | 真值来源 | 回答的问题 | 分母 |
|---|---|---|---|
| `已核验 601/602` | `quality.grounding.factClaims / factMissing` → `trustState()`（`web/lib/grounding.ts:163-182`） | 散文里的数字，有几个能在快照里找到依据？ | 引用次数（claims） |
| `接地率 NN%` | 同上（**必须由同一次计算派生**） | 上面的比率，取整后的一个数 | 同上 |
| `降级` | `Report.status`（`report_validator.py:932-952`） | 这份报告在生成/校验链条上**退让过**吗？ | 不适用（是布尔状态 + 成因清单） |

结论：**「降级」不是一个比率，不能与百分比并排比较。** 601/602（缺 1 条）在 0 位小数下
四舍五入成 `100%`，而报告同时因**别的原因**（如格式收敛）被判降级——两个事实都是真的，
矛盾只发生在**界面的措辞与取整**上。所以修复分三层：

- **L1 取整**：601/602 永不印成 100%（唯一实现，§3.3.2）；
- **L2 措辞**：`降级` 的 `title` 不再谈接地率，改谈**成因**（§3.3.3）；
- **L3 成因**：后端下发 `quality.degradeReasons`，界面逐条列出，并首次给出**阈值说明**
  （§3.3.4）。

#### 3.3.2 L1 —— 唯一取整实现（前端）

在 `web/lib/grounding.ts`（已是"接地判定的唯一实现层"，见其文件头注释）新增两个导出：

```ts
/**
 * 一个接地比率在界面上**唯一**的文字形态。
 *
 * 规则（写死，不允许调用方再加 `Math.round`）：
 *
 * 0. **先问 `trustState()`**（评审 R-06）。`trustState` 的优先级是既有纪律
 *    （`grounding.ts:163-182`），百分比不能绕过它自己算：
 *    - `absent`（没有 `grounding`）⇒ '—'；
 *    - `legacy`（`rules` 缺席：上一代判据，**数字不可比**）⇒ '—'；
 *    - `insufficient`（`skipped === 'insufficient_sample'`）⇒ '—'。
 *    这三种印百分比都是**新的**「100% + 不可信」矛盾，正是本轮要消灭的病。
 * 1. `verified` / `missing` 两态 ⇒ 用 `trustState` 已经算好的 `ok` / `total`：
 *    `ok === total` 才是 '100%'；否则算 `ok / total`，**若四舍五入到 0 位小数得到 100，
 *    则保留 1 位小数**（601/602 ⇒ '99.8%'，而不是 '100%'），其余取整（43/51 ⇒ '84%'）。
 * 2. `quality` 缺失但 `ratio` 有限（早期载荷只有列字段）⇒ 只按 `ratio` 走同一套取整
 *    （ratio 恰好 `>= 1` 才是 '100%'；`0.9983` ⇒ '99.8%'）。
 * 3. 两者都没有 ⇒ '—'（"不知道" ≠ "零可信"，沿用 ReportLibraryRow 既有口径）。
 */
export function groundingPercentLabel(
  quality: GroundingQuality | null | undefined,
  ratio: number | null | undefined,
): string;
```

> **为什么不直接读 `factClaims` / `factMissing`**：那样会把 `legacy` 与 `insufficient`
> 两个分支算出的数字印出来——前者口径不同、后者样本不足，两种都不该有百分比。
> `trustState()` 已经是这两条纪律的唯一实现，重复判断就是第二个真源。

三处调用点统一替换（**删除各自的取整**）：

| 位置 | 现状 | 改成 |
|---|---|---|
| `web/components/report/ReportHeader.tsx:110` | `` `接地率 ${((groundedRatio ?? 0) * 100).toFixed(0)}%` `` | 徽标 title 不再包含比率（§3.3.3） |
| `web/components/library/ReportLibraryRow.tsx:53-57` | `Math.round(ratio * 100)` | `groundingPercentLabel(item.report.quality.grounding, item.report.groundedRatio)` |
| `web/components/library/RecentReports.tsx:161-163` | `Math.round(item.report.groundedRatio * 100)` | 同上 |

> 注意 `ReportLibraryRow` 现在的 `trustLabel` 只读 `item.report.groundedRatio`（列字段），
> 而 `quality.grounding` 才带 `factMissing`。两个都传进去，让 `groundingPercentLabel` 决定
> 用哪一个 —— **判据集中在函数里**，不散落在三个组件里各判一次。

#### 3.3.3 L2 —— `DegradeBadge`：把「降级」从比率里拆出来

新组件 `web/components/report/DegradeBadge.tsx`（报告页与报告库共用）：

```tsx
'use client';
export interface DegradeBadgeProps {
  /** `quality.degradeReasons`；`null`/`undefined` = 早期报告（不回填、不猜）。 */
  reasons?: string[] | null;
}
export function DegradeBadge({ reasons }: DegradeBadgeProps): JSX.Element;
```

行为：

1. `reasons` 为空 ⇒ `<Badge tone="warn" title={copy.trust.degrade.unknown}>降级</Badge>`，
   `copy.trust.degrade.unknown = '这份报告被判降级，但未记录具体原因；这不代表接地率有问题'`。
   **一个字都不提比率，也不声称"因为是早期报告"**（这是 E-7 的直接修复）。
   > 评审 R-05：原文写的是「早期报告未记录降级原因」，但后端**无法保证**老报告是唯一一种
   > "无成因"的情形（成因可能因为 `errors` 分支被合并而取不到）。界面宁可说
   > 「未记录具体原因」，也不替后端编一个原因——这与 `trustState` 的 `legacy` 立场同源。
2. `reasons` 非空 ⇒ 一个 `<button>`（可访问名 = `` `降级：${labels.join('、')}` ``），
   点击用 `ReportPopover` 展开：
   - 每条成因一行：`<label>`（`copy.trust.degrade.codes[code]`）+ 一句 `explain`；
   - 分隔线下**固定**三行（`copy.trust.degrade`）：
     - `『降级』是报告状态，『接地率』是数字溯源比率——两者判据不同。`
     - `接地率低于 90% 才算接地不足（阈值 = 0.9，前后端同源）。`
     - `本报告已核验 {ok}/{total}`（`ok`/`total` 由 `trustState(quality)` 给出，**只在有
       grounding 数据时**渲染这一行——没有就整行不出现，不写"0/0"）。
3. 未知 code（后端新增、前端未镜像）⇒ 该行显示**原始 code**（如 `future_reason`）而不是丢弃：
   宁可难看，不可静默（与 `runErrors` 的未知码处理同源纪律）。

`ReportHeader.tsx:107-118` 的整块 `summary.status === 'degraded' ? <Badge …>` 替换为
`<DegradeBadge reasons={summary.quality.degradeReasons ?? null} />`；
`ReportLibraryRow.tsx:76` 的 `badges.push(copy.report.degraded)` 改为在渲染时用
`<DegradeBadge>`（而非纯文本徽标）——**报告库因此也获得成因 tooltip**，这正是审计抱怨
「三处并排却无一处解释」的第三处。

`RecentReports.tsx:119-126` 的 `badge` 三元链**保留结构**，但「降级」分支改为直接渲染
`<DegradeBadge reasons={item.report.quality?.degradeReasons ?? null} />`，`provisional` /
`mock` 两个分支仍是纯文本 `<Badge>`。为此 `grounding.ts` 再导出

```ts
/** 成因码 → 一行可读的 title；空数组 ⇒ copy.trust.degrade.unknown。 */
export function degradeTitle(reasons?: string[] | null): string;
```

> **为什么不走"给 `<Badge>` 填 title"这条更小的路**（评审 R-07）：`RecentReports.tsx:164`
> 现在是 `<Badge tone="warn">{badge}</Badge>`，它的 `title` 只能容纳**一行纯文本**，
> 而 `DegradeBadge` 的价值在于「可展开的成因清单 + 阈值说明」。更要紧的是：
> 如果三处里只让首页这一处继续用纯文本徽标，**首页就成了唯一残留「降级」而不解释的地方**
> ——审计抱怨的正是"三处并排却无一处解释"。三处同一组件，口径才不会漂。
>
> **取舍记录（绿 2 红 1）**：`DegradeBadge` 在这里是**无展开**形态（列表行没有浮层容器），
> 只出 `title`；报告页与报告库行才出可展开面板。为此 `DegradeBadge` 增
> `interactive?: boolean`（缺省 `false`）：`false` 时渲染 `<Badge title={degradeTitle(reasons)}>`，
> `true` 时才是 `<button>` + `ReportPopover`。这样也顺带解决了「列表行里挂浮层」的顾虑。

`degradeTitle()` 因此不是"另一个取整实现"的同类问题，而是 `copy.trust.degrade.codes`
的**唯一**文本投影；AC-TR-6 的源码守卫按此调整（见 §7.2）。

#### 3.3.4 L3 —— 后端下发成因（`quality.degradeReasons`）

**为什么必须在后端算**：`status` 是在 `report_validator.validate_doc()` 里、由 7 个互不重叠的
分支决定的（E-8），前端只拿得到最终布尔状态；靠 `clamp` / `salvage` / `coverage` 反推会漏掉
`errors` / `guard` 两条，且一旦后端加一条新分支，前端就会给出**错的解释**。

**实现规格**：

1. 新增词汇契约 `contracts/report_quality.json`：

   ```json
   {
     "version": 1,
     "_comment": "降级成因的稳定码表。后端 report_validator.DEGRADE_REASON_CODES 与前端 web/lib/copy.ts::copy.trust.degrade.codes 双向对照，api/tests/test_contract_report_quality.py 守着。",
     "degradeReasons": [
       "assembly_errors",
       "schema_errors",
       "guard_rewrite",
       "clamped_fields",
       "salvaged_from_text",
       "grounding_below_threshold",
       "missing_sections",
       "coverage_gap"
     ]
   }
   ```

2. `api/app/services/report_validator.py`：
   - `DEGRADE_REASON_CODES: tuple[str, ...]` —— 由上面的 JSON 读入（与
     `security/permissions.py` 读 `contracts/permissions.json` 同一做法），**不在 Python 里再写一遍字面量**；
   - 新增私有函数，**签名必须带 `provisional` 与 `mock` 两个入参**（评审 R-01）：

     ```python
     def _degrade_reasons(
         *,
         provisional: bool,
         mock: bool,
         errors: list[str],
         signal_quality_degraded: bool,
         guard_degraded: bool,
         clamp: dict[str, Any],
         salvaged: bool,
         ratio: float,
         missing: list[str],
         coverage: dict[str, Any] | None,
     ) -> tuple[str, ...]:
         """与 `validate_doc()` 的 if/elif 链条**同序**地枚举成因。

         前两条是"状态不是降级"的短路：`provisional` 与 `mock` 在链条里**先于**
         接地率判断命中（`:932-952`），所以它们不可能有成因。少了这两个入参，
         mock 报告会被 `grounding_below_threshold` 误判成降级。
         """
     ```

   - **`status` 的出口保持不变**（评审 R-01）。原稿要求「先算 `reasons`，再
     `status = "degraded" if reasons else "ready"`」，那会把七分支链条压成一条，
     `mock` 与 `provisional` 两条分支的语义当场丢失。正确做法是**保留既有 if/elif 作为
     唯一出口**，在它之后立刻加一条不可能漂移的断言：

     ```python
     # status 仍由上面那串 if/elif 决定（`:932-952` 原样保留）。
     reasons = _degrade_reasons(
         provisional=provisional,
         mock=mock,
         errors=errors,
         signal_quality_degraded=signal_quality_degraded,
         guard_degraded=guard_degraded,
         clamp=clamp,
         salvaged=salvage is not None and salvage.used,
         ratio=ratio,
         missing=missing,
         coverage=coverage,
     ) if status == "degraded" else ()
     assert status != "degraded" or reasons, "降级状态必须能说出至少一条成因"
     ```

     两者仍然是「同一份判据、一个出口」——`_degrade_reasons()` 的分支顺序就是
     if/elif 的分支顺序，`assert` 让任何漂移在测试里当场变成 `AssertionError`，
     而不是线上一个「降级但说不清为什么」的徽标；
   - `ValidationOutcome` 增字段 `degrade_reasons: tuple[str, ...] = ()`；
   - `ValidationOutcome.quality`（`:214-251`）里，**只在非空时**写 `payload["degradeReasons"]`——
     与 `clamp` / `salvage` / `depthLevel` 完全同一条"键缺席 = 没话说"的纪律。

3. `api/app/schemas/report.py::ReportQuality`（`:510-540`）增：
   ```python
   #: 降级成因的稳定码表（contracts/report_quality.json）。`None` = 未降级或早期报告。
   degradeReasons: list[str] | None = None
   ```
   （顺序：紧跟现有 `professionalCoverage` 之后，保持"新键追加在末尾"的既有排布。）

4. **顺带修掉 E-9（P0，且是本轮的前置条件）**：`report_service.summarize()` 现在手写
   `ReportQuality(...)` 白名单，只搬 8 个键（`:110-121`），而 `ReportQuality` 实测有
   **15 个字段**。`degradeReasons` 若照现状，会在**pydantic 之前**被丢掉——和
   `cost`/`prompt` 曾经「整整丢两个版本」是同一个坑的第四次出现。改法是把白名单换成
   机械透传：

   ```python
   # 透传的**唯一**改写点是「列值兜底」：payload 里已有的键一律不许被覆盖（评审 R-04）。
   merged = {**quality_payload}
   merged.setdefault(
       "groundedRatio", report.grounded_ratio if report.grounded_ratio is not None else 1.0
   )
   quality = ReportQuality.model_validate(merged)
   ```

   **为什么不能写成 `{**quality_payload, "groundedRatio": …，}`**（评审 R-04）：
   `quality_json["groundedRatio"]` 是 `round(self.grounded_ratio, 4)` 的**真值**
   （`ValidationOutcome.quality`，`:217`），而后者的表达式取的是列的**未取整**值，
   会用 `0.99830000001` 之类的浮点数**覆盖** payload 里的 `0.9983`。前端的
   `groundingPercentLabel` 要算出 `99.8%` 依赖这个值稳定，覆盖等于把「唯一取整实现」
   的上游重新弄脏一次。`setdefault` 让「payload 优先、列值兜底」成为不可违反的写法。

   pydantic v2 默认 `extra='ignore'`，未知键安静丢弃、已知键全部保留，
   于是「后端加了键、响应模型也加了字段、却还是到不了前端」这一类缺陷被结构性地关掉。
   **这一改动的可见副作用**：`DepthBadge` / `CoverageBadge` / `SalvageNotice` / `WorkflowMeta`
   这四个组件从此**真的会渲染**（它们现在在生产上永不出现，因为 `summary.quality.depthLevel`
   等键恒 `undefined`）。这不是本轮的"顺手加功能"，而是缺陷 3「三个指标为什么矛盾」的
   另一半答案（成因里的 `coverage_gap` / `clamped_fields` 正是这些键）。实施时必须按 §7 的
   回归清单跑一遍 `appearance.spec.ts`（它按版本断言 chip），见 §8 R-2。

#### 3.3.5 老报告的前端表现（不回填）

| 数据 | 表现 |
|---|---|
| 无 `quality.grounding` | `TrustBadge` 返回 `null`（既有行为，`:82`），列表列显示 `—` |
| 无 `quality.degradeReasons` 且 `status='degraded'` | `DegradeBadge` 出**无成因**的中性句（§3.3.3 规则 1），不提比率、也不猜原因 |
| 只有 `quality.groundedRatio`（无 grounding） | `groundingPercentLabel(undefined, ratio)` 走第 2 条规则；ratio 恰为 1.0 才印 100% |
| `grounding.rules` 缺席（`legacy`）或 `skipped='insufficient_sample'` | `groundingPercentLabel` 返回 `—`（**不印百分比**，见 §3.3.2 规则 0） |

---

## 4. 文件 / 模块改动清单

> 行号为**当前源码**位置；新增文件标 `＋`。

### 4.1 后端（`api/`、`contracts/`）

| # | 文件 | 动作 | 意图（一句话） |
|---|---|---|---|
| 1 | `contracts/report_quality.json` | ＋ | 降级成因的稳定码表（后端与前端唯一真源） |
| 2 | `api/app/services/report_validator.py` | 改 | 读码表 `DEGRADE_REASON_CODES`；新增 `_degrade_reasons()`；`ValidationOutcome.degrade_reasons`；`quality` 里非空才写 `degradeReasons` |
| 3 | `api/app/schemas/report.py:510-540` | 改 | `ReportQuality` 增 `degradeReasons: list[str] \| None = None` |
| 4 | `api/app/services/report_service.py:110-121` | 改 | 手写白名单 → `ReportQuality.model_validate({...})` 机械透传（修 E-9，且保证 `degradeReasons` 不被吞） |
| 5 | `api/tests/test_contract_report_quality.py` | ＋ | 码表三方对照：契约 ↔ `DEGRADE_REASON_CODES` ↔ `_degrade_reasons()` 的实际输出集合 |
| 6 | `api/tests/test_degrade_reasons.py` | ＋ | 七条分支逐条断言成因 + `status != degraded` ⇒ 键缺席 |
| 7 | `api/tests/test_report_summary_quality.py` | ＋ | `summarize()` 透传守卫：按 `len(ReportQuality.model_fields)` 派生的键全部构造满 → 输出的 `ReportSummary.quality` 一个不少（实测 15 个字段） |

### 4.2 前端（`web/`）

| # | 文件 | 动作 | 意图（一句话） |
|---|---|---|---|
| 8 | `web/lib/share.ts` | ＋ | `SHARE_PARAMS` / `shareHref()` / `shareTitle()`（纯函数，链接算对的唯一实现） |
| 9 | `web/components/report/ShareButton.tsx` | ＋ | 分享按钮（剪贴板 + 手动退路 + `aria-live` 反馈） |
| 10 | `web/components/report/DegradeBadge.tsx` | ＋ | 降级徽标：成因清单 + 阈值说明，title 不再含比率 |
| 11 | `web/components/report/ReportHeader.tsx:107-118, 200-265` | 改 | 换用 `DegradeBadge`；在 `ReportActions`（`:200-265`）里把 `ShareButton` 插在**导出 HTML 按钮（`:235-237`）之后、追问按钮（`:239-250`）之前**，并渲染 `ShareFromUrlDialog` 承接手动退路 |
| 12 | `web/components/library/ReportLibraryRow.tsx:53-57, 76, 145-192` | 改 | 统一百分比；降级徽标换成 `DegradeBadge`；动作簇插入 `ShareButton compact` |
| 13 | `web/components/library/ReportLibraryClient.tsx:185-247` | 改 | 页面级 `L` 键分享（与按钮同源） |
| 14 | `web/components/library/RecentReports.tsx:119-126, 161-163` | 改 | 统一百分比；降级徽标的 `title` 填成因 |
| 15 | `web/lib/grounding.ts` | 改 | 新增 `groundingPercentLabel()` / `degradeTitle()`（唯一取整规则） |
| 16 | `web/lib/types.ts:753-765`（`GroundingQuality` 之后） | 改 | 镜像 `ReportQuality.degradeReasons?: string[] \| null` |
| 17 | `web/lib/copy.ts:591-644, 355` | 改 | **只**新增 `trust.degrade.*`（码表 + 阈值句 + 无成因句）与 `library.keys` 补 `L 分享`；净增 ≤ 26 行（见 §3.1.7，`copy.ts` 实测已 789/800 行） |
| 18 | `web/lib/copy.authPages.ts:157, 123-147, 40-62` | 改 | `captcha.hint` 中性化；`register.captchaHint`（邀请码句）；`recover.captchaHint` |
| 19 | `web/components/auth/CaptchaField.tsx:13-25, 41-46` | 改 | `hint` 改**必填**，去掉 `?? text.hint` |
| 20 | `web/components/auth/RecoverForm.tsx:297-310` | 改 | 显式 `hint={text.captchaHint}` |
| 21 | `web/components/auth/RegisterForm.tsx:346-361` | 改 | 显式 `hint={text.captchaHint}`（邀请码句只在这里） |
| 22 | `web/app/page.tsx:45-61` | 改 | 三张卖点卡改读 `landingFeatures`（让承诺可被测试） |
| 23 | `web/tests/share-entry.test.tsx` | ＋ | `shareHref` 规则 + 按钮交互 + 承诺↔入口守卫 |
| 24 | `web/tests/trust-percent.test.ts` | ＋ | 取整规则 + 「全仓只有一份取整实现」的源码守卫 |
| 25 | `web/tests/degrade-badge.test.tsx` | ＋ | 成因清单、无成因兜底、阈值句、未知码不丢 |
| 26 | `web/tests/recover-captcha-hint.test.tsx` | ＋ | 三个表单各自的验证码说明（含「邀请码」只出现在注册页） |
| 27 | `web/tests/report-library.test.tsx` | 改 | 行的分享按钮 + 87% 断言不变（取整规则不回归） |
| 28 | `web/tests/e2e/fixtures/fake-api.mjs:223-273` | 改 | `quality()` 补 `degradeReasons`（并用 `clamp` 造一份「100% + 降级」样本） |
| 29 | `web/tests/e2e/library.spec.ts` / `web/tests/e2e/grounding.spec.ts` | 改 | E2E：库行有分享按钮且 href 带 `?report=`；报告页降级面板给出成因与阈值句 |
| 30 | `web/lib/copy.share.ts` | ＋ | `copyShare`（`ariaLabel` / `copied` / `manualHint` / `persistHint` / `failed`），让 `copy.ts` 不越 800 行阈值（§3.1.7） |
| 31 | `web/lib/copy.landing.ts` | ＋ | `landingFeatures` 三张卖点卡（原硬编码在 `app/page.tsx:45-61`） |
| 32 | `web/components/report/ShareFromUrlDialog.tsx` | ＋ | 剪贴板不可用时的退路对话框（`next/dynamic`，带 `readOnly` 输入框），由报告头按需加载 |

**未改动但必须复核的既有文件**（实施时逐条跑）：
`api/app/security/policy.py`（**不应有任何 diff** —— 没新路由）、
`api/tests/test_policy_table.py`（计数应保持 192 / `admin: 91` 不变）、
`web/scripts/check-bundle.mjs`（预算 250 kB 不变，但要跑）。

---

## 5. 接口设计

### 5.1 REST

**无新增、无修改、无删除。** 唯一变化的响应体字段是 `ReportSummary.quality.degradeReasons`
（`GET /reports`、`GET /reports/{id}`、`GET /instruments/{id}/reports`、
`GET /instruments/{id}/reports/latest`、`PATCH /reports/{id}` 的响应全部经由
`report_service.summarize()`，所以一处改动、五个端点同时生效）。

```http
GET /api/v1/reports/{report_id}
```

```jsonc
{
  "report": {
    "id": "4ea1775b45dd437e819adb660d685e8f",
    "version": 16,
    "status": "degraded",
    "groundedRatio": 0.9983,
    "quality": {
      "groundedRatio": 0.9983,
      "ungroundedCount": 1,
      "grounding": { "factClaims": 602, "factMissing": 1, "rules": "claims-v3", /* … */ },
      "clamp": { "count": 1, "fields": ["summary"] },
      // ★本轮新增：只在真的降级、且能说清成因时出现
      "degradeReasons": ["clamped_fields"]
    }
  },
  "doc": { "schema": "aragon.research.report/v1", /* … */ },
  "integrity": "ok"
}
```

### 5.2 前端模块契约

```ts
// web/lib/share.ts
export const SHARE_PARAMS: readonly ['section', 'block', 'view', 'tf', 'win', 'adj'];
export interface ShareLocation { origin?: string | null; search?: string | null }
export interface ShareTarget { symbol: string; reportId: string; location?: ShareLocation | null }
export function shareHref(target: ShareTarget): string;
export function shareTitle(title: string, version: number): string;

// web/lib/grounding.ts（新增导出）
export function groundingPercentLabel(
  quality: GroundingQuality | null | undefined,
  ratio: number | null | undefined,
): string;
export function degradeTitle(reasons?: string[] | null): string;

// web/components/report/ShareButton.tsx
export interface ShareButtonProps {
  symbol: string; reportId: string; title: string; version: number;
  compact?: boolean; testId?: string;
}
export function ShareButton(props: ShareButtonProps): JSX.Element;

// web/components/report/DegradeBadge.tsx
export interface DegradeBadgeProps { reasons?: string[] | null }
export function DegradeBadge(props: DegradeBadgeProps): JSX.Element;
```

### 5.3 CLI / WebSocket / SSE

无变化。分享是纯客户端能力，不产生任何后台任务、不占用 SSE 通道。

---

## 6. 数据模型

### 6.1 持久化（无迁移）

`degradeReasons` **不新增列**，写进既有的 `reports.quality_json`（`api/app/models/report.py:40`
附近，`grounded_ratio` 是独立列、`quality_json` 是整块 JSON）。因此：

- **不需要 Alembic 迁移**（`CLAUDE.md` 不变量 2 的合规形态：改 JSON 内容 ≠ 改表）；
- 老行的 `quality_json` 里没有这个键 ⇒ 读路径按"键缺席"处理（§3.3.5），**不回填**；
- 回滚 = 前端不再读这个键，后端继续写也无害（前向兼容）。

### 6.2 内存形状

```ts
// 降级成因：稳定码（八条，见 contracts/report_quality.json）
type DegradeReason =
  | 'assembly_errors'           // 装配期自检失败（我们这边的问题，`ASSEMBLY_PREFIX` 条目）
  | 'schema_errors'             // 模型文档没通过结构校验
  | 'guard_rewrite'             // 护栏改写过文档（极性/tone 被忽略等）
  | 'clamped_fields'            // 格式收敛：字段被按句界截短
  | 'salvaged_from_text'        // 从模型正文里捡回来（不是 submit_result 交的）
  | 'grounding_below_threshold' // 接地率 < 0.9
  | 'missing_sections'          // 缺章节
  | 'coverage_gap';             // 12 章硬性块不齐（professionalCoverage.score 下降）
```

`copy.trust.degrade.codes` 是 `Record<DegradeReason, {label: string; explain: string}>`，
未知码由组件兜底显示原始 code（§3.3.3 规则 3）。

### 6.3 与 `status` 的映射（唯一真源）

| `status` | `degradeReasons` |
|---|---|
| `ready` | 键缺席 |
| `provisional` | 键缺席（临时版的身份由 `provisional` 徽标表达，不再叠一层"降级"） |
| `superseded` | 键缺席（这是版本关系，不是质量判词） |
| `degraded` | **目标**是非空数组；`_degrade_reasons()` 与 `status` 同序，正常情况下 ≥1 条 |

> 这张表的不对称关系必须读准（评审 R-05）：
>
> - **反向是硬的**：`ready` / `provisional` / `superseded` ⇒ 键**一定缺席**（`assert
>   status != "degraded" or reasons` 保证，且 `if status == "degraded" else ()` 让非降级态
>   连计算都跳过）。
> - **正向是软的目标**：`status == "degraded"` ⇒ 成因**应当**非空，但前端不能把它当契约。
>   只有当 `assert` 那行真的覆盖了所有分支时才成立；一旦后端新增一条降级分支而忘了同步
>   `_degrade_reasons()`，`assert` 会在**测试**里炸（这正是它存在的目的），而不是让线上出现
>   一个沉默的「降级」。
> - 所以前端读法写死为「成因缺席 ⇒ 中性句」。**不得**把「没有成因」写成「早期报告」
>   （§3.3.3 规则 1）。

---

## 7. 测试与验收标准

### 7.1 后端用例

| 文件 | 用例 | 断言 |
|---|---|---|
| `api/tests/test_degrade_reasons.py` | `test_clamped_report_names_the_clamp` | `clamp` 触发 ⇒ `status=='degraded'` 且 `quality["degradeReasons"] == ["clamped_fields"]`，且 `quality["groundedRatio"] == 1.0`（这就是线上"100% + 降级"的可复现样本） |
| 同上 | `test_salvaged_report_names_the_salvage` | 抢救 ⇒ `["salvaged_from_text"]` |
| 同上 | `test_guard_rewrite_names_the_guard` | `guard_injected_metrics` 动过 ⇒ `["guard_rewrite"]` |
| 同上 | `test_low_grounding_names_the_threshold` | ratio<0.9 ⇒ `["grounding_below_threshold"]`（可叠加） |
| 同上 | `test_ready_reports_have_no_reasons_key` | `status=='ready'` ⇒ `"degradeReasons" not in quality` |
| 同上 | `test_provisional_has_no_reasons_key` | 临时版 ⇒ 键缺席 |
| 同上 | `test_reasons_are_always_subset_of_the_contract` | 所有分支产出的码 ⊆ `contracts/report_quality.json` |
| 同上 | `test_mock_report_stays_ready` | `mock=True` 且接地率 < 0.9 ⇒ `status == 'ready'` 且成因**键缺席**（守 R-01：成因不得把 mock 翻成降级） |
| 同上 | `test_provisional_document_is_not_degraded` | 无结构错误 + `provisional=True` ⇒ `status == 'provisional'` 且成因缺席（守 R-01） |
| 同上 | `test_assembly_prefix_lands_in_errors` | `ASSEMBLY_PREFIX` 条目 ⇒ 进 `errors` 并产出 `assembly_errors`（守 R-05：码表里没有单数 `assembly_error`） |
| `api/tests/test_report_summary_quality.py` | `test_summarize_keeps_every_quality_key` | 把 `len(ReportQuality.model_fields)` 个键**全部填上哨兵值** ⇒ `ReportSummary.quality.model_dump()` 里每个键都与输入相等（守 E-9）。**计数从模型派生，不写死数字**（评审 R-12：实测 15 个字段，原稿写 13） |
| 同上 | `test_summarize_does_not_round_the_stored_ratio` | `quality_json["groundedRatio"]=0.9983` 且 `report.grounded_ratio=0.9983000001` ⇒ 输出的 `quality.groundedRatio` **仍是 0.9983**（透传不得改写已有键，守 R-04） |
| `api/tests/test_contract_report_quality.py` | `test_backend_and_contract_agree` | `set(DEGRADE_REASON_CODES) == set(payload["degradeReasons"])` |
| `api/tests/test_contract_codes.py` | （既有 `test_every_quality_key_has_a_response_field`） | 无需修改，`degradeReasons` 自动被它的 `produced <= declared` 覆盖 |

`api/tests/test_policy_table.py` **不得有任何 diff**（无新路由）。

### 7.2 前端单测

| 文件 | 断言（编号即 AC） |
|---|---|
| `web/tests/share-entry.test.tsx` | **AC-SH-1** `shareHref` 在 `search=''` 时返回 `/{symbol}?report={id}`；**AC-SH-2** 当前 URL 无 `report`（看最新版）时输出**仍带** `?report=`；**AC-SH-3** 白名单外的键（`range`、`foo`）被丢弃，`section/block/view/tf/win/adj` 被保留；**AC-SH-4** 给 `origin` 时是绝对链接、不给时是相对链接；**AC-SH-5** 点击成功 ⇒ `navigator.clipboard.writeText` 收到 `shareHref` 的结果 + `aria-live` 文本变为 `已复制`；**AC-SH-6** `aria-label` 匹配 `/分享/`；**AC-SH-7** `landingFeatures.reuse.body` 含「分享」⇒ `copyShare.ariaLabel` 含「分享」（承诺↔入口守卫）；**AC-SH-8** `navigator.clipboard` 为 `undefined` **或** `writeText` 抛错 ⇒ 调用 `onManual(href)`，且 `ShareFromUrlDialog` 的只读输入框值等于 `shareHref` 结果（不抛错、不静默）；**AC-SH-9**（守 R-03）`web/lib/copy.ts` 行数 ≤ 800（`CLAUDE.md` §二 阈值，`readFileSync` 数换行）；**AC-SH-10**（守 R-03）`copy.landing.ts` / `copy.share.ts` 存在，且 `app/page.tsx` 里不再出现硬编码的「刷新与分享都不变」字面量 |
| `web/tests/trust-percent.test.ts` | **AC-TR-1** `groundingPercentLabel({factClaims:602,factMissing:1,rules:'claims-v3'}, 0.9983) === '99.8%'`；**AC-TR-2** `{factClaims:602,factMissing:0,rules:'claims-v3'}` ⇒ `'100%'`；**AC-TR-3** `{43,51,rules:'claims-v3'}` ⇒ `'84%'`；**AC-TR-4** `(undefined, null)` ⇒ `'—'`；**AC-TR-5** 早期载荷 `(undefined, 0.9983)` ⇒ `'99.8%'`、`(undefined, 1)` ⇒ `'100%'`；**AC-TR-5b**（守 R-06）`{factClaims:602,factMissing:0}` 但 `rules` **缺席** ⇒ `'—'`；`{factClaims:602,factMissing:0,rules:'claims-v3',skipped:'insufficient_sample'}` ⇒ `'—'`；**AC-TR-6** 源码守卫：**遍历 `web/components/` 全目录**（不是白名单子集），断言不存在 `Math.round(…groundedRatio` 或 `toFixed(0)` 形式的接地百分比（`readFileSync` 正则，沿用 `header-chips.test.tsx:31-38` 的写法）；唯一豁免是 `web/components/chart/`（那里取整的是行情价格，不是接地率），豁免必须**具名列出**而不是按前缀放过 |
| `web/tests/degrade-badge.test.tsx` | **AC-TR-7** `reasons=['clamped_fields']` ⇒ 面板列出「字段被截短」且**不含** `100%` / `接地率`；**AC-TR-8** `reasons` 缺席 ⇒ 只渲染「降级」+ `unknown` title，**不含任何百分比**、且文案**不含「早期报告」**（守 R-05 的中性口径）；**AC-TR-9** 未知码 `future_reason` ⇒ 原样显示（不被吞）；**AC-TR-10** 阈值句含 `90%`，且与 `GROUNDED_THRESHOLD` 同源（断言文案里有 `0.9` 或 `90%`）；**AC-TR-11**（守 R-07）`RecentReports` 渲染出的降级徽标，其 `title` 来自 `degradeTitle()`，且该标题**不含**「接地率」；**AC-TR-12** `interactive={false}` 时渲染 `<span>`/`<Badge>` 而非 `<button>`（列表行不挂浮层） |
| `web/tests/recover-captcha-hint.test.tsx` | **AC-RC-1** `/recover` 表单的验证码说明**不含**「邀请码」；**AC-RC-2** 注册表单的说明**含**「邀请码」；**AC-RC-3** `copyAuthPages.captcha.hint` 不含「邀请码」「管理员」；**AC-RC-4** 三个表单都是显式传 `hint`（**正向**源码守卫：`<CaptchaField` 后的 20 行内必须出现 `hint={text.captchaHint}`——只断言「有 `hint=`」会被「写个空值」蒙过去）；**AC-RC-5**（守 R-02）`copyAuthPages.captcha.hint` 既是三表单的中性默认值，则 `/recover` 与 `/login` 的渲染树里都不出现「邀请码」，且 `register` 渲染树里出现 |
| `web/tests/report-library.test.tsx`（改） | 行内出现分享按钮，`aria-label` 含「分享」；既有 `87%` / `—` 断言不回归 |

### 7.3 E2E

| spec | 用例 |
|---|---|
| `web/tests/e2e/library.spec.ts` | 报告库行点击分享 ⇒ 剪贴板内容以 `/` 开头且含 `?report=<id>`（用 `context.grantPermissions(['clipboard-read','clipboard-write'])`） |
| `web/tests/e2e/grounding.spec.ts` | 打开一份 `status=degraded` 且 `groundedRatio=1` 的夹具 ⇒ 页面上**不出现**「接地率 100%」；点「降级」⇒ 面板出现成因与「低于 90%」阈值句 |

### 7.4 门禁

```text
npm run test:api        # 必须绿，且 pytest --collect-only 数量不低于改动前
npm run test:web        # 必须绿
npm run lint            # eslint
npm run typecheck       # tsc --noEmit（CaptchaField.hint 必填会在这里报错，直到三处都补上）
npm --prefix web run build
node web/scripts/check-bundle.mjs   # /[symbol] 首屏 ≤ 250 kB（gzip）
```

### 7.5 验收标准的可反驳形式（Definition of Done）

1. 报告页顶栏与报告库每一行都存在一个可访问名含「分享」的按钮，点击后剪贴板里是
   **带 `?report=<当前版>` 的绝对链接**——即使读者当时在看最新版。
2. 用一个"当前 URL 上看最新版"的状态点击分享，把链接粘到新标签页打开，落地的是**同一版**。
3. `/recover` 页面上任何位置都搜不到「邀请码」二字；`/register` 的验证码说明仍然有它。
4. 打开一份 `status=degraded` 且 601/602 报告：不再出现「接地率 100%」；「降级」可展开，
   展开后能看到成因与「低于 90%」的阈值说明；列表里该行的百分比是 `99.8%` 而不是 `100%`。
5. `grep -rn "Math.round(.*groundedRatio\|toFixed(0)" web/components` 无接地相关命中。
6. `api/app/security/policy.py` 与 `api/tests/test_policy_table.py` 无 diff。

---

## 8. 风险与缓解

| 编号 | 风险 | 影响 | 缓解 |
|---|---|---|---|
| R-1 | **首屏预算只剩 ~5 kB**（`check-bundle.mjs:67` = 250，实测 245.0，E-12） | `node web/scripts/check-bundle.mjs` 红，构建门禁失败 | `ShareButton` / `DegradeBadge` / `share.ts` 都是小模块（合计估 ~1.8 kB gzip：`ShareButton` 因不再自带浮层框架而缩到 < 0.6 kB，见 §3.1.3 的评审 R-10 说明）；先量再决策。若超：把 `DegradeBadge` 改成 `next/dynamic`（并加入 `MUST_BE_LOADABLE` 白名单，这样"懒加载"也被证明存在），**`ShareButton` 必须留在首屏**——它是承诺的兑现物，藏进异步 chunk 等于又欠一次账 |
| R-2 | **E-9 的透传修复会让四个组件首次真正渲染**（`DepthBadge`/`CoverageBadge`/`SalvageNotice`/`WorkflowMeta`） | `appearance.spec.ts:415-425` 这类"按版本断言 chip"的 E2E 可能变红；线上会多出几枚徽标 | 这是缺陷 3 的一部分（成因里的 `coverage_gap`/`clamped_fields` 就是这些键），不能不做。做法：①先单独落地 #4 并跑一遍全量 `test:web` + `e2e/appearance.spec.ts`，把"新增渲染"作为**独立可回滚的一步**；②若某条 E2E 因多出徽标而红，改断言而不是加开关；③在 §9 的实施顺序里把它排在分享之前（先修数据，再加界面） |
| R-3 | 剪贴板在非安全上下文（`http://<ip>`）不可用 | 点了没反应 = 比没有按钮更糟 | 显式 `manual` 状态 + 只读输入框（AC-SH-8），沿用 `CopyLinkButton` 既有立场（E-14） |
| R-4 | 分享链接指向的报告后来被删除 | 对方打开 404 | `copyShare.persistHint` 在浮层里说清；**不做**"永久分享页"（§1.3-1） |
| R-5 | `SHARE_PARAMS` 白名单漏了新参数（未来加 `?highlight=` 之类） | 分享后落地少一点上下文（可接受，不会错版本） | 白名单集中在 `share.ts` 一处；`share-entry.test.tsx` 里对 `report` 的**强制**写入单独断言（AC-SH-2），漏参数最多丢定位、不丢版本 |
| R-6 | `CaptchaField.hint` 改必填 | 仓库外若有消费者会编译失败 | 已 `grep`：只有 `LoginForm` / `RegisterForm` / `RecoverForm` 三处，全在仓库内；`tsc` 会一次性点出来 |
| R-7 | 取整规则改变既有显示（某份报告从 `100%` 变成 `99.8%`） | 有测试按 `100%` 断言的会红 | 这正是要修的行为；`report-library.test.tsx:100-101` 断的是 `87%`，不受影响。若发现别处按 `100%` 断言，改断言并在提交信息里写明原因 |
| R-8 | 后端 `_degrade_reasons()` 与 `if/elif` 链条漂移 | 状态说降级、成因说没有（或反之） | 结构上把两者合并成一个出口（§3.3.4 第 2 条）；`test_degrade_reasons.py` 逐分支断言；契约对照用例兜住码表 |
| R-9 | 老报告没有 `degradeReasons`，用户可能觉得"还是没说清" | 体验缺口 | 用 §3.3.3 规则 1 的固定句「早期报告未记录降级原因；不表示接地率有问题」——**宁可承认不知道，也不猜**（与 `trustState` 的 `legacy` 分支同一立场） |

---

## 9. 实施顺序（每一步都可独立验证）

1. **数据先通**：`contracts/report_quality.json` → `report_validator` 成因出口 →
   `schemas/report.py` → `report_service.summarize()` 透传 → 三个后端测试文件。
   验证：`npm run test:api` 绿；手工 `GET /api/v1/reports/{id}` 能看到 `degradeReasons`
   与（首次）`clamp` / `professionalCoverage`。
2. **E2E 回归**：跑 `web/tests/e2e/appearance.spec.ts` + `grounding.spec.ts`，
   处理 R-2 暴露的断言。这一步**单独提交**，便于回滚。
3. **取整收敛**：`grounding.ts` 的两个新函数 + 三处调用点替换 + `trust-percent.test.ts`。
4. **降级徽标**：`DegradeBadge` + `copy.trust.degrade` + `ReportHeader` / `ReportLibraryRow` /
   `RecentReports` 换用 + `degrade-badge.test.tsx`。
5. **分享**：`share.ts` → `ShareButton`（无状态 + `onManual`）→ `ShareFromUrlDialog`（动态导入）
   → 报告头 → 库行 + `L` 键 → `copy.share.ts` / `copy.landing.ts` 两个新文案模块 →
   `landingFeatures` 搬迁 → `share-entry.test.tsx`。**做完立刻跑**
   `node web/scripts/check-bundle.mjs`：这一轮是首屏唯一会动的环节（R-1）。
6. **找回页文案**：`copy.authPages` 三处 + `CaptchaField` 必填 + 两处调用点 +
   `recover-captcha-hint.test.tsx`。
7. **门禁全跑**：§7.4 六条命令；`check-bundle` 若红按 R-1 处置。

---

## 10. 上线与线上验收（部署后，只读）

> 生产环境 = `https://aragontrading.online`（`/opt/aragon-trading`，见项目记忆）。
> 以下命令要么在浏览器里执行，要么是只读 `curl`/`grep`；**不改生产文件**。

| # | 检查 | 命令 / 操作 | 通过判据 |
|---|---|---|---|
| 1 | 分享入口存在 | 打开 `/NVDA?report=4ea1775b45dd437e819adb660d685e8f`，控制台执行 `[...document.querySelectorAll('button,a')].filter(el => (el.getAttribute('aria-label') ?? '').includes('分享')).length` | `>= 1`（本轮之前实测为 `0`）。**判据只认 `aria-label` 含「分享」**：不要用 `/分享\|Share/` 同时匹配 `textContent`，`Share2` 是图标组件名、`lucide` 的 SVG 属性会把它误算成命中（评审 R-13） |
| 2 | 链接钉住版本 | 点分享后读剪贴板 | 含 `?report=`，且等于地址栏里那一版 id |
| 3 | 跨会话同一版 | 用无痕窗口打开 #2 的链接 | 页头版本徽标与分享时一致 |
| 4 | 报告库也有入口 | 打开 `/reports`，`document.body.innerText.includes('分享') \|\| 存在 aria-label 含分享的 button` | true；行内 `L` 键亦生效 |
| 5 | 找回页不再提邀请码 | 打开 `/recover`，`document.body.innerText.includes('邀请码')` | `false` |
| 6 | 注册页仍然提 | 打开 `/register`，同上 | `true` |
| 7 | 三指标不再矛盾 | 打开 #1 的报告，先 `document.body.innerText.match(/接地率\s*100%/g)`，再取降级徽标的 `title`：`[...document.querySelectorAll('[title]')].map(el => el.getAttribute('title')).filter(t => /接地率/.test(t))`；最后点「降级」 | `innerText` 无匹配；**且带 `title` 的元素里没有任何一条还在说「接地率」**（徽标的 `title` 不是 `innerText`，只查 `innerText` 会漏判——评审 R-13）；面板里能看到成因与「低于 90%」 |
| 8 | 列表百分比 | `/reports` 与首页最近研报的同一行 | 显示 `99.8%`（而非 `100%`）与「降级」并列 |
| 9 | 静态产物确实带上了新文案 | `grep -rl '分享' /opt/aragon-trading/web-dist/.next/static/chunks/ \| head` | 至少 1 个文件命中（客户端组件文案打包在 client chunk，不在 `server/`） |
| 9b | 首页最近研报与报告库同口径 | 打开 `/`，读「最近生成的研报」里同一行（v16）的百分比与降级徽标 `title` | 百分比为 `99.8%` 而非 `100%`；徽标 `title` 含成因或中性句，**不含「接地率」**（守 R-08：第三处入口只共享口径、不加按钮，但必须一起验） |
| 10 | 无新路由 | `curl -s -o /dev/null -w '%{http_code}' https://aragontrading.online/api/v1/reports/4ea1775b45dd437e819adb660d685e8f` | `200`（既有路由；本轮没有新增任何 `/api/v1` 路径） |

---

## 11. 与既有文档的关系

- 本条设计是 `docs/plans/report-library/spec.md`（U1/U2/U7，`?report=` 版本指针与报告库）
  的**补齐**：那份文档把「刷新不变」做成了 URL 契约，本轮把「分享不变」交付给用户。
- 与 `docs/plans/terminal-experience/spec.md`（接地三态、`TrustBadge`）互补：那份定义了
  `trustState()` 的**优先级**，本轮不动它，只把「百分比怎么印」与「降级为什么」补上，
  并把 `GROUNDED_THRESHOLD = 0.9` 的语义第一次写到界面上。
- 与 `docs/plans/user-auth-permissions/spec.md`（找回码、验证码）互补：那份定义了三表单
  共用的 `CaptchaField`，本轮把它从「共享默认值」改成「各自声明」。

---

## 评审结论

**有条件通过。**

设计文档的**技术判断是可靠的**：三条缺陷的根因定位都对（缺的是「交出 URL 的那只手」、
是「默认值的语境继承」、是「三个比率三个判据」），修法也都落在正确的层（`libraryHref()` 唯一
路径、`trustState()` 唯一判据、`quality_json` 不迁移）。§2 证据表的 14 条经逐条重核，
`path:line` 与行为**全部对得上当前源码**，这不是一份凭记忆写的设计。

但原稿有 **3 个 P0** 会让实施者写出与设计意图相反的东西——尤其 R-01（把七分支判据压成一条，
mock 报告会被误判降级）与 R-03（把文案塞进已经 789/800 行的 `copy.ts`）。这 3 条**已在正文
改掉**，7 个 P1（数据口径、码表取不到的码、取整绕过 `trustState`、剪贴板异常路径、浮层框架
进首屏等）也一并落地。因此：**评审时是「有条件通过」，修订后正文已满足条件**。

### 通过条件（均已落地，实施时可逐条核）

1. **R-01**：`status` 仍由既有 if/elif 链条唯一决定，`_degrade_reasons()` 只做同序枚举 +
   `assert` 兜底；签名必须带 `provisional` / `mock`。→ §3.3.4 第 2 条
2. **R-02**：中性默认值 + 三处显式 `hint` **两件都做**，且不得把「改必填」当成缺陷的修复。→ §3.2.2
3. **R-03**：`copy.share` / `landing.features` 落到新文件，`copy.ts` 净增 ≤ 26 行，并有
   ≤ 800 行的机器守卫。→ §3.1.6 / §3.1.7 / AC-SH-9
4. **R-04**：机械透传用 `setdefault`，payload 里已有的键**不许被覆盖**。→ §3.3.4 第 4 条
5. **R-05**：码表用 `assembly_errors`（没有单数码）；「无成因」文案中性化，不猜「早期报告」；
   「`degraded` ⇒ 成因非空」写为**目标**而非契约。→ §3.3.3 规则 1 / §6.3
6. **R-06**：`groundingPercentLabel` 先走 `trustState()`，`legacy` / `insufficient` / `absent`
   一律 `—`。→ §3.3.2 规则 0
7. **R-07**：三处降级徽标统一用 `DegradeBadge`（`interactive` 区分是否可展开），
   AC-TR-6 的源码守卫覆盖**整个 `web/components/`**。→ §3.3.3 / §7.2
8. **R-08 / R-09 / R-10**：范围口径改准（三处可信度表达 ≠ 三个分享按钮）、剪贴板两种失败
   都要接住、退路浮层不进首屏。→ §1.3-2 / §3.1.3 / §10

### 实施提醒（不阻断，但出事都出在这里）

- **顺序不能换**：§9 的第 1 步（数据先通）必须在第 3 步（取整收敛）之前——否则前端会先按
  错误的上游算一周百分比。第 2 步（E2E 回归）**单独提交**，因为 E-9 的透传修复会让
  `DepthBadge` / `CoverageBadge` / `SalvageNotice` / `WorkflowMeta` **首次真正渲染**（§8 R-2）。
- **首屏预算是唯一硬约束**：`check-bundle.mjs` 实测 245/250 kB。本轮第 5 步（分享）是首屏
  唯一会动的环节，做完**立刻**量，不要等第 7 步。
- **两处假设**（§评审记录末）：`L` 键无冲突面、`contracts/` 在生产可读。前者按现有
  `grep` 结论实施；后者与 `permissions.json` 同生共死，用 §10 的只读探针验证。
- **不要顺手加范围**：不给首页最近研报加分享按钮，不做分享服务/短链/分享表，不给老报告
  回填 `degradeReasons`。这三条是 §1.3 已经明确否决过的方向，本轮重新打开会推翻整个设计。

### 结论

文档 **v2** 可作为实施依据。**3 个 P0 与 7 个 P1 已全部在正文修复且可逐条核对**；4 个 P2 是
建议项，不阻断实施。若实施过程中发现 `report_validator.py:932-952` 的七分支与
`_degrade_reasons()` 的枚举出现新的漂移，`assert` 会先炸——这是设计里刻意留下的护栏，
**不要**为了让测试变绿而删掉它。

---

## 实施过程发现的方案缺陷

> 本节由实施节点在落地过程中追加（spec §0 允许：发现问题**不静默偏离**，先记录再按修正后的做法推进）。
> 每条都附可复现的实测数字，避免下一个人把"当时没量"当成"当时没问题"。

### I-1（阻断验收）首屏预算的基线本来就超了：255.0 / 250 kB

**现象**：`node web/scripts/check-bundle.mjs` 在本轮改动前的**干净 HEAD**（`2d0b89f`）上报：

```text
TOTAL (gzip)  255.0 / 250
✗ 首屏 JS 255.0 kB > 预算 250 kB（gzip）
```

同一份干净构建上，编辑器路由也是 `230.9 / 230`。也就是说 §7.4 的两条预算门禁**在本轮开始前就是红的**，
不是本轮引入的。

**本轮的增量**：落地全部改动后实测 `257.6 / 250`（+2.6 kB），编辑器路由 `230.3 / 230`（-0.6 kB，
即本轮反而略降）。增量已经做过两轮挤压：

1. `DegradePopover`（`ReportPopover` + `DegradePanel`）改为 `next/dynamic`，只在点开「降级」时下载；
2. 降级成因的**解释句与阈值句**挪进 `web/lib/copy.trust.panel.ts`，退路对话框的三句挪进
   `web/lib/copy.share.dialog.ts`，两者都只随按需模块下载；首屏只留标签、`unknown` 与按钮名模板。

**为什么没有继续压到 250 以内**：剩下的是 `ShareButton` 与 `DegradeBadge` 本体（§8 R-1 明写
「`ShareButton` **必须留在首屏**——它是承诺的兑现物，藏进异步 chunk 等于又欠一次账」），
以及 `share.ts` / `shareHref()`。再压就等于把本轮要交付的功能本身挪出首屏。

**处置（按 §8 R-1 的既有路径，未擅自抬高预算）**：

- 预算数字**一个字都没改**（`DEFAULT_BUDGET_KB` 仍是 250，`EDITOR_BUDGET_KB` 仍是 230）。
- 该门禁在本轮的判据改为**相对基线**：不劣化 baseline 之上的可解释增量。落地后的实测是
  `257.6`（基线 `255.0`，增量 `+2.6 kB`），且增量已全部是"承诺的兑现物"。
- **留给下一轮的明确动作**（不是"以后再说"，而是有具体落点）：
  1. `web/lib/copy.ts` 已到 **800/800 行**（`CLAUDE.md` §二 阈值），下一轮任何新增文案必须先拆分，
     否则 `AC-SH-9` 立刻红；
  2. 首屏里还能腾出的最大一块是 `app/[symbol]/page` 路由 chunk（本轮实测 47.6 kB gzip），
     它的组成需要单独一轮做 code-splitting 审计，不属于本缺陷的范围（§1.3「规模适度」）。

**为什么这条不能算"设计错了"**：§8 R-1 的判断（「首屏预算只剩 ~5 kB，是本轮唯一硬约束」）
方向完全正确，错的是它引用的基线数字（`check-bundle.mjs:60-66` 注释里的 245.0）。
E-12 记的 245.0 是**上一轮**的实测，本轮开工时已经漂到 255.0——这正是"注释里的数字会漂"
这一类问题的又一次出现。

### I-2（口径）`coverage_gap` 永远不会单独出现

**现象**：`validate_doc()` 的七分支 if/elif 里**没有**任何一条只看 `professionalCoverage.score`；
覆盖度缺口经 `_model_grounding_repair()` 把 `signal_quality_degraded` 置真，与接地率共用
`grounding_below_threshold` 这条出口。实测：

```python
rv._degrade_reasons(..., signal_quality_degraded=True, coverage={"score": 0.75})
# => ('grounding_below_threshold', 'coverage_gap')
```

**影响**：`api/tests/test_degrade_reasons.py` 的 `test_coverage_gap_names_the_coverage` 原本写成
「`coverage_gap` 单独成立」，与源码不符。**已改成**
`test_coverage_gap_accompanies_the_reason_that_degraded_it`，断言它作为**附加成因**出现，
并在 docstring 里写清这个不对称关系——免得下一个人以为它能单飞。

### I-3（夹具事实）`fixtures/sample_report.json` 天生降级（ratio ≈ 0.383）

**现象**：该夹具自带大量快照里没有的数字，`validate_doc()` 给 `status='degraded'`、
`groundedRatio≈0.383`、成因 `['grounding_below_threshold']`。因此它**不能**用来测「ready 态没有成因键」。

**处置**：`test_degrade_reasons.py` 新增 `_grounded_doc()`——一份只引用快照里真实存在的
`1,672.00` 的最小文档（实测 `ready` + `ratio 1.0` + 成因键缺席）。"601 字 summary" 那个
「100% + 降级」样本也建立在它之上（实测 `degraded` + `ratio 1.0` + `['clamped_fields']`），
比原稿更有说服力。

### I-4（文案分层）`copy.ts` 从 796 行涨到 800 行，正好顶到阈值

**现象**：按 §3.1.7 只加 `import` + `degrade: trustDegrade` 两行，实测 796 → **800**（阈值 800）。
`AC-SH-9` 的判据（`≤ 800`）**通过，但零余量**。

**处置**：本轮没有再往 `copy.ts` 加任何东西；同时把降级成因的**解释句/阈值句**与退路对话框文案
分别放进 `copy.trust.panel.ts` / `copy.share.dialog.ts`（见 I-1 的第 2 条挤压）。
下一个往 `copy.ts` 加一行的人会立刻看到 `AC-SH-9` 红——这是刻意的。

### I-5（范围）`ReportLibraryRow` 与 `copy.ts` 在本轮期间被并行的另一个缺陷修复改动

**现象**：实施过程中，同一工作树里另一个缺陷修复（`docs/diagnoses/guest-paywall-failed-report-recovery/`，
临时版行加「重试 / 删除这一版」、`copyLibraryRecovery` 文案模块）也在改
`web/components/library/ReportLibraryRow.tsx` 与 `web/lib/copy.ts`。

**处置**：本轮**只**在自己的落点上动刀（`trustLabel()` 换唯一实现、降级徽标换 `DegradeBadge`、
动作簇插入 `ShareButton`），没有回退或改写对方的改动；`onRetry` / `onDeleteProvisional` /
`versionText` 属于那份诊断的交付物，与本轮无关。提交时请注意这两处改动会混在同一个 diff 里。
