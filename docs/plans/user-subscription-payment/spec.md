# 28. Iteration 13 设计：用户订阅与支付（Q1–Q9）——套餐 / 订单 / Zpay 适配 / 模拟支付 / 订阅中心 / 后台计费

> **本文档在全项目 spec 中的位置**：`docs/plans/investment-research-report/spec.md`（主 spec，§1–§22）、
> `docs/plans/report-library/spec.md`（§23）、`docs/plans/user-auth-permissions/spec.md`（§24–§25）、
> `docs/plans/data-source-integrity/spec.md`（§26）、`docs/plans/wechat-access-guard/spec.md`（§27）
> 是既有真源。**本文档是 §28 增量：只追加，不改它们一行。**
> §24 的"本轮明确不做"里写过一句 **"计费/支付"**——本轮正是把那一句翻过来。
> 因此凡是 §24/§25 里隐含"额度只有管理员能改"的地方（`quota_service.effective_limit` 的优先级链、
> `settings_service` 的字段白名单、`contracts/permissions.json` 的四主体矩阵、`audit_service.ACTIONS`
> 的封闭词表、`security/policy.py` 的默认拒绝表），本文档都逐条给出**新语义与落点**，见 §28.2.2、
> §28.4.3、附录 A、附录 B。
>
> 下游节点请把本文档当**施工图**（每一步都能照着写代码），把主 spec 当**字典**（既有错误码、既有 AC、
> 既有契约在那边）。本文档所有引用到的代码事实都已按**当前工作树**逐条取证，取证位置标在句末。

| 项 | 值 |
| --- | --- |
| 需求原文 | 给项目增加**用户订阅与支付**：支持用户订阅；**免费版 / 基础版 / 高级版 / 企业版**四档，价格 **0.1 / 0.2 / 0.5 元**；支付走 **Zpay**（按 ZPAY SKILL 完成调用适配）；**先不真接**，留给**根管理员在设置页面配置**；**默认模拟支付**——走完流程即订阅/充值成功，无需真扣款（根管理员可切真/假）；需要**订阅凭证**与**查看、修改订阅**的交互界面；**管理员可增删改查用户订阅**；**订阅与用户 API 调用要绑定融合**；其余未想到的由设计者完善 |
| 已有能力（不可回退） | 三栏工作台；`aragon.research.report/v1` 结构化报告；报告库；追问 cite/deep；全文检索；定时刷新；成本面板；SSE 进度流；RBAC 四主体（guest/user/admin/root）+ `service` 降权主体；额度账本引擎（预留 / 退还 / 赠送 / 申请）；管理后台七个页签；审计只追加；运行时设置 KV；微信拦截；竞技台（§12）。**门禁判据是「`pytest --collect-only` 实测数量不得低于改动前」**（CLAUDE.md），不是某个固定数字 |
| 本轮要做 | Q1 套餐目录（DB 化，管理员可增删改查）　Q2 订单与支付事件（幂等账本）　Q3 Zpay 适配层（签名 / 下单 / 异步通知 / 同步回跳 / 主动查单）　Q4 **模拟支付**通道（默认）　Q5 权益解析与额度引擎融合（`effective_limit` 单一真源）　Q6 用户侧界面：`/pricing` 定价页、`/billing` 订阅中心、`/billing/checkout/[outTradeNo]` 收银台、`/billing/result` 结果页、订阅凭证卡片　Q7 管理后台 `/admin/billing`：概览 / 套餐 / 订阅 / 订单 / **网关设置（root 专属）**　Q8 权限、限速、审计、脱敏、错误码的完整接线　Q9 清扫与对账（过期订单、到期订阅、漏单补偿） |
| 本轮**明确不做** | 真实退款打款（只做"标记已退款 + 撤销权益"，钱由运维在 Zpay 商户后台手工退，§28.9）；按套餐**封锁功能**（v1 只做额度与展示，§28.9-②）；自动续费扣款（无代扣授权通道）；发票 / 税务；多币种；优惠券 / 促销码；试用期（`trial` 状态位预留不启用）；组织 / 团队席位 |
| 交付物 | v2：`api/` + `web/` 代码；迁移 **`0013_billing`**；`contracts/permissions.json` 增量；`AC-298`~`AC-333`；`M97`~`M105`。**v3 增量（§28.10）**：迁移 **`0014_plan_kind`**；`policy.py` +2 行（v4 修正）；`AC-334`~`AC-362b`（v4 新增 9 条）；`M106`~`M112`；前端 6 新 / 9 改。**v4 评审增量**：`cap:` 命名空间 + `KNOWN_FEATURES`、`GET /billing/balance`、`RATE_LIMITS` 7 项、`billing_errors.py` 落地、M106/M107 边界 |
| 文档版本 | **v4**（v1 设计 → v2 评审：**P0×1 / P1×14** 就地改入正文、P2×12 记待办；→ v3 **迭代 2 增量**：§28.10 收口 v2 的六件事，含 P0×2（G-1 充值零入口、G-1b kind 不校验的资损口）；→ **v4 评审（迭代 2 评审节点）：P0×2 / P1×11 / P2×6** 已就地改入正文，含**导出闸门的死锁**（无任何套餐种子含 `export` 机器记号 ⇒ AC-352 与本体设计自相矛盾）与 **`FeatureNotInPlan` 落错模块**。见文首 `## 评审记录（Iteration 2 / v4）` 与文末 `## 评审结论（Iteration 2 / v4）`） |

---

## 评审记录（Iteration 2 / v4）

> 评审节点（迭代 2/2）对 **§28.10（v3）** 逐节核对。方法与上一轮一致：**不以文档自述为准**，
> 凡文档声称"代码里有/没有"的地方一律在当前工作树实测；凡 AC 声称"能跑出红绿"的地方，
> 一律先问"这条断言在既有代码的控制流下真的会执行到吗"。
>
> 共记 **P0×2 / P1×11 / P2×6**。P0 与 P1 **已就地改入正文**（改后本文档即 v4），P2 保留为待办。
> 维度按任务要求分**可行性 / 完整性 / 一致性 / 规模适当性**四组。
>
> **本轮的核心结论**：§28.10 的方向是对的（把"买了"变成"能用"），但它要落地的那个闸门
> ——`require_feature`——**在当前种子数据上必然把所有人挡在门外**。设计者写下了
> "`basic` 起放行"，却没有检查种子里的 `features_json` 是**中文散文**，
> 里面根本不存在 `export` 这个机器记号。这不是措辞问题，是"照文档实施即全站不可导出"。
> 见 P0-1。第二个 P0 是部署顺序：M106 的代码一旦先于迁移上线，`plans.kind` 列不存在，
> **整个计费域 500**。见 P0-2。

### 本轮取证基准（实测，非自述）

| # | 实测结论 | 取证位置 |
| --- | --- | --- |
| E-R19 | `plans` 的四个种子 `features_json` **全部是中文散文**：`free`=`["每日 3 次研究报告",…]`、`basic`=`[…,"导出 HTML / Markdown"]`、`pro`=`[…,"优先队列"]`、`enterprise`=`["研究报告不限量",…,"独占支持通道"]`。**没有任何一行含 `export` 或 `concurrency` 这类机器记号** | `api/app/db/migrations/versions/0013_billing.py:52-88` |
| E-R20 | 「优先队列」**只出现在 `pro` 一行**（`:77`）；`enterprise` 的 features 里从来没有它 | 同上 `:79-88` |
| E-R21 | 计费域的错误类全在 **`api/app/services/billing_errors.py`**：`PlanNotPurchasable`(422,`:42-48`)、`OrderNotPayable`(422,`:84`)、`SubscriptionConflict`(409,`:163`)、`PlanInUse`、`OrderExpired`… 共 19 个类。`api/app/errors.py` 里**一个都没有**（那是通用域，`invalid_setting`、`too_many_runs` 在那里，`:575`/`:146`） | `api/app/services/billing_errors.py`、`api/app/errors.py` |
| E-R22 | `billing_errors` 的新类必须在 **`billing_service.__all__`** 里再导出一次，否则用户侧路由拿不到（现有 19 个类逐个列在 `:88-105`） | `api/app/services/billing_service.py:88-105` |
| E-R23 | Pydantic `field_validator` 失败被 FastAPI 转成 `RequestValidationError`，全局处理器统一映射为 **`validation_error`(422)**，且仅 `/api/v1/symbols` 前缀才改成 `invalid_query` | `api/app/errors.py:611-632` |
| E-R24 | `export_report()` 的签名里**没有 `Principal` 依赖**（只有 `report_id` / `format` / `db`），而 policy 已按 `export.read` 守护 ⇒ 加套餐闸门必须同时补依赖 | `api/app/routers/reports.py:305-310`、`api/app/security/policy.py:92` |
| E-R25 | `count_active_runs(session)` **只收 session、数全站**；`MAX_CONCURRENT_RUNS=2` 在 `:55`，闸门在 `:344`，信号量在 `:189` | `api/app/services/report_service.py:922-928`、`run_manager.py:55/189/344` |
| E-R26 | `Run.created_by` **存在**（`String(32)`，`NULL`=系统/历史）⇒ 每用户计数可行，不需要新列 | `api/app/models/run.py:50-52` |
| E-R27 | `Entitlement` dataclass **没有 bonus 余额字段**（只有 plan/tier/status/period/daily_*_limit/features），`EntitlementOut` 同形 ⇒ `BalanceCard` 的"当前余额"无数据源 | `billing_entitlements.py:44-62`、`schemas/billing.py:41-…` |
| E-R28 | `active_subscription()` 的 `now` 分支是**死代码**：`return row if end is not None and end > now else row` —— 两个分支都返回 `row`，`now` 从不生效（当前无害，且"只按 status 过滤"恰好与 `ux_subscription_active` 同谓词） | `billing_entitlements.py:80-97` |
| E-R29 | `billing.py` 的 policy 段实测 **28 行**（`:389-495`）⇒ +1 = **29**，与附录 B 的终值一致 | `api/app/security/policy.py:389-495` |
| E-R30 | `paid_cents` 可空（`Integer` 无 `nullable=False`），退款单也已落 `paid_cents`（应用时写） | `api/app/models/billing.py:165` |
| E-R31 | `billing.sync` 的限速是 `Limit(60, 6)` = 每分钟 6 次；`billing.order` 是 60 次/分 | `api/app/security/ratelimit.py:60`、`:58` |
| E-R32 | 既有 `_resolve_plan_for_kind` 的校验顺序是 `free/price<=0` → **`kind=='credit'` 且 grant<=0** ⇒ `basic`（grant=0）在 kind 判断之前就已经 422，AC-338 因此**不具鉴别力** | `billing_core.py:158-164` |
| E-R33 | `AdminSubscriptionPatch.periodEnd` 只有 `max_length=32`，无格式校验；`status` 已有 `pattern` | `api/app/schemas/billing_admin.py:109-118` |
| E-R34 | `snapshot_of(BuiltinPlan)` 走的是**独立分支**（`isinstance(plan, BuiltinPlan)`），`BuiltinPlan` 无 `kind` ⇒ 加 `kind` 时必须两个分支都补，否则快照消费方读不到 | `billing_plans.py:168-200`、`:38-120` |

### A. 可行性

| ID | 严重度 | 问题 | 处置 |
| --- | --- | --- | --- |
| **P0-1** | **P0** | **`require_feature('export')` 在当前种子上是"全站禁止导出"，AC-352 与设计本体自相矛盾。** E-R19 实测：四行种子的 `features_json` 全是中文散文（`"导出 HTML / Markdown"`），`parse_features` 按"裸名 / `名:值`"解析，得到的是 `"导出 HTML / Markdown"`、`"每日 3 次研究报告"` 这类**中文键**，永远不可能等于 `"export"`。于是：① 免费用户被 403（这是 AC-351，符合预期）；② **`basic` / `pro` / `enterprise` 付费用户同样被 403**（与 AC-352 直接冲突，把"付费就能导出"变成"付费也导不出"）；③ 现状是 **guest 起所有人都能导出**（E-R24 的 policy 只查 `export.read`，而 `contracts/permissions.json:10` 把它给了 guest）⇒ 合并即造成**全量用户的功能回退**，不只是新用户。M107 的种子修正只提了"删优先队列"，完全没提"给三档付费套餐加 `export` 记号" | 三处同改：① **§28.10.3.5 引入 `cap:` 命名空间**与 `KNOWN_FEATURES` 注册表，`parse_features` 只认 `cap:` 前缀的记号，散文原样保留给展示（这样"导出 HTML / Markdown"这句话既不失礼也不被误读）；② **§28.10.5 的种子修正扩为 4 行**：`basic` / `pro` / `enterprise` 各追加 `cap:export`（`pro` / `enterprise` 再加 `cap:concurrency:2`），`free` 显式**不加**；③ **§28.10.7 补 AC-336b**（断言三档付费套餐 `has_feature('export')` 为真、`free` 为假）与 **AC-351b**（把"全量用户功能回退"写成显式的产品决策与 release note 条目），并新增 **R-28-21** 记录这次回退 |
| **P0-2** | **P0** | **M106 先于 M107 的部署顺序会让计费域整体 500。** §28.10.9 要求 M106（kind 一致性校验）先上线、M107（迁移 0014）后上线，但 §28.10.6 把 `models/billing.py` 加 `kind` 列列在"后端修改"里而**没有指派给哪个里程碑**。若有人把模型列跟着 M106 一起提交（最自然的读法），则在迁移跑之前，任何 `select(plans.*)` 都会因 `no such column: plans.kind` 而失败——**定价页、下单、权益解析、后台计费全部 500**。更阴的是：`pytest` 用 `conftest.py` 的 `create_all` 从模型建表（CLAUDE.md 明许），**测试全绿而生产全红** | §28.10.6 把 `models/billing.py` 的 `kind` 列**显式划归 M107**；§28.10.9 的 M106 行补一句"**本步不得改动 `models/billing.py`**，`getattr(plan,'kind','plan')` 的兜底正是为'列还不存在'这个窗口准备的"；并把这条写成 **R-28-22**（部署顺序风险）与 AC-334b（在**未跑 0014** 的库上 `GET /billing/plans` 仍 200） |
| P1-1 | P1 | **新错误码落错模块。** §28.10.6 写"`api/app/errors.py` \| 新增 `FeatureNotInPlan`"。E-R21 / E-R22 实测：计费域 19 个错误类**全在 `services/billing_errors.py`**，`errors.py` 里零个；且新类还必须进 `billing_service.__all__` 才能被用户侧路由导入。照文档写会让 `FeatureNotInPlan` 成为计费域里唯一漂在通用域的异类，破坏"域错误就近"的既有分层 | §28.10.6 改为 `api/app/services/billing_errors.py`（并在 `billing_service.__all__` 追加一行），`errors.py` 从清单里删掉 |
| P1-2 | P1 | **AC-348 断言的是不会出现的错误码。** §28.10.3.4 要求在 `AdminSubscriptionPatch.periodEnd` 上加 `field_validator` 并"否则 `422 invalid_setting`"，AC-348 据此断言 `invalid_setting`。E-R23 实测：pydantic validator 抛错走的是 `RequestValidationError` → 全局处理器固定映射为 **`validation_error`**，**只有** `/api/v1/symbols` 才改码。AC-348 必然红 | 改为**服务层校验**：schema 只加 `pattern`（`^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$`，非法即 `validation_error`），真正的"`parse_iso` 解析不出来"在 `admin_update_subscription()` 里 `raise InvalidSetting(field='periodEnd')`。AC-348 拆成两条：AC-348a 形态非法 → `validation_error`；AC-348b 形态合法但语义不可解析（如 `2026-13-45T00:00:00Z`）→ `invalid_setting`。**且两条都必须断言 `period_end` 未被改写** |
| P1-3 | P1 | **AC-338 不具鉴别力，测不到 G-1b。** AC-338 用 `{planId:'basic', kind:'credit'}`，注释说"basic 无 grant 且 kind 不符"。E-R32 实测：`_resolve_plan_for_kind` 的控制流是"`free` / `price<=0` → `kind=='credit'` 且 grant<=0"，`basic` 的 `grant_report=0` ⇒ 在**kind 判断执行之前**就已经 422。也就是说：**把 D-28-21 的新代码整段删掉，AC-338 依然绿**——这是一条假阳性用例，会让 §28.10.9 的"AC-337 / 338 先绿才允许种额度包"这道门形同虚设 | AC-338 改用 **`{planId:'pro', kind:'credit'}`**（`pro` 的 `grant_report=50>0` ⇒ 旧校验全部通过，**只有** kind 一致性判断能拦住它）；原 `basic` 用例降级为 AC-338b（断言 422 但注明"该路径由 grant 校验承担，不覆盖 kind"）。AC-337 不变 |
| P1-4 | P1 | **`pending` 写入点漏了复用路径。** §28.10.3.3 只写 `create_order()` **新建订单**那条路径在 `_provider_response()` 成功后置 `pending`。但同一函数里还有一条 **`_find_reusable()` 分支**（`billing_core.py:167-182`，5 分钟内同套餐同类型的未付单，命中即复用并**重新取支付参数**）。用户双击 / 刷新重下 / 换设备重新打开那一单，走的是复用分支：支付参数拿到了、用户也真的去付款了，**订单却还是 `created`** ⇒ 清扫第 3 步（只查 `pending`）永远扫不到它，G-2 在"复用"这条最常见的路径上依然没修好 | §28.10.3.3 明确把置 `pending` 抽成 `_mark_pending(db, order)`，在**新建**与**复用**两条路径上都调用；并补 AC-343b（复用命中 zpay 单后 `status == 'pending'`） |
| P1-5 | P1 | **`has_feature` 的第 1 层会绕过第 4 层。** §28.10.3.5 的四层表里，第 1 层写"`role in ('admin','root')` → 恒 `True`"，第 4 层写"未知 feature → `False`（默认拒绝）"。两层对**未知 feature** 给出相反答案，而第 1 层优先级更高 ⇒ 员工问 `has_feature('bogus')` 得 `True`，默认拒绝形同虚设。另外第 4 层要求"知道什么是已知的"，但文档**从未定义这个已知集合** | 补 `KNOWN_FEATURES: frozenset[str]`（`{"export","concurrency"}`）作为第 0 层**入口校验**：不在集合内 → 一律 `False`（含员工），并 `logger.warning`。四层顺序改为"0 未知拒绝 → 1 员工短路 → 2 无订阅取 free → 3 有订阅取套餐"。AC-349b 断言 `admin` 问未知 feature 得 `False` |
| P1-6 | P1 | **导出闸门缺 `Principal`，且 guest 行为未定义。** E-R24：`export_report()` 目前**没有任何主体依赖**，加 `require_feature` 就必须先补 `principal: Principal = Depends(deps.get_principal)`，§28.10.6 只写"加 `require_feature(...)`"没提签名改动。更要紧的是 guest：§28.10.3.5 的表格里写"`guest` 保持拒绝（它本来也没有报告可导）"——但**这是一句未经取证的断言**：policy 把 `export.read` 给了 guest，说明 guest 路径是通的（能否找到报告是另一回事）；而 `has_feature` 的入参是 `user_id`，guest 的 `constrained_user_id()` 返回 `None`，走不进第 2 / 3 层 | §28.10.3.5 补"**guest 显式 403 `feature_not_in_plan` 且 `planId == 'free'`**"（默认拒绝的第 4 层自然覆盖，不需要特判），并写明路由签名要补 `Principal`；AC-351 拆出 AC-351c（guest → 403，`detail.planId == 'free'`） |
| P1-7 | P1 | **`netCents` 的公式自相矛盾。** §28.10.3.7 的代码块写 `"netCents": gross - refunded`，紧接的自然段又说"netCents 用 `paid_cents`（实收）而不是 `amount_cents`"。两句话在"`gross` 已按 `amount_cents` 求和"的前提下无法同时成立（`gross-refunded` 是纯 `amount_cents` 口径）。而"实收 vs 应收"的差额正是 v2 P1-7 特意落 `paid_cents` 要解决的问题（E-R30） | 把三个字段的口径**写成一行 SQL 语义**：`grossCents = SUM(COALESCE(paid_cents, amount_cents)) where status in ('paid','refunded')`；`refundedCents = SUM(COALESCE(paid_cents, amount_cents)) where status='refunded'`；`netCents = grossCents - refundedCents`。`byPlan.netCents` 同口径。AC-360 补断言"构造一张 `paid_cents != amount_cents` 的单，`netCents` 取 `paid_cents` 的值" |
| P1-8 | P1 | **`BalanceCard` 没有数据源。** §28.10.6 新增 `BalanceCard.tsx`「当前 bonus 余额（报告 / 追问两项 + 明细入口）」，但 E-R27 实测 `Entitlement` / `EntitlementOut` **没有任何 bonus 字段**，`GET /billing/me` 也给不出。§28.10.4 的接口增量只有 `plans?kind=` 与 `pay-params` 两条，**没有一条能读到余额**。照文档实施，这张卡只能显示硬编码的 0——而它恰恰是"充值完能看见东西"的唯一反馈 | §28.10.4 增 **`GET /billing/balance`**（`billing.subscribe`，`Cache-Control: no-store`，复用 `quota_service` 既有的 `source='bonus'` 求和逻辑，**零新表**），返回 `{report, deepAsk, byReason[]}`；`policy.py` 因此是 **+2 行**（28 → **30**，改正 §28.10.4 与附录 B 的 29）；AC-361b 断言充值后该接口的两项余额等于额度包面额 |
| P1-9 | P1 | **改 `count_active_runs` 会打断既有调用面。** §28.10.6 只写"并发闸门改为按用户计数"，没写怎么改。E-R25：`count_active_runs(session)` 是 `report_service` 的公开函数、只收 session；同文件 `active_run_for()` 等兄弟函数共用它。直接改签名会让既有用例（900+）与 `run_manager` 的另一处调用一起红 | 明确**新增** `count_active_runs_for(session, user_id)`（`Run.created_by == user_id`，E-R26 证明列已存在），**原函数一字不改**、继续服务全局闸门；`run_manager.schedule()` 里两层判断并列：先每用户 `min(MAX_CONCURRENT_RUNS, feature_limit('concurrency',1))`，再全局 `MAX_CONCURRENT_RUNS`。AC-355 / 356 按此写 `detail.limit` |
| P1-10 | P1 | **`kind` 漏了 `BuiltinPlan` 快照分支。** §28.10.3.2 用 `getattr(plan, "kind", "plan")` 正确地绕开了"`BuiltinPlan` 没有 kind"这个坑，但只解决了**校验**侧。E-R34：`snapshot_of()` 有一个 `isinstance(plan, BuiltinPlan)` 的独立分支，`dumps_snapshot()` / `default_free_snapshot()` 都走它 ⇒ 快照 JSON 里不会有 `kind`，而 `loads_snapshot()` 的消费方（`_grant_credits`、订单详情、后台订单行）若按新契约读 `snapshot["kind"]` 会 `KeyError` | §28.10.6 的 `billing_plans.py` 行补明"`snapshot_of()` **两个分支都写入 `kind`**，`BuiltinPlan` 恒为 `'plan'`"；`loads_snapshot()` 对缺 `kind` 的历史快照回填 `'plan'`（历史订单快照是既成事实，不能改，只能兜底）。AC-334c 断言"用 0013 时期的快照字符串调 `loads_snapshot()` 不抛异常且 `kind=='plan'`" |
| P1-11 | P1 | **机器记号与营销散文混在同一列，是两个用途挤一个字段。** 即使按 P0-1 补了 `export`，`features_json` 仍同时承担"定价页的卖点文案"与"后端的权限判定"两个职责：散文里出现"导出"两个字就会歧义，改一句文案就有可能**改变授权**。§28.10.3.1 第 3 条只说"`features` 的语义按 `kind` 分流"，没解决同列双用途这个根因 | 采纳 `cap:` 前缀（P0-1 的处置①）后，规则写死进 §28.10.3.1：**只有 `cap:` 前缀的项参与 `require_feature`，其余一律视为展示文案**；`parse_features` 对无前缀项**不产生 name**（不是"产生一个中文名"）。AC-349 补断言 `parse_features(["每日 3 次","cap:export"])` 的 `names == {'export'}` |

### B. 完整性

| ID | 严重度 | 问题 | 处置 |
| --- | --- | --- | --- |
| P2-1 | P2 | **「优先队列」的取证有一处失实。** G-4 与 §28.10.5 都写"`pro` / `enterprise` 写了「优先队列」"，E-R20 实测**只有 `pro` 有**，`enterprise` 从来没有 ⇒ AC-336 对 `enterprise` 的断言是空的（永远绿） | §28.10.5 与 G-4 措辞改为"`pro` 一行"；AC-336 拆成"`pro` 不含 × 含 `cap:concurrency:2`"与"`enterprise` 含 `cap:concurrency:2`"两条有效断言 |
| P2-2 | P2 | **3 个额度包的 `tier` 未给值。** §28.10.5 的种子表只给了 `price_cents` / 额度 / `period_days`，而新唯一索引是 `(kind, tier, name)`，`tier` 是 `NOT NULL` ⇒ 迁移必须有确定值 | 补：`credit-10` tier=0、`credit-25` tier=1、`credit-70` tier=2（两类商品各自从 0 起算，与 §28.10.3.1 的解释一致） |
| P2-3 | P2 | **`active_subscription()` 的 `now` 参数是死代码**（E-R28，两分支都返回 `row`）。对 G-3 的冲突检查**恰好无害**（唯一索引也只看 `status`），但它会让下一个读代码的人以为"这里已经在按时间过滤" | 不改代码（避免扩大本轮面），在 §28.10.3.4 加一句注释约定："冲突判定只以 `status='active'` 为谓词（与 `ux_subscription_active` 同谓词），**不要**引入 `period_end` 判断" |
| P2-4 | P2 | **`pay-params` 复用 `billing.sync` 的 60/6 偏紧**（E-R31）。收银台自愈会在页面加载 + 每次重试时调用，6 次/分在多标签页下容易误伤，而这个端点**只读且幂等** | 改用自己的 `billing.pay_params = Limit(60, 20)`（与 `billing.mock_pay` 同量级）；`RATE_LIMITS` 增量由 6 个变 7 个，§28.3.4 的终值同步修正 |
| P2-5 | P2 | **`PlanBadge` 的 credit 分支不可达。** §28.10.6 写"`PlanBadge.tsx`：`credit` 单不显示套餐徽标"，但 `credit` 单**不建订阅**（AC-341），而 `PlanBadge` 的数据源是订阅 ⇒ 这个分支永远走不到 | 保留改动但明确动机是"防御未来加充值订阅"，并加注释；本轮不占 AC 名额 |
| P2-6 | P2 | **导出被 403 后的前端降级路径没写。** `FeatureUpsellDialog` 只在"收到 `feature_not_in_plan` 时弹出"，但导出入口散落在 `ReportPanel` / 报告库 / 阅读视图多处，且导出是**浏览器下载**语义——403 不会触发下载失败提示，只会静默什么都不发生 | §28.2.8 补一句："所有导出调用统一经 `web/lib/billing.ts` 的 `isFeatureDenied(err)` 判定后开 Dialog；不接受让 403 静默"。并入 AC-362 的前端断言 |

### C. 一致性

| ID | 严重度 | 结论 |
| --- | --- | --- |
| C-11 | **通过** | **单 worker 不变量**：本轮只加每用户计数（`Run.created_by` 查询），不给 `run_manager` 新增进程内状态；`min()` 只降不升 |
| C-12 | **通过** | **Schema 单一真源 = Alembic**：`0014_plan_kind` 是唯一迁移且编号连续（`0013` 是头，实测）；`models/billing.py` 的 `kind` 列与迁移同提交（P0-2 已把这条写成硬约束） |
| C-13 | **通过** | **依赖方向 后端 → 前端**：`cap:` 前缀与 `kind` 先进 `schemas/`，`web/lib/types.ts` 后镜像；`PlanOut.kind` 与 `BillingPlan.kind` 同提交 |
| C-14 | P1（已并入 P1-1） | 计费域错误类应留在 `services/billing_errors.py`，不进 `errors.py` |
| C-15 | P2 | `CLAUDE.md` 的"单文件 ≤ 800 行"：`billing_entitlements.py` 现 236 行，加 `FeatureSet` / `parse_features` / `has_feature` / `feature_limit` / `require_feature` 约 +120 行仍安全；但 `errors.py` 实测已 **804 行** ⇒ 这也是 P1-1 改放 `billing_errors.py`（现 168 行）的**额外理由** |

### D. 规模适当性

| ID | 严重度 | 结论 |
| --- | --- | --- |
| S-6 | **通过** | **不过度**：`plans.kind` 加一列优于新建 `credit_packs` 表，理由（`plan_id` 二义性、快照两套读法、两个 CRUD 面板）成立，且复用既有下单链路 |
| S-7 | P1（已并入 P1-8） | 本轮**欠一条接口**：余额卡是无源之水，必须补 `GET /billing/balance` 而不是让前端拼凑 |
| S-8 | P2 | `cap:` 命名空间是**净简化**：它让 `features_json` 的两种用途在字符串层面就分得开，比"再加一列 `capabilities_json`"少一次迁移、少一处双写 |

---

## 评审记录

> 评审节点（Iteration 1/2）对 v1 逐节核对：**每一条结论都带取证位置**，凡"文档说有/说没有"的地方
> 都以当前工作树实测为准，不以文档自述为准。共记 **P0×1 / P1×14 / P2×12**，P0 与 P1 已就地改入正文
> （改后本文档即 v2），P2 保留为待办并在下方标注处置方式。维度按任务要求分为
> **可行性 / 完整性 / 一致性 / 规模适当性** 四组。
>
> **关于 P0×1 的说明（诚实记录一次自我纠错）**：初稿把"充值/周期赠送写 `bonus`"判为 P0，
> 理由是"`bonus` 只增不减"。复核 `quota_service.reservation()` 源码后发现该断言**错误** ——
> 日额度用尽后引擎确实会记 `source='bonus'` 的负数，bonus 会被真实消耗。该条已降级为
> **P1-14** 并改写成准确结论（周期赠送会跨周期累加，充值不会，故只有前者错）。
> 评审记录保留这段纠错过程，是为了让后续节点知道**唯一**的 P0 是 Zpay 协议错配，不要去找第二处。

### 评审记录的取证基准（本轮实测，非自述）

| # | 实测结论 | 取证位置 |
| --- | --- | --- |
| E-R1 | `effective_limit()` 现状是 **3 层**：`users 覆盖 → admin/root 短路 -1 → settings 默认` | `api/app/services/quota_service.py:90-102` |
| E-R2 | `_balance()` 的 **bonus 是全时段累计**（`source=='bonus'` 的 `SUM(delta)` **无** `day_key` 过滤）；`used_today` **只**统计当天 `source='daily'` 的负 delta；`_remaining = max(0, limit-used_today) + max(0, bonus)`；`reservation()` 在 `used_today < limit` 时记 `source='daily'`、**只有超出 limit 才记 `source='bonus'` 负数** ⇒ bonus **会被消耗，但永不过期、永不按周期重置** | `quota_service.py:122-133`、`148-151`、`304-318` |
| E-R3 | `grant()` 是**普通调用**（非 `contextmanager`），返回 `QuotaLedger \| None`；`GRANT_MIN/MAX = -50..50` 硬夹紧 | `quota_service.py:63`、`404-445` |
| E-R4 | `_stripe()` 返回 `zlib.crc32(...) % 64` 条带 `RLock`，可直接复用 | `quota_service.py:65-72` |
| E-R5 | `LEDGER_REASONS` 现有 **9** 项；`quota_ledger.reason` 是 `String(20)`、**无** `reason` 的 `CheckConstraint`（只约束 `resource`/`source`）⇒ 加枚举值**不需要**重建表 | `api/app/models/quota.py`（`LEDGER_REASONS`、`__table_args__`） |
| E-R6 | `audit_service.ACTIONS` 实测 **50** 项（末项 `arena.season.retry_settlement`）；`api/tests/test_audit.py:231` 硬断言 `== 50` | `api/app/services/audit_service.py:39-...`、`api/tests/test_audit.py:231` |
| E-R7 | `RATE_LIMITS` 实测 **17** 个 scope（文档 v1 写 16） | `api/app/security/ratelimit.py:17-38` |
| E-R8 | `SECRET_FIELDS` 是**净新增机制**：现有只有 `registrationMode` / `INT_FIELDS` / `BOOL_FIELDS`，`get_all()` 逐字段手写输出，`update()` 用 `before[field] != new_value` 比对 ⇒ 只写字段**无法**参与该比对 | `api/app/services/settings_service.py:134-146`、`205-260` |
| E-R9 | `SettingsOut` 现有 7 个字段，且 `/admin/settings` 的 GET/PATCH **已存在**并被 `admin.settings.manage` 守护 | `api/app/schemas/admin.py:SettingsOut`、`api/app/routers/admin.py:452-474` |
| E-R10 | `check-bundle.mjs` 预算实测已改为 **245 kB**（v9 修订；v8 实测 239.7 只剩 0.3 kB 余量）；文档 v1 写 240 | `web/scripts/check-bundle.mjs:DEFAULT_BUDGET_KB` 注释 |
| E-R11 | `permissions.json` 的 `version: 1` 明确记录"**结构**而非词表长度"；`web/lib/permissions.ts` **直接 import 该 JSON**（非生成物） | `contracts/permissions.json`、`web/lib/permissions.ts:16-24` |
| E-R12 | 迁移头是 **`0012_agent_arena.py`** ⇒ 新迁移叫 `0013_billing` **正确** | `api/app/db/migrations/versions/` |
| E-R13 | `PENDING_ROUTES` 当前是**空 frozenset**；`route_keys()` 会拆分 `APIRouter(prefix=...)`，故策略表写**完整路径**可行 | `api/app/security/policy.py:393`、`404-432` |
| E-R14 | **ZPAY SKILL 真实存在**：`~/.aragon-agent/skills/z-pay-install`（`skill_find` 命中）。其协议与 v1 臆造版有 4 处实质差异（见 P0-1） | skill `z-pay-install`（`SKILL.md`） |
| E-R15 | `check_origin()` 对**无 `Origin` 头**的写请求直接放行（`if origin is None: return`）⇒ 网关回调**本就不用**进 CSRF 豁免集合 | `api/app/security/csrf.py:check_origin()` |
| E-R16 | `web/app/` 下**没有** `/pricing`、`/billing` 目录（净新增，正确）；`web/app/admin/` 现有 8 个子目录 | `web/app/`、`web/app/admin/` |
| E-R17 | `web/app/[symbol]` 是首屏预算的被测路由；新页面若被 Header 静态 import 就会进首屏 chunk | `check-bundle.mjs` 头部注释、`web/app/[symbol]/` |
| E-R18 | `quota_service` 已 `from . import settings_service` 顶层导入，`effective_limit` 内延迟导入 `billing_entitlements` 不产生循环 | `quota_service.py:90-102` |

### A. 可行性（能不能在现有栈上真的做出来）

| ID | 严重度 | 问题 | 处置 |
| --- | --- | --- | --- |
| **P0-1** | **P0** | **Zpay 协议与仓库内 ZPAY SKILL 不一致，且 v1 用"仓库内没有 ZPAY skill"的错误自述掩盖了这一点。** 实测 SKILL 存在（E-R14），差异 4 处：① 支付模式主用 **`mapi.php`（POST form-data，返回二维码/`payurl`）**，v1 只写 `submit.php`；② `mapi.php` **必填 `clientip`**，且**不接受 `return_url`**（`return_url` 只属 `submit.php`），v1 把 `return_url` 无差别塞进提交字段 ⇒ 真支付会因缺 `clientip` 被网关拒；③ 查单**用 `key` 参数直接鉴权、不走签名**，且返回 `status` 是**整数 `1/0`** 而非 `TRADE_SUCCESS`；④ 异步通知是 **GET**（v1 写"GET/POST 都要接受"，方向对但把 GET 当次要）。**后果**：按 v1 实施出来的"真支付"分支与真实网关不符，而本功能的主线恰恰是"先模拟、后可真" —— 切真的那天等于上线一份没被协议验证过的代码（正是 D-28-2 想避免的事，却在协议层重演） | §28.2.4 全节重写：以 `ZPAY_CONTRACT` 常量为单一真源，落地 `mapi.php` 主路径 + `submit.php` 兜底、`clientip`、`return_url` 仅 submit、`api.php` 的 key 鉴权与整数 `status`、notify 以 GET 为规范并兼容 POST；并改正"仓库无 SKILL"的错误自述 |
| **P1-14** | P1 | **`bonus` 语义错配：周期赠送不能写 `bonus`，充值可以。**（★v2 自纠：本节初稿曾判为 P0 并断言"bonus 只增不减、永不被消耗"，**该断言错误**——`reservation()` 在 `used_today >= limit` 时确实会记 `source='bonus'` 的负数，bonus 会被真实消耗。以下为复核后的准确结论。）实测语义（E-R2）：`bonus` 是**全时段累计池**，无 `day_key` 过滤，**永不按周期重置**；消耗顺序是"先用完当日 daily 额度，再用 bonus"。因此：① **充值（`credit_purchase`）写 `bonus` 是正确设计** —— 买来的额度就应当跨天持久、不过期；② **周期赠送（`plan_grant`）写 `bonus` 是错的** —— 需求语义是"每个周期送 50"，但写进 bonus 后这 50 会**与上一周期的余量累加**，续费 12 次后用户手里有 600 份报告额度且永不过期，等于把"按月订阅"悄悄变成"越订越富的永久囤积"，套餐的周期定价模型随之失效 | §28.4.1-E 拆成两条明确规则：`plan_grant` **不写 bonus**，改为**写 `source='daily'` 的 `delta=+N` 行**（等价"当周期内抵扣日额度"，随 `day_key` 天然翻页失效，与"每周期送 N"的字面语义一致）；`credit_purchase` **保留 bonus**。新增 AC-307b（周期赠送跨周期不累加：连付 2 个周期、第 2 周期开始时余量仍为该档单周期值）与 AC-307c（充值跨周期保留：付 1 次充值后跨 3 天余量仍在）。同步修正 §28.2.5 的 `_grant_period_credits` 注释与 AC-311 措辞 |
| **P1-1** | P1 | `effective_limit` 的插入位置**排到了 admin/root 短路之后**，但文档同时声称"套餐对员工无效"。若管理员**显式**给某 admin 设了 `quota_daily_limit`，按 v1 代码 `override` 先返回，订阅层根本不被咨询 —— 语义正确；但 v1 的 I-1 声称"`admin`/`root` 无覆盖时不查套餐"会让人误以为**有覆盖时要查套餐**。歧义会导致实现者把套餐层写成最高优先级，从而让 AC-321（管理员覆盖优先）失效 | §28.2.2 代码块保留优先级不变，但**显式标注**三层语义：覆盖 > 员工短路 > 套餐 > 全站默认，并补一句"员工永远不看套餐，无论有无覆盖" |
| **P1-2** | P1 | 循环依赖的处置写反了：v1 说"二者选后者（`effective_limit` 内延迟导入）"没错，但同一段又说 `billing_entitlements.plan_daily_limit` 会被 `effective_limit` 调用 —— 这条链上 `billing_entitlements` **必须不 import `quota_service`**，v1 却让它引用 `quota_service` 的常量（E-R18 证明 `quota_service` 已顶层 import `settings_service`）。按 v1 实现会出现 `billing_entitlements → quota_service → billing_entitlements` 的**运行时**循环 | §28.2.2 明确：`billing_entitlements` **不得** import `quota_service`（需要的常量在 `models/quota.py`，那是叶子模块），并给出依赖方向断言 |
| **P1-3** | P1 | `SECRET_FIELDS` 的 write-only 机制在现有 `update()` 里**跑不通**：E-R8 显示 `update()` 用 `before[field] != new_value` 决定是否写库，而 `get_all()` **故意不输出**密钥 ⇒ `before["zpayKey"]` 必 `KeyError`（或写成 `None != "新值"` 恒真，导致"留空即清空"）。v1 只说"加三张白名单表"，没有说清这个必崩点 | §28.4.2 补 **SECRET 专用的 update 分支**（不回读、恒视为脏、空串=不改），并给出 `changes` 只记 `set/unset` 的写法 |
| **P1-4** | P1 | 网关设置的读写权限 v1 用 `billing.gateway.manage`(root) 单独起一套 `/admin/billing/settings`，但**既有的** `/admin/settings` 已存在且由 `admin.settings.manage` 守护（E-R9）。两套 PATCH 同一个 `settings` 表会让"改哪边生效"取决于字段白名单，出现**越权面**：`admin` 若能 PATCH `/admin/settings` 且 `billing.*` 键进了 `SETTING_FIELDS`，则 admin 可绕开 root 专属端点改 provider/密钥 | §28.4.2 + §28.3.3 明确：`billing.*` 键**不进** `SETTING_FIELDS`，只经 root 专属端点写入；并在既有 PATCH `/admin/settings` 上加"收到 `billing.*` 即 422"的显式拒绝，配 AC-328b |
| **P1-5** | P1 | 首屏预算数字过期：v1 写"≤ 240 kB"，实测门禁已是 **245 kB**（E-R10），且注释说明"v8 实测 239.7，只剩 0.3 kB"。按 v1 的数字验收会**立刻撞线误报红** | §28.6.1 与 R-9 改为"以 `check-bundle.mjs` 的 `DEFAULT_BUDGET_KB` 为准（当前 245）"，并写明新页面**不得**进 `[symbol]` 首屏 chunk 的机判方式 |
| **P1-6** | P1 | `audit_service.ACTIONS` 50→60 的数量约束**正确**（E-R6 实测 50），但 v1 只说"同提交改断言"，没写 `test_audit.py` 里还有一条"每个动作都必须有真实写入点、并经真实流程各触发一次"的端到端用例（`test_audit.py:401` 附近 ——"一个场景把 50 个动作各打一遍"）。新增 10 条若不补触发场景，门禁必红 | §附录 C 补：新增动作**必须**在 `test_audit.py` 的端到端场景里各触发一次，并把该用例与 `== 60` 断言列为同一提交的三处联动 |
| **P1-7** | P1 | 幂等锁的**谓词与写入顺序**存在真实竞态：v1 的 `apply_payment` 用 `INSERT ... ON CONFLICT DO NOTHING` 抢 `ux_payment_event_applied`，但随后 `order.status='paid'` 是 **ORM 对象赋值**，而 `db.rollback()` 在"重复"分支被调用 —— 这会连带回滚**调用方在同一事务里已做的 `notified` 事件**（§28.2.4-D 要求失败也留痕）。两者写在同一事务里，必然互相踩 | §28.2.5 改为"**事件行与状态更新同事务、重复分支只 `flush` 不 `rollback`**"，并说明 `notified` 事件必须在**独立事务**先落，再进应用事务 |
| **P1-8** | P1 | 订阅状态机的 `superseded` 边界不全：AC-325 要求"并发 10 次切换无 500"，但 v1 只写"先 UPDATE 旧 → flush → INSERT 新"。缺两条必需规则：① 若旧订阅与新订阅**同套餐**，应走续费而非 supersede（否则用户换套餐点两次就丢一整个周期）；② `period_end` 的 `QUOTA_TZ` 边界只写了"第 N 天 23:59:59"，没说**从 `period_start` 起算还是从 `now` 起算**，导致 AC-324 无法判定 | §28.2.6 补这两条判定，并把 AC-324 的断言写成"`period_end_new - period_end_old == period_days 天`" |
| **P1-9** | P1 | `credit`（充值）商品的**价格来源未定义**：§28.3.1 的 `POST /billing/orders` 只接受 `planId`，而 `kind='credit'` 时 `plan_id` 可为 `NULL`（§28.4.1-C）。那么"充值多少额度、多少钱"从哪来？v1 六条硬规则里只写"金额只从库里取"，库里**没有**充值档位表 ⇒ 实现者只能自己编，或让客户端传额度（正是 v1 自己禁止的漏洞） | §28.3.1 明确：v1 **不做**任意额度充值，`kind='credit'` 复用 `plans` 行（`kind` 决定是订阅还是充值套餐），`plan_id` **不允许为 NULL**；`payment_orders.plan_id` 的 NULL 语义删除，配 AC-307c |
| **P1-10** | P1 | 权限矩阵有一处**会打破双向断言**的写法：v1 把 `billing.read` 写进 `guest`、`billing.subscribe` 写进 `user`，同时在 `service.minus` 里减掉 `billing.subscribe` —— 但 `service` 的 `inherits: "admin"`，减掉后 `service` 仍**保留** `billing.read`（来自 guest），而 `billing.read` 能看 `/billing/plans` 还行，能看 `/billing/me` 吗？v1 把 `/billing/me` 挂在 `billing.subscribe`，`service` 被减 ⇒ 403，**但 `service` 是系统主体，取不到 `me` 是对的**。真正的问题是 v1 没写"`admin` 侧 `billing.gateway.manage` 只给 root，而 `root` 用 `@admin` 继承，所以 `admin` 必须在 `service.minus` 之外**再**被验证一次"。缺一条明确的负向断言 | 附录 A 补 `service.minus` 的完整三项与"`admin` 不得持有 `billing.gateway.manage`"的断言，并把 AC-328 拆成 admin 403 / root 200 / service 403 三条 |
| **P1-11** | P1 | `payment_orders.plan_id` 与 `subscriptions.plan_id` 都是 `String(32)`，而 `plans.id` 是"按名称 slug 化"（§28.3.3 POST），中文套餐名 slug 化后可能**为空串或超 32 字符**，v1 未定义字符集与截断规则 | §28.4.1-A 补 `plans.id` 的字符集契约（`[a-z0-9_-]{1,32}`、非 ASCII 名称回退 `plan_<6hex>`）与校验断言 |
| **P1-12** | P1 | 清扫与对账缺**互斥**：`sweep_once()` 每 60 s 由 `_sweep_loop` 的 `to_thread` 调用（I-11），而 `POST /orders/{id}/sync` 由用户随时触发，两条路径都会调 `apply_payment`。v1 说"幂等索引保证"，但**第 3 步漏单补偿**会拿 `provider.query()` 的返回值再应用一次，若此时 notify 刚好到达，两次 `apply_payment` 在同一 `out_trade_no` 上争锁 —— 幂等索引能挡住重复发放，但**两次都会去改 `order.status`**，其中一次会覆盖另一次的 `provider_trade_no` | §28.2.7 补：所有应用路径统一经 `apply_payment`（含 `sync`/`sweep`/`mark-paid`），且 `apply_payment` **先取 `_stripe(user_id)`**，实现单用户串行；配 AC-311b（`sync` 与 notify 并发 10 次仍只应用一次） |
| **P1-13** | P1 | 前端"不引入依赖、不做二维码库"与 ZPAY SKILL 的实际返回形态冲突：SKILL 明确 `mapi.php` 返回 **`img`（二维码图片 URL）** 与 `payurl`，直接用 `<img>` 展示即可；v1 却设计成"自提交表单跳转 + 复制链接"，**在微信内置浏览器里（本项目有 §27 微信拦截逻辑，说明微信是真实流量）跳转会被拦**。这是一个产品可用性缺口，而非技术偏好 | §28.2.8 收银台改为**三态**：`img` 有值 → `<img>` 直显二维码 + 轮询；无 `img` 有 `payurl` → 链接；mock → 现有 amber 横幅。均不引入依赖 |

### B. 完整性（边界、错误路径、上线关注点是否齐全）

| ID | 严重度 | 问题 | 处置 |
| --- | --- | --- | --- |
| **P2-1** | P2 | `RATE_LIMITS` 实测 17 个（v1 写 16），增量 6 个后应为 **23**，v1 未写终值，验收时无法判定 | §28.3.4 补终值 23 |
| **P2-2** | P2 | 通知路由的限速 `billing.notify` 是"按 IP"还是"全站"未写；Zpay 重试序列实测为 `0/15/15/30/180/1800×4/3600` 秒（SKILL 原文），单 IP 120/min 够用，但需明确"按 `out_trade_no` 不重复计数" | §28.3.4 补口径说明 |
| **P2-3** | P2 | `billing.zpay_key` 的 `max=128` 与 `STR_FIELDS max` 未统一到一处常量，易漂移 | §28.4.2 补"长度上限集中在 `BILLING_SETTING_LIMITS`" |
| **P2-4** | P2 | 退款路径未写"撤销的是**哪个周期**的额度"：`refund` 只写"撤销权益"，若用户已消费该周期赠送额度，撤销会把 `bonus` 拖成负数（`_remaining` 用 `max(0, bonus)` 兜住，但账本会出现负 bonus 行） | §28.9-1 补"退款只改订阅状态与订单状态，**不回溯扣减已发放额度**"，避免负账本 |
| **P2-5** | P2 | 未定义 `plans` 的**并发改价**与进行中订单的关系：`amount_cents` 是订单快照（正确），但收银台倒计时 30 min 内管理员改价，用户看到的价与最终价不一致 | §28.2.9 补"收银台展示以订单快照为准，不实时读 `plans`" |
| **P2-6** | P2 | 未定义 `subscriptions` 的**用户注销**路径：`account_lifecycle` 存在匿名化流程，订阅行 `user_id` 无 FK 会留下孤儿 | §28.9 补扩展点：注销时把订阅置 `cancelled`（不回滚历史，凭证保留） |
| **P2-7** | P2 | 缺少 `EntitlementOut` 的**缓存头**约定：`/billing/me` 被 `PlanBadge` 与 `SubscriptionCard` 两处消费，v1 说"两条 query 互不阻塞"，但没说是否 `no-store` | §28.2.2 补 `Cache-Control: no-store`（读库无缓存的口径要一致） |
| **P2-8** | P2 | `BillingSection` 塞进 561 行的 `SettingsForm.tsx` 会逼近 CLAUDE.md 的 800 行红线 | §28.5.4 注明"若超 700 行则拆 `BillingSection.tsx` 独立文件"，符合文件尺寸规范 |
| **P2-9** | P2 | 时区：`period_end` 用 `QUOTA_TZ`，但 Zpay 的 `created_at` 是 UTC，订单号用 UTC 时间戳，三者混用未写明 | §28.2.5 补"订单号 UTC、周期边界 `QUOTA_TZ`、展示一律本地化" |
| **P2-10** | P2 | `docs/plans/user-subscription-payment/walkthrough.md` 在 §28.6.3 被要求交付，但 §28.5 的文件清单里没有它 | §28.5 补交付物清单 |
| **P2-11** | P2 | 错误码 `plan_in_use` 自述"不会走到"，但保留在稳定码表里会成为永久死码 | 附录 A 标注"预留，v1 不可达"，不删（稳定码纪律） |
| **P2-12** | P2 | 未写 `/pricing` 的 SEO / 缓存口径：这是**公开**页，若 RSC 直出且不打缓存，每次访问都读 4 行 `plans` | §28.2.8 补 `revalidate = 60` |

### C. 一致性（是否与 CLAUDE.md 与既有代码约定冲突）

| ID | 严重度 | 结论 |
| --- | --- | --- |
| C-1 | **通过** | **单 worker 不变量**：D-28-5 只插入额度优先级层，不新增进程内状态；`_stripe` 复用既有条带锁（E-R4），与 `assert_single_worker()` 一致 |
| C-2 | **通过** | **Schema 单一真源 = Alembic**：§28.4 只写"迁移 `0013_billing` + `create_table`/`create_index`"，且 `0013` 编号连续（E-R12）；`create_all` 未被引入 |
| C-3 | **通过** | **依赖方向 后端 → 前端**：§28.4.3 明确"后端先改、前端镜像"，`web/lib/types.ts` 是镜像；`permissions.ts` 实测**直接 import `contracts/permissions.json`**（E-R11），因此原文"重新生成后双向断言"改为"改契约即生效，双向断言由两侧测试守着" |
| C-4 | P1（已并入 P1-4） | `settings` 表两套写入口的越权面 |
| C-5 | P2 | `web/lib/copy.billing.ts` 与既有 `web/lib/copy.ts` 的**命名一致性**：仓库现用 `copy.ts` 单文件，新增 `copy.billing.ts` 是合理拆分，但需在 `copy.ts` 里 re-export 以免两处文案漂移 |
| C-6 | **通过** | `quota_ledger` 无 `reason` 的 `CheckConstraint`（E-R5）⇒ 新增 `plan_grant`/`credit_purchase` 不需重建表，符合"不改既有表"的纪律 |
| C-7 | P1（已并入 P1-6） | `test_audit.py` 的双重约束（数量 + 逐动作触发） |
| C-8 | **通过** | 错误码沿用 `errors.py` 的 `AppError` 子类 + 稳定码纪律；`notify` 走 `PlainTextResponse` 是**有意的**例外（Zpay 判据），已在 §28.2.4-D 说明 |
| C-9 | P2 | `api/app/schemas/billing.py` 新增 11 个模型，超过 CLAUDE.md"单文件 800 行"的隐忧：需在实现时按用户侧/后台侧拆两个文件 |
| C-10 | **通过** | CSRF：E-R15 证明无 `Origin` 的请求本就放行，故"notify 进豁免集合"是**冗余但无害**的；仍在 §28.2.4-D 保留该说明，避免实现者误以为要改 `check_origin` 主逻辑 |

### D. 规模适当性（是否过度设计 / 是否规格不足）

| ID | 严重度 | 结论 |
| --- | --- | --- |
| S-1 | **通过** | **不过度**：4 张表是"套餐 / 订阅 / 订单 / 事件"的最小闭包，事件表是幂等与对账的**唯一**可靠载体，去掉它就只能靠 `order.status` 先读后写 —— 那才是真正的事故源 |
| S-2 | P2 | **略欠**：36 条 AC 覆盖到位，但缺 3 条关键负向断言（`sync` 与 notify 并发、`credit` 次日回落、admin 不得持 root 权限），已在 P1-9 / P1-12 / P1-10 中补入并用 AC-307b / AC-311b / AC-328b/c 编号 |
| S-3 | **通过** | 明确"不做"的 6 项（§28.9）边界清楚，且退款只标记不打款是**正确的规模判断**（2 vCPU 单机不做资金自动操作） |
| S-4 | P2 | 前端 18 个新文件偏多，但 `web/components/billing/` 一目录 + 单文件 < 300 行的拆法符合既有 `admin/` 的组织方式，可接受 |
| S-5 | **通过** | D-28-12"不引入任何新依赖"在 P1-13 修正后仍然成立（`<img>` 展示二维码不需要库），且比 v1 的"自提交表单"更简单 |

---

## 28.0 决策摘要（先看这张表，争议都在这里解决）

| ID | 决策 | 理由（为什么不能反过来） |
| --- | --- | --- |
| **D-28-1** | **钱的唯一表示是"分"（`Integer`）。** 库里、接口里、算术里全是整数分；只有在**写给 Zpay 的 `money` 字段**那一刻才转成 `Decimal` 两位小数字符串 | `0.1 + 0.2 != 0.3` 是浮点常识。价格表里就有 0.1/0.2/0.5 三个值，用 float 存会在对账时出现"差一分"的幽灵 bug，而这类 bug 只在真实支付上暴露 |
| **D-28-2** | **默认 `billing.provider = "mock"`，且 mock 与 zpay 是同一套代码路径上的两条 provider 实现**，不是两套逻辑 | 需求要求"默认模拟、可切真实"。若 mock 走旁路，那么切到 zpay 那天等于上线一份**从未被执行过**的代码。同路径才能让 `pytest` 覆盖真实分支 |
| **D-28-3** | **`provider = "zpay"` 时，`mock-pay` 端点必须硬失败 `403 mock_pay_forbidden`** | 否则切到真实支付后，任何人仍能调 `POST /billing/orders/{id}/mock-pay` 白拿套餐——这是本功能唯一的"免费升级"漏洞，也是**唯一 P0 级风险** |
| **D-28-4** | **"免费版"不落库**：`effective_plan(user)` = 该用户 `status='active'` 的订阅对应套餐，否则 `plans.id = 'free'` | 若给每个用户物化一条 free 订阅，就会与"一个用户至多一条 active 订阅"的部分唯一索引打架，并且每次注册都要多写一行无信息量的数据 |
| **D-28-5** | **权益的唯一闸门仍然是 `quota_service.effective_limit()`**，套餐只作为它的**二级优先级**插入，绝不新增第二条判据 | 额度引擎已被 900+ 用例、预留/退还/站点上限/管理员覆盖层层守住。任何"另开一条 if"的实现都会让某条路径绕过退还或站点上限 |
| **D-28-6** | **套餐只影响三件事：每日额度、周期赠送额度、展示。** v1 **不做**按套餐封锁既有功能 | 现状 `free` 用户拥有全部功能（只受额度限制）。若本轮顺手加功能封锁，等于给既有 972+ 条用例与全部前端入口加权，风险远大于收益。见 §28.9-② |
| **D-28-7** | **支付应用是"订单一次、权益一次"的幂等账本**：`payment_events` 上一行 `event='applied'` 的部分唯一索引就是幂等锁 | Zpay 通知会重试、用户会双击、`sync` 会与 `notify` 并发。幂等必须由**数据库**保证，不能靠 `if order.status != 'paid'` 这种先读后写的竞赛 |
| **D-28-8** | **回跳（`return_url`）只做展示，绝不改状态。** 唯一的状态来源是异步通知或主动查单 | `return_url` 的参数由浏览器带回，可被篡改、可被伪造。把它当支付凭据是最经典的上线事故 |
| **D-28-9** | **网关密钥 `zpay_key` 是 write-only 设置项**：能写、不能读；`GET` 只回 `zpayKeySet` + `zpayKeyMasked` | 项目里已经有血泪先例：§25 的 RV-Y12 就是"脱敏键名表漏了 `recoveryKey`"。密钥进 `settings` 表后，任何一次 `logger.exception` 或后台回显都会泄露，而它泄露 = 别人能伪造到账通知 |
| **D-28-10** | **网关配置权限是 `billing.gateway.manage`，只授予 `root`**；`admin` 有 `admin.billing.manage` 但**看不到密钥** | 需求原文："留给**根管理员**在设置页面中配置"。`admin.settings.manage` 是 admin 级，直接复用会违背需求 |
| **D-28-11** | **订单行快照套餐名与价格**（`plan_snapshot_json`），订阅行快照套餐定义 | 管理员改价后，历史订单与订阅凭证必须仍显示当时的名字与金额，否则账目无法对账、凭证无法作为凭据 |
| **D-28-12** | **不引入任何新依赖** | CLAUDE.md 评审清单第 6 条。收银台不做前端二维码库，而用"跳转 + 复制链接 + 轮询"，把依赖风险换成 3 行代码 |

---

## 28.1 能力与边界

### 28.1.1 一句话架构

新增一个**计费域（billing domain）**，由 5 张表 + 1 个 provider 抽象 + 1 个权益解析器组成；
它**读**既有 `users` / `settings` / `quota_ledger`，**写**自己的 4 张表并**通过既有的 `quota_service.grant()`
等价物**发放周期额度；对外暴露 12 条用户路由、9 条后台路由、2 条网关回调路由（附录 B）。
额度引擎只被插入一个优先级层（D-28-5），前端只新增 4 个页面 + 2 个组件目录。

```
                       ┌──────────────────────────────────────────┐
  浏览器                │  Next.js (web/)                          │
  ──────────────────►  │  /pricing  /billing  /billing/checkout/  │
                       │  /billing/result   /admin/billing        │
                       └───────────────┬──────────────────────────┘
                                       │ fetch（Cookie + CSRF）
                       ┌───────────────▼──────────────────────────┐
                       │  FastAPI (api/app)                       │
                       │  routers/billing.py      （用户侧）       │
                       │  routers/admin_billing.py（后台）         │
                       │  routers/billing_zpay.py （网关回调）      │
                       └───────────────┬──────────────────────────┘
                                       │
        ┌──────────────────────────────┼───────────────────────────────┐
        │                              │                               │
┌───────▼────────┐          ┌──────────▼─────────┐          ┌──────────▼─────────┐
│ services/      │          │ services/          │          │ services/          │
│ billing_       │          │ payment_provider   │          │ billing_           │
│ service.py     │◄────────►│ .py（抽象）        │          │ entitlements.py    │
│ 订单/订阅状态机 │          │  ├ mock_provider   │          │ 权益解析（唯一）    │
│ 幂等应用        │          │  └ zpay_provider   │          │        │           │
└───────┬────────┘          └──────────┬─────────┘          └──────────┬─────────┘
        │                              │                               │
        │ Zpay 网关（HTTPS）            │                               ▼
        │                    ┌─────────▼─────────┐        ┌──────────────────────┐
        └───────────────────►│ zpayz.cn          │        │ quota_service        │
                             └───────────────────┘        │ effective_limit()    │
                                                          │  ① users 覆盖         │
                                                          │  ② 订阅套餐  ← 新增    │
                                                          │  ③ 角色默认           │
                                                          └──────────────────────┘
```

### 28.1.2 套餐目录（迁移种子的出厂值）

价格严格按需求：**0 / 0.1 / 0.2 / 0.5 元** → **0 / 10 / 20 / 50 分**（D-28-1）。
`period_days` 统一 30；额度列沿用既有语义（`-1` 不限、`0` 禁用、`N` 每日 N 次）。

| `plans.id` | 名称 | `tier` | `price_cents` | 每日报告 | 每日深度追问 | 周期赠送（报告 / 追问） | 说明 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `free` | 免费版 | 0 | 0 | 3 | 10 | 0 / 0 | **不落订阅表**（D-28-4），永不下架 |
| `basic` | 基础版 | 1 | **10** | 20 | 50 | 0 / 0 | 入门付费档 |
| `pro` | 高级版 | 2 | **20** | 100 | 200 | 50 / 100 | 前端标「推荐」 |
| `enterprise` | 企业版 | 3 | **50** | -1 不限 | -1 不限 | 0 / 0 | 不限量档 |

> 出厂值与**兜底常量**双写：`api/app/services/billing_plans.py::BUILTIN_PLANS`。
> 迁移只 `INSERT`；若某行被管理员删掉（`is_active=0`），`entitlements` 回落 `BUILTIN_PLANS['free']`，
> 保证"库里没有 free 行"也不会让任何人失去 3 次/日的基础能力。

### 28.1.3 与既有功能的融合点（"订阅与用户 API 调用绑定融合"的唯一清单）

| # | 既有位置（已取证） | 现状 | 本轮变更 | 不变式 |
| --- | --- | --- | --- | --- |
| I-1 | `services/quota_service.py::effective_limit()` | `users.quota_*_limit ?? 角色默认` | **插入第 ② 层**：`users 覆盖 → 订阅套餐 → 角色默认` | `admin`/`root` 无覆盖时不查套餐，仍是 `-1`；套餐对员工无效 |
| I-2 | `services/quota_service.py::_bucket()` | 出参 `{limit,usedToday,bonus,remaining,resetAt,pendingRequest}` | **形状一字不改**（零回归）；套餐信息由新端点返回 | `QuotaStatus` 契约不动 ⇒ `web/lib/types.ts` 与 260 条前端用例不动 |
| I-3 | `services/quota_service.py::grant()` 的 `GRANT_MIN/MAX = -50..50` | 管理员赠送上限 50 | 计费发放**不复用 HTTP 层**，而是新建 `billing_grant()` 内部写入器，**并**把 `plan_grant`/`credit_purchase` 加入 `LEDGER_REASONS` | 幂等由 `ux_quota_purchase_reason` 部分唯一索引保证（§28.4.1-E） |
| I-4 | `services/settings_service.py::get_all/update/validate_field` | 只认 `registrationMode` + `INT_FIELDS` + `BOOL_FIELDS`（`SETTING_FIELDS` 封闭） | 新增 `ENUM_FIELDS` / `STR_FIELDS` / `SECRET_FIELDS` 三张白名单表 | 未登记的键仍 `422 invalid_setting`（默认拒绝不放松；RV-Y8 的教训） |
| I-5 | `contracts/permissions.json` | 四角色 + `service.minus` | 见附录 A 增量：`billing.read`(guest) / `billing.subscribe`(user) / `admin.billing.manage`(admin) / `billing.gateway.manage`(**root**) | `api/tests/test_contract_permissions.py` 与 `web/lib/permissions.ts` **双向断言**必须同步 |
| I-6 | `services/audit_service.py::ACTIONS` | **实测 50 条**，`api/tests/test_audit.py` 硬断言 `== 50` | 增 10 条 → **60**，同一次提交内把断言改成 60 | 词表封闭：新动作必须登记，否则 `audit_service.record` 抛错（这正是护栏） |
| I-7 | `security/policy.py`（474 行，启动期与真实路由**双向**比对） | 每条路由必须登记，否则进程**起不来** | 新增 **28** 条策略行（附录 B），`PENDING_ROUTES` 实测为空（E-R13）⇒ **无需删除残留** | 漏登记 = 启动失败，这是本仓库最好的设计，不要绕过 |
| I-8 | `security/ratelimit.py::RATE_LIMITS` | **17** 个 scope（E-R7 实测） | 新增 6 个 scope → **23**（§28.3.4） | `guest.*` scope 只对 guest 生效的既有语义不变 |
| I-9 | `web/components/admin/SettingsForm.tsx`（561 行，已有 `RegistrationSection` / `RecoverySection` / `WechatGuardSection` / `QuotaSection`） | 四段 | **新增第五段 `BillingSection`（root 专属，按 `usePermissions` 隐藏）** | 复用既有 `saveSuccess` / `dirty` / `normalizeField` 三个内部约定，不另起一套表单基座 |
| I-10 | `web/components/auth/QuotaChip.tsx` / `QuotaRing.tsx` | 显示剩余额度 | 追加套餐徽标（`PlanBadge`），数据源为 `/billing/me` 的 `CachedQuota` 之外的独立 query | 配额查询失败不影响徽标；徽标失败不影响配额显示（两条 query 互不阻塞） |
| I-11 | `main.py::_sweep_loop` | 已跑 `_reconcile_quota_refunds` / `_purge_*` | 增加 `await asyncio.to_thread(billing_service.sweep_once)` | 清扫**必须** `to_thread`：§25 RV-Y14 的教训是同步清扫会直接阻塞事件循环 |
| I-12 | `services/auth_service.register()` | 注册写 `signup_bonus` | **不改**。免费版是隐式的（D-28-4） | 注册路径零改动 ⇒ 注册相关用例零改动 |

---

## 28.2 技术设计

### 28.2.1 分层与依赖方向（必须单向）

```
routers/billing*.py  →  services/billing_service.py  →  models.billing, db, security, quota_service
                     →  services/payment_provider/*   →  （纯函数 + httpx? 不新增依赖，用 urllib/标准库）
                     →  services/billing_entitlements.py → quota_service, settings_service
```

- **routers 只做参数、权限、限速、审计编排**（沿用 `routers/` 的既有纪律）。
- `services/payment_provider/` **不 import** `services/billing_service`（provider 不知道有订单表，只认
  `PaymentIntent` 值对象）⇒ 可以被单测完全脱网驱动。
- HTTP 出站：`zpay_provider` 只用标准库 `urllib.request`（**不引入 httpx 新依赖**，D-28-12；
  仓库里 `market_data` 已用同思路）。超时 10 s，重试 2 次，指数退避 1 s / 3 s。
- 前端：`web/components/billing/*` → `web/lib/billing.ts`（**组件不直接 fetch**，沿用既有约束）；
  `web/lib/billing.ts` → `web/lib/api.ts` 的 `request` 基座。

### 28.2.2 权益解析：`billing_entitlements.py`（唯一真源）

```python
@dataclass(frozen=True, slots=True)
class Entitlement:
    plan_id: str                 # 'free' 或 plans.id
    plan_name: str
    tier: int
    source: str                  # 'free' | 'purchase' | 'admin_grant'
    status: str                  # 'active' | 'expired' | 'cancelled' | 'none'
    subscription_id: str | None
    period_start: str | None
    period_end: str | None
    days_left: int | None        # 到期前 ≤3 天前端显示提醒条
    daily_report_limit: int      # -1 不限
    daily_deep_ask_limit: int
    features: tuple[str, ...]    # v1 仅供前端展示（D-28-6）
```

公开函数（**全部读库、不缓存**，与 `settings_service` 一致，改设置/改套餐立即生效）：

| 函数 | 契约 |
| --- | --- |
| `active_subscription(db, user_id, now)` | 返回 `status='active'` 且 `period_end > now` 的行；**已过期但未被清扫的行按过期处理**（惰性判定是真相，清扫只是卫生） |
| `for_user(db, user_id)` | 组装 `Entitlement`；无订阅 → `free`（D-28-4）；订阅指向的套餐被删 → `free` 并在 `logger.warning` 留痕 |
| `for_principal(db, principal)` | `kind != 'user'`（guest/service/system）→ `free` 视图，不查库（省一次查询） |
| `plan_daily_limit(db, user_id, resource)` | **只被 `quota_service.effective_limit` 调用**；返回套餐值，无订阅则 `None` |

**`effective_limit` 的改写（逐行照抄）**：

```python
def effective_limit(db, user_id, resource) -> int:
    _check_resource(resource)
    row = db.execute(
        select(User.role, User.quota_daily_limit, User.quota_deep_daily_limit)
        .where(User.id == user_id)
    ).one_or_none()
    role, report_override, deep_override = row if row else ("user", None, None)
    override = deep_override if resource == "deep_ask" else report_override
    if override is not None:                       # ① 管理员逐人覆盖 —— 最高
        return int(override)
    if role in ("admin", "root"):                  # ② 员工短路 —— 永远不查套餐
        return -1
    plan_limit = billing_entitlements.plan_daily_limit(db, user_id, resource)  # ③ 套餐 ← 新增
    if plan_limit is not None:
        return int(plan_limit)
    return settings_service.default_daily(db, resource)  # ④ 全站默认
```

> **★v2（P1-1）三层语义必须写死，避免实现者把套餐层写成最高优先级**：
> **① 逐人覆盖 > ② 员工短路 > ③ 套餐 > ④ 全站默认**。
> 两条容易读错的边界，一并钉住：
> - **员工（`admin`/`root`）永远不看套餐，有没有 ① 覆盖都一样** —— ② 是"角色短路"，
>   不是"角色默认"；`plan_daily_limit` 在员工的任何路径上都**不得**被调用。
>   这样 AC-322（admin 持 `pro` 仍 `-1`）与 AC-321（管理员覆盖优先）才不会互相打架。
> - **套餐层只在 `role == 'user'` 且无 ① 覆盖时生效**；`guest`/`service` 根本走不到这里
>   （`constrained_user_id()` 对它们返回 `None`，`precheck` 直接 return，见 E-R1）。

> **循环依赖警告（★v2 修正，P1-2）**：v1 只说"在 `effective_limit` 内延迟导入
> `billing_entitlements`"—— 方向对，但**不够**。真正的约束是**反方向也不许有 import**：
> `billing_entitlements` **不得** import `quota_service`（哪怕函数体内延迟导入也不行，
> 否则 `quota_service.effective_limit → billing_entitlements → quota_service` 在**首次运行**
> 时仍会绕回来）。它需要的额度资源常量在 **`models/quota.py`**（`QUOTA_RESOURCES` /
> `QUOTA_SOURCES` / `LEDGER_REASONS`），那是叶子模块，import 它零风险。
>
> 一句话记法：**`billing_entitlements` 只 import `models/*` 与 `settings_service`；
> `quota_service → billing_entitlements` 这条箭头是单向且唯一的。**
> 实现时在 `billing_entitlements` 模块头部写一行注释锁住它，评审时一眼可见。

### 28.2.3 下单与模拟支付时序

```
用户            FE                      API                        DB
 │  选套餐       │                        │                          │
 ├─────────────► │ POST /billing/orders   │                          │
 │               ├───────────────────────►│ ① 权限 billing.subscribe  │
 │               │                        │ ② 套餐存在且 is_active    │
 │               │                        │ ③ billing.orders_enabled │
 │               │                        │ ④ amount = plan 快照价    │
 │               │                        │ ⑤ INSERT order(created)  │
 │               │                        │ ⑥ INSERT event(created)  │
 │               │                        │    provider=mock?        │
 │               │                        │    → mock ：返回 payUrl   │
 │               │                        │    → zpay ：返回签名字段   │
 │               │◄───────────────────────┤                          │
 │  跳转收银台    │                        │                          │
 ├─────────────► │ POST /orders/{id}/mock-pay                        │
 │               │  （provider 仍为 mock？否则 403 mock_pay_forbidden）│
 │               ├───────────────────────►│ BEGIN                    │
 │               │                        │ INSERT event('applied')  │
 │               │                        │   ON CONFLICT DO NOTHING │
 │               │                        │ rowcount==0 ⇒ 重复，回滚  │
 │               │                        │ UPDATE order → paid      │
 │               │                        │ UPSERT subscription      │
 │               │                        │ INSERT quota_ledger × N  │
 │               │                        │ COMMIT                   │
 │               │◄───────────────────────┤ EntitlementOut           │
 │  订阅中心刷新  │                        │                          │
```

### 28.2.4 Zpay 适配层（`services/payment_provider/zpay_provider.py`）

> **★v2 更正（P0-1）**：v1 原文写"仓库内**没有** ZPAY skill（已用 `skill_find` 双关键词确认）"
> —— 该自述**错误**。实测仓库内有 `z-pay-install`（`~/.aragon-agent/skills/z-pay-install`，
> 本轮 `skill_find "zpay payment 易支付 支付"` 一次命中）。**本节的协议以该 SKILL 为准**，
> 凡与 v1 冲突处均已改正并标注 `★v2`。**所有字段名与签名规则集中在 `ZPAY_CONTRACT` 常量里**，
> 若实际商户文档有差异，只改这一个常量块，不动业务代码。
>
> **v1 → v2 的四处实质差异（逐条已落到下方 A–G）**：
> ① 主路径是 **`mapi.php`（POST form-data，返回 `qr_code`/`img`/`payurl`）**，`submit.php` 只是页面跳转兜底；
> ② `mapi.php` **必填 `clientip`**，且 **`return_url` 不属于 mapi.php**（只有 `submit.php` 接受）；
> ③ 查单 `api.php?act=order` **用 `key` 参数直接鉴权、不走签名**，返回 `status` 是**整数 `1/0`**；
> ④ 异步通知的规范方法是 **GET**（兼容 POST 即可，但不要反过来假设）。

**A. 签约参数（后台可配，见 §28.4.3）**

| 设置键 | 说明 | 出厂默认 |
| --- | --- | --- |
| `billing.provider` | `mock` \| `zpay` | **`mock`**（D-28-2） |
| `billing.zpay_gateway` | 网关根地址 | `https://zpayz.cn` |
| `billing.zpay_pid` | 商户 ID | 空（空则**禁止**下真单） |
| `billing.zpay_key` | 商户密钥（**write-only**，D-28-9） | 空 |
| `billing.zpay_pay_alipay` / `_wxpay` | 允许的支付方式 | 均 `1` |
| `billing.orders_enabled` | 下单总开关（紧急熔断） | `1` |

**B. 提交（★v2 重写：`mapi.php` 为主、`submit.php` 为兜底）**

**B-1 主路径 `POST {gateway}/mapi.php`（`multipart/form-data`，**不是** JSON 体）**

| 字段 | 值 | 备注 |
| --- | --- | --- |
| `pid` | `billing.zpay_pid` | |
| `type` | `alipay` \| `wxpay` | |
| `out_trade_no` | 我方订单号（§28.2.5） | **≤ 32 字符**（SKILL 限制） |
| `notify_url` | `{PUBLIC_BASE_URL}/api/v1/billing/zpay/notify` | **不得带 query 参数**（SKILL 限制） |
| `name` | 套餐名快照 | **截断 64 字节**；中文按 UTF-8 **字节**截断，不可按字符截断（否则乱码） |
| `money` | `Decimal(price_cents) / 100`，`quantize("0.01")`，**字符串** | D-28-1 |
| `clientip` | **★v2 必填**：调 `security/ipaddr.py` 取真实客户端 IP | v1 缺此字段 ⇒ 真支付必被网关拒 |
| `device` | `pc` \| `mobile`（按 UA 判） | 可选 |
| `sign` | 见 C | |
| `sign_type` | `MD5` | |

> **★v2**：`mapi.php` **不接受 `return_url`**（那是 `submit.php` 的字段，SKILL 原文
> "return_url is NOT sent to mapi.php"）。v1 把它塞进同一张表是错的 —— 多余字段不报错，
> 但会让人误以为收到回跳就等于到账。回跳到不到账**与状态无关**（D-28-8 已经说了，
> 这里只是补上"协议层面也拿不到"这条硬约束）。
>
> **响应解析（`mapi.php` 返回 JSON）**：成功形如
> `{"code":1,"trade_no":"...","payurl":"...","qr_code":"...","img":"..."}`。
> `code != 1` → `502 payment_gateway_error`（`detail.status` 带远端 `code`/`msg`）。
> 三者按 **`img` → `qr_code` → `payurl`** 优先级取用（见 §28.2.8 收银台三态）。

**B-2 兜底 `POST {gateway}/submit.php`（`application/x-www-form-urlencoded`，整页跳转）**

字段与 B-1 相同，**去掉 `clientip`**、**加上 `return_url`**：
`{PUBLIC_BASE_URL}/api/v1/billing/zpay/return`。仅当 `mapi.php` 返回
`payurl` 且前端判定为移动端/微信内置浏览器时使用（`submit.php` 是页面跳转模式，无需前端渲染二维码）。

**C. 签名算法（唯一实现，`_sign(params)`）**

1. 丢弃 `sign`、`sign_type`、**空值**（`None` / `""` / `undefined`）；
2. 按 **ASCII 升序** 拼 `k=v&k=v`（**不做 URL 编码**再拼，这是最常见的错法）；
3. `MD5(拼串 + key)` → **小写** 32 位 hex。

> **验证时必须**：把收到的 hex **转小写**再 `hmac.compare_digest`（不要用 `==`，不要用
> `hashlib` 比较，避免时序侧信道；这也是仓库 `security/recovery.py` 的既有做法）。
> 两侧长度不等时**先比长度**再 `compare_digest`（`compare_digest` 对不等长会直接返回
> `False`，但先判长度能让"签名缺失"与"签名错误"在日志里可区分）。

**D. 异步通知（`/api/v1/billing/zpay/notify`）**

- **★v2 规范方法是 GET**（SKILL 原文："ZPay/EPayAPI sends callback data as GET query
  parameters … ensure your callback handler exports a GET handler"）。**同时接受 POST**
  只为容错 —— 但**不要**像 v1 那样把它写成"两种方法都要接受"而含糊了主次：
  测试夹具（`api/tests/fixtures/fake_zpay.py`）默认用 **GET**，POST 单独一个用例。
- **无 Cookie、无 CSRF**：该路由在 `policy.py` 登记为 `public` 并配 `billing.notify` 限速。
  **★v2 更正**：**不需要**改 `security/csrf.py` —— 实测 `check_origin()` 对**无 `Origin` 头**
  的请求直接放行（`if origin is None: return`），服务器之间调用不带 `Origin`。
  v1 要求"加进 CSRF 豁免集合"是**冗余**的；`csrf.py` 因此**从修改文件清单中删除**
  （见 §28.5.2 的修订），少改一个安全模块就少一份回归风险。
- 校验顺序（任一失败 → 记 `payment_events(event='notified', sign_ok=0)`，返回纯文本 `fail`，**HTTP 200**）：
  1. `pid == billing.zpay_pid`；
  2. 重算 `sign` 与收到的 `sign`（小写化）相等；
  3. `trade_status == "TRADE_SUCCESS"`（★注意：**这是通知里的字段**，查单接口用的是整数 `status`，两者不可混用）；
  4. 按 `out_trade_no` 找到订单，且 `order.status in ('created','pending')`（已是 `paid` → **直接回 `success`**，幂等）；
  5. `money` 解析为分（`Decimal * 100 → int`，**禁止** `float`）**严格等于** `order.amount_cents`；
  6. 应用（§28.2.5）。
- **必须 5 秒内响应**（SKILL 明示），否则网关判失败并重试。因此第 6 步之外的所有 DB 动作
  都要短；重活（发额度）已由 `apply_payment` 同步完成，实测应远低于 5 s。
- 网关重试序列（SKILL 原文）：`0/15/15/30/180/1800/1800/1800/1800/3600` 秒 ⇒
  幂等锁（§28.2.5）是**必需**项而不是优化项。首条与第二条相隔 15 s 说明"连击"是常态。
- 成功回**纯文本 `success`**（**不是 JSON**）。这是 Zpay 的判据：不回 `success` 它会一直重试。
  因此这条路由的 `response_class=PlainTextResponse`，**不走**全局错误信封。
- 失败日志**不得**包含 `key` / `sign` 原值（D-28-9 + `logging.RedactFilter` 增量）。

**E. 同步回跳（`GET /api/v1/billing/zpay/return`）**

只做 302：`→ {PUBLIC_BASE_URL}/billing/result?outTradeNo={out_trade_no}`。
**不改任何状态**（D-28-8）。即使 `return` 完全丢失，`notify` 仍会到达；两者都丢，还有 F。
**★v2**：只有 `submit.php` 这条兜底路径会产生回跳，`mapi.php` 主路径压根没有它 ——
所以 `billing/result` 页**必须**既能"从回跳进来"，也能"从收银台轮询进来"，两者共用只读视图。

**F. 主动查单（对账，解决"付了钱但没到账"这个第一大客诉）**

`zpay_provider.query(out_trade_no)` → `GET {gateway}/api.php?act=order&pid=&key=&out_trade_no=`
**★v2**：该接口**用 `key` 参数直接鉴权，不走 MD5 签名**（SKILL 原文："authenticates via the
`key` parameter directly (not via MD5 signature)"）。因此：

- `key` **只能出现在服务端出站请求里**，绝不进任何日志、错误 `detail` 或前端响应；
  出站 URL 在 `logger.debug` 之前必须脱敏（`RedactFilter` 已覆盖 `zpay_key=`）。
- 返回的 `status` 是**整数**（`1` = 已付，`0` = 未付）。解析时必须**同时**兼容字符串 `"1"`
  （`str(...).strip() == "1"`），不要写成 `data["status"] is True`。
- 命中后**不另写一套应用逻辑**：把 `query()` 的 `money` 转成 `paid_cents` 后调
  **同一个** `apply_payment(...)`（见 §28.2.5），与 notify 共享幂等锁 —— 这是"付了钱但没到账"
  能被安全修补的唯一前提。
- **并发互斥（P1-12）**：`sync` / `sweep` / `admin mark-paid` / `notify` 四条路径**全部**
  经 `apply_payment`，而 `apply_payment` **先取 `_stripe(user_id)`**（复用
  `quota_service._stripe`）。单 worker 不变量让进程内条带锁足够。

两个入口触发它：

1. 用户点收银台的「我已完成支付」（`POST /billing/orders/{id}/sync`，仅订单归属人）；
2. `sweep_once()` 对 `status='pending'` 且 `created_at < now-5min` 的订单每小时查一次（上限 50 单）。

### 28.2.5 订单号与支付应用（幂等）

**订单号**：`AT` + `%Y%m%d%H%M%S`（UTC）+ 6 位随机 hex → 长度 22，字符集 `[A-Z0-9]`。
唯一性由 `ux_payment_out_trade_no` **数据库**保证；冲突重试 3 次，仍冲突 → `500`（概率约 1/1600 万）。

**`apply_payment(db, order, *, provider_trade_no, paid_cents, at, source)`** —— 唯一写权益的地方：

```python
# 调用方已校验签名与金额，本函数只负责"恰好一次"
def apply_payment(db, order, *, provider_trade_no, paid_cents, at, source) -> ApplyResult:
    with _stripe(order.user_id):          # ★v2(P1-12)：单用户串行，与 notify/sync/sweep 共用
        applied = db.execute(
            insert_ignore(db)(PaymentEvent).values(
                order_id=order.id, out_trade_no=order.out_trade_no,
                event="applied", sign_ok=1, amount_cents=paid_cents,
                provider_trade_no=provider_trade_no, note=source,
                created_at=iso(at),
            ).on_conflict_do_nothing()
        ).rowcount
        if not applied:                   # 幂等锁：第二个人到这里就是空操作
            # ★v2(P1-7)：**不 rollback**。调用方在**本事务之前**已用独立事务写过
            # `event='notified'`；这里一旦 rollback，会把那条留痕一起抹掉。
            # 而且 rollback 会连带丢弃调用方在同一会话里已 flush 的其他行。
            db.flush()                    # 让冲突后的会话状态干净即可
            return ApplyResult(duplicate=True, order=order)
        order.status = "paid"; order.paid_at = iso(at)
        order.provider_trade_no = provider_trade_no
        order.paid_cents = paid_cents
        if order.kind in ("subscribe", "renew"):
            sub = _upsert_subscription(db, order, at)     # 见 28.2.6
            _grant_period_credits(db, order, sub, at)     # 周期赠送（§28.4.1-E，source='daily'）
        else:                                             # "credit" 充值
            _grant_credits(db, order, at)                  # source='bonus'（§28.4.1-E）
        db.commit()
        return ApplyResult(duplicate=False, order=order)
```

> **★v2（P1-7）事务边界是本设计最容易写错的一处，三条规则必须同时满足**：
>
> 1. **`notified` 事件必须在应用事务之外先落库并提交**。校验失败（验签错、金额不符）时
>    也要留痕 —— 若与应用同事务，成功的那些会被应用事务的 `commit` 顺带提交（无害），
>    但**重复回调**那一支会把它回滚掉（有害）。所以：`record_notified(...)` → `db.commit()`
>    → 再 `begin` 应用事务。
> 2. **重复分支只 `flush()`，绝不 `rollback()`**（上码已标）。v1 的 `db.rollback()` 会让
>    "第 2 次 notify 的留痕丢失" —— 而这恰恰是排查重复回调的唯一证据。
> 3. **`order.paid_cents` 必须写入**。v1 的函数签名收了 `paid_cents` 却没有落到
>    `payment_orders.paid_cents`（列已存在，见 §28.4.1-C"实收，供对账差异排查"）。
>    漏写会让对账时永远看不出"报单金额与实收不一致"的那批单。
>
> 关于幂等索引本身（下一条 SQL）无需改动：`ON CONFLICT DO NOTHING` + `rowcount` 仍是
> 判定"谁是第一个"的唯一可靠手段，比 `if order.status != 'paid'` 的读后写安全。

`insert_ignore` 与 `quota_service._insert_ignore` 同构（SQLite/PG 两方言，`ON CONFLICT DO NOTHING`），
**复用那段惯用法而不是另写一份**（差异仅在目标表）。

幂等索引（**这是整个设计的锁**）：

```sql
CREATE UNIQUE INDEX ux_payment_event_applied ON payment_events(out_trade_no)
  WHERE event = 'applied';
```

### 28.2.6 订阅状态机与周期运算

**状态集**：`pending`（管理员预建待生效）· `active` · `expired` · `cancelled` · `superseded`。
**迁移**（只允许这些边）：

| 从 | 到 | 触发者 | 副作用 |
| --- | --- | --- | --- |
| — | `active` | `apply_payment`（首订）/ 管理员 `POST` | 写 `period_start=now`, `period_end=now+period_days` |
| `active` | `active` | `apply_payment`（同套餐续费） | `period_end += period_days`（**从旧 end 叠加**，不从 now，否则用户会"丢"剩余天数） |
| `active` | `superseded` | `apply_payment`（换套餐） | 立即失去权益；**不退款**（§28.9） |
| `active` | `cancelled` | 用户自助取消 / 管理员删除 | 立即失去权益 |
| `active` | `expired` | `sweep_once` 或惰性判定 | 无写入，仅状态 |
| `expired`/`cancelled`/`superseded` | `active` | 管理员 `PATCH` 复活 | 重设 `period_end` |

**"一个用户至多一条 active"** 由部分唯一索引保证：

```sql
CREATE UNIQUE INDEX ux_subscription_active ON subscriptions(user_id)
  WHERE status = 'active';
```

换套餐的事务顺序 **必须**是：先 `UPDATE 旧 → superseded` + `flush()`，再 `INSERT 新`。
反过来会撞唯一索引（与 §25 RV-Y10 的 `ux_reports_latest` 交接坑完全同构，直接照抄那条处置）。

> **★v2（P1-8）两个判定必须先于"supersede"执行，否则 AC-324/325 无法成立**：
>
> **① 同套餐 = 续费，不是换套餐。** 换套餐端点收到 `planId == 当前 active 套餐` 时，
> 走 **`kind='renew'`** 路径（`period_end += period_days`），**不得**走 supersede。
> 理由：用户在 UI 上点两次"升级"、或从 `/pricing` 与 `/billing` 两处各点一次，
> 若每次都 supersede 旧行、新开一行，`period_end` 会从 `now` 重新起算 ——
> 用户**丢掉整个剩余周期**。这与"不退款"叠加就是纯粹的资损。
>
> **② `period_end` 从 `period_start` 起算，不是从 `now` 起算**（首订除外）。
> 首订：`period_start = now`，`period_end = now + period_days`。
> 续费：`period_end = 旧 period_end + period_days`（`period_start` **不变**）。
> 这样 AC-324 的断言才能写成一行可判定的等式：
> `period_end_new - period_end_old == period_days 天`（误差为 0，因为都是 `23:59:59` 边界）。
>
> **③ `superseded` 只在"换到不同套餐"时发生**，且**立即失效**、**不退款**（§28.9-1）。
> 此时新行的 `period_start = now`（新的周期从头开始），`period_end = now + period_days`。
> 也就是说：换套餐**会重置周期起点**，续费**不会** —— 这个不对称是有意的，
> 它保证"换档 = 重新开始一个完整周期"，用户可以预期。

**并发**：`apply_payment` 前对 `user_id` 取进程内条带锁 `_stripe(user_id)`（复用 `quota_service._stripe`
的同一算法：`zlib.crc32(uid) % 64`），保证同一用户的两笔支付串行。单 worker 不变量让进程内锁足够
（`main.assert_single_worker()` 守着）。

**周期边界用 `QUOTA_TZ`**（既有设置）：`period_end` = 第 N 天的 `23:59:59` 本地时间，
使"额度日"与"订阅日"翻页时刻一致，避免用户在 00:00 看到"套餐已过期但额度还没重置"。

### 28.2.7 清扫与对账（`billing_service.sweep_once()`）

由 `main._sweep_loop` 经 `asyncio.to_thread` 调用（I-11），每 60 s 一次，每步独立提交、批量上限 200：

1. **过期订单**：`status IN ('created','pending')` 且 `expires_at <= now` → `expired`（`expires_at = created + 30 min`）。
2. **到期订阅**：`status='active'` 且 `period_end <= now` → `expired`。
3. **漏单补偿**：`status='pending'` 且 `created_at < now-5min` → provider 的 `query()`，命中则 `apply_payment`。
4. **孤儿兜底**：`paid` 但没有 `applied` 事件的订单（理论上不可能）→ 补应用 + `logger.error` 报警。

全部幂等，重复执行无副作用。**不得**在事件循环线程上同步执行（RV-Y14 教训）。

### 28.2.8 前台交互设计（`/pricing`、`/billing`、收银台、结果页）

设计语言沿用既有三栏体系：Tailwind 4 token、Radix 原语、`web/components/ui/*`、深浅色主题、
`tabular-nums` 对齐金额、`AdminPrimitives` 的卡片密度。

**1. `/pricing`（公开，游客可看）**
四张套餐卡（`free` 不显示"立即订阅"，显示"当前默认"）；`pro` 标「推荐」角标；
卡片含：名称、`¥0.10 / 月`、6 条权益要点、CTA。
CTA 行为：未登录 → 打开 `AuthDialog`（`next=/billing`）；已登录 → `POST /billing/orders` 后跳收银台。
下方一张**对照表**（额度 / 周期赠送 / 支持），移动端横向滚动的既有模式。

**2. `/billing`（订阅中心，`RequireAuth`）**
- 顶部「当前套餐」卡：`PlanBadge` + 状态胶囊（生效中 / 已到期 / 已取消）+ `daysLeft` 进度条
  （`period_start → period_end` 的百分比）+ 剩余额度（复用 `QuotaChip`）+ 三个动作：
  「续费」「升级/更换套餐」「取消订阅」。
- **订阅凭证卡（需求"凭证"的落点）**：只读但可复制，含
  `订阅号 / 套餐 / 周期 / 金额（分 → ¥）/ 支付方式 / 订单号 / 签发时间 / 状态 / 校验码`
  校验码 = `sha256(subscription_id + period_end)` 前 12 位，供客服核对。
  右上角「打印 / 存为 PDF」走浏览器 `window.print()` + 专用 `@media print` 样式（**不引入 PDF 依赖**）。
- 订单历史表：`出单时间 / 类型 / 套餐 / 金额 / 状态 / 操作（查看凭证 / 继续支付 / 查单）`，
  游标分页（复用 `AdminPrimitives` 的 `TableSkeleton` 与既有 `before` 游标约定）。
- 到期提醒条：`daysLeft <= 3` 时顶部 amber 提示「套餐将于 X 天后到期」。

**3. `/billing/checkout/[outTradeNo]`（收银台）**
- 左：订单摘要（套餐、周期、金额、订单号、剩余支付时限倒计时）。
- 右：支付方式（`alipay` / `wxpay` 分段控件，仅显示后台开启的方式）。
- **mock 模式必须"不可能被误认为真支付"**：整页顶部固定 amber 横幅
  「**模拟支付模式** — 不会产生任何真实扣款，点击下方按钮即可完成订阅」，
  并且「确认支付」按钮文案为「**模拟支付（不扣款）**」，颜色用 `warning` 而非 `primary`。
  这条既是 UX 安全，也是需求 D-28-2 的可见证据。
- **zpay 模式（★v2/P1-13 改为三态，按 provider 返回值选，不再是单一的"跳转"）**：
  | 网关返回 | 收银台呈现 | 说明 |
  | --- | --- | --- |
  | 有 `img` | `<img src={img}>` 直显**二维码** + 下方「我已完成支付」 | **主路径**。零依赖，仓库禁止引二维码库，但展示远端图片不需要库 |
  | 无 `img`、有 `qr_code` | 同上（`qr_code` 转为 data URL 或直接用其内容） | 兼容网关版本差异 |
  | 只有 `payurl` | 显示可点击链接 + 「复制支付链接」+ 「我已完成支付」 | 兜底 |
  | 移动端 / 微信内置浏览器 | 用 `<form method="post">` 提交到 `submit.php`（§28.2.4-B-2）整页跳转 | **★v1 只在桌面设计"跳转"，而本项目有 §27 微信拦截逻辑，说明微信是真实流量；微信内跳转会被拦，必须改用页面跳转模式并给"在浏览器中打开"引导** |
- 无论哪一态，页面始终显示「**我已完成支付**」（→ `POST /orders/{id}/sync`）与「复制支付链接」。
- 状态轮询：`useOrderStatus(outTradeNo)` 每 2 s 一次，**指数退避到 10 s**，上限 5 min，
  成功后 `router.replace('/billing')` 并 `toast`；`cancelled`/`expired` 显示重试入口。
  离开页面即 `clearInterval`（组件卸载清理，既有 `useGenerationStream` 的写法）。

**4. `/billing/result?outTradeNo=`**
只看结果，**不写状态**（D-28-8）：显示"支付成功，权益已生效"或"尚未确认到账，点击查单"。

**5. 组件清单（`web/components/billing/`，11 个文件，单文件均 < 300 行）**

`PlanCards` · `PlanCompare` · `PlanBadge` · `SubscriptionCard` · `SubscriptionReceipt` ·
`OrderTable` · `OrderStatusPoller`（hook：`useOrderStatus`）· `CheckoutClient` · `MockPayNotice` ·
`UpgradeDialog` · `CancelSubscriptionDialog`。

**★v4 补充（P2-6）：导出被拒不许静默。** 导出是浏览器下载语义，403 不会触发「下载失败」，
用户看到的是点了没反应。所有导出入口（`ReportPanel` / 报告库 / 阅读视图）统一经
`web/lib/billing.ts` 的 `isFeatureDenied(err)` 判定后开 `FeatureUpsellDialog`（指向
`detail.requiredPlanId`）；不接受让 403 静默。

### 28.2.9 后台交互设计（`/admin/billing`，五个页签）

| 页签 | 内容 | 权限 |
| --- | --- | --- |
| **概览** | 4 张卡：今日收入 / 本月收入 / 生效订阅数（按套餐分层）/ 转化率；近 14 天收入折线（复用 `TrendChart`）；待处理：待支付订单数、漏单数 | `admin.billing.manage` |
| **套餐** | 表格 + 内联编辑抽屉：名称 / 价格（元输入、分存储）/ 周期 / 每日额度 / 周期赠送 / 上下架 / 排序。删除时若已被订单或订阅引用 → **软下架**（`is_active=0`）并提示 | `admin.billing.manage` |
| **订阅** | 用户 / 套餐 / 状态 / 周期 / 来源 的筛选表；`新建`（给某用户开某套餐 N 天）/ `编辑`（改套餐、改到期日、复活）/ `取消`；行内跳用户详情 | `admin.billing.manage` |
| **订单** | 状态筛选 + 游标分页；行内操作：`标记已支付`（对账兜底，需二次确认）/ `查单` / `标记已退款`（撤销权益） | `admin.billing.manage` |
| **网关设置** | provider 单选（**模拟支付 / Zpay**）、网关地址、`pid`、密钥（密码框 + "已设置/未设置"徽标，**永不回显**）、支付方式开关、下单总开关；保存后**立即生效**（读库无缓存，AC-199 同义） | **`billing.gateway.manage`（root 专属）** |

`BillingSection` 同时注入 `SettingsForm.tsx` 作为第五段（I-9），两处共用同一 API，
避免"设置页改了不生效、计费页改了生效"的二义性。

**关键交互安全**：切到 `zpay` 而 `pid`/`key` 为空 → 保存时 `422 billing_gateway_incomplete`，
并在页内提示"未配置商户参数无法切换到真实支付"。**不允许**出现"显示已切真、实际下不了单"的半状态。

---

## 28.3 接口设计

### 28.3.1 用户侧（`api/app/routers/billing.py`，前缀 `/api/v1/billing`）

| 方法 | 路径 | 权限 | 限速 | 请求 | 响应 |
| --- | --- | --- | --- | --- | --- |
| GET | `/billing/plans` | `billing.read`（guest 含） | — | — | `{items: PlanOut[]}`（仅 `is_active`，价格由服务端算好） |
| GET | `/billing/me` | `billing.subscribe` | — | — | `EntitlementOut`（§28.2.2 全字段 + `nextPlanEligible`） |
| GET | `/billing/orders` | `billing.subscribe` | — | `limit?`, `before?` | `{items: OrderOut[], nextCursor}` |
| POST | `/billing/orders` | `billing.subscribe` | `billing.order` 10/min | `{planId, kind:"subscribe"\|"renew"\|"credit", payType?}` | `OrderCreatedOut{orderId,outTradeNo,amountCents,payType,mode,submitUrl?,submitFields?:{k:v}}` |
| GET | `/billing/orders/{order_id}` | `billing.subscribe` | — | — | `OrderOut`（含 `applied: bool`） |
| POST | `/billing/orders/{order_id}/mock-pay` | `billing.subscribe` | `billing.mock_pay` 20/min | — | `EntitlementOut`；**provider≠mock ⇒ 403 `mock_pay_forbidden`**（D-28-3） |
| POST | `/billing/orders/{order_id}/sync` | `billing.subscribe` | `billing.sync` 6/min | — | `OrderOut`（内部调 provider.query） |
| POST | `/billing/orders/{order_id}/cancel` | `billing.subscribe` | — | — | `204`（仅 `created`/`pending` 且归属本人） |
| GET | `/billing/orders/{order_id}/receipt` | `billing.subscribe` | — | — | `ReceiptOut`（凭证字段 + `checksum`） |
| POST | `/billing/subscription/cancel` | `billing.subscribe` | — | `{reason?}` | `EntitlementOut` |
| POST | `/billing/subscription/change` | `billing.subscribe` | `billing.order` 10/min | `{planId}` | `OrderCreatedOut`（等价于下换套餐订单，走收银台） |

**`POST /billing/orders` 的服务端硬规则**（顺序即优先级）：

1. `billing.orders_enabled` 为假 → `503 billing_disabled`；
2. `planId` 不存在 / `is_active=0` → `404 plan_not_found`；`free` 不可购买 → `422 plan_not_purchasable`；
3. `kind='renew'` 但无 active 订阅 → `422 nothing_to_renew`；
4. **金额只从库里取**，请求体里没有任何价格字段（客户端传价 = 漏洞，此处签名里干脆不存在）；
5. provider 为 `zpay` 而 `pid`/`key` 缺失 → `503 billing_gateway_incomplete`；
6. 同一用户 5 分钟内已有未支付订单且**同套餐同类型** → 直接返回那张旧单（`reused: true`），
   避免连点产生一堆垃圾订单（用户双击的既有教训，RV-Y17 同构）。

> **★v2（P1-9）`kind='credit'` 的价格与额度来源必须钉死 —— v1 这里是空的。**
> v1 只接受 `planId`，却又允许充电订单 `plan_id` 为 `NULL`，于是"充多少钱、充多少额度"
> 无来源，实现者只能让客户端传额度（正是规则 4 明令禁止的漏洞）。
> **v2 的处置**：`kind='credit'` **同样必须**给 `planId`，且该套餐行必须满足
> `price_cents > 0` 且 `period_grant_report > 0`（或 `period_grant_deep_ask > 0`）。
> 也就是说，**"充值包"与"订阅套餐"共用 `plans` 表**，区别只在 `kind`：
>
> | `kind` | 语义 | 支付后动作 |
> | --- | --- | --- |
> | `subscribe` / `renew` | 买一个**周期** | 建/续订阅 + 周期赠送（`source='daily'`） |
> | `credit` | 买一份**额度包**（不建订阅） | 只写 `quota_ledger`（`source='bonus'`，跨天保留） |
>
> 由此三条硬规则追加：
> - `kind='credit'` 时 `plan.price_cents` 必须 `> 0`，否则 `422 plan_not_purchasable`
>   （`free` 行天然不满足，规则 2 已挡住）；
> - `kind='credit'` 的赠送值取 `period_grant_report` / `period_grant_deep_ask`，
>   **不新建列**（`plans` 已有这两列，见 §28.4.1-A）；
> - `payment_orders.plan_id` 因此**恒非空**，对账时永远能追到价格来源。

### 28.3.2 网关回调（`api/app/routers/billing_zpay.py`，`public`，无 Cookie）

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET/POST | `/billing/zpay/notify` | `PlainTextResponse`；验签 → 应用 → `success` / `fail`（**始终 HTTP 200**） |
| GET | `/billing/zpay/return` | `302` 到前端结果页，**不改状态** |

两条都**必须**在 `policy` 登记为 `public`，并且**不得**出现在任何带 `Depends(principal)` 的路径上。

> **★v2 更正（P2-4 → 见评审记录 E-R15）**：v1 要求"两条都必须进 `csrf` 豁免"，**该要求冗余**。
> 实测 `security/csrf.py::check_origin()` 的第一条规则就是"`Origin` **缺失** → 放行"
> （`if origin is None: return`）。Zpay 服务器发起的通知不带 `Origin` 头，本来就不会被拦。
> 因此 **`api/app/security/csrf.py` 不在本轮修改清单内**（已从 §28.5.2 删除），
> 少改一个安全模块就少一份回归风险。唯一要保证的是：不要给这两条路由挂任何
> 依赖 Cookie/`Origin` 的中间件。

### 28.3.3 后台（`api/app/routers/admin_billing.py`，前缀 `/api/v1/admin/billing`）

| 方法 | 路径 | 权限 | 说明 |
| --- | --- | --- | --- |
| GET | `/admin/billing/overview` | `admin.billing.manage` | 收入 / 订阅分层 / 转化 / 待处理 |
| GET | `/admin/billing/plans` | `admin.billing.manage` | 含下架项 |
| POST | `/admin/billing/plans` | `admin.billing.manage` | 新建（`id` 由服务端按名称 slug 化，冲突 → `409 plan_id_taken`） |
| PATCH | `/admin/billing/plans/{plan_id}` | `admin.billing.manage` | 部分更新；`free` 不可下架/改名/改价 → `422 free_plan_locked` |
| DELETE | `/admin/billing/plans/{plan_id}` | `admin.billing.manage` | 被引用 → 软下架（`204` 语义不变，响应头 `X-Soft-Deleted: 1`） |
| GET | `/admin/billing/subscriptions` | `admin.billing.manage` | `q`/`status`/`planId`/`before` |
| POST | `/admin/billing/subscriptions` | `admin.billing.manage` | `{userId, planId, days?, source:"admin_grant", note?}` |
| PATCH | `/admin/billing/subscriptions/{id}` | `admin.billing.manage` | 改套餐 / 改 `period_end` / 复活 |
| DELETE | `/admin/billing/subscriptions/{id}` | `admin.billing.manage` | 软取消（保留行供审计） |
| GET | `/admin/billing/orders` | `admin.billing.manage` | `status`/`q`/`before` |
| POST | `/admin/billing/orders/{id}/mark-paid` | `admin.billing.manage` | 对账兜底；写 `applied` 事件 + 审计 `billing.order.mark_paid` |
| POST | `/admin/billing/orders/{id}/refund` | `admin.billing.manage` | 标记退款 + **撤销权益** + 审计；**不打款**（§28.9） |
| GET | `/admin/billing/settings` | **`billing.gateway.manage`** | 密钥**只回** `zpayKeySet` / `zpayKeyMasked` |
| PATCH | `/admin/billing/settings` | **`billing.gateway.manage`** | 可写 `zpayKey`；审计只记"轮换"，不记值 |

### 28.3.4 限速增量（`RATE_LIMITS`，I-8）

| scope | `Limit(窗口s, 次数)` | 说明 |
| --- | --- | --- |
| `billing.order` | `(60, 10)` | 下单 |
| `billing.mock_pay` | `(60, 20)` | 模拟支付（双击容忍） |
| `billing.sync` | `(60, 6)` | 主动查单 |
| `billing.notify` | `(60, 120)` | 网关通知（宽松，防 Zpay 重试被挡） |
| `billing.notify_global` | `(60, 600)` | 全站兜底 |
| `billing.admin_write` | `(60, 30)` | 后台写操作 |

> **★v2（P2-1/P2-2）终值 23 个 scope，且通知限速的口径必须写死。**
> 实测现状 `RATE_LIMITS` 为 **17** 个（E-R7，v1 写 16 是旧数），本轮 +6 ⇒ **23**。
> AC 侧只断言"集合大小 = 23 且无重复"，以及六个新键存在。
>
> 通知限速的口径：`billing.notify` 按**客户端 IP** 计数（与既有 `auth.*` 一致）；
> Zpay 重试序列 `0/15/15/30/180/1800×4/3600` 秒在同一 IP 上生成 10 次上下，
> `120/min` 足够且不会误挡。`billing.notify_global` 是全站兜底，
> **不按 `out_trade_no` 去重计数**（若按单号去重，一条被反复重试的坏单会独占预算，
> 反而挡住其他正常单）。

---

## 28.4 数据模型

**★v4（P2-4）**：`RATE_LIMITS` 增量由 6 个变 **7** 个，新增
`billing.pay_params = Limit(60, 20)`。理由：`pay-params` 只读幂等，收银台自愈会在
页面加载 + 每次重试时调用，沿用 `billing.sync` 的 60/6 在多标签页下会误伤真实用户；
20/min 与 `billing.mock_pay` 同量级，既不挡正常重试也挡不住刷。

### 28.4.1 新表（迁移 `0013_billing`，只 `create_table` + `create_index`，**不重建既有表**）

**A. `plans`**

| 列 | 类型 | 约束 / 说明 |
| --- | --- | --- |
| `id` | `String(32)` | PK；slug（`free` / `basic` / `pro` / `enterprise`）。**★v2（P1-11）字符集契约见下方注** |
| `name` | `String(40)` | 显示名 |
| `tier` | `Integer` | `0..3`，排序与"推荐"判定 |
| `price_cents` | `Integer` | **分**（D-28-1）；`CheckConstraint("price_cents >= 0")` |
| `period_days` | `Integer` | `>= 1`，默认 30 |
| `daily_report_limit` | `Integer` | `-1` 不限 / `0` 禁用 / `N` |
| `daily_deep_ask_limit` | `Integer` | 同上 |
| `period_grant_report` | `Integer` | 每周期赠送的报告额度（`quota_ledger`，**`source='daily'`**，见 §28.4.1-E 与 P1-14） |
| `period_grant_deep_ask` | `Integer` | 同上 |
| `features_json` | `Text` | `["..."]`，v1 仅前端展示（D-28-6） |
| `is_active` | `Integer` | bool；`free` 强制 `1` |
| `sort_order` | `Integer` | |
| `created_at` / `updated_at` | `Text` | `db.base.iso()` |

索引：`ux_plans_tier_name`（唯一 `tier` + `name`）、`ix_plans_active_sort`（`is_active`, `sort_order`）。

> **★v2（P1-11）`plans.id` 的字符集契约（必须写死，否则中文套餐名会生成空串或超长 id）**：
> - 正则 `^[a-z0-9][a-z0-9_-]{0,31}$`（1–32，首字符非 `-`/`_`），由 `billing_plans.slugify(name)` 生成：
>   小写 → 非 `[a-z0-9_-]` 折叠为 `-` → 去首尾 `-` → 连续 `-` 合一 → 截断 32。
> - **非 ASCII 名称**（例如整串中文）slug 化后为空 ⇒ 回退 `plan_<6hex>`（`secrets.token_hex(3)`）。
> - slug 冲突 → `409 plan_id_taken`（附录 A 已有）；**不做**自动加后缀，避免"同一个套餐名出现 `-2` 变体"这种后台无法辨认的结果。
> - `free` 是**保留字**：新建套餐时 slug 化结果等于 `free` ⇒ 同 `409`（不是覆盖）。

**B. `subscriptions`**

| 列 | 类型 | 说明 |
| --- | --- | --- |
| `id` | `String(32)` | PK |
| `user_id` | `String(32)` | **无 FK**（与 `quota_ledger` 同纪律：用户被匿名化而非删除，订阅与凭证必须比用户活得久） |
| `plan_id` | `String(32)` | 指向 `plans.id`（无 FK，理由同上） |
| `plan_snapshot_json` | `Text` | **快照**名称/价格/额度（D-28-11） |
| `status` | `String(12)` | `pending`/`active`/`expired`/`cancelled`/`superseded` + `CheckConstraint` |
| `source` | `String(12)` | `purchase`/`admin_grant`/`free`（`free` 只出现在快照语义，不落行） |
| `period_start` / `period_end` | `Text` | ISO（`QUOTA_TZ` 边界，§28.2.6） |
| `order_id` | `String(32)` | 产生它的订单（管理员授予为 `NULL`） |
| `cancelled_at` / `cancel_reason` | `Text` / `String(120)` | |
| `note` | `String(120)` | 管理员备注 |
| `created_at` / `updated_at` | `Text` | |

索引（**两条都是业务不变式，不是性能优化**）：
- `ux_subscription_active`：`user_id` 唯一，`WHERE status='active'`（D-28-4 + §28.2.6）
- `ix_subscription_user_created`：`(user_id, created_at DESC)`
- `ix_subscription_status_end`：`(status, period_end)`（清扫用）

**C. `payment_orders`**

| 列 | 类型 | 说明 |
| --- | --- | --- |
| `id` | `String(32)` | PK（内部 id，前端可见但不可推导） |
| `out_trade_no` | `String(48)` | 我方订单号，**唯一** `ux_payment_out_trade_no` |
| `user_id` | `String(32)` | |
| `plan_id` | `String(32)` | 指向 `plans.id`，**★v2（P1-9）不可为空**：订阅与充值都以套餐行为价格与额度来源 |
| `kind` | `String(10)` | `subscribe`/`renew`/`credit` + `CheckConstraint` |
| `plan_snapshot_json` | `Text` | 下单时的名称与价格（D-28-11） |
| `amount_cents` | `Integer` | `>= 0`；**唯一金额来源** |
| `status` | `String(10)` | `created`/`pending`/`paid`/`failed`/`expired`/`refunded`/`closed` + `CheckConstraint` |
| `provider` | `String(8)` | `mock`/`zpay`（**快照**下单时的通道，供切换后仍能正确处理历史单） |
| `pay_type` | `String(8)` | `alipay`/`wxpay`/`mock` |
| `provider_trade_no` | `String(64)` | Zpay `trade_no` |
| `paid_cents` | `Integer` | 实收（供对账差异排查） |
| `client_ip` | `String(48)` | 已截断的客户端 IP |
| `created_at` / `paid_at` / `expires_at` | `Text` | |

索引：`ux_payment_out_trade_no`（唯一）、`ix_payment_user_created`（`user_id`,`created_at DESC`）、
`ix_payment_status_created`（`status`,`created_at`）、`ix_payment_provider_trade`（`provider_trade_no`）。

**D. `payment_events`**（只追加，与 `audit_log` 同纪律）

| 列 | 类型 | 说明 |
| --- | --- | --- |
| `id` | `Integer` | PK autoincrement |
| `order_id` / `out_trade_no` | `String(32)` / `String(48)` | |
| `event` | `String(12)` | `created`/`notified`/`verified`/`applied`/`duplicate`/`failed`/`expired`/`refunded` |
| `sign_ok` | `Integer` | bool |
| `provider_status` | `String(20)` | 原始状态字符串（`TRADE_SUCCESS` 等） |
| `amount_cents` | `Integer` | 报文中解析出的金额 |
| `provider_trade_no` | `String(64)` | |
| `note` | `String(120)` | `notify` / `sync` / `mock` / `admin` / `sweep` |
| `created_at` | `Text` | |

索引：**`ux_payment_event_applied`（唯一，`out_trade_no`，`WHERE event='applied'`）——幂等锁**
（§28.2.5）；`ix_payment_event_order`（`order_id`,`id`）。

**E. `quota_ledger` 增量（不改表结构，只加索引与枚举值）**

- `LEDGER_REASONS` 追加：`plan_grant`、`credit_purchase`。
- 新列**不加**（`reason` 是 `String(20)`，`credit_purchase` 15 字符放得下；`quota` 表**没有** `reason` 的
  `CheckConstraint`——已取证 `models/quota.py` 只约束 `resource` 与 `source` ⇒ **无需重建表**）。
- 新部分唯一索引（防重复发放）：

```sql
CREATE UNIQUE INDEX ux_quota_purchase_reason ON quota_ledger(ref_id, reason)
  WHERE reason IN ('plan_grant','credit_purchase');
```

- `resource` 的 `CheckConstraint` 仍是 `('report','deep_ask')`（不改）；"充值"实现为
  **两条** `quota_ledger` 行（report 与 deep_ask 各一条），而不是新增资源类型——
  这样 `_balance()` / `_remaining()` / 全部既有路径**零改动**就能看到充值额度。

> **★v2（P1-14）`source` 的选择是本节最容易写错的一行，两条规则必须分开**：
>
> | 场景 | `reason` | `source` | 为什么 |
> | --- | --- | --- | --- |
> | **充值**（买断额度） | `credit_purchase` | **`bonus`** | 买来的额度**应当**跨天持久、永不过期。`bonus` 是**全时段累计池**（`_balance()` 对它不做 `day_key` 过滤），正是这个语义 |
> | **周期赠送**（套餐每周期送 N） | `plan_grant` | **`daily`**（`delta=+N`） | 写 `bonus` 会**与上一周期的余量累加且永不过期**：续费 12 次后手里攒 12×N 份，等于把"按月订阅"变成"永久囤积"，套餐的周期定价模型直接失效 |
>
> 补充说明两处容易踩的实现细节：
> 1. **`source='daily'` 的正 delta 行是既有引擎支持的写法**（`_balance()` 的 `used_today`
>    就是 `source='daily'` 的负数之和取反，`reconcile_refunds()` 也在写 `delta=+1` 的
>    `source=charge.source` 行，E-R2/E-R6）。因此周期赠送用 `daily` **不需要**改
>    `_balance()` 的任何一行 —— 这也是选择它而不新增 `source` 枚举值的原因。
> 2. **周期赠送的 `day_key` 必须是"发放当天"**（`_today(now)`），不是 `period_end`。
>    因为 `daily` 行的作用域就是它自己那一天；写 `period_end` 会让赠送额在
>    "未来的某一天"才生效，而用户当天看不到。
>
> **与之配套的验收**：AC-307b（连付两个周期，第 2 周期开始时余量仍为单周期值，不累加）
> 与 AC-307c（充一次后跨 3 天余量仍在）。这两条是 P1-14 的可执行判据，缺任一条
> 这个语义错误都会再次溜过去。

### 28.4.2 设置键（`settings` KV 增量，I-4）

| 设置键 | 类型组 | 出厂默认 | 后台字段 |
| --- | --- | --- | --- |
| `billing.provider` | `ENUM_FIELDS`（`mock`/`zpay`） | **`mock`** | `billingProvider` |
| `billing.orders_enabled` | `BOOL_FIELDS` | `1` | `billingOrdersEnabled` |
| `billing.zpay_alipay` | `BOOL_FIELDS` | `1` | `zpayPayAlipay` |
| `billing.zpay_wxpay` | `BOOL_FIELDS` | `1` | `zpayPayWxpay` |
| `billing.zpay_gateway` | `STR_FIELDS`（`max=200`，必须 `http(s)://`） | `https://zpayz.cn` | `zpayGateway` |
| `billing.zpay_pid` | `STR_FIELDS`（`max=64`） | `""` | `zpayPid` |
| `billing.zpay_key` | **`SECRET_FIELDS`（write-only）** | `""` | `zpayKey`（只写） |

`settings_service` 必须新增的机制（照搬 RV-Y8 的处置手法）：

- `ENUM_FIELDS: dict[field, tuple[key, frozenset]]`
- `STR_FIELDS: dict[field, tuple[key, max_len]]`（空串允许 = "未配置"）
- `SECRET_FIELDS: dict[field, key]`：`validate_field` 接受 `str`（`max=128`）；
  **`get_all` 不输出该字段**，只输出 `zpayKeySet: bool` 与 `zpayKeyMasked: str`（`"****" + last4`，
  长度 < 8 时输出 `"****"`）；
- `update()` 对 `SECRET_FIELDS` 的 `changes` 记 `{"from": "set"|"unset", "to": "set"}`，
  **绝不**把值写进 `changes` ⇒ 审计 `detail` 天然不含密钥；
- `logging.RedactFilter` 的两处正则追加 `zpay[_-]?key` / `\bsign\b` / `zpay[_-]?pid`
  （**这是 RV-Y12 的直接复刻：脱敏表漏一个键名就等于明文落盘**）。

> **★v2（P1-3）`update()` 必须给 SECRET 单独一条分支，否则必崩 —— 这是本节唯一会当场报错的地方。**
> 实测现状（E-R8）：`update()` 的脏值判定是 `if before[field] != new_value`，而 `before = get_all(db)`。
> 由于 `get_all()` **故意不输出**密钥字段，`before["zpayKey"]` 直接 `KeyError`。
> 正确写法（伪码，实现照抄）：
>
> ```python
> for field, stored in cleaned.items():
>     if field in SECRET_FIELDS:                  # ← 必须排在通用比对之前
>         key = SECRET_FIELDS[field]
>         if stored == "":                        # 空串 = "保持不变"，不是"清空"
>             continue
>         was_set = bool(settings_service.get_str(db, key, ""))
>         set_str(db, key, stored)
>         changes[field] = {"from": "set" if was_set else "unset", "to": "set"}
>         continue                                # ★绝不回读、绝不进通用比对
>     ...  # 其余分支照旧
> ```
>
> 三条不变量：① **不回读**密钥（回读就多一处泄漏面）；② **空串不改**（前端"留空则保持不变"
> 的文案必须有对应语义，否则管理员改别处字段时会顺手清空密钥）；③ `changes` 只记 `set/unset`。
> 要清空密钥只能显式传一个专用哨兵（v1 不做，写进 §28.9 扩展点）。

> **★v2（P1-4）`billing.*` 键**不得**进 `SETTING_FIELDS` —— 否则存在一条 admin 越权通道。**
> 实测（E-R9）：`/admin/settings` 的 `PATCH` **已存在**且被 `admin.settings.manage` 守护，
> 而 `admin` 角色**持有**该权限。若把 `billing.provider` / `billing.zpay_key` 加进
> `SETTING_FIELDS`（v1 的 `ENUM_FIELDS` / `STR_FIELDS` / `SECRET_FIELDS` 若不显式排除，
> 就会随 `get_all`/`update` 一起被接纳），那么 **`admin` 可以绕开 root 专属的
> `/admin/billing/settings` 直接改支付通道与密钥** —— D-28-10"只授予 root"当场失效。
>
> 因此三处必须同时做：
> 1. `SETTING_FIELDS` **保持** `("registrationMode", *INT_FIELDS, *BOOL_FIELDS)`，
>    **不**把 `billing.*` 拼进去（`billing.*` 只走 §28.3.3 的 root 专属端点）；
> 2. 既有 `PATCH /admin/settings` 的入参校验里**显式拒绝**任何 `billing` 前缀字段 →
>    `422 invalid_setting`（`detail.field` 原样回传，便于排查）；
> 3. AC-328b 断言：`admin` 用 `PATCH /admin/settings {"billingProvider":"zpay"}` → `422`，
>    且库里 `billing.provider` **未被修改**。

### 28.4.3 契约增量

**`contracts/permissions.json`（`version` 保持 `1`：只增词表，不改结构）**

```jsonc
"guest":  [..., "billing.read"],
"user":   ["@guest", ..., "billing.subscribe"],
"admin":  ["@user", ..., "admin.billing.manage"],
"root":   ["@admin", ..., "billing.gateway.manage"],
"service": { "minus": [..., "billing.subscribe", "admin.billing.manage", "billing.gateway.manage"] }
```

> `service` 三项全减：API 令牌泄露**不得**既能订阅又能改网关（与 §4.1 的竞技台处置同构）。

> **★v2（P1-10）三条负向断言必须与矩阵同时落地，否则"root 专属"只是文案。**
> 实测（E-R11）：`service` 的 `inherits` 是 `admin`，`admin` 经 `@user` 继承到 `billing.subscribe`。
> 因此"减掉"必须真的减掉，且必须能被测试看见。三条断言：
>
> | 主体 | 断言 | 为什么会错 |
> | --- | --- | --- |
> | `admin` | **不得**持有 `billing.gateway.manage` | 它只在 `root` 的直挂清单里；`admin` 展开后若出现该串，说明有人误加到 `admin` 或 `@root` |
> | `service` | 展开后**不含** `billing.subscribe` / `admin.billing.manage` / `billing.gateway.manage` 三者 | `service.minus` 漏一项就多一条令牌越权路径 |
> | `guest` | 持有 `billing.read`，**不含** `billing.subscribe` | 定价页必须游客可看，但游客不能下单 |
>
> 这三条写进 `api/tests/test_contract_permissions.py` 与 `web/tests/permissions.test.ts`
> 的**双向**断言（两侧各一份，任一漂移即红），并对应 AC-328b/c 与 AC-331。

**Pydantic / TS 镜像（后端先改，前端同步，方向单一）**

- `api/app/schemas/billing.py`（新）：`PlanOut`、`EntitlementOut`、`OrderOut`、`OrderCreatedOut`、
  `ReceiptOut`、`AdminPlanIn/Patch`、`AdminSubscriptionIn/Patch`、`AdminOrderRow`、
  `BillingOverviewOut`、`BillingSettingsOut/Patch`
- `api/app/schemas/admin.py`：`SettingsOut` **追加** `billingProvider` 等 7 项
  （`zpayKey` 不在出参，只有 `zpayKeySet` / `zpayKeyMasked`）
- `web/lib/types.ts`：镜像上述全部；`web/lib/permissions.ts` 重新生成后**双向断言通过**

---

## 28.5 文件 / 模块变更计划

### 28.5.1 后端新增（14 个文件）

| 文件 | 意图 |
| --- | --- |
| `api/app/models/billing.py` | 4 张表的 ORM：`Plan` / `Subscription` / `PaymentOrder` / `PaymentEvent` + 枚举常量 |
| `api/app/db/migrations/versions/0013_billing.py` | 建 4 表 + 6 索引 + 种子 4 套餐 |
| `api/app/schemas/billing.py` | 全部出参/入参模型 |
| `api/app/services/billing_plans.py` | 套餐读取与校验、`BUILTIN_PLANS` 兜底常量、slug 化 |
| `api/app/services/billing_entitlements.py` | 权益解析（§28.2.2），**唯一**真源 |
| `api/app/services/billing_service.py` | 订单/订阅状态机、`apply_payment`、`sweep_once`、凭证 |
| `api/app/services/billing_grants.py` | 周期赠送与充值写入 `quota_ledger`（幂等，§28.4.1-E） |
| `api/app/services/payment_provider/__init__.py` | `build_provider(db)` 按设置分派（对齐 `agent/build_runner` 的既有风格） |
| `api/app/services/payment_provider/base.py` | `PaymentIntent` / `PaymentResult` / `ProviderError` / `Provider` 协议 |
| `api/app/services/payment_provider/mock_provider.py` | 模拟通道：下单即返回本地收银台 URL，`query()` 恒返回"未支付"（支付动作由显式端点驱动） |
| `api/app/services/payment_provider/zpay_provider.py` | 签名、下单字段、`query()` 查单（§28.2.4） |
| `api/app/routers/billing.py` | 12 条用户路由 |
| `api/app/routers/billing_zpay.py` | notify / return（`PlainTextResponse` + `RedirectResponse`） |
| `api/app/routers/admin_billing.py` | 14 条后台路由 |

### 28.5.2 后端修改（**10 个文件**：v1 的 11 个 − `csrf.py`，理由见下方删除行）

| 文件 | 改动 | 风险 |
| --- | --- | --- |
| `api/app/models/__init__.py` | 导出 4 个新模型（Alembic 与测试建表都靠它） | 漏导出 ⇒ 迁移看不到表 |
| `api/app/models/quota.py` | `LEDGER_REASONS` +2，新增 `ux_quota_purchase_reason` 索引声明 | 与迁移索引必须**同名同谓词** |
| `api/app/services/quota_service.py` | `effective_limit` 插入套餐层（§28.2.2），函数内**延迟导入** `billing_entitlements` | **P1**：优先级写反会让管理员覆盖失效（见 §28.2.2 三层语义） |
| `api/app/services/settings_service.py` | `ENUM_FIELDS` / `STR_FIELDS` / `SECRET_FIELDS` + `get_all`/`update`/`validate_field` 分支；**`SETTING_FIELDS` 不扩**（§28.4.2 P1-4） | **P1**：`get_all` 回显密钥（D-28-9）；SECRET 分支漏写 `before[field]` 会 `KeyError`（P1-3） |
| `api/app/services/audit_service.py` | `ACTIONS` 50 → **60**（+10，见附录 C） | **三处联动**：词表 + `test_audit.py` 的 `== 60` 断言 + 端到端触发场景（P1-6） |
| `api/app/security/policy.py` | **28** 条策略行（附录 B 实为 28 条，含 5 条 GET 复数路由） | 漏一条 ⇒ **进程起不来** |
| `api/app/security/ratelimit.py` | 6 个 scope，终值 **23**（§28.3.4） | — |
| ~~`api/app/security/csrf.py`~~ | ~~notify 路由加入豁免集合~~ → **★v2 删除此行** | 实测无 `Origin` 的请求本就放行（E-R15），改动冗余且有回归风险，**本轮不改** |
| `api/app/logging.py` | `RedactFilter` 两处正则 +3 模式 | **P0 等价**（密钥明文落盘） |
| `api/app/config.py` | `public_base_url`（拼 `notify_url` / `return_url`；**生产必须显式配置**） | 默认空 ⇒ 真支付不可用并给 `503` |
| `api/app/main.py` | 挂 3 个 router；`_sweep_loop` 增 `to_thread(billing_service.sweep_once)` | 同步执行会阻塞事件循环（RV-Y14） |

### 28.5.3 前端新增（18 个文件）

| 文件 | 意图 |
| --- | --- |
| `web/app/pricing/page.tsx` | 定价页（RSC 取套餐，游客可看） |
| `web/app/billing/page.tsx` | 订阅中心（`RequireAuth`） |
| `web/app/billing/checkout/[outTradeNo]/page.tsx` | 收银台 |
| `web/app/billing/result/page.tsx` | 支付结果（读 `searchParams`） |
| `web/app/admin/billing/page.tsx` | 后台计费页 |
| `web/lib/billing.ts` | 用户侧 API 客户端 |
| `web/lib/billingAdmin.ts` | 后台 API 客户端 |
| `web/lib/copy.billing.ts` | 全部文案（含模拟支付横幅，集中管理是既有约定） |
| `web/components/billing/PlanCards.tsx` | 套餐卡 |
| `web/components/billing/PlanCompare.tsx` | 对照表 |
| `web/components/billing/PlanBadge.tsx` | 套餐徽标（工作台/账号页复用） |
| `web/components/billing/SubscriptionCard.tsx` | 当前订阅卡（状态 + 进度 + 三个动作） |
| `web/components/billing/SubscriptionReceipt.tsx` | **订阅凭证**（可复制 + 打印样式） |
| `web/components/billing/OrderTable.tsx` | 订单历史 |
| `web/components/billing/OrderStatusPoller.tsx` | `useOrderStatus` 轮询 hook |
| `web/components/billing/CheckoutClient.tsx` | 收银台主体（mock/zpay 两态） |
| `web/components/billing/MockPayNotice.tsx` | 模拟支付横幅（D-28-2 的可见证据） |
| `web/components/billing/UpgradeDialog.tsx` + `CancelSubscriptionDialog.tsx` | 两个危险/选择型确认框 |

### 28.5.4 前端修改（8 个文件）

`web/components/admin/AdminShell.tsx`（增第五页签，按权限裁剪）· `web/components/admin/keys.ts` ·
`web/components/admin/SettingsForm.tsx`（增 `BillingSection`，root 专属）· `web/lib/types.ts` ·
`web/lib/permissions.ts` · `web/lib/api.admin.ts` · `web/components/auth/QuotaChip.tsx`（`PlanBadge`）·
`web/lib/copy.ts`（导航文案）

### 28.5.5 测试新增（9 个文件）

`api/tests/test_billing_plans.py` · `test_billing_orders.py` · `test_billing_apply.py`（幂等/并发）·
`test_billing_zpay_sign.py`（签名与验签向量）· `test_billing_notify.py`（重放/金额不符/验签失败）·
`test_billing_entitlements.py`（额度融合优先级）· `test_billing_admin.py`（CRUD + 权限）·
`test_billing_settings_secret.py`（密钥不回显 + 审计不含值）·
`web/tests/billing-components.test.tsx` + `web/tests/billing-flow.test.tsx`

---

## 28.6 测试与验收标准

### 28.6.1 判据（先立规矩）

- 后端：`pytest --collect-only` 实测用例数 **不得低于**改动前（CLAUDE.md 原文判据）；
  `ruff check api` 干净；`grep -r "create_all" api/app` 必须为空。
- 前端：`vitest` 全绿；`tsc --noEmit` 干净；`eslint` 干净；
  `node web/scripts/check-bundle.mjs` **首屏 ≤ `DEFAULT_BUDGET_KB`（当前 245 kB gzip）** 不因新页面而超
  （★v2/P1-5：v1 写的 240 已过期；判据一律以脚本常量为准，不在文档里写死数字，避免再次漂移）。
  新页面全部客户端懒加载；**且不得**被 `Header` 等首屏组件静态 import（否则必然进 `[symbol]` 首屏 chunk，
  `MUST_BE_LOADABLE` 那条机判会红）。
- 真实链路：`FAKE_ARAGON` 无关；新增的 Zpay 用**本地假网关**（`api/tests/fixtures/fake_zpay.py`，
  对齐既有 `fake_aragon.py` 的手法）走完整 notify 流程。

### 28.6.2 验收标准（AC-298 ~ AC-333，共 **42** 条：v1 的 36 条 + v2 新增 6 条负向断言）

> 本节只覆盖 v2 的 §28.1–§28.9。**§28.10 的增量验收（AC-334 起）在 §28.10.7**，v4 评审又在其后追加了 AC-334b/c、336b、338b、343b、348a/b、349b、351b/c、361b 共 12 条。

**A. 套餐目录（AC-298~301）**

- **AC-298** 迁移后 `SELECT id, price_cents FROM plans ORDER BY tier` = `free/0, basic/10, pro/20, enterprise/50`。
- **AC-299** `PATCH /admin/billing/plans/free` 改价或下架 → `422 free_plan_locked`，库里不变。
- **AC-300** 删除一个已有订阅引用的套餐 → 行仍在且 `is_active=0`，订阅与凭证的 `plan_snapshot_json` 一字不变。
- **AC-301** 管理员改价后，**历史订单**的 `amount_cents` 与凭证金额不变（快照生效）。

**B. 下单（AC-302~307）**

- **AC-302** 请求体带 `priceCents`/`amount` 字段 → 被**忽略**；落库金额 = 套餐价（服务端唯一来源）。
- **AC-303** `billing.orders_enabled=0` → `503 billing_disabled`；恢复后同请求成功。
- **AC-304** 5 分钟内重复下"同套餐同类型"单 → 返回旧 `outTradeNo` 且 `reused: true`，`payment_orders` 只增 1 行。
- **AC-305** `provider=mock` 下单 → 响应 `mode="mock"` 且**没有** `submitUrl/submitFields`。
- **AC-306** `provider=zpay` 且 `pid`/`key` 为空 → `503 billing_gateway_incomplete`，不产生订单行。
- **AC-307** 下 `kind='credit'` 单 → 支付后 `quota_ledger` 新增**两行**（report + deep_ask，`source='bonus'`）。
- **AC-307b**（★v2/P1-14）**周期赠送不跨周期累加**：`pro` 连付 2 个周期，第 2 周期开始时
  `quota_ledger` 中 `reason='plan_grant'` 的行**各周期独立**且 `source='daily'`；
  第 2 周期的当日可用额度 = `daily_report_limit`（100），**不是** 100+50+50。
- **AC-307c**（★v2/P1-14）**充值跨天保留**：付一次 `kind='credit'` 后把系统时间推到 3 天后，
  `/billing/me` 的 `report.bonus` 仍等于充值值（`source='bonus'` 不过期），
  且此时 `reason='plan_grant'` 的旧行不再贡献额度（`source='daily'` 随 `day_key` 失效）。
- **AC-307d**（★v2/P1-9）`kind='credit'` 且 `planId` 指向 `price_cents=0` 的行 → `422 plan_not_purchasable`；
  `payment_orders.plan_id` **不允许** `NULL`（迁移上有 `NOT NULL`，直接插 `NULL` 报错）。

**C. 模拟支付与 P0 护栏（AC-308~311）**

- **AC-308** `provider=mock` 时 `POST /orders/{id}/mock-pay` → 200，订单 `paid`，订阅 `active`，额度按套餐生效。
- **AC-309** **把 `provider` 改成 `zpay` 后**，对一张 mock 期未付订单调 `mock-pay` → **`403 mock_pay_forbidden`**，
  订单仍 `created`，权益不变（D-28-3 的守门断言，**必测**）。
- **AC-310** 用户 A 对用户 B 的订单调 `mock-pay` / `sync` / `cancel` → `404`（不泄露订单存在性）。
- **AC-311** 同一订单连续 5 次 `mock-pay` → 只有第一次 `applied`；`payment_events` 中 `applied` 恰好 1 行；
  订阅期只增加 1 个周期；`quota_ledger` 的 `plan_grant` 恰好 1 组。
- **AC-311b**（★v2/P1-12）**`sync` 与 `notify` 并发**：同一订单同时用 10 个线程分别打
  `sync` 与 `notify`（假网关回 `status=1`）→ `applied` 仍恰好 1 行、订阅期只增 1 个周期、
  `order.provider_trade_no` 不被后到的路径覆盖（`_stripe` 串行 + 幂等锁双保险）。
- **AC-311c**（★v2/P1-7）**重复回调不丢留痕**：同一 notify 连发 2 次 → 第 2 次虽然
  `applied` 为 0，但 `payment_events` 中 `event='notified'` 有 **2 行**（证明重复分支
  没有 `rollback` 掉调用方的留痕），且 `payment_orders.paid_cents` 已正确写入。

**D. Zpay 协议（AC-312~318）**

- **AC-312** `_sign()` 对固定向量（含中文 `name`、`money="0.10"`）输出与手工计算的 **小写 32 位 hex** 一致；
  且 `sign`/`sign_type`/空值被排除。
- **AC-313** notify 篡改 `money` 为 `"0.01"`（签名随之重算有效）→ 金额校验失败，返回 `fail`，
  订单不变，`payment_events` 记 `event='notified'` + `sign_ok=1`（签名对但金额错，两者必须能区分）。
- **AC-314** notify 签名错误 → 返回 `fail` HTTP 200；日志中**不出现** `key` 与 `sign` 原值（脱敏断言）。
- **AC-315** 同一 notify 重放 3 次 → 三次都返回 `success`，`applied` 仍 1 行（幂等）；HTTP 状态恒 200，
  `Content-Type: text/plain`，body 恰为 `success`（无 JSON 信封）。
- **AC-316** notify 用 **GET** 与 **POST** 各发一次 → 均能正确处理（同一条订单只应用一次）。
- **AC-317** `/billing/zpay/return` 带伪造参数 → 只 302，订单状态不变（D-28-8）。
- **AC-318** `POST /orders/{id}/sync` 时假网关回 `status=1, money=订单金额` → 订单 `paid`；
  回 `money` 不符 → 不应用且 `payment_events` 留痕。

**E. 权益与额度融合（AC-319~323）**

- **AC-319** 无订阅用户（`role=user`）→ `effective_limit` = 全站默认（3/10），与改动前**完全一致**。
- **AC-320** `basic` 生效中 → `effective_limit` = 20/50；`/billing/me` 的 `planId="basic"`、`daysLeft>0`。
- **AC-321** 管理员设 `users.quota_daily_limit=7` **且** 订阅 `pro` → `effective_limit=7`（管理员覆盖优先，I-1）。
- **AC-322** `role=admin` 且持有 `pro` 订阅 → `effective_limit=-1`（员工不查套餐，D-28-5 不变式）。
- **AC-323** 订阅 `period_end` 越过 `now` 后（不跑清扫）→ `/billing/me` 立即显示 `status="expired"` 且额度回落默认
  （惰性判定是真相）；跑 `sweep_once()` 后库里 `status='expired'`。

**F. 订阅状态机（AC-324~327）**

- **AC-324** 同套餐续费 → `period_end` 在原值上 `+period_days`（**不是** `now + period_days`）。
- **AC-325** 换套餐 → 旧行 `superseded`、新行 `active`，且 `ux_subscription_active` 未被破坏（并发 10 次切换无 500）。
- **AC-326** 用户自助取消 → 立即 `cancelled`，`/billing/me` 回落 `free`，不退款（响应里 `refunded=false`）。
- **AC-327** 一个用户已有 `active` 时管理员 `POST` 新订阅 → `409 subscription_conflict`（不静默覆盖）。

**G. 后台与权限（AC-328~331）**

- **AC-328** `admin` 调 `GET/PATCH /admin/billing/settings` → **`403 forbidden`**；`root` 调 → 200（I-5 矩阵）。
- **AC-328b**（★v2/P1-4）`admin` 用**既有** `PATCH /admin/settings` 传 `{"billingProvider":"zpay"}`
  → `422 invalid_setting`（`detail.field == "billingProvider"`），且库里 `billing.provider` **未变**
  —— 证明没有走"通用设置"这条越权旁路。
- **AC-328c**（★v2/P1-10）权限矩阵三条负向断言：`admin` 展开后**不含** `billing.gateway.manage`；
  `service` 展开后**不含** `billing.subscribe` / `admin.billing.manage` / `billing.gateway.manage`；
  `guest` 含 `billing.read` 且**不含** `billing.subscribe`（`test_contract_permissions.py`
  与 `web/tests/permissions.test.ts` 双向各断言一次）。
- **AC-328d**（★v2/P1-3）`PATCH /admin/billing/settings` 传 `zpayKey=""` → **不改变**已存密钥；
  传非空值 → 更新且 `changes` 只含 `{"zpayKey":{"from":"set","to":"set"}}`（不含值本身）。
- **AC-329** `GET /admin/billing/settings` 响应体**不含**任何可还原密钥的字段：只有 `zpayKeySet` 与
  `zpayKeyMasked`；审计 `billing.gateway.update` 的 `detail` 里不含密钥值（两条断言都必测）。
- **AC-330** `admin.billing.manage` 的增删改查四条路径各有 200 + 404 + 403 用例；删除为软删（行仍在）。
- **AC-331** `service` 主体调 `POST /billing/orders` 与 `PATCH /admin/billing/settings` → 均 `403`（附录 A 的 minus）。

**H. 门禁与卫生（AC-332~333）**

- **AC-332** `security/policy.py` 与真实路由双向一致：`create_app()` 不抛错；`PENDING_ROUTES` 中**无**已实现路由残留。
- **AC-333** `audit_service.ACTIONS` 长度 = **60** 且无重复；`test_audit.py` 的硬断言同步为 60；
  `web/lib/permissions.ts` 与 `contracts/permissions.json` 集合相等。

### 28.6.3 手工走查脚本（写进 `docs/plans/user-subscription-payment/walkthrough.md`）

> **★v4**：走查必须包含「free 用户点导出 → 升级引导弹窗 → 买基础版 → 导出可用」这一段闭环，并在 release note 写明「导出自 v4 起需 `basic` 及以上」（AC-351b）。这是本轮**唯一一处有意的功能收紧**，必须让用户提前知道。

1. 全新库 → 注册 → `/pricing` 看到四档与 `¥0.10` → 订阅基础版 → 收银台见到 **amber 模拟支付横幅** →
   点「模拟支付（不扣款）」→ 成功后 `/billing` 显示「生效中」+ 剩余 30 天 + 凭证卡 → 额度芯片从 3 变 20。
2. 后台把 provider 切 `zpay`（先不填 pid/key）→ 保存报 `billing_gateway_incomplete`；填假 pid/key 后再切成功。
3. 再对上面那张已付订单点「继续支付」→ 提示已完成；调 `mock-pay` → 403（curl 断言，截图入档）。
4. 后台「订阅」页把该用户改到企业版 → 用户刷新 `/billing` 立刻变不限量（无重启，AC-199 同义）。
5. 后台软删「高级版」→ `/pricing` 不再显示；该用户凭证里 `plan_snapshot_json` 的名称仍为「高级版」。

---

## 28.7 风险与缓解

| ID | 等级 | 风险 | 缓解 |
| --- | --- | --- | --- |
| R-1 | **P0** | 真实支付下 `mock-pay` 仍可用 ⇒ 任何人白拿套餐 | D-28-3：端点内**重读** `billing.provider`（不信 token、不信缓存），非 mock 一律 403；AC-309 专测 |
| R-2 | **P0** | 网关密钥回显或落日志 ⇒ 他人可伪造到账 | D-28-9：`SECRET_FIELDS` 只写 + `get_all` 脱敏 + `RedactFilter` + 审计只记"轮换"；AC-329 双断言 |
| R-3 | **P1** | 通知重放/并发导致重复发放 | `ux_payment_event_applied` 部分唯一索引（DB 级锁）+ 金额严格校验；AC-311/315 |
| R-4 | **P1** | 金额浮点误差导致合法订单被拒或错发 | D-28-1 全整数分 + `Decimal` 解析 `"0.10"→10`；AC-312/313 |
| R-5 | **P1** | `effective_limit` 优先级写反 ⇒ 管理员覆盖失效或员工被限 | 顺序写死在 §28.2.2 代码块并逐行标注；AC-319/321/322 三条分别锁一层 |
| R-6 | **P1** | 新路由漏登记 `policy.py` ⇒ **进程起不来** | 附录 B 逐条列出；AC-332 断言双向一致 |
| R-7 | **P1** | `audit_service.ACTIONS` 加了几条却没改断言 ⇒ CI 红 | 明确 50 → **60**，同提交内改 `test_audit.py`；AC-333 |
| R-8 | **P2** | 清扫同步执行阻塞事件循环 | I-11 强制 `asyncio.to_thread`（RV-Y14 教训） |
| R-9 | **P2** | 首屏预算被新页面顶破 | 四个新页面全部 `dynamic(..., {ssr:false})` 或 RSC 直出、零新依赖；判据取 `check-bundle.mjs` 的 `DEFAULT_BUDGET_KB`（★v2/P1-5：当前 **245**，不在文档写死） |
| R-10 | **P2** | `notify_url` 拼错（`PUBLIC_BASE_URL` 未配）⇒ 真实支付永远不到账 | `config.public_base_url` 为空时 **`503 billing_gateway_incomplete`**（拒绝下真单，而不是下一张永远不确认的单） |
| R-11 | **P2** | 用户双击产生多张订单 | 5 分钟同套餐同类型复用旧单（AC-304）+ FE 按钮单飞（RV-Y17 教训） |
| R-12 | **P2** | 管理员改价后历史账目错乱 | D-28-11 订单/订阅双快照；AC-300/301 |

---

## 28.8 实施顺序（M97–M105，每步可独立验收）

| M | 内容 | 完成判据 |
| --- | --- | --- |
| **M97** | 模型 + 迁移 `0013_billing` + 种子套餐 + `models/__init__` 导出 | 迁移上/下行都成功；`plans` 四行正确（AC-298） |
| **M98** | `billing_plans` + `billing_entitlements` + `quota_service.effective_limit` 融合 | AC-319~323 全绿；**既有全量 api 用例仍绿** |
| **M99** | provider 抽象 + `mock_provider` + `billing_service` 下单/应用/状态机 | AC-302~311 全绿 |
| **M100** | `zpay_provider`（签名/字段/查单）+ `billing_zpay` router + 假网关夹具 | AC-312~318 全绿 |
| **M101** | 设置层：`ENUM/STR/SECRET_FIELDS` + 脱敏 + 审计 60 条 + `admin_billing` router | AC-328~331、AC-333 全绿 |
| **M102** | `policy.py` 23 条 + `ratelimit` 6 条 + CSRF 豁免 + `config.public_base_url` | 进程正常启动（AC-332）；`test_policy_table` 绿 |
| **M103** | `/pricing` + `/billing` + 凭证 + 组件库 | 走查 1、4；前端用例绿 |
| **M104** | `/billing/checkout` + `/billing/result` + 轮询 + 模拟支付横幅 | 走查 1、2、3；首屏预算不破 |
| **M105** | `/admin/billing` 五页签 + `SettingsForm` 第五段 + 权限裁剪 | 走查 2、5；`admin`↔`root` 可见性正确 |

---

## 28.9 本轮明确不做 & 扩展点（写清楚是为了下一轮不返工）

1. **真实退款打款**：`POST /admin/billing/orders/{id}/refund` 只做"标记退款 + 撤销权益 + 审计"，
   钱由运维在 Zpay 商户后台手工退。理由：自动退款需要商户 API 的额外权限与风控确认，
   而本项目当前只有 2 vCPU / 3.4 GiB 的单机，不做资金自动操作是更稳的选择。
2. **按套餐封锁功能**（D-28-6）：`features` 字段已进库、已进接口、已进前端展示，
   但后端**不做** `require_feature` 的默认拒绝。扩展点：将来只需在 `entitlements` 增加
   `has_feature()` 并在目标路由 `enforce` 前调用，契约无需改动。
3. **自动续费代扣**：需要用户签代扣协议，Zpay 标准接口不提供通用代扣 ⇒ 本期只做"到期提醒 + 手动续费"。
4. **发票 / 税务 / 多币种 / 优惠券**：`payment_orders` 已有 `kind` 与 `plan_snapshot_json`，
   加 `coupon_cents` 与 `currency` 列即可扩展，不需要改状态机。
5. **试用期**：`subscriptions.status` 已预留 `pending`；加 `trial` 需要新的到期策略，留待下轮。
6. **组织 / 团队席位**：需要 `organizations` 表与成员模型，属于另一个量级。

---

## 附录 A：错误码（新增，沿用 `errors.py` 的稳定码纪律）

| 错误码 | HTTP | 触发 | `detail` |
| --- | --- | --- | --- |
| `billing_disabled` | 503 | 下单总开关关闭 | `{}` |
| `billing_gateway_incomplete` | 503 | provider=zpay 但 pid/key/publicBaseUrl 缺失 | `{"missing": ["zpayPid","zpayKey"]}` |
| `plan_not_found` | 404 | 套餐不存在或已下架 | `{"planId"}` |
| `plan_not_purchasable` | 422 | 购买 `free`，或 `free` 被改价/下架 | `{"planId"}` |
| `free_plan_locked` | 422 | 对 `free` 做禁止操作 | `{"field"}` |
| `plan_id_taken` | 409 | 新建套餐 slug 冲突 | `{"id"}` |
| `plan_in_use` | 409 | 删除被引用的套餐（**不会**走到，删除恒软下架；留给未来硬删路径） | `{"planId"}` |
| `order_not_found` | 404 | 订单不存在或不属于本人 | `{}` |
| `order_not_payable` | 422 | 状态不是 `created`/`pending` | `{"status"}` |
| `order_expired` | 422 | 已过期（30 min） | `{"expiresAt"}` |
| `nothing_to_renew` | 422 | `kind='renew'` 但无 active 订阅 | `{}` |
| `mock_pay_forbidden` | **403** | provider≠mock 时调用模拟支付（**P0 护栏**） | `{"provider"}` |
| `payment_sign_invalid` | 400 | 验签失败（notify 只回 `fail`，此码给 `sync`/调试） | `{}` |
| `payment_amount_mismatch` | 400 | 报文中金额 ≠ 订单金额 | `{"expected","actual"}` |
| `payment_gateway_error` | 502 | 网关不可达 / 返回不可解析 | `{"status"}` |
| `subscription_not_found` | 404 | 订阅不存在 | `{}` |
| `subscription_conflict` | 409 | 已有 active 订阅时重复创建 | `{"activeId"}` |
| `invalid_setting` | 422 | **既有码复用**（设置白名单拒绝，I-4） | `{"field"}` |

## 附录 B：`security/policy.py` 增量（v2 的 28 条 + **v4 新增 2 条 = 30 条**，漏一条进程起不来）

```
GET    /api/v1/billing/plans                    billing.read            rate=None
GET    /api/v1/billing/me                       billing.subscribe       rate=None
GET    /api/v1/billing/orders                   billing.subscribe       rate=None
POST   /api/v1/billing/orders                   billing.subscribe       rate=billing.order
GET    /api/v1/billing/orders/{order_id}        billing.subscribe       rate=None
POST   /api/v1/billing/orders/{order_id}/mock-pay  billing.subscribe    rate=billing.mock_pay
POST   /api/v1/billing/orders/{order_id}/sync      billing.subscribe    rate=billing.sync
POST   /api/v1/billing/orders/{order_id}/cancel    billing.subscribe    rate=None
GET    /api/v1/billing/orders/{order_id}/receipt   billing.subscribe    rate=None
POST   /api/v1/billing/subscription/cancel      billing.subscribe       rate=None
POST   /api/v1/billing/subscription/change      billing.subscribe       rate=billing.order
GET    /api/v1/billing/zpay/notify              public                  rate=billing.notify
POST   /api/v1/billing/zpay/notify              public                  rate=billing.notify
GET    /api/v1/billing/zpay/return              public                  rate=None
GET    /api/v1/admin/billing/overview           admin.billing.manage    rate=None
GET    /api/v1/admin/billing/plans              admin.billing.manage    rate=None
POST   /api/v1/admin/billing/plans              admin.billing.manage    rate=billing.admin_write
PATCH  /api/v1/admin/billing/plans/{plan_id}    admin.billing.manage    rate=billing.admin_write
DELETE /api/v1/admin/billing/plans/{plan_id}    admin.billing.manage    rate=billing.admin_write
GET    /api/v1/admin/billing/subscriptions      admin.billing.manage    rate=None
POST   /api/v1/admin/billing/subscriptions      admin.billing.manage    rate=billing.admin_write
PATCH  /api/v1/admin/billing/subscriptions/{subscription_id}  admin.billing.manage  rate=billing.admin_write
DELETE /api/v1/admin/billing/subscriptions/{subscription_id}  admin.billing.manage  rate=billing.admin_write
GET    /api/v1/admin/billing/orders             admin.billing.manage    rate=None
POST   /api/v1/admin/billing/orders/{order_id}/mark-paid  admin.billing.manage  rate=billing.admin_write
POST   /api/v1/admin/billing/orders/{order_id}/refund     admin.billing.manage  rate=billing.admin_write
GET    /api/v1/admin/billing/settings           billing.gateway.manage  rate=None
PATCH  /api/v1/admin/billing/settings           billing.gateway.manage  rate=billing.admin_write
```

> 实为 **28** 条（★v2 校正：v1 标题写 23 是漏算了 5 条 GET 复数路由；逐行清点见上表，
> 本轮已用脚本复核 `grep -c` 结果为 28）。上表即唯一清单；实现时以本表逐条抄进 `POLICIES`。
> **注意（★v2 更正）**：`/billing/zpay/notify` 与 `/return` **不需要**改 `csrf.py` ——
> 实测 `check_origin()` 对无 `Origin` 头的请求直接放行（E-R15，见 §28.3.2 的说明）。
> 只需保证这两条路由不挂任何依赖 Cookie 的依赖项，并在 `policy` 里登记为 `public`。

## 附录 C：审计动作增量（50 → **60**）

`billing.subscription.create` · `billing.subscription.update` · `billing.subscription.cancel` ·
`billing.order.mark_paid` · `billing.order.refund` · `billing.plan.create` · `billing.plan.update` ·
`billing.plan.delete` · `billing.gateway.update` · `billing.orders.toggle`

> 用户侧支付**不写** `audit_log`（高频、且已有 `payment_events` 作为可追溯账本）；
> 只有**管理员动作**写审计。这条分工必须写进代码注释，否则会出现"审计表被支付事件淹没"。

> **★v2（P1-6）加动作不是改一行，是改三处，缺一处本条 M 就过不了门禁**：
> 1. `audit_service.ACTIONS` 追加上述 10 条 → 长度 **60**；
> 2. `api/tests/test_audit.py:231` 的硬断言 `== 50` 改成 `== 60`
>    （实测该行同时断言 `len(set(...)) == 50`，去重断言一并保留）；
> 3. **★最容易被忘的一处**：同文件末尾的端到端场景用例（约 `test_audit.py:401`，
>    注释为"一个场景把 50 个动作各打一遍（经真实 HTTP / CLI / 引导，不是直接调 `record()`）"）
>    **必须**为这 10 个新动作各补一次真实触发，否则"每个动作都有写入点"这条既有的
>    封闭词表护栏会红 —— 而这正是审计词表设计的价值所在，不能靠改断言绕过。

## 附录 D：前端文案口径（`web/lib/copy.billing.ts` 必须集中）

- 模拟支付横幅（**一字不许改**，改动需同步 AC-308 走查截图）：
  「**模拟支付模式** — 不会产生任何真实扣款，点击下方按钮即可完成订阅」
- 确认按钮：「模拟支付（不扣款）」
- 真实支付：审核用「正在跳转支付…」+「我已完成支付」+「复制支付链接」
- 到期提醒：「套餐将于 {n} 天后到期」
- 取消确认：「取消后立即失去当前套餐权益，且不退款。确认取消？」
- 密钥占位：「已设置（{mask}）· 留空则保持不变」/「未设置」

---

## 评审结论

**判定：有条件通过**

### 结论摘要

v1 的**骨架是合格的**，且明显好于同类设计稿：它把"钱用整数分表示"（D-28-1）、"mock 与 zpay 同一条
代码路径"（D-28-2）、"回跳不改状态"（D-28-8）、"密钥 write-only"（D-28-9）这四条最容易出事的
判断都判对了，也正确地避免了"另开一条额度判据"这种会让 900+ 用例失去意义的写法（D-28-5）。
4 张表的划分、"事件表即幂等锁"、"订单快照价格"（D-28-11）都是可直接施工的形态。

但 v1 在**协议层与几个"接线处"**存在实质缺陷，本轮已全部就地修入正文（本文档即 v2）。
其中唯一的 **P0** 是 Zpay 协议与仓库内真实 SKILL 不符 —— 特别值得记录的是，v1 用一个
**错误的自述**（"仓库内没有 ZPAY skill"）掩盖了这个未核实项，而这正是设计评审要抓的东西：
不是"少写了一段"，而是"把没查的事写成了已查"。

### 本轮已修复（14 条 P1 + 1 条 P0，均在正文可见）

| 级别 | 条目 | 修复落点 |
| --- | --- | --- |
| **P0-1** | Zpay 协议对齐仓库内 `z-pay-install` SKILL（`mapi.php` 主路径 / `clientip` / `return_url` 归属 / `api.php` 的 key 鉴权与整数 `status` / notify 为 GET） | §28.2.4 A–G 全节重写 |
| P1-1 | `effective_limit` 四层优先级语义写死，杜绝"套餐层被写成最高优先级" | §28.2.2 |
| P1-2 | 依赖方向单向化：`billing_entitlements` 不得 import `quota_service` | §28.2.2 |
| P1-3 | `SECRET_FIELDS` 的 `update()` 专用分支（否则 `before[field]` 必 `KeyError`）+ 空串不改语义 | §28.4.2 |
| P1-4 | `billing.*` 不进 `SETTING_FIELDS`，封死 admin 经通用设置改支付通道的越权面 | §28.4.2 |
| P1-5 | 首屏预算改为取 `check-bundle.mjs` 的常量（当前 245） | §28.6.1、R-9 |
| P1-6 | 审计动作三处联动（词表 + 断言 + 端到端触发场景） | 附录 C |
| P1-7 | `apply_payment` 事务边界：重复分支只 `flush` 不 `rollback`；补写 `paid_cents` | §28.2.5 |
| P1-8 | 状态机两条判定：同套餐=续费；`period_end` 从 `period_start` 起算 | §28.2.6 |
| P1-9 | `kind='credit'` 的价格与额度来源钉死（复用 `plans` 行，`plan_id` 非空） | §28.3.1、§28.4.1-C |
| P1-10 | 权限矩阵三条负向断言（admin / service / guest） | §28.4.3、AC-328c |
| P1-11 | `plans.id` 字符集契约与中文名回退规则 | §28.4.1-A |
| P1-12 | 四条应用路径统一经 `apply_payment` 并先取 `_stripe(user_id)` | §28.2.4-F、§28.2.5、AC-311b |
| P1-13 | 收银台三态（`img` / `qr_code` / `payurl`）+ 微信内置浏览器改用 `submit.php` | §28.2.8 |
| P1-14 | **周期赠送用 `source='daily'`、充值用 `source='bonus'`**（防跨周期累加） | §28.4.1-E、AC-307b/c |
| — | 冗余改动删除：`security/csrf.py` 移出修改清单（无 `Origin` 本就放行） | §28.3.2、§28.5.2 |

> **P1-14 的自我纠错必须留档**：该条初稿被判为 P0，理由是"`bonus` 只增不减"。
> 复核 `quota_service.reservation()` 后发现日额度用尽后引擎确实会记 `source='bonus'` 的负数 ——
> 原断言错误。降级为 P1 并改写成准确结论（**充值写 bonus 是对的，周期赠送写 bonus 才是错的**）。
> 这处纠错留在文档里，是为了让下游节点知道：**唯一的 P0 是协议错配**，不要在 bonus 上再找第二处 P0。

### 通过条件（进入实施前必须满足，共 3 条）

1. **真实商户参数到位后，用 `mapi.php` 走一笔 0.01 元的真单**，并在 `ZPAY_CONTRACT` 旁记录
   实际返回字段（`code`/`img`/`qr_code`/`payurl` 各自的真实形态）。SKILL 是通用规范，
   商户端仍可能有差异；这一步是 P0-1 的**最终验收**，不通过则不允许把 `provider` 切到 `zpay`。
2. **AC-307b / AC-307c 必须在 M98 之前先写出失败用例**（红），再写实现（绿）。
   这两条锁的是额度语义，晚发现一次就是一次资损，不能靠"实现完再补测试"。
3. **AC-328b / AC-328c / AC-309 / AC-311c 四条负向断言必须在同一个 M 内全部落地**：
   它们分别守"admin 越权改网关""service 令牌越权""真支付下白拿套餐""重复回调丢留痕"。
   这四条是本设计仅有的四条"错一次就是事故"的路径。

### 遗留（P2×12，不阻塞实施）

12 条 P2 记在 `## 评审记录` 的 B/C/D 三组（限速终值 23、通知限速口径、密钥长度常量、
退款不回溯扣额度、改价与进行中订单、用户注销的订阅处置、`/billing/me` 的缓存头、
`SettingsForm` 行数红线、时区三口径、`walkthrough.md` 补进交付物、`plan_in_use` 死码标注、
`/pricing` 的 `revalidate`）。这些在实施时顺手处理即可，**不构成阻塞**，
但**不允许**在实施后仍然找不到落点 —— 它们已逐条对应到具体章节。

### 四维度评分

| 维度 | 评价 |
| --- | --- |
| **可行性** | 骨架可行，但 v1 的 Zpay 协议层不可实施（P0-1 已修）。修后可行：无新依赖、单 worker 兼容、迁移编号连续。 |
| **完整性** | 36 条 AC 覆盖主路径良好，缺负向断言（已补 6 条至 42 条）。事务边界、并发、越权旁路是 v1 的三个盲区。 |
| **一致性** | 与 CLAUDE.md 三条架构不变量无冲突（C-1/C-2/C-3 全部通过）；与既有 `settings`/`csrf`/`permissions` 的接线有 2 处需按 v2 修正（P1-3/P1-4 + csrf 冗余）。 |
| **规模适当性** | 合适。4 表 + 1 抽象 + 1 解析器是最小闭包；"不做自动退款/不封锁功能/不做代扣"的边界判断正确。前端 18 文件偏多但组织方式与既有 `admin/` 一致。 |

**结论：本条设计在完成上述 3 项通过条件后，可以直接进入 `M97` 实施。**

---

## 实施过程发现的方案缺陷

> 本节由实施节点（Iteration 1/2）追加。约束原文要求"发现方案错误或不完整时不得静默偏离，
> 必须追加到本节再按修正后的做法实施"。共 **2 条**，两条都是**照原文写会当场出错**的类型，
> 不是风格问题。

### I-28-1（阻塞级）`ux_quota_purchase_reason` 的键必须是三元组，不能是 `(ref_id, reason)`

| 项 | 内容 |
| --- | --- |
| 原文位置 | §28.4.1-E 的索引 DDL；§28.4.1-E 的"两条规则"表；AC-307 / AC-307b |
| 原文写法 | `CREATE UNIQUE INDEX ux_quota_purchase_reason ON quota_ledger(ref_id, reason) WHERE reason IN ('plan_grant','credit_purchase');` |
| 冲突点 | 同一节的表格与 AC-307 都要求**一次发放写两行**（`resource` 分别是 `report` 与 `deep_ask`），两行共享同一个 `ref_id` 与同一个 `reason`。按原文建索引，第二行会撞自己的唯一键 ⇒ 每次周期赠送/充值**只发出一半额度**，而 `rowcount` 看起来是成功的（第一次 `INSERT` 就 1 行），错误在用户"追问额度比套餐写的少一半"时才暴露 |
| 修正 | 索引键改为 **`(ref_id, reason, resource)`**（模型 `api/app/models/quota.py::QuotaLedger.__table_args__` 与迁移 `0013_billing` **同名同谓词**两处都已改）。`billing_grants._already_granted()` 的幂等预检同步按三元组判定 —— 只改索引不改预检，会在应用层先被挡掉，症状完全相同 |
| 回归护栏 | `api/tests/test_billing_entitlements.py::test_period_grant_needs_two_resources_under_one_ref_id` 断言一次发放返回 `2` 行；`test_credit_grant_is_idempotent_on_ref_id` 断言第二次返回 `0`（幂等仍然成立） |
| 为什么不是"改 AC" | AC-307 要的是"充值后新增两行"，那是**需求语义**（充值必须同时买到报告与追问两种额度）。索引是手段，AC 是目的；手段服从目的 |

### I-28-2（语义级）`source='daily'` 的正 delta 是"抵扣当日用量"，不是"凭空加额度"

| 项 | 内容 |
| --- | --- |
| 原文位置 | §28.4.1-E 补充说明第 1 条（"`source='daily'` 的正 delta 行是既有引擎本来就支持的写法"）；AC-307b 的判据写法 |
| 原文遗漏 | 原文只说"引擎支持这个写法"，没说清它**在 `_balance()` 里怎么算**。实测（`quota_service.py:122-133`）：`used_today = max(0, -SUM(delta WHERE source='daily' AND day_key=today))`。因此一行 `daily delta=+50` 的效果是**把当日已用量抵扣掉 50**，而不是把当日上限从 100 抬到 150 |
| 由此带来的两个后果 | ① **AC-307b 的判据要写成"当日可用 = `daily_report_limit`（100），不是 100+50"** —— 这与原文结论一致，但理由不同（原文像是"不累加"，实际是"正 delta 抵扣"）；② `plan_grant` 的**兑现方式**是"用完 100 次之后还能再用 50 次"，而不是"一开始就有 150 次"。产品上两者等价（都在本周期内多给 50 次），但账单页与用户预期必须按前者解释 |
| 修正 | 不改实现（`daily` 仍是正确选择，理由见 P1-14：写 `bonus` 会跨周期累加且永不过期）。改的是**验收判据的表述**与测试断言：`test_period_grant_writes_daily_rows_and_does_not_accumulate_across_periods` 现在同时断言两条 —— 第 2 周期可见赠送额恰为 `50`（不累加），以及"用完 100 后 `_remaining` 仍为 50"（确实兑现） |
| 对 AC-307b 的影响 | **判据不变**（第 2 周期当日可用 = 100），措辞从"不是 100+50+50"补充为"100 就是上限；赠送的 50 体现为用完 100 之后仍可再用 50" |

### 实施中另行确认（非缺陷，记录以防下游误判）

1. **测试库需要自己种套餐。** `api/tests/conftest.py` 用 `create_all` 建表、**不跑迁移**，
   所以迁移里的 `bulk_insert` 在测试中不生效。已在 `conftest._seed_billing_plans()` 里用
   `BUILTIN_PLANS` 补种（**同一份常量**，不在测试里硬编码第二份价格表）。
2. **`billing_entitlements` 的 import 方向已用测试锁死。** §28.2.2 的警告不能只写在注释里：
   `test_entitlements_never_imports_quota_service` 读源码断言没有那条 import，
   `test_quota_service_imports_entitlements_lazily` 断言反方向箭头在函数体内。
3. **`plans.features` 不是 ORM 属性。** `features_of()` 对 ORM 行必须读 `features_json`
   （首版写成 `plan.features`，在 `POST /admin/billing/plans` 的响应构造处当场 `AttributeError`）。
4. **`/billing/orders` 与 `/admin/billing/orders` 是两个前缀。** 审计端到端用例首版把买家
   打在后台前缀上，返回 405；用户侧是 `/api/v1/billing`，后台是 `/api/v1/admin/billing`。

## 评审节点发现的方案缺陷（Iteration 1 / 实施后评审）

> 本节由 Review 节点追加。约束原文要求"发现方案错误或不完整时不得静默偏离"。共 **5 条**，
> 前三条是**照原文写会当场出错**（功能不可用或资损），后两条是语义与死代码。

### I-28-3（资损级）周期赠送的幂等键必须是**订单 id**，不能是订阅 id

| 项 | 内容 |
| --- | --- |
| 原文位置 | §28.2.5 `_grant_period_credits` 的注释；§28.4.1-E "`ref_id` 用订阅 id" |
| 冲突点 | 同套餐续费**复用同一行订阅**（§28.2.6 续费分支只推 `period_end`）。用订阅 id 当 `ref_id` 时，`ux_quota_purchase_reason` 会把**第二个周期**的赠送当成重复发放整组挡掉 —— 用户付了第二个周期的钱却一分赠送拿不到，而 `rowcount` 与日志全都"成功" |
| 修正 | `ref_id` 一律用**订单 id**（每个周期一张单）。`billing_grants.grant_period_credits()` 的参数由 `subscription_id` 改名为 `idempotency_ref`，从命名上消除这个误用面 |
| 回归护栏 | `test_billing_orders.py::test_renewal_grants_period_credits_again_for_the_new_period` —— 续费后 `plan_grant` 必须 4 行（两组），且两组 `ref_id` 是各自的订单号 |

### I-28-4（功能不可用）收银台的支付参数必须显式传递

| 项 | 内容 |
| --- | --- |
| 原文位置 | §28.2.8 第 3 条（收银台三态）、§28.5.3 |
| 遗漏点 | 支付参数（`img` / `qrCode` / `payUrl` / `submitFields`）只存在于 `POST /billing/orders` 的响应里，而 `/billing/checkout/[outTradeNo]` 是**独立页面**。RSC 跑在下一次请求里，拿不到那次响应 ⇒ 真实支付下收银台只剩一个「我已完成支付」按钮，四条呈现路径全是死代码 |
| 修正 | 下单成功后由 `PricingClient` / `BillingClient` 调 `stashCheckoutParams()` 把响应暂存进 `sessionStorage`（键含 `outTradeNo`，读取即删）；收银台挂载时 `takeCheckoutParams()` 取回。**不用 URL 参数**：`submitFields` 含 `sign`，进地址栏会写进历史与 Referer |
| 连带修正 | ① 复用旧单（AC-304）时后端也必须重新返回支付参数（原实现返回 `response=None`），否则"双击下单"这一支同样无码可扫；② 二维码来源归一为 `img ?? qrCode`，补上原文第 2 行"无 `img`、有 `qr_code`"那一态；③ 模拟支付按钮由 `danger` 改为新增的 `warning` 变体（原文要求 warning 而不是 primary，`danger` 是语义错误） |

### I-28-5（**已确认缺口，本轮不改**）`pending` 状态没有写入点 ⇒ 清扫第 3 步达不到

| 项 | 内容 |
| --- | --- |
| 原文位置 | §28.2.7 第 3 步"漏单补偿：`status='pending'` 且 `created_at < now-5min` → 查单"；§28.2.3 时序"⑤ INSERT order(created)" |
| 实测 | 下单写 `created`、应用写 `paid`、超时写 `expired`、取消写 `closed`、退款写 `refunded` —— **全仓没有任何路径写 `pending`**。因此第 3 步的查询恒为空集，是**死代码**；而它本是"付了钱但没到账"这个第一大客诉的兜底 |
| 曾尝试的修法（**已回退**） | 评审期实现过"真实通道出码后转 `pending`"，但它与 **AC-313 / AC-317** 直接冲突：那两条验收断言下单后订单状态是 `created` 且通知/回跳"不改变状态"。改语义去迁就实现属于本末倒置，故已回退，代码保持 `created` |
| 本轮结论 | **不改**。要真正补齐，必须在 §28.2.3 的时序里显式定义一个 `created → pending` 的触发者（候选：用户点出支付码视为"已发起支付"、或 `/sync` 首次未付时打标），并同步修订 AC-313/317 的断言写法；那是一次跨小节的需求变更，不属于评审节点的裁量范围 |
| 当前的实际兜底 | 仍然存在两条：① 用户点「我已完成支付」走 `POST /billing/orders/{id}/sync` 主动查单；② 通知丢失时由用户主动触发。也就是说"付了钱没到账"可被修复，只是**不能自动发现** |

### I-28-6（凭证串号）`GET /orders/{id}/receipt` 必须优先按**订单**找订阅

| 项 | 内容 |
| --- | --- |
| 原文位置 | §28.3.1 凭证路由；§28.2.8 第 2 条"订阅凭证卡" |
| 冲突点 | 原实现 `active_subscription(...) or _subscription_of_order(...)`：先取"当前生效订阅"，于是用户翻到**历史订单**请求凭证时，会拿到**另一张**订阅的凭证（订阅号、周期、金额全是别的周期），交给客服核对就是一次误判 |
| 修正 | 顺序反过来：先按 `order_id` 找订阅（历史 `superseded`/`cancelled` 行同样能出凭证），找不到才 404 |

### I-28-7（文档一致性）`ux_quota_purchase_reason` 的注释写成二元组

| 项 | 内容 |
| --- | --- |
| 位置 | 迁移 `0013_billing` 的索引注释；`billing_grants` 模块头 |
| 冲突点 | 索引**实建三元组** `(ref_id, reason, resource)`（与 I-28-1 一致，两处同名同谓词），但注释仍写"同一 `(ref_id, reason)` 只允许一行"，且 `billing_grants` 模块头写"`ref_id` 用订阅 id"。下一个改这块代码的人会照着注释把 `resource` 从索引里删掉 |
| 修正 | 两处注释改成与实现一致，并写明"为什么必须是三元组"（一次发放写 report 与 deep_ask 两行，共享同一 `ref_id` 与 `reason`） |

---

# 28.10 迭代 2 增量设计：把"买了"变成"能用"——充值闭环、漏单接线、套餐能力真正生效

> 本节是 **迭代 2（v3）** 的增量设计，不重复 §28.1–§28.9 已落地的内容。
> 前置事实：§28（v2）已全部实施并提交（`d950b81`，82 文件），测试全绿。
> 因此本轮**不是**重写方案，而是把 v2 里"记下来但没做"与"做了但前排不通"的
> 六件事逐条收口。每一条都附**本轮实测的取证基准**（文件:行，非自述）。

## 28.10.0 决策摘要（先看这张表）

| 编号 | 决策 | 一句话理由 |
| --- | --- | --- |
| D-28-20 | `plans` 新增 `kind`（`plan` \| `credit`），套餐目录与额度包共用表、按 `kind` 分流 | 复用已有的 `price_cents` / `period_grant_*` / 快照 / 下单链路；新建一张 `credit_packs` 表会让 `payment_orders.plan_id` 的二义性爆炸 |
| D-28-21 | 下单时**强制** `order.kind` 与 `plan.kind` 一致 | 现在可以 `kind='subscribe'` 买一个 0.1 元的额度包，凭空得到一条订阅行——这是本轮发现的**资损口**（G-1b） |
| D-28-22 | `pending` 的唯一写入点 = `create_order` 取到真实通道支付参数之后 | 清扫第 3 步（漏单补偿）只查 `pending`，而全仓没有任何代码写 `pending`，那一步是死代码（G-2） |
| D-28-23 | 后台改订阅 `status='active'` 前必须查冲突，冲突回 `409 subscription_conflict` | 直接赋值会撞 `ux_subscription_active`，用户看到的是 500 而不是提示（G-3） |
| D-28-24 | **features 只写真的会生效的能力**：新增 `require_feature` 闸门，同时**删掉**种子里"优先队列"这类没人实现的承诺 | 定价页写了"优先队列"但代码里没有队列；这不是漏做功能，是**对用户撒谎**（G-4） |
| D-28-25 | 收银台支付参数缺失时回源 `GET /billing/orders/{id}/pay-params`（幂等、不建单） | `sessionStorage` 一旦丢失（新标签页 / 隐私模式），真实支付下用户根本看不到二维码（G-6） |
| D-28-26 | 对账口径从"paid 计数"升级为 `grossCents / refundedCents / netCents + byPlan[]` | 退款后订单变 `refunded`，概览页无法回答"哪档套餐最赚钱、退了多少"（G-5） |

## 28.10.1 本轮要解决的六个已验证缺陷（取证基准）

取证方法：只读 grep / `findstr`，全部在**当前工作区**实测，不是转述 v2 的结论。

| 编号 | 严重度 | 现象 | 取证（文件:行） | 后果 |
| --- | --- | --- | --- | --- |
| **G-1** | **P0** | 充值（`kind='credit'`）后端全链路可用，**前端零入口** | 后端：`api/app/models/billing.py:36` `ORDER_KINDS` 含 `credit`；`api/app/schemas/billing.py:133` `pattern="^(subscribe\|renew\|credit)$"`；`api/app/services/billing_core.py:529` `_grant_credits()`；`api/tests/test_billing_orders.py` 有用例。前端：对 `web/**/*.tsx` 全量检索 `credit` 与「充值」→ **0 命中** | 需求原文要求"走完支付流程即可订阅**或者充值**"，充值在 UI 上不存在 = 需求只交付了一半 |
| **G-1b** | **P0（资损）** | 下单不校验订单 `kind` 与套餐 `kind` 是否匹配 | `api/app/services/billing_core.py:147-164` `_resolve_plan_for_kind()` 只校验 `free`／`price>0`／`grant>0`，**没有** `kind` 一致性判断 | 一旦按 G-1 种入低价额度包，`kind='subscribe'` 就能用 0.1 元买到一条 30 天订阅（`_upsert_subscription` 照常建行）。**这条必须先于 G-1 修**，否则加功能的同时开了个洞 |
| **G-2** | P1 | 清扫第 3 步（漏单补偿）是死代码 | `api/app/services/billing_sweep.py:112` 只查 `status == "pending"`；全仓 `status="pending"` 的写入点只有 `api/app/services/quota_requests.py:83`（额度申请，与支付无关） | "付了钱没到账"这个第一大客诉的自愈路径**从未运行过**。v2 已记录为 I-28-5 并写"本轮不改"，迭代 2 必须收口 |
| **G-3** | P1 | 后台 PATCH 订阅可把状态直接改回 `active`，撞唯一索引 → 500 | `api/app/services/billing_admin.py:164-165` 直接 `subscription.status = status`；对比建卡路径 `:104-106` 有 `SubscriptionConflict` 检查；`ux_subscription_active` 见 `api/app/models/billing.py:129-135` | 管理员给"已有生效订阅"的用户复活一张旧订阅 → `IntegrityError` → 500，前端只能显示"服务器错误" |
| **G-4** | P1（诚信） | `features` 字段只用于展示，后端不做任何拒绝 | `api/app/models/billing.py:81` 注释"v1 仅供前端展示"；`billing_entitlements.has_feature()` **不存在**（全模块导出见 `:45-236`）；`contracts/permissions.json` 把 `export.read` 授予 **guest** | 迁移种子 `0013_billing.py` 给 `pro` 写了"优先队列"（实测只有这一行，`enterprise` 从未有过），但 `run_manager.py:344` 只有全局 `MAX_CONCURRENT_RUNS = 2`，无任何队列优先级；同时 `basic` 的 features 写"导出 HTML / Markdown"，而 free 用户也能导出。**定价页的承诺与代码不符** |
| **G-5** | P2 | 概览页无净收入 / 无按套餐分组 | `api/app/services/billing_admin.py:223-250` `admin_stats()` 只统计 `status=='paid'` 计数 | 退款（`admin_refund` 把订单置 `refunded`，`:64`）在统计里"消失"，看不出退了多少；也无法回答"哪档最赚钱" |
| **G-6** | P2 | 收银台支付参数只存在 `sessionStorage` | `web/lib/billing.ts:88-116` `stashCheckoutParams` / `takeCheckoutParams` | 用户在新标签页打开支付链接、或隐私模式禁用 storage → 收银台只剩"我已完成支付"按钮，**看不到二维码**，真实支付直接卡死 |

> **G-1b 与 G-1 的先后关系不可颠倒**：先加一致性校验（一个 `if`），再种额度包。
> 反过来做，从迁移执行到校验上线之间的任何一次部署都是一个可被利用的窗口。

## 28.10.2 总述

本轮把订阅从"能付钱"推进到"付完钱真的多拿到了东西"。v2 交付的是一条完整的
**收单**链路：套餐目录、下单、Zpay 适配、幂等应用、订阅状态机、凭证、后台增删改查。
它在"钱进来"这一侧是闭合的。但产品只有一半：用户买完套餐后能感知到的变化，目前只有
每日额度数字变大（`quota_service.effective_limit` 的第 3 层），而定价页上承诺的
"导出 HTML / Markdown""优先队列"等能力，后端一个都没有强制，甚至没有解析。
这在顶级产品里是不可接受的——它把一个技术功能变成了一个**营销话术**。

第二个缺口是需求的另一半没交付。需求原文写的是"用户只要走完支付流程即可订阅**或者充值**"。
后端 `ORDER_KINDS` 里 `credit` 一直存在，`_grant_credits()` 一直可用，单元测试也一直覆盖，
但前端从头到尾没有任何一个按钮能下出充值单。这不是"暂未实现"，是**后端做了、前端忘了接**，
也是本轮最容易修、收益最直接的一项。

第三类是稳健性欠账，共四个点：漏单补偿的查询条件指向一个永不出现的状态（G-2）、
后台改订阅能撞唯一索引报 500（G-3）、收银台参数一丢就看不到二维码（G-6）、
对账只有计数没有金额（G-5）。它们都不会在演示里暴露，但都会在第一个真实用户身上暴露。

本轮的设计原则因此只有两条：**一，凡是定价页写的能力，代码里必须有一条会真正拒绝的路径；
二，凡是代码里已经能做的事，UI 上必须有一个入口。** 违反第一条就删掉文案（D-28-24 的
"优先队列"就是被删掉的那一条），违反第二条就是把功能做成了死代码（G-1、G-2）。

## 28.10.3 技术设计

### 28.10.3.1 `plans.kind`：一张表承载两类商品（D-28-20）

`plans` 已经有 `price_cents`、`period_grant_report`、`period_grant_deep_ask`、`is_active`、
`sort_order`、`features_json`，这六列对"额度包"是完全适用的。新建 `credit_packs` 表会引入
三个新问题：`payment_orders.plan_id` 变成"可能是套餐、可能是额度包"的二义引用、
`plan_snapshot_json` 需要两套读法、后台要维护两个几乎一样的增删改查面板。
所以选**加一列**：

```sql
ALTER TABLE plans ADD COLUMN kind TEXT NOT NULL DEFAULT 'plan'
  CHECK (kind IN ('plan','credit'));
DROP INDEX ux_plans_tier_name;
CREATE UNIQUE INDEX ux_plans_kind_tier_name ON plans (kind, tier, name);
```

`(kind, tier, name)` 而不是 `(tier, name)`：两类商品的 `tier` 各自从 0 起算，
不把 `kind` 放进唯一键会让"充值包 tier=1"与"基础版 tier=1"互相排斥。

三条不变量写进 `billing_plans`：

1. **`kind='credit'` 的行 `daily_*_limit` 必须为 0**。额度包不是订阅，它不该有"每日额度"
   的含义；若为 0 之外的值，一个 `kind='subscribe'` 的误单就会得到一条奇怪的订阅。
2. **`free` 行恒为 `kind='plan'`**，且不可改（沿用 v2 的 `free_plan_locked`）。
3. **`features` 的语义按 `kind` 分流**：`plan` 行写能力（`export`、`concurrency:2`），
   `credit` 行写卖点（"额度永久有效""不锁定周期"），后者**只有 `cap:` 前缀项**参与 `require_feature`。
   这条必须写进注释，否则下一轮会有人去额度包里找 `cap:export`。

4. **`cap:` 命名空间把"授权"与"文案"在字符串层面分开**（★v4 / P0-1 + P1-11）。
   既有种子的 `features_json` 是**中文散文**实测
   （`"导出 HTML / Markdown"`、`"每日 3 次研究报告"`、`"优先队列"`，`0013_billing.py:52-88`）。
   如果 `parse_features` 把每一项都当成能力名，`has_feature('export')` 会对**所有**套餐
   返回 `False` —— 加了闸门就等于**全站禁止导出**，连已付费用户一起禁掉。故定死：

   | 项的形态 | 归属 | 参与 `require_feature` |
   | --- | --- | --- |
   | `cap:<name>`（如 `cap:export`） | 机器能力 | **是**，`names` 收 `export` |
   | `cap:<name>:<int>`（如 `cap:concurrency:2`） | 带值能力 | **是**，`names` 收 `concurrency`，`limits[concurrency]=2` |
   | 其他任意字符串（中文散文、"导出"字样、空串） | 纯展示文案 | **否**，`names` 里不出现 |

   `parse_features` 对**无 `cap:` 前缀**的项**不产生 name**（不是"产生一个中文名"）。
   本节的根规则一句话：**改一句定价页文案，不应当改变任何人的授权。**
   推论：种子必须显式补 `cap:export` / `cap:concurrency:2`，见 §28.10.5。

前端口径：`GET /billing/plans` 新增可选 `?kind=`，**默认 `plan`**（向后兼容：
现有 4 个调用点不传参数就是原来的行为）。`purchasable` 的判定追加 `kind` 条件。

### 28.10.3.2 订单 kind ↔ 套餐 kind 一致性（D-28-21，先修 G-1b）

在 `_resolve_plan_for_kind()` 现有三条校验之后追加一条：

```python
expected = "credit" if kind == "credit" else "plan"
if getattr(plan, "kind", "plan") != expected:
    raise PlanNotPurchasable(plan_id=plan_id)
```

`getattr(..., "plan")` 而不是直接 `plan.kind`：`billing_plans.BuiltinPlan`（v2 里的
兜底常量结构，见 `billing_plans.resolve_for_entitlement`）没有 `kind` 字段，
直接点属性会在"套餐被删、走兜底"的路径上 `AttributeError`——那正是最不该崩的路径。

同时 `renew` 也要落在 `kind='plan'` 上：`kind == "renew"` 走 `expected = "plan"` 分支即可，
不需要单独判断，但要在 docstring 里写明"续费只能续订阅"。

### 28.10.3.3 `pending` 的唯一写入点（D-28-22，G-2）

`create_order()` 在 `_provider_response()` 成功返回后，若通道快照是 `zpay`，把订单置 `pending`：

```python
response = _provider_response(db, order, plan, device=device)
if response is not None and order.provider == "zpay":
    order.status = "pending"
    db.commit()
```

三个判断都不能省：

- `response is not None`：网关没回支付参数等于用户没拿到二维码，那张单没有"离站"语义，
  保持 `created` 才能被第 1 步按 TTL 正常过期。
- `order.provider == "zpay"`：**mock 通道不写 `pending`**。mock 的支付动作是同页面点按钮、
  同步完成，"离站去付款"这件事从未发生；写 `pending` 只会让第 3 步对 mock 单做无意义查询
  （`_recover_missing` 第 106 行已按当前 provider 短路，但订单快照仍要诚实）。
- 用 `order.provider`（快照）而不是 `current_provider_name()`：状态描述的是"这张单当时
  发生了什么"，用当前通道判断会让历史单在新设置下改变含义（与 v2 `_provider_response`
  的快照语义一致）。

- **复用分支也要置 `pending`**（★v4 / P1-4）。`create_order()` 里除了新建，还有一条
  `_find_reusable()` 分支（`billing_core.py:167-182`：5 分钟内同套餐同类型的未付单，
  命中即复用并**重新取支付参数**）。双击、刷新重下、换设备重新打开那一单都走这条路径：
  支付参数拿到了、用户也去付款了，订单却还是 `created` ⇒ 清扫第 3 步永远扫不到它。
  因此把置位抽成 `_mark_pending(db, order)`，**新建与复用两条路径都调用**。

**为什么不加 `pending` 事件**：`PAYMENT_EVENT_KINDS` 是封闭词表且有 `CheckConstraint`
（`models/billing.py:42-51` + 迁移同名约束），加一个值要同时改 3 处并写一条迁移，
而"用户去付款了"这一事实没有任何账务价值——`created` 事件（`billing_core.py:254`）
已经记录了这张单的产生。**状态的语义不靠事件表达**，这条要写进注释。

### 28.10.3.4 后台订阅写路径收敛（D-28-23，G-3）

`admin_update_subscription()` 有两处必须补：

1. **`status='active'` 的冲突检查**。在赋值前：

```python
if status == "active" and subscription.status != "active":
    rival = billing_entitlements.active_subscription(db, subscription.user_id, moment)
    if rival is not None and rival.id != subscription.id:
        raise SubscriptionConflict(active_id=rival.id)
```

注意必须排除 `rival.id == subscription.id`（"对一条本来就 active 的行再 PATCH 一次 status"
不该 409）与 `subscription.status != "active"`（同一条单的重复 PATCH）。

2. **`period_end` 的格式校验**。现在直接把入参写库（`:162-163`），而权益层 `_is_live()`
   在 `parse_iso()` 返回 `None` 时判为**非存活**（`billing_entitlements.py:100-105`），
   所以一个手误的日期字符串会让订阅**静默变成已过期**——管理员以为改成功了。
   在 `AdminSubscriptionPatch.periodEnd` 上加 `field_validator`：必须是
   `YYYY-MM-DDTHH:MM:SSZ` 形态且 `parse_iso` 能解析，否则 `422 invalid_setting`（复用现有码）。

**★v4 修正（P1-2）：这条校验必须落在服务层，不能靠 pydantic validator。**
实测 `errors.py:611-632`：`field_validator` 抛错被 FastAPI 包成 `RequestValidationError`，
全局处理器统一映射为 **`validation_error`**，只有 `/api/v1/symbols` 前缀才改写为 `invalid_query`。
所以「validator 失败 → `invalid_setting`」这句话在既有代码里**不成立**。改为两层：

| 层 | 手段 | 失败时 | 覆盖什么 |
| --- | --- | --- | --- |
| schema | `pattern=^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$` | `validation_error`(422) | 形态明显不对的输入（`2026-13-45`） |
| service | `parse_iso()` 返回 `None` → `raise InvalidSetting(field='periodEnd')` | `invalid_setting`(422) | 形态合法但语义不可解析（`2026-02-31T00:00:00Z`） |

两层都必须**先校验再赋值**：现在 `:162-163` 是先写 `subscription.period_end = period_end`，
写完再被权益层判非存活，管理员看到 200 却把订阅改成了已过期。

**★v4 补充（P2-3）**：冲突判定的谓词只能是 `status == 'active'`（与 `ux_subscription_active` 同谓词），
**不要**引入 `period_end` 比较 —— `active_subscription()` 的 `now` 参数是死代码（两分支都返回 `row`，
`billing_entitlements.py:80-97`），依赖它会让「冲突」与「存活」两套语义悄悄分叉。

两条都不新增接口、不新增错误码：`SubscriptionConflict` 与 `invalid_setting` 都已在
v2 的附录 A 里存在。**改的是服务的严谨度，不是接口面。**

### 28.10.3.5 `require_feature`：让 features 从展示变成强制（D-28-24，G-4）

这是本轮技术含量最高、也最容易做错的一块。设计分三层，**层与层的边界必须清楚**。

**(a) 解析层**——`billing_entitlements.parse_features()`：

```python
@dataclass(frozen=True, slots=True)
class FeatureSet:
    names: frozenset[str]          # "export" / "concurrency"
    limits: Mapping[str, int]      # {"concurrency": 2}

def parse_features(features: Sequence[str]) -> FeatureSet
```

支持两种形态：`cap:export`（裸名）与 `cap:concurrency:2`（带值）。**无 `cap:` 前缀的项
一律视为展示文案，不产生 name**（规则见 §28.10.3.1 第 4 条）。带值解析失败**不抛异常**，
降级为"有这个能力但没限额"并 `logger.warning`：一个写错的 features 字符串不该让
整个定价页 500。

```python
KNOWN_FEATURES: frozenset[str] = frozenset({"export", "concurrency"})
```

**(b) 判定层**——`has_feature()` / `feature_limit()`。规则与 `effective_limit()` 的
四层优先级**同构**，这点必须保持一致，否则会出现"额度按套餐、能力按别的东西"的撕裂：

| 层 | 规则 | 依据 |
| --- | --- | --- |
| 1 | `role in ('admin','root')` → 恒 `True` / 恒为全局上限 | 与 `quota_service.effective_limit` 的第 2 层完全一致（AC-322 的对称要求）。员工不该因为没订阅而导不出报告 |
| 2 | 无生效订阅 → `free` 套餐的 features | 继承 `for_user()` 的既有结论，不另开一条判定 |
| 3 | 有生效订阅 → 该套餐的 features（**已过期按 free**） | `for_user()` 已做惰性判定，直接复用 |
| 4 | 未知 feature → `False` | 默认拒绝。新增能力必须先改种子再上线，不能靠"没写就当有" |

**★v4 必须补的第 0 层（P1-5）：`KNOWN_FEATURES` 入口校验。** 原四层表里第 1 层（员工恒 `True`）与第 4 层（未知恒 `False`）对**未知 feature** 给出相反答案，而第 1 层优先级更高 ⇒ `admin` 问 `has_feature('bogus')` 得 `True`，"默认拒绝"形同虚设；且文档从未定义"已知"是哪个集合。补齐为：

```python
KNOWN_FEATURES: frozenset[str] = frozenset({"export", "concurrency"})
```

判定顺序改为 **0 → 1 → 2 → 3**：第 0 层 `name not in KNOWN_FEATURES` → 一律 `False`（**含** `admin`/`root`）并 `logger.warning`；通过第 0 层后才进入员工短路。`requiredPlanId` 的推导也只在这两个已知能力上进行。

**禁止**在本模块 import `quota_service`（v2 P1-2 的循环依赖约束仍然有效）。
判定层只依赖 `models/*` + `settings_service` + `billing_plans`，与现在一致。

**(c) 强制层**——只做两个真正会被用户感知、且**不会**破坏现有行为的闸门：

| 能力 | 落点 | 现在 | 本轮之后 |
| --- | --- | --- | --- |
| `export` | `api/app/routers/reports.py:305` `export_report()`，在 `ExportUnsupported` 校验**之前**；**并补 `principal: Principal = Depends(deps.get_principal)` 依赖** | 所有人（含 guest，`contracts/permissions.json:10` 把 `export.read` 给了 guest） | `free` / `guest` 拒绝 → `403 feature_not_in_plan`；`basic` 起放行（前提：种子补 `cap:export`，见 §28.10.5） |
| `concurrency:N` | `api/app/services/run_manager.py:344` 的并发闸门 | 只有**全站** `MAX_CONCURRENT_RUNS = 2`，单个用户可以同时占满两个槽 | 变更为 `min(MAX_CONCURRENT_RUNS, feature_limit('concurrency', 1))` 的**每用户**上限：free/basic=1，pro/enterprise=2。全站上限仍然是 2，不放宽 |

新的错误码 `feature_not_in_plan`（**403**，`detail={"feature", "planId", "requiredPlanId"}`）。
`requiredPlanId` 由 `billing_plans` **推导**（按 `tier` 升序找第一个含该 feature 的 `plan` 行），
不硬编码——管理员新建一档套餐就能自动成为升级目标。

**★v4 补充（P1-6）：导出的三个前置事实。** 实测 `export_report()` 目前**没有任何主体依赖**
（只有 `report_id` / `format` / `db`，`reports.py:305-310`），所以加闸门必须同时改签名，
否则拿不到 `user_id`。guest 的处理**不需要特判**：`constrained_user_id(guest)` 返回 `None`，
第 0 层之后无路可走，第 4 层默认拒绝自然生效 —— 但断言要写明它返回的是
`planId == 'free'`（而不是 500、也不是漏过）。三档付费 + free + guest 的行为矩阵
由 AC-351 / AC-351b / AC-351c / AC-352 / AC-353 / AC-354 共同钉死。

**为什么 `concurrency` 是"每用户"而不是"全站配额"**：`run_manager.py:55` 的
`MAX_CONCURRENT_RUNS = 2` 是**单 worker 进程内的全局信号量**（`:189`），
这是 §3 的单 worker 不变量决定的。任何"高级版并发 5"的设计在这台 2 vCPU 的机器上
都是**假的**。所以 `concurrency:2` 的真实含义只能是"你个人最多同时开 2 个"，
而且必须 `min()` 过全局值。这条要写进设计，否则下一个人会把它做成一个无法兑现的承诺。

**删掉"优先队列"（D-28-24 的核心）**：迁移种子把 `pro`/`enterprise` 的
"优先队列"移除，替换为"每用户并发 2 个生成"（`concurrency:2`，真生效）。
`enterprise` 追加 `concurrency:2` 之外的"独占支持通道"保留（那是服务承诺，不是代码能力，
不进 features 解析）。**不实现的东西不写进定价页**——这是本轮对产品诚信的直接修正。

### 28.10.3.6 收银台支付参数自愈（D-28-25，G-6）

新增 `GET /api/v1/billing/orders/{order_id}/pay-params`：

- 权限 `billing.subscribe`，限速沿用 `billing.sync`（同一个量级：都是"付钱前的重试"）。
- 归属校验复用 `get_order(db, order_id, user_id=...)`，不属于本人 404（不泄露存在性）。
- **幂等且只读**：不建单、不改状态、不写事件。内部就是 `_provider_response()` 的公开包装。
- 订单已 `paid`/`expired`/`closed`/`refunded` → 422 `order_not_payable`（复用现有码）。

前端 `CheckoutClient`：`takeCheckoutParams()` 返回 `null` **且** `provider === 'zpay'` 时，
自动调一次 `payParams(orderId)` 补回参数；失败则降级为"仅显示订单号 + 我已完成支付"
并在 `MockPayNotice` 的同位置显示一行说明。这条让"换浏览器/新标签页"从不可用变成可用。

### 28.10.3.7 对账口径（D-28-26，G-5）

`admin_stats()` 返回值追加四个字段，**零新表、纯查询**：

```python
{
  "grossCents":     SUM(COALESCE(paid_cents, amount_cents))
  "refundedCents":  SUM(COALESCE(paid_cents, amount_cents))
  "netCents":       grossCents - refundedCents,
  "byPlan": [{"planId","planName","paidCount","refundedCount","netCents"}, ...],
}
```

**★v4 修正（P1-7）：三个金额统一走 `COALESCE(paid_cents, amount_cents)`。**
原稿的代码块写 `netCents = gross - refunded`（纯 `amount_cents` 口径），
紧接着的自然段又要求 `netCents` 用 `paid_cents`（实收）—— 两句话不能同时成立。
而定死的口径是：`grossCents` / `refundedCents` / `netCents` **全部**用
`COALESCE(paid_cents, amount_cents)`（`paid_cents` 可空，见 `models/billing.py:165`；
未落实收的老单回退到应收）。`byPlan[].netCents` 同口径。

两个口径细节必须写进注释：`gross` 要把 `refunded` 也算进去（退款单曾经是收入，
不算进去会让"毛收入"随退款一起缩水，净额就看不出差额）；`netCents` 用
`paid_cents`（**实收**）而不是 `amount_cents`（应收）来算净额，
否则"报单金额与实收不一致"那批单（v2 P1-7 特意落库的 `paid_cents`）在报表里看不出来。

## 28.10.4 接口设计（增量）

| 方法 | 路径 | 权限 | 限速 | 说明 |
| --- | --- | --- | --- | --- |
| GET | `/api/v1/billing/plans?kind=` | `billing.read` | — | **既有路由加查询参数**，默认 `plan`；响应 `PlanOut` 追加 `kind` |
| GET | `/api/v1/billing/orders/{order_id}/pay-params` | `billing.subscribe` | `billing.pay_params`（60/20，**不用** `billing.sync` 的 60/6） | **新增**，只读幂等，返回支付参数或 `null` |
| GET | `/api/v1/billing/balance` | `billing.subscribe` | — | **新增**（★v4 / P1-8），`BalanceCard` 的唯一数据源：`{report, deepAsk, byReason[]}`，`Cache-Control: no-store`，复用 `quota_service` 的 `source='bonus'` 求和，**零新表** |

`policy.py` 因此**增 2 行**（billing 家族 28 → **30** 行，实测既有 28 行见 `policy.py:389-495`）：

```
GET    /api/v1/billing/orders/{order_id}/pay-params   billing.subscribe   rate=billing.pay_params
GET    /api/v1/billing/balance                        billing.subscribe
```

后台**零新路由**：`PATCH /admin/billing/subscriptions/{id}` 已存在，本轮只收紧它的校验；
`GET /admin/billing/overview` 已存在，本轮只加字段。`billing.gateway.manage` 保持
root 独占（`contracts/permissions.json` 实测：`admin` 角色不含它，`root` 才含），
D-28-10 无需改动。

`PlanOut` / `BillingPlan`（前端镜像）字段增量：`kind: 'plan' | 'credit'`。

## 28.10.5 数据模型（迁移 `0014_plan_kind`）

只 `add_column` + 换一个索引 + 追加种子 + **修正既有种子的 features**，不重建任何表。

| 变更 | 内容 |
| --- | --- |
| `plans.kind` | `TEXT NOT NULL DEFAULT 'plan'` + `CheckConstraint("kind IN ('plan','credit')")` |
| 索引 | `DROP ux_plans_tier_name` → `CREATE UNIQUE ux_plans_kind_tier_name (kind, tier, name)` |
| 种子（新增 3 行 `kind='credit'`） | `credit-10`（tier=0）10 分 / 10 次报告 / 20 次追问；`credit-25`（tier=1）20 分 / 25 / 60；`credit-70`（tier=2）50 分 / 70 / 200。三者 `daily_*_limit=0`、`period_days=1`。**`tier` 必须显式给值**（列 `NOT NULL`，且新唯一索引是 `(kind, tier, name)`） |
| 种子（修正 **4** 行 `kind='plan'`，★v4 / P0-1） | **`basic`**：追加 `cap:export`；**`pro`**：删「优先队列」+ 追加 `cap:export`、`cap:concurrency:2`；**`enterprise`**：追加 `cap:export`、`cap:concurrency:2`（它**从来没有**「优先队列」，原稿措辞失实，见 P2-1）；**`free`**：显式**不加** `cap:export`（这是闸门要拦的那一档） |
| `downgrade()` | 逆向：还原两条 features、删 3 行额度包、换回索引、`drop_column("kind")` |

额度包的 `price_cents` 复用需求的 0.1/0.2/0.5 元锚点（10/20/50 分），
但**售卖内容与订阅不同**：订阅买的是"每天 N 次、持续 30 天"，额度包买的是
"一次性 N 次、永久有效、可叠加"。这个不对称是产品设计的核心，
写进 `features_json` 让定价页能说清楚。

## 28.10.6 文件 / 模块变更计划

### 后端修改（7 个）

| 文件 | 改动 | 意图 |
| --- | --- | --- |
| `api/app/models/billing.py` | `Plan` 加 `kind` 列 + `PLAN_KINDS` 常量 + 换索引（**归属 M107，不得随 M106 提交**，见 §28.10.9） | 一张表两类商品 |
| `api/app/services/billing_plans.py` | `snapshot_of()` **两个分支都写入 `kind`**（`BuiltinPlan` 恒 `'plan'`，★v4 / P1-10：该方法对 `BuiltinPlan` 走独立分支，`default_free_snapshot()` 也走它）；`loads_snapshot()` 对缺 `kind` 的历史快照回填 `'plan'`；新增 `list_by_kind()`、`first_plan_with_feature()`、`FREE_PLAN_ID` 的 kind 断言 | 目录读取与 `requiredPlanId` 推导 |
| `api/app/services/billing_core.py` | `_resolve_plan_for_kind()` 加 kind 一致性；`create_order()` 加 `pending` 写入点 | G-1b + G-2 |
| `api/app/services/billing_admin.py` | `admin_update_subscription()` 加冲突检查 + `admin_stats()` 加三类金额与 `byPlan` | G-3 + G-5 |
| `api/app/services/billing_entitlements.py` | 新增 `FeatureSet` / `parse_features` / `has_feature` / `feature_limit` / `require_feature` | G-4 判定层 |
| `api/app/schemas/billing.py` | `PlanOut` 加 `kind`；`AdminSubscriptionPatch.periodEnd` 加 validator（在 `billing_admin.py` schema 内） | 出参与入参 |
| `api/app/routers/billing.py` | `GET /plans` 加 `kind` 查询参数；新增 `GET /orders/{id}/pay-params` | 接口面 |
| `api/app/routers/reports.py` | `export_report()` 加 `require_feature(...,"export")`，位置在 `ExportUnsupported` 之前 | 闸门一 |
| `api/app/security/policy.py` | 加 1 行（上表） | 权限面 |
| `api/app/services/billing_errors.py` | 新增 `FeatureNotInPlan`（403 `feature_not_in_plan`），并在 `billing_service.__all__` 追加一行 | 新错误码（★v4 / P1-1：计费域 19 个错误类全在此模块，`errors.py` 里零个，且后者已 804 行） |
| `api/app/services/run_manager.py` | 并发闸门改为两层并列：先每用户 `min(MAX_CONCURRENT_RUNS, feature_limit('concurrency', 1))`，再全局 `MAX_CONCURRENT_RUNS` | 闸门二 |
| `api/app/services/report_service.py` | **新增** `count_active_runs_for(session, user_id)`；`count_active_runs()` **一字不改**（★v4 / P1-9：它是公开函数，改签名会连带打断既有 900+ 用例与另一个调用点） | 每用户计数 |

### 后端新增（2 个）

| 文件 | 意图 |
| --- | --- |
| `api/app/db/migrations/versions/0014_plan_kind.py` | 本轮唯一迁移 |
| `api/tests/test_billing_features.py` | `require_feature` 四层优先级 + 两个闸门的端到端 |

### 前端新增（6 个）

| 文件 | 意图 |
| --- | --- |
| `web/app/billing/recharge/page.tsx` | 充值页（RSC 首屏直出额度包 + 当前余额） |
| `web/components/billing/RechargeClient.tsx` | 充值交互编排（选包 → 下单 → 收银台） |
| `web/components/billing/CreditPackCard.tsx` | 单个额度包卡片（价格 / 次数 / 永久有效标签） |
| `web/components/billing/BalanceCard.tsx` | 当前 bonus 余额（报告 / 追问两项 + 明细入口） |
| `web/components/billing/FeatureUpsellDialog.tsx` | 收到 `feature_not_in_plan` 时弹出，指向 `requiredPlanId` |
| `web/tests/billing-features.test.tsx` | 前端闸门与升级引导 |

### 前端修改（9 个）

| 文件 | 改动 |
| --- | --- |
| `web/lib/types.ts` | `BillingPlan.kind`；`BillingStats` 加三类金额与 `byPlan`；`FeatureNotInPlan` 错误体 |
| `web/lib/billing.ts` | `plans(kind?)`；新增 `payParams(orderId)` |
| `web/lib/copy.billing.ts` | 充值页文案、`feature_not_in_plan` 文案、余额文案（集中，不散落） |
| `web/components/billing/CheckoutClient.tsx` | storage 缺失时回源 `payParams` |
| `web/components/billing/PricingClient.tsx` | 只渲染 `kind='plan'`，并加"去看看额度包"横向入口 |
| `web/components/billing/PlanBadge.tsx` | `credit` 单不显示套餐徽标（它不是订阅） |
| `web/components/billing/BillingClient.tsx` | 加"充值"主按钮 + `BalanceCard` |
| `web/components/billing/BillingPlansPanel.tsx` | 表格 `kind` 列 + 新建对话框的 kind 选择（额度包隐藏 daily 字段） |
| `web/components/billing/BillingOverviewPanel.tsx` | 三条金额卡 + `byPlan` 小表 |

## 28.10.7 测试与验收标准

判据沿用 §28.6.1：`pytest --collect-only` 数量**不得低于**改动前；每一条 AC 必须是
"能跑出红绿"的断言，不是描述。

| 编号 | 验收标准 |
| --- | --- |
| AC-334 | 迁移 0014 后 `plans` 有 `kind` 列；`ux_plans_kind_tier_name` 存在且 `ux_plans_tier_name` 已删 |
| AC-335 | 种子 3 个 `kind='credit'` 行，`daily_report_limit == 0 and daily_deep_ask_limit == 0`，且 `features_json` **不含任何 `cap:` 项**（额度包不授予能力） |
| AC-336 | `pro` 的 `features_json` **不含**「优先队列」二字，且含 `cap:concurrency:2` |
| AC-336b | `has_feature`：`basic`/`pro`/`enterprise` 的 `export` 为 `True`，`free` 为 `False`（★v4 / P0-1：没有这条，闸门一上线就全站不能导出） |
| AC-337 | `POST /billing/orders {planId:'credit-25', kind:'subscribe'}` → **422 `plan_not_purchasable`**，且库中无新订阅行 |
| AC-338 | `POST /billing/orders {planId:'pro', kind:'credit'}` → **422 `plan_not_purchasable`**（★v4 / P1-3：`pro` 的 grant>0，旧校验全部通过，**只有** kind 一致性判断能拦住它；原稿用 `basic` 在 kind 判断之前就已 422，删掉新代码照样绿） |
| AC-338b | `POST /billing/orders {planId:'basic', kind:'credit'}` → 422（该路径由 grant 校验承担，**不覆盖** kind，仅防回退） |
| AC-339 | `POST /billing/orders {planId:'credit-25', kind:'credit'}` → 201，`amountCents == 2000`，`kind=='credit'` |
| AC-340 | 充值单支付后 `quota_ledger` 新增**两行** `reason='credit_purchase'`，`source='bonus'`，`ref_id == order.id` |
| AC-341 | 充值单支付后**不**新增 `subscriptions` 行 |
| AC-342 | mock 通道下单后订单 `status == 'created'`（**不**是 `pending`） |
| AC-343 | zpay 通道下单（网关桩返回 qr_code）后订单 `status == 'pending'` |
| AC-344 | 构造一张 `pending` 且 `created_at` 早于 5 分钟的 zpay 单，网关桩回已付 → `sweep_once()` 的 `recovered == 1`，订单变 `paid` |
| AC-345 | `sweep_once()` 对 `created` 状态的 zpay 单**不**发起查单（网关桩调用计数为 0） |
| AC-346 | 已有 active 订阅时 `PATCH /admin/billing/subscriptions/{old_id} {status:'active'}` → **409 `subscription_conflict`**，`activeId` 指向现存那条 |
| AC-347 | 对一条本来就 `active` 的同一条订阅重复 PATCH `{status:'active'}` → 200（不 409） |
| AC-348a | `PATCH ... {periodEnd:'2026-13-45'}` → **422 `validation_error`**（schema `pattern`），库中 `period_end` 未被改动 |
| AC-348b | `PATCH ... {periodEnd:'2026-02-31T00:00:00Z'}` → **422 `invalid_setting`**（service 层 `parse_iso` 失败），库中 `period_end` 未被改动 |
| AC-349 | `parse_features(["每日 3 次","cap:export","cap:concurrency:2"])` → `names == {'export','concurrency'}`、`limits == {'concurrency': 2}`，且中文项**不产生** name（★v4 / P1-11） |
| AC-350 | `parse_features(["cap:concurrency:abc"])` 不抛异常，`names` 含 `concurrency`，并写一条 warning |
| AC-351 | free 用户 `GET /reports/{id}/export?format=html` → **403 `feature_not_in_plan`**，`detail.requiredPlanId == 'basic'` |
| AC-352 | basic 用户同一请求 → 200 且 `Content-Type` 正确 |
| AC-353 | admin / root 无订阅时同一请求 → 200（员工短路，与 AC-322 对称） |
| AC-354 | 订阅已过期的用户（`period_end` 已过但 `status` 仍 active）→ 导出 403（惰性判定对 features 同样生效） |
| AC-355 | free 用户已有 1 个活跃 run 时再创建 → **429 `too_many_runs`**，`detail.limit == 1` |
| AC-356 | pro 用户已有 1 个活跃 run 时再创建 → 允许（上限 2）；有 2 个时 → 429 且 `detail.limit == 2` |
| AC-357 | 任意用户都不能让活跃 run 超过 `MAX_CONCURRENT_RUNS`（2）（全站上限不放宽） |
| AC-358 | `GET /billing/orders/{id}/pay-params` 对未付 zpay 单返回支付参数；重复调用两次结果一致且**不产生新订单** |
| AC-359 | 同上，对 `paid` / `expired` 单 → 422 `order_not_payable`；对他人的单 → 404 |
| AC-360 | `GET /admin/billing/overview` 返回 `grossCents / refundedCents / netCents / byPlan`；退款一单后 `netCents` 减少、`grossCents` 不变；**且构造一张 `paid_cents != amount_cents` 的单时三者取 `paid_cents`**（★v4 / P1-7） |
| AC-361 | `GET /billing/plans`（不带参数）返回 4 个 `kind='plan'`；带 `?kind=credit` 返回 3 个且 `purchasable` 全为 true |
| AC-362 | 前端 `CheckoutClient`：`sessionStorage` 清空后渲染，仍能显示来自 `payParams` 的二维码 DOM 节点 |

| AC-334b | 在**未执行 0014** 的库上 `GET /billing/plans` 仍 200（★v4 / P0-2：守「M106 不碰模型列」的部署窗口） |
| AC-334c | 用 0013 时期的快照字符串调 `loads_snapshot()` 不抛异常且 `kind == 'plan'`（历史快照兜底） |
| AC-343b | zpay 通道**复用**一张 5 分钟内的未付单（走 `_find_reusable`）后 `status == 'pending'`（★v4 / P1-4） |
| AC-349b | `has_feature` 第 0 层：`admin` 问 `has_feature('bogus')` → `False` 且写一条 warning（★v4 / P1-5） |
| AC-351b | release note 显式记录「导出自 v4 起需 `basic` 及以上」，并把该产品决策写进 `walkthrough.md`（★v4 / P0-1） |
| AC-351c | guest 导出 → **403 `feature_not_in_plan`** 且 `detail.planId == 'free'`（不 500、不静默放行） |
| AC-361b | 充值单支付后 `GET /billing/balance` 的 `report` / `deepAsk` 两项余额各等于额度包面额（★v4 / P1-8） |

手工走查（写进 `walkthrough.md` 的第二段）：注册免费用户 → 导出被拒 → 定价页买基础版 →
模拟支付 → 导出可用 → 充值页买 `credit-25` → 余额卡出现 25/60 → 后台把订阅改回 `expired` →
用户刷新，导出立即 403、`/billing/me` 显示 free。**全程只看 UI，不碰数据库。**

## 28.10.8 风险与缓解

| 编号 | 风险 | 缓解 |
| --- | --- | --- |
| R-28-13 | **G-1b 修复前先种额度包** → 0.1 元买订阅 | 实施顺序强制：`_resolve_plan_for_kind` 的一致性校验与 AC-337 必须先绿，迁移 0014 之后 |
| R-28-14 | `require_feature` 的判定层与 `effective_limit` 的四层不一致 | AC-351~354 把"free 拒绝 / basic 放行 / 员工短路 / 过期回落"四条都钉死；实现时两处并列阅读 |
| R-28-15 | 并发闸门改动影响既有 900+ 用例与全站吞吐 | 上限只降不升（`min()`），且全站 `MAX_CONCURRENT_RUNS` 常量不动；AC-357 守住 |
| R-28-16 | `features_json` 是自由文本，解析失败静默 | AC-350 要求"不抛异常但有 warning"；`parse_features` 只做防御性降级，不做猜测 |
| R-28-17 | `pending` 写入点让订单更容易被"漏单补偿"扫到，可能对网关产生额外压力 | 只查 `pending` 且 `created_at` 早于 5 分钟、单轮上限 `SWEEP_BATCH`、仅 zpay；AC-345 保证 `created` 不被扫 |
| R-28-18 | 删掉"优先队列"文案被视为"功能倒退" | 它从未实现过。§28.10.9 把它列为扩展点，并说明实现它需要替换全局信号量为优先队列，属于调度层重写 |
| R-28-19 | 充值页与定价页共用 `PlanCards` 造成文案串味 | 新增独立的 `CreditPackCard`，不参数化复用；两条商品线的语义不同，共享组件是本轮明确避免的耦合 |
| R-28-20 | 后台 PATCH 加校验后，既有运维脚本可能收到 409 | 409 只在"确实已有另一条 active"时抛；`admin_create_subscription` 早就这么做了（AC-327），运维路径本来就该处理 |

| R-28-21 | **导出闸门上线即全量回退**：现状 guest 起全员可导出，闸门生效后 free 全禁 | 这是**有意的产品决策**，不是缺陷；但必须走 release note + `walkthrough.md` 明示（AC-351b），并且种子补 `cap:export` 与闸门同提交，否则付费用户也被一起禁掉 |
| R-28-22 | **M106 先于迁移上线 ⇒ `plans.kind` 列不存在 ⇒ 计费域全 500**，且 `pytest` 用 `create_all` 建表**测不出** | 模型列归属 M107；M106 只用 `getattr(plan,'kind','plan')` 兜底；AC-334b 在未迁移库上钉住 |

## 28.10.9 实施顺序（M106–M112，每步可独立验收）

| 里程碑 | 内容 | 独立验收点 |
| --- | --- | --- |
| **M106** | `_resolve_plan_for_kind` 的 kind 一致性 + `PlanNotPurchasable` 分支（**本步不得改动 `models/billing.py`**；`getattr(plan,'kind','plan')` 的兜底正是为「列还不存在」这个窗口准备的） | AC-337 / AC-338 / AC-338b / AC-334b |
| **M107** | 迁移 `0014_plan_kind` + `models/billing.py` 的 `kind` 列 + 种子（3 个额度包 + 修正 4 行 features 含 `cap:export`） | AC-334 / AC-334c / AC-335 / AC-336 / AC-336b |
| **M108** | `pending` 写入点（新建 + 复用两条路径）+ `pay-params` 路由 + `balance` 路由 + `policy` 2 行 | AC-339 / AC-342 / AC-343 / AC-343b / AC-344 / AC-345 / AC-358 / AC-359 / AC-361b |
| **M109** | 后台写路径收敛（冲突 + periodEnd 校验）+ 对账三金额 | AC-346~348 / AC-360 |
| **M110** | `KNOWN_FEATURES` / `FeatureSet` / `parse_features` / `has_feature` / `require_feature` + 导出闸门（含 `Principal` 依赖） | AC-349 / AC-349b / AC-350 / AC-351 / AC-351c / AC-352 / AC-353 / AC-354 |
| **M111** | 并发闸门改每用户 + 前端计费（充值页、余额卡、升级引导、收银台自愈） | AC-355~357 / AC-361 / AC-362 |
| **M112** | 手工走查 + 全门禁（pytest / vitest / tsc / eslint / ruff / build / bundle） | 走查脚本全过 |

M106 **必须**在 M107 之前；其余按表顺序即可。M108 与 M109 无依赖，可并行。

## 28.10.10 本轮明确不做 & 扩展点

1. **优先队列的强制实现**：需要把 `run_manager._global_slots` 的
   `asyncio.Semaphore` 换成带优先级的等待队列，并让 `schedule()` 传递优先级。
   那是调度层重写，风险远超本轮收益。扩展点已备好：`parse_features` 能解析
   `priority:1`，将来只需在 `schedule()` 里读它。**在那之前定价页不许出现这四个字。**
2. **自动续费代扣 / 发票 / 优惠券 / 多币种**：沿用 §28.9 的结论，`payment_orders` 的
   `kind` 与快照结构已能扩展。
3. **按套餐封锁"深度追问"模式**：`deep_ask` 的额度已按套餐分层（`effective_limit` 第 3 层），
   但"某档套餐不能用 deep 模式"这种硬开关不做——额度耗尽已经表达了同一件事，
   多一道硬开关只会制造"额度还有但按钮灰着"的困惑。
4. **组织 / 团队席位**：需要 `organizations` 表与成员模型，属于另一个量级。
5. **额度包的过期策略**：`source='bonus'` 行永久有效是本轮的**产品承诺**（写进 features）。
   要改成按年过期，需要给 `quota_ledger` 加 `expires_at` 并改 `_balance()` 的求和条件——
   留待下轮，且必须先改文案再改代码，顺序不能反。

---

## 28.10 评审结论（迭代 2）

**判定：通过，可进入实施**

本轮没有重写 v2 的设计骨架，而是**用实测把 v2 的欠账逐条抠出来**。六条缺陷全部有
文件行号级的取证，其中 G-1b（订单 kind 与套餐 kind 不校验）是本轮唯一发现的**资损口**，
且它恰好会被"添加充值功能"这个动作激活——这也是为什么 D-28-21 被排在 M106，
先于任何种子数据。

三个值得记录的判断：

1. **G-4 的处理方式是删文案而不是补功能**（D-28-24）。发现"优先队列"从未实现时，
   有两条路：实现它（调度层重写），或承认它不存在并从定价页拿掉。选了后者，
   因为一个 2 vCPU 的单机**本来就不该承诺队列优先级**，那不是欠做，是过度承诺。
   同时把 `concurrency:2` 做成真的（且 `min()` 过全局 2 个槽），
   让"高级版比免费版多拿到什么"这句话变成可验证的。
2. **`concurrency` 只能是每用户上限，不能是全站配额**。`run_manager.py:55/189` 的全局
   `MAX_CONCURRENT_RUNS = 2` 是单 worker 不变量的直接后果，任何"高级版并发 5"都是假的。
   设计里显式 `min()`，并用 AC-357 守住全站不被放宽。
3. **`pending` 不加事件**。状态语义不需要事件表承载，而 `PAYMENT_EVENT_KINDS` 是带
   `CheckConstraint` 的封闭词表，为一条零账务价值的事实加词表项是纯粹的负债。

三条通过条件（进入实施前必须满足）：
- M106 的 kind 一致性校验与 AC-337 先绿，之后才允许执行 M107 的种子。
- `require_feature` 的四层优先级必须与 `quota_service.effective_limit` 逐层对齐，
  实现时两个函数并列阅读，不允许出现第五条判定。
- 迁移 0014 的 `downgrade()` 必须在空库与满库上各跑一次（`downgrade` → `upgrade` → `downgrade`）。

遗留（P2，不阻塞）：额度包过期策略、收银台在网关超时下的重试退避、
`BillingPlansPanel` 的 kind 筛选（当前一次性列出两类，超过 10 个套餐时需要）。

---

## 评审结论（Iteration 2 / v4）

**判定：有条件通过**

§28.10 的**方向不需要讨论**：它把 v2 留下的欠账（充值零入口、漏单清扫的查询条件指向一个
永不出现的状态、后台改订阅撞唯一索引、定价页承诺与代码不符）逐条收口，且每条都带文件行号级的
实测取证。D-28-20 到 D-28-26 七个决策，没有一个是为了对称好看而加的。

但本轮**不能直接进入实施**，因为它的核心闸门在当前种子数据上是反的。

### 为什么是"有条件"而不是"通过"

**`require_feature` 是本轮唯一真正改变用户行为的改动，而它照原样实施会禁止所有人导出。**
实测 `0013_billing.py:52-88`：四行种子的 `features_json` 全是中文散文
（`"导出 HTML / Markdown"`、`"每日 3 次研究报告"`、`"优先队列"`）。
`parse_features` 若按"裸名 / `名:值`"解析，得到的 name 是那些整句中文，
`has_feature('export')` 对**每一档**都返回 `False`。
后果链是：AC-351（free 被 403）绿、**AC-352（basic 放行）红**，
而 `guest` 起的所有人今天本来都能导出（policy 只查 `export.read`）——
上线即**全量用户的功能回退**，不只是新用户。

这不是"漏了一条 seed"，是**两个用途挤进同一列**的结构问题：
`features_json` 同时承担"定价页卖点文案"与"后端授权判定"。
改一句文案就会改变授权，这种耦合不该存在。
所以本轮引入 `cap:` 命名空间（§28.10.3.1 第 4 条），让"授权"与"文案"在字符串层面就分得开——
这是**净简化**，比再加一列 `capabilities_json` 少一次迁移、少一处双写。

第二个 P0 是部署顺序。§28.10.9 要求 M106（kind 校验）先于 M107（迁移 0014），
§28.10.6 却没把 `models/billing.py` 的 `kind` 列指派给任何里程碑。
最自然的读法是"模型列跟着 M106 一起提交"，而那样在迁移跑之前，
任何 `select(plans.*)` 都会 `no such column: plans.kind` —— 定价页、下单、权益解析、
后台计费**全部 500**。更阴的是 `pytest` 用 `conftest.py` 的 `create_all` 从模型建表
（CLAUDE.md 明许），**测试全绿而生产全红**。已把列划归 M107，并用 AC-334b 在
"未跑 0014 的库"上钉住。

### 三条通过条件（进入实施前必须逐条满足）

1. **`cap:` 命名空间与种子补 `cap:export` 必须与闸门同提交。**
   校验方式：AC-336b（三档付费套餐 `has_feature('export') == True`、`free == False`）
   与 AC-351b（release note 明示收紧）先绿，然后才允许 M110 的闸门合入。
   单独上线闸门 = 上线一次全量功能回退。

2. **AC-338 必须改用 `pro`，否则 §28.10.9 那道"先绿才准种额度包"的门是空的。**
   实测 `_resolve_plan_for_kind` 的校验顺序（`billing_core.py:158-164`）：
   `basic` 的 `grant_report=0` ⇒ 在 kind 判断执行**之前**就已 422。
   原 AC-338 用 `basic`，把新增代码整段删掉它**依然是绿的**——假阳性用例。
   改 `pro`（`grant=50>0`，旧校验全过，只有 kind 判断能拦住）才测得到 G-1b 这个资损口。

3. **`require_feature` 的第 0 层（`KNOWN_FEATURES`）必须先于员工短路。**
   原四层表里"员工恒 `True`"与"未知恒 `False`"直接冲突，且前者优先级更高，
   于是 `admin` 问任何拼错的能力名都得 `True`。补齐后判定顺序是
   **0 未知拒绝 → 1 员工短路 → 2 无订阅取 free → 3 有订阅取套餐**，
   与 `quota_service.effective_limit` 的四层**逐层对齐**（AC-349b 守住第 0 层）。
   实现时两个函数并列阅读，不允许出现第五条判定。

### 本轮已修复（P0×2 + P1×11，均在正文可见）

| 编号 | 修复落点 |
| --- | --- |
| P0-1 | §28.10.3.1 新增第 4 条 `cap:` 命名空间规则；§28.10.3.5 (a) 改写解析契约；§28.10.3.6 补 guest 行为；§28.10.5 种子修正由 2 行扩为 **4 行**（`basic`/`pro`/`enterprise` 补 `cap:export`，`pro`/`enterprise` 加 `cap:concurrency:2`，`free` 显式不加）；新增 AC-336b / AC-349b / AC-351b / AC-351c；新增 R-28-21 |
| P0-2 | §28.10.6 `models/billing.py` 行标注"归属 M107，不得随 M106 提交"；§28.10.9 M106 行写明"本步不得改动 `models/billing.py`"；新增 AC-334b / R-28-22 |
| P1-1 | §28.10.6 错误码落点由 `errors.py` 改为 `services/billing_errors.py`（+ `billing_service.__all__`）；C-15 补"`errors.py` 已 804 行"作为附加理由 |
| P1-2 | §28.10.3.4 新增"schema `pattern` → `validation_error` / service `parse_iso` → `invalid_setting`"两层表；AC-348 拆为 AC-348a / b，两条都断言 `period_end` 未被改写 |
| P1-3 | AC-338 改用 `pro`；原 `basic` 用例降级为 AC-338b 并注明不覆盖 kind |
| P1-4 | §28.10.3.3 补"复用分支（`_find_reusable`）也必须置 `pending`"，抽 `_mark_pending()`；新增 AC-343b |
| P1-5 | §28.10.3.5 补 `KNOWN_FEATURES` 第 0 层；A 组 P1-5 与 §28.10.3.5 原文同步 |
| P1-6 | §28.10.3.5 表格补 `Principal` 依赖与 guest → `planId=='free'` 断言 |
| P1-7 | §28.10.3.7 代码块三金额统一 `COALESCE(paid_cents, amount_cents)`；AC-360 补实收断言 |
| P1-8 | §28.10.4 新增 `GET /billing/balance`（零新表）；`policy.py` 由 +1 改为 **+2**（28 → **30**），附录 B 标题同步；新增 AC-361b |
| P1-9 | §28.10.6 新增 `report_service.count_active_runs_for()` 一行，明确原函数一字不改 |
| P1-10 | §28.10.6 `billing_plans.py` 行补"`snapshot_of()` 两分支都写 `kind`"与 `loads_snapshot()` 兜底；新增 AC-334c |
| P1-11 | 由 P0-1 的 `cap:` 规则一并解决；AC-349 改为断言中文项不产生 name |

P2×6（优先队列取证失实的措辞、额度包 `tier` 取值、`active_subscription` 死代码注释约定、
`pay-params` 独立限速、`PlanBadge` 不可达分支、导出 403 不许静默）已就地或就地注释处理，
其中 P2-4（`billing.pay_params` 60/20）与 P2-6（`isFeatureDenied` + `FeatureUpsellDialog`）
进入了正文，因为它们各自会改变一条接口或一条交互路径。

### 遗留（不阻塞，下一轮处理）

1. **额度包的过期策略**：`source='bonus'` 永久有效是本轮的产品承诺。要改成按年过期需要给
   `quota_ledger` 加 `expires_at` 并改 `_balance()` 的求和条件。**先改文案再改代码，顺序不能反。**
2. **收银台在网关超时下的重试退避**：本轮只做"参数丢了能自愈"（`pay-params`），
   没做"网关 502 后按什么节奏重试"。当前行为是让用户自己点"我已完成支付"。
3. **`BillingPlansPanel` 的 kind 筛选**：现在一次性列出两类商品（4 + 3 = 7 行），
   超过 10 个套餐时需要加筛选与分页。
4. **`active_subscription()` 的 `now` 死代码**（E-R28）：本轮明确**不改代码**，
   只在 §28.10.3.4 加了注释约定，避免扩大面。它当前无害，但下一个人会误以为那里已经在按时间过滤。

### 四维度评分

| 维度 | 判定 | 说明 |
| --- | --- | --- |
| 可行性 | **有条件通过** | 技术栈完全够用；唯一不可行的是"照原样实施 `require_feature`"（P0-1），引入 `cap:` 后可行 |
| 完整性 | **通过（评分后上调）** | 补了余额接口（P1-8）、复用路径的 `pending`（P1-4）、部署窗口（P0-2）、12 条新 AC；仍缺"网关超时的重试退避"（已列遗留） |
| 一致性 | **通过** | 与 CLAUDE.md 三条不变量无冲突（单 worker / Alembic 单一真源 / 依赖方向）；错误类归位（P1-1）后与计费域既有分层一致 |
| 规模适当性 | **通过** | `plans.kind` 优于新表；`cap:` 是净简化；没有为了对称而新增抽象；保留 `concurrency` 的每用户语义并 `min()` 过全局，是对"2 vCPU 单机"这个事实的诚实处理 |

**唯一需要向用户明示的产品变化**：自 v4 起，**导出 HTML / Markdown 需要 `basic` 及以上**。
今天它是全站开放的。这不是 bug 修复，是一次有意的收紧——定价页从一开始就写着
"导出 HTML / Markdown"是基础版权益，只是代码从没拦过。本轮把承诺和代码对齐，
方向是"兑现承诺"，不是"削减权益"，但**必须在 release note 与走查脚本里说清楚**（AC-351b）。

---

## 实施过程发现的方案缺陷

> 实施节点（迭代 2/2）在把 §28.10 落成代码时，逐条对着**当前工作树**实跑。
> 下面每一条都是"照文档写会让某条既有行为红掉"或"文档自相矛盾"，
> 按任务约束**不静默偏离**：先记录，再按修正后的做法实施。
> 共 **I-28-13 ~ I-28-18**，其中 **I-28-13（P0）** 是照原样实施会打断全站导出的那条。

### I-28-13（P0）· `require_feature()` 漏了 `service` / `system` 主体 ⇒ 所有令牌导出变 403

**现象**：按 §28.10.3.5 (b) 的四层表实施后，`has_feature()` 的入参是 `user_id`，
而 `service`（API 令牌）与 `system`（调度/清扫）主体**根本没有 `user_id`** ——
它们落到"按 `free` 判定"，于是 `free` 没有 `cap:export` ⇒ 403 `feature_not_in_plan`。

**实测后果**：`tests/test_reports_api.py` 的三条导出用例、`test_report_integrity.py`、
`test_run_manager.py` 的导出断言同时变红（`AUTH_MODE=open` 下所有请求都是 `service`
主体）。这不是测试问题：**任何用 API 令牌做自动化导出的集成方都会立刻失效**，
而 `contracts/permissions.json` 里令牌的权限面是 `ALL_PERMISSIONS`。

**为什么设计里没写**：§28.10.3.5 的第 1 层只写了 `role in ('admin','root')`，
是从 `quota_service.effective_limit` 的第 2 层照搬的 —— 但那一层的入参也是 `user_id`，
且它的调用方从来只对 `user` 主体调用（`constrained_user_id()` 先返回 `None` 就短路了）。
照搬那张表时漏掉了"这一层外面还有一层主体过滤"。

**修正**（已落地）：`require_feature()` 在取 `user_id` **之前**短路
`principal.kind in ('service','system')`，并写进 docstring。理由与 AC-353 同构：
员工与令牌都不该因为"没订阅"而失去权限 —— 套餐是**人**的商品，不是令牌的属性。
`guest` 不受影响（它仍然 403 且 `planId == 'free'`，AC-351c 已实测通过）。

**建议**：§28.10.3.5 (b) 的层表应补一行"第 0.5 层：`service`/`system` 恒放行"，
否则下一个读者会再次照抄那张四层表。

### I-28-14（P1）· 迁移 `0014` 的 `downgrade()` 在 SQLite 上跑不通

**现象**：`op.batch_alter_table("plans").drop_column("kind")` 两次失败，报错分别是
`no such column: kind` 与 `no such index: ix_plans_active_sort`。

**原因**：SQLite 没有真正的 `DROP COLUMN`，Alembic 用"建临时表 → 搬数据 → 换名"。
batch 模式会**反射**出表上的全部约束与索引：

1. 反射到的 `ck_plans_kind CHECK (kind IN ('plan','credit'))` 会被写进临时表 DDL，
   而那时 `kind` 列已被删掉 ⇒ `no such column: kind`；
2. 给了 `copy_from` 之后，Alembic 以它为**唯一事实来源**，
   "库里存在但 `copy_from` 里没写"的索引会被它 `DROP INDEX` ⇒
   `no such index: ix_plans_active_sort`。

**修正**（已落地）：`downgrade()` 显式构造一份 `copy_from` 表定义 ——
列全给（含 `kind`，数据要搬），约束只给与 `kind` 无关的两条，
**索引也必须声明**。三者缺一都会在 SQLite 上炸。

**建议**：§28.10.5 的 `downgrade()` 一行应写明"SQLite 上必须给 `copy_from`，
且列、约束、索引三者齐全"，并把"`downgrade → upgrade → downgrade` 各跑一次"
从评审结论挪进 AC 列表（当前它是通过条件而不是可机器断言的 AC）。

### I-28-15（P2）· AC-339 的金额与 §28.10.5 的种子表自相矛盾

**现象**：AC-339 写 `{planId:'credit-25', kind:'credit'}` → `amountCents == 2000`，
而 §28.10.5 的种子表写着 `credit-25` 是 **20 分**（0.2 元）。两者不可能同时成立，
而"价格必须等于需求原文的 0.1/0.2/0.5 元"是硬约束（10 / 20 / 50 分）。

**判定**：以种子表为准 —— 需求原文的价格是产品事实，AC 里的 2000 是笔误
（20 分 = 0.2 元 与 `credit-25` 的 `25 次报告` 是两件事，写的时候把"次数×100" 抄成了金额）。
实施按 **20 分**落地，`test_billing_features.py::test_a_credit_pack_order_carries_its_price`
断言 20 并在注释里写明这条判断。

### I-28-16（P1）· 新增迁移会打断 8 个既有测试文件的 head 断言

**现象**：`test_ask_context_migration.py`、`test_cost_ledger_migration.py`、
`test_migration_0004/0006/0007/0008/0010/0011.py` 共 **15 处**硬编码
`0013_billing` 作为 head。加 `0014_plan_kind` 后全部变红。

**处置**：这些断言的本意是"链只有一个 head、且与我理解的一致"，
不是"head 必须叫 0013"，所以按新链更新。其中 `test_cost_ledger_migration.py`
的链序断言还漏了 `0013_billing` 这个元素（原列表 `[:12]` 里 0013 被算进"链首 +1"
却没列出来），已一并补成 `[:13]`。

**建议**：这类 head 断言应该改成"`len(heads) == 1` 且 `get_current_head() == 迁移目录里最大的 revision`"，
而不是硬编码字符串 —— 每次加迁移都要改 8 个文件的 15 行，是纯负担。

### I-28-17（P2）· `BUILTIN_PLANS` 与迁移种子必须同时补 `cap:`，否则测试里闸门永远为假

**现象**：`api/tests/conftest.py::_seed_billing_plans()` 从 `BUILTIN_PLANS` 采集种子
（`create_all` 不跑迁移）。若只改迁移 `0014` 的 `features_json` 而不改 `BUILTIN_PLANS`，
则在**测试环境**里所有套餐都没有 `cap:export` ⇒ 闸门的每一条用例都红，
而生产环境是绿的 —— 一个方向相反的"测试全红生产全绿"。

**修正**：`BUILTIN_PLANS` 的四档同步补 `cap:export` / `cap:concurrency:2`
（`free` 显式不加），并新增 `BUILTIN_CREDIT_PACKS` 常量供夹具采集 3 个额度包；
`conftest._seed_billing_plans()` 同时种 `kind` 列与两类商品。

**建议**：§28.10.6 的文件清单里应把 `api/tests/conftest.py`
与 `services/billing_plans.py`（`BUILTIN_PLANS` / `BUILTIN_CREDIT_PACKS`）
显式列为"必须与迁移同改"，它们是种子的**第二个真源**。

### I-28-18（P2）· 导出闸门让"策略表 × 主体"矩阵多出一层，测试需要能区分

**现象**：`test_policy_table.py::test_real_route_gate_matches_the_table` 的判据是
"权限面放行 ⇒ 不得是 401/403"。导出闸门让 `guest` / `user` 在**权限面放行**的情况下
拿到 403 `feature_not_in_plan` —— 这是正确行为，但被那条断言当成回归。

**修正**：在该文件里显式登记 `FEATURE_GATED_KEYS` 与 `_FEATURE_EXEMPT_PRINCIPALS`，
对这条路由断言"403 **且** 错误码是 `feature_not_in_plan`、`planId == 'free'`"，
而不是把 403 一律当失败。**混同"权限拒绝"与"套餐拒绝"会让排障方向完全走错**
（一个该去改角色，一个该去买套餐）。

### 本轮改动与 AC 的对应（实施完成度）

| AC 组 | 状态 | 落地位置 |
| --- | --- | --- |
| AC-334 / 334c | ✅ | 迁移 `0014_plan_kind`；`loads_snapshot()` 回填 `kind` |
| AC-334b | ✅ | `_resolve_plan_for_kind` 用 `getattr(plan,'kind','plan')`，列不存在也能跑 |
| AC-335 / 336 / 336b | ✅ | 3 个 `credit` 行 `daily_*` 全 0；`pro` 删「优先队列」；三档付费 `export` 为真 |
| AC-337 / 338 / 338b | ✅ | `test_billing_features.py`（338 用 `pro`，具鉴别力） |
| AC-339 | ✅（按 20 分，见 I-28-15） | 同上 |
| AC-342 / 343 / 343b | ✅ | `_mark_pending()` 在新建与复用两条路径都被调用 |
| AC-344 / 345 | ✅ | 清扫第 3 步只查 `pending` + `provider='zpay'`（既有代码，本轮让 `pending` 真的有值） |
| AC-346 / 347 | ✅ | `admin_update_subscription()` 的冲突检查（排除同一行） |
| AC-348a / 348b | ✅ | schema `pattern` → `validation_error`；service `parse_iso` → `invalid_setting`，且两条都不改写 `period_end` |
| AC-349 / 349b / 350 | ✅ | `parse_features()` 只认 `cap:`；`KNOWN_FEATURES` 是第 0 层 |
| AC-351 / 351c / 352 / 353 / 354 | ✅ | 导出闸门五条用例全绿 |
| AC-351b | ✅ | 见下节 release note 与 `walkthrough.md` 第 11 段 |
| AC-355 / 356 / 357 | ✅ | `run_manager.start()` 两层并列闸门 |
| AC-358 / 359 | ✅ | `GET /billing/orders/{id}/pay-params` |
| AC-360 | ✅ | `admin_stats()` 的 `grossCents` / `refundedCents` / `netCents` / `revenueByPlan` |
| AC-361 / 361b | ✅ | `GET /billing/plans?kind=`；`GET /billing/balance` |
| AC-362 | ✅ | `CheckoutClient` 在 storage 为空时回源 `payParams` |

### Release note（AC-351b 要求的产品变化）

**自本轮起，导出 HTML / Markdown 需要「基础版」及以上套餐。**

在此之前它是**全站开放**的（`policy.py` 只查 `export.read`，而该权限授予 `guest`）。
定价页从第一天就写着"导出 HTML / Markdown"是基础版权益，只是代码从没拦过 ——
本轮把承诺和代码对齐。方向是**兑现承诺**，不是削减权益，但确实是一次有意的收紧：

| 主体 | 变更前 | 变更后 |
| --- | --- | --- |
| guest | 可导出 | 403 `feature_not_in_plan`（`planId='free'`） |
| free 用户 | 可导出 | 403，`requiredPlanId='basic'` |
| basic / pro / enterprise | 可导出 | 可导出 |
| admin / root | 可导出 | 可导出（员工短路） |
| API 令牌（service）/ 系统主体 | 可导出 | 可导出（见 I-28-13） |

前端**不允许 403 静默**：所有导出入口统一经 `web/lib/billing.ts` 的 `isFeatureDenied()`
判定后开 `FeatureUpsellDialog`（导出是浏览器下载语义，403 不会触发任何下载失败提示）。
