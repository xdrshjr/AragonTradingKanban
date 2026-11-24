# 27. Iteration 10 设计：微信内置浏览器访问拦截开关（W1–W6）

> **文档版本：v2**（Iteration 10 设计评审后修订；v1 = 设计节点初稿）。
> v1 → v2 的每一处改动都由「评审记录」驱动，逐条给出落点；结论见文末「评审结论」。
> **本文档在全项目 spec 中的位置**：主 spec 为 `docs/plans/investment-research-report/spec.md`（§1–§22），
> `report-library`（§23）、`user-auth-permissions`（§24–§25）、`data-source-integrity`（§26）是既有增量。
> 本文档是**§27 增量**：只追加，不改它们一行。凡本文引用既有能力（设置 KV、审计、策略表、中间件、SW 缓存隔离），
> 一律给出 `path:line` 证据，实现者按图施工、按证据复核，不需要再猜任何一处。

| 项 | 值 |
| --- | --- |
| 需求原文 | 「这个项目是一个网页项目，然后它对应的要给对应的这样的一个设置中增加一个可以选择开启或者关闭的一个选项，然后默认是开启的，就是当它开启了以后，这个网站从微信上进行打开的时候，就不允许进行打开了。总而言之呢，就是给它一个功能，能够支持开启以后，微信内部打开之后，就让它无法正常打开的这种就可以，对应的这个域名」 |
| 一句话解读 | 在**管理后台「系统设置」**里加一个开关（**默认开启**）；开启时，**用微信内置浏览器（UA 含 `MicroMessenger`）打开本站任何页面都被拦下**并给出去用系统浏览器打开的指引；关闭后微信内正常访问。改动**无需重启、≤5 秒生效**。 |
| 已有能力（不可回退） | 三栏工作台、结构化报告、报告库、追问、全文检索、定时刷新、成本面板、引擎自检、SSE 进度流、离线只读 SW、用户/权限/后台/审计（§24–§25）、数据源完整性（§26）；既有 `settings` KV 表 + 后台「系统设置」面板 + `settings.update` 审计；`next` 中间件（只做无需网络的两件事）；SW 的「只缓存 guest 导航」纪律 |
| 本轮要做 | W1 设置项（KV + 校验 + 审计）　W2 公开只读守卫端点　W3 前端 UA 判定纯函数 + 中间件拦截　W4 拦截页（指引 + 复制链接 + 关闭后的放行跳转）　W5 后台开关 UI　W6 SW 缓存隔离、运维兜底、验收脚本 |
| 本轮明确不做 | API 层（XHR/SSE）按 UA 拦截；nginx `map` 级 UA 拦截；按域名/路径白名单；设备指纹与风控；企业微信（`wxwork`）拦截；支付宝/微博/钉钉等其它 webview 的拦截；按用户的个性化豁免 |
| 交付物 | `api/` + `web/` 代码；**无 Alembic 迁移**（复用 `settings` KV）；`AC-WX-1`~`AC-WX-24`；`M73`~`M77` |
| 编号约定 | 本文用 **§27**（§26 已被 `data-source-integrity` 占用）；里程碑接 **M73**（现存最大 `M72`）；验收项用 **`AC-WX-n`** 前缀，**不占用数字段**（现存最大 `AC-297`），避免与既有 297 条编号相撞 |
| 变更规模 | **v2**：新增 9 个文件、修改 14 个文件；新增 1 个后端测试文件 + 6 个前端测试文件，另改 3 个既有测试文件；净增代码预计 430–580 行 |

---

## 评审记录

> 评审对象：本文件 **v1**（§27 微信内置浏览器访问拦截开关，1051 行 / 69 kB）。
> 评审维度：**可行性**（能否用现有技术栈真的做出来）/ **完整性**（边界、错误路径、上线与冒烟）/
> **一致性**（与 `CLAUDE.md` 三条不变量、与仓库里已存在的纪律是否冲突）/ **范围适当性**。
> 严重度：**P0** = 照此实施会做出错误行为、或根本实施不了；**P1** = 会留下缺口、与既有纪律冲突、
> 或验收判据本身不成立；**P2** = 表述、计数、可复现性瑕疵。
>
> 共 **21 条：1 P0 / 8 P1 / 12 P2**。**P0 与 P1 全部已在正文就地修正**（每条给落点，正文对应处带
> `v2 修订（Pxx-n）` 标记）；P2 已修 10 条（P2-4、P2-5 只补说明）。修正后版本标记为 **v2**，结论见文末。

### R-0 评审时逐条回到代码核对的事实（不是转述 v1 的结论）

| v1 的断言 | 实测（本工作树） | 结论 |
| --- | --- | --- |
| E-1 设置 KV 的读写/校验全在 `settings_service` | `DEFAULTS` `:39-47`、`BOOL_FIELDS` `:132`、`SETTING_FIELDS` `:133`、`validate_field` `:150-170`、`get_all` `:173-179`、`update` `:182-202` 逐条一致；另：`get_str`（`:50-54`）在缺行时**返回 `DEFAULTS[key]`** | 准确（并解释了 P1-2 为什么要按"严格假值"写） |
| E-2 `SettingsOut` 6 个字段 | `schemas/admin.py:263-269` | 准确 |
| E-3 `GET/PATCH /admin/settings` + `settings.update` 审计 + `commit` | `routers/admin.py:455-474`（`:469-473` 记审计后 `commit`）、`policy.py:238-239` | 准确 |
| E-4 默认拒绝 + 路由未登记即起不来 | `policy.py:1-27`、`_api()` `:65-69`、`main.py:489` `policy.verify_against_app(app)` | 准确 |
| E-5 新路由器以 `gated` 挂载 | `main.py:452-479`（`gated = [Depends(deps.enforce)]` 在 `:452`）、`_PRIVATE_PREFIXES` 在 `:96` | 准确 |
| E-6 中间件只做两件无需网络的事 | `web/middleware.ts:1-53`（docstring `:6-17`、matcher `:49-52`） | 准确 |
| E-7 `safeNext()` 是唯一的站内路径守卫 | `web/lib/safeNext.ts:22-39`；签名 `value: string \| string[] \| null \| undefined` ⇒ v1 的 `safeNext(from, '/')` 可直接编译 | 准确 |
| E-8 SW 只缓存 guest 导航、network-first | `web/public/sw.js`：`shouldCacheNavigation` `:56-61`、`isNeverCachePath` `:49-53`、`NEVER_CACHE_PREFIXES` `:47`、install `:75-92`、`handleNavigate` `:147-165`、`CACHE_NAME` `:29` | 准确（行号落在 v1 给的区间内） |
| E-9 根布局每次渲染都取一次 `/me` | `web/app/layout.tsx:25`（robots）、`:41-48`（`loadInitialMe`，`:44` 是 2500 ms）、`:50-62`（`RootLayout`） | 准确 |
| E-10 `apiBase()` 服务端走 `INTERNAL_API_BASE` | `web/lib/api.ts:139-142`（`SERVER_BASE`）、`:107` `TIMEOUT_MS = 8000`；`deploy/systemd/aragon-trading-web.service:22` **确实设了** `INTERNAL_API_BASE=http://127.0.0.1:8000` | 准确（R-6 的前提成立：单进程、回环、不绕 TLS） |
| E-11 文案按用途拆模块是预算纪律 | `web/lib/copy.ts:682-684`；`copy.admin.ts:432-492`（`settings` 块，`recovery` 在 `:461-468`） | 准确 |
| E-12 `RecoverySection` 是完整先例 | `web/components/admin/SettingsForm.tsx:125-165`、装配在 `:474-506`、`const t = copyAdmin.settings` 在 `:26` | 准确 |
| E-13 前端镜像类型与 PATCH 客户端已就位 | `web/lib/types.ts:1490-1498`（`authRecoveryEnabled?` 在 `:1493`）、`adminApi.adminPatchSettings` | 准确 |
| E-14 测试基建可承载 | `web/tests/middleware-serverapi.test.ts` 直接调 `middleware()` 并断言 matcher；`web/vitest.config.ts:11` 有 `server-only` 替身；`api/tests/test_admin_api.py:1068-1088` 是**两处**整 dict 断言 | 准确 |
| **v1 未覆盖**：策略表总数被测试钉住 | `api/tests/test_policy_table.py:223` `assert len(POLICIES) == 122` | 加一行必红 ⇒ **P1-3** |
| **v1 未覆盖**：`npm run ci` 不含首屏预算 | `scripts/ci.mjs:42-48` 只有 ruff / pytest / tsc / eslint / vitest；`web/package.json` 无 `check-bundle` 脚本，只能手跑 `node scripts/check-bundle.mjs` | ⇒ **P1-4** |
| **v1 未覆盖**：部署脚本已有自检与冒烟 | `deploy/ops/deploy.sh:129-158`（import + OpenAPI 自检，`need` 是**子集**断言 ⇒ 加新路由不会炸）；`:205-225` 已有生产冒烟段且失败会 `die` | ⇒ **P1-7** 的落点 |
| **v1 未覆盖**：`get_settings()` 带 `@lru_cache(maxsize=1)` | `api/app/config.py:318-337`；`api/tests/test_recovery.py:441` 用 `monkeypatch.setattr(get_settings(), …)` 改运行时开关 | ⇒ **P2-6** |
| **v1 未覆盖**：`ENABLE_PY_REWRITE` 会引入 `/py/:path*` | `web/next.config.ts:13-19`；中间件 matcher 未排除 | ⇒ **P1-8** |
| **v1 未覆盖**：异步 RSC + `redirect()` 的测试先例 | `web/tests/admin-console.test.tsx:30-36`（`redirect` 抛 `REDIRECT:`）、`:97`（`rejects.toThrow`）、`:102`（`render(await Page())`） | ⇒ **P2-5** |
| **v1 未覆盖**：部署脚本支持分次上线 | `deploy/ops/deploy.sh:6-19`（`--no-src` / `--no-web` / `--no-restart`） | ⇒ **P2-7** |

### R-1 P0（1 条，已修）

| ID | 维度 | 问题 | 落点 |
| --- | --- | --- | --- |
| **P0-1** | 可行性（自相矛盾的设计） | **「关闭开关」这一半的行为会变成无限重定向环，微信里彻底打不开。** 中间件只认 UA、**看不见开关**（`web/middleware.ts:28-47`，D-1 有意如此），所以它对微信请求**永远** rewrite 到 `/blocked/wechat`；而 v1 的拦截页在开关关闭时 `redirect(from)` 回到**原始 pathname**（§27.3.4 `:315-316`）。下一次请求仍带微信 UA ⇒ 又被 rewrite ⇒ 又渲染拦截页 ⇒ 又 redirect……`ERR_TOO_MANY_REDIRECTS`。v1 自己在 §27.3.10 里写"微信请求（开关关闭）＝上述一跳 + 一次 307，可接受"，但那条 307 的落点正是会被再次 rewrite 的路径；`AC-WX-8`（无死循环）只覆盖了 `from === '/blocked/wechat'` 这一种，**恰好漏掉本条**。因为出厂默认开启，这个洞只在"管理员关掉开关之后"暴露，而那时全站微信访客同时失效，属于最难解释的一类事故。 | §27.3.3（`GUARD_PASS_COOKIE` 与 `isGuardPassFresh`）、§27.3.4（新增 `/blocked/wechat/release` 与页面改 `redirect(release)`）、§27.0.1 新增 D-11、AC-WX-21/22/23、R-12 |

> **修法（v2 采用）**：把"开关已关闭"这件事交给**代价为零的 Cookie**，让中间件继续零网络。
> 开关关闭时拦截页不直接跳原路径，而是先跳 `/blocked/wechat/release?to=…`；该 Route Handler 在
> **服务端再确认一次开关**（关闭才发通行 Cookie，开启则 307 回拦截页，因此它不能当绕过入口用），
> 发一个 `wxguard_pass=<epoch秒>`、`Max-Age=60` 的 Cookie 后 307 到目标；中间件见到**新鲜**的通行
> Cookie 就跳过拦截（纯算术，不联网），于是第二跳直达真页面，环被切断。
> **被否决的替代方案**（见 R-4）：在中间件里查开关（破 D-1）、`from` 上加可伪造的查询标记（一行就能绕过）、
> 把拦截搬到根布局（要重写 D-2 与 6 条验收项，改动面远大于收益）。

### R-2 P1（8 条，已修）

| ID | 维度 | 问题 | 落点 |
| --- | --- | --- | --- |
| **P1-1** | 完整性 | `siteGuard()` 的失败兜底**没有写回缓存**：`catch` 里 `return { … ttlSec: FAILURE_TTL_SEC }` 之后就结束了，`cached` 仍为 `null`。于是 R-4 写的"`FAILURE_TTL_SEC=30` 避免每请求撞挂掉的 API"**是死代码**——API 抖动期间，每一次微信页面渲染都要再吃一次 1.5 s 超时，微信用户看到的是 1.5 s（+ 根布局 2.5 s）的停顿，而不是"30 秒内只撞一次"。 | §27.3.5（`catch` 分支写回 `cached`）、AC-WX-13 |
| **P1-2** | 一致性 | `wechat_block_enabled` 的 docstring 明确写"库行若被人工写成 `"true"`/`"yes"` 这类脏值，`== "1"` 会静默地变成关闭，而**默认开启是需求口径**"，紧接着的代码**就是** `raw == "1"`。两者不能同时成立：照代码实施，手工写的 `"true"` 会让开关变关闭，与 §27.2.2 的"默认开启"口径相反。（`get_str` 缺行时返回 `DEFAULTS[key]`，所以 `raw is None` 那半句也是死分支。） | §27.3.7（改为"只有明确的假值才算关"）、AC-WX-20 |
| **P1-3** | 完整性 | `api/tests/test_policy_table.py:223` 是 `assert len(POLICIES) == 122`。加一行 `_api("GET", "/site/guard", …)` 之后这条必红，而 §27.4.3 的文件清单里**没有**这个文件，§27.9 M73 也没提。按清单施工的人会在最后一步撞上一个计划外的红点，而 `AC-WX-17` 自称"`test_policy_table.py` 全绿"。 | §27.4.3、§27.9 M73 第 4 步、AC-WX-17 |
| **P1-4** | 完整性（判据不成立） | `AC-WX-16` 的判据是"`npm run ci` 中 `web/scripts/check-bundle.mjs` 通过"，但 `scripts/ci.mjs:42-48` 只跑 ruff / pytest / tsc / eslint / vitest，**没有**首屏预算这一步；`web/package.json` 里也没有任何脚本调用 `check-bundle.mjs`。照判据跑会得到"通过"（因为它根本没跑），这是一条会自己骗过自己的验收项。 | §27.7 命令口径与 AC-WX-16 |
| **P1-5** | 一致性 | 公开端点 `GET /api/v1/site/guard` 的出参类型只声明在 `web/lib/siteGuard.ts`（`server-only`）里。项目纪律是"后端 schema → `web/lib/types.ts` 镜像，永远改后端真源再同步前端"（`CLAUDE.md:32-34`，`types.ts` 顶部就写着"镜像 `api/app/schemas/`"）。把一个 HTTP 契约类型藏进只能在服务端 import 的模块，等于绕开这条唯一真源：下一个人想在客户端用同一个形状时只能复制一份。 | §27.3.5（改为 `import type { SiteGuard } from './types'`）、§27.3.9（`types.ts` 增加 `SiteGuard`）、§27.5.3 |
| **P1-6** | 可行性（判据不成立） | `AC-WX-11` 要求 `Cache-Control` **逐字等于** `no-store`。中间件与 Next 双双会写这个头：动态 RSC 响应通常被 Next 写成 `private, no-cache, no-store, max-age=0, must-revalidate`，中间件写的那份是否最终胜出取决于渲染模式与版本。逐字断言会让**正确实现**报红，逼着实现者去改 `next.config` 或中间件顺序——那是为了让测试变绿而改产品行为。 | AC-WX-11（改为包含断言）与 §27.5.4 |
| **P1-7** | 完整性 | 本轮新增一个**公开端点**和一条**拦截行为**，但生产侧没有任何自动化观测：`AC-WX-15` 全靠人拿手机在微信里点。而仓库本来就有一条会在失败时 `die` 掉部署的冒烟链（`deploy/ops/deploy.sh:205-225`：首页 / health / reports 零跳转 / authMode / 匿名 401）。新端点与拦截行为不进这条网，等于上线后第一周只能靠用户报障。 | §27.3.12 第 4 步、§27.4.2（`deploy/ops/deploy.sh`）、AC-WX-24 |
| **P1-8** | 完整性 | `next.config.ts:13-19` 是一个**文档化的部署模式**：`ENABLE_PY_REWRITE=1` 时浏览器对 Next 说 `/py/:path*`，由 Next 代理到 FastAPI。中间件 matcher（`web/middleware.ts:49-52`）没有排除 `/py/`，于是该模式下微信里的 XHR/SSE 会被 rewrite 成拦截页 HTML——页面看着"已放行"（若开关关闭），但所有数据请求都拿到一坨 HTML。当前默认关闭，所以不给 P0；但方案不能只在默认形态下正确。 | §27.3.3 matcher、§27.2.3 加一条说明 |

### R-3 P2（11 条，已修 9 条）

| ID | 维度 | 问题 | 落点 |
| --- | --- | --- | --- |
| **P2-1** | 一致性 | D-8 与 §27.5.3 说 `GUARD_HEADER` / `GUARD_WECHAT` 从 `web/middleware.ts` 导出、供 SW"核对同一个头名"，但 `web/public/sw.js` 是被静态托管的纯 JS，**永远不可能** import 一个 TS 常量；而且中间件入口除 `middleware` / `config` 之外多导出符号是没必要的风险面。 | 常量移入 `web/lib/wechat.ts`；`sw.js` 侧用字面量并通过既有 `module.exports` 暴露，`sw-isolation.test.ts` 断言两者相等 |
| **P2-2** | 表述 | `saved: '微信内置浏览器拦截已{state}'` 配 `on: '已开启 · 微信内无法打开'` 会得到"**已已开启**"。（`copy.admin.ts:465-467` 的 `recovery` 现在就有这个毛病，但新代码不该复制它。） | §27.3.9 文案改为 `'微信内置浏览器拦截：{state}'` |
| **P2-3** | 完整性 | `CopyLinkButton` 复制 `window.location.pathname`。当用户是**直接**打开的 `/blocked/wechat`（或 release 回跳落在拦截页）时，复制到的是拦截页 URL，粘贴到系统浏览器只会再看到一屏拦截页。 | 页面把 `path={target}` 传给按钮，按钮只拼 `origin`；AC-WX-12 措辞改为"不作为**可见文本**渲染"（`from` 仍只带 pathname） |
| **P2-4** | 表述 | §27.7 的基线"pytest 972 passed / vitest 260 passed"是黑板 `F-IMPL6` 那一轮的记录，不是本轮开工时的实测。口径（`--collect-only` 不得低于改动前）本身是对的，数字容易被当成目标。 | §27.7 加注来源 |
| **P2-5** | 可复现性 | `wechat-blocked-page.test.tsx` 要测"异步 RSC + `redirect()`"，但没给写法锚点；vitest 里直接 `render(<Page />)` 拿到的是 Promise，必然假红。 | §27.4.3 指名先例 `web/tests/admin-console.test.tsx:30-36,97,102` |
| **P2-6** | 可复现性 | `AC-WX-19` 没写测试怎么写。`get_settings()` 是 `@lru_cache(maxsize=1)`，`monkeypatch.setenv` **不会**改变已缓存的实例，写错了会得到"兜底没生效"的假红。 | AC-WX-19 指名 `monkeypatch.setattr(get_settings(), 'wechat_guard_force_allow', True)`（先例 `api/tests/test_recovery.py:441`） |
| **P2-7** | 完整性 | §27.3.12 说"先上 API 后上 web"，但没给可执行命令；`deploy/ops/deploy.sh` 默认一次把两边都换掉。 | §27.3.12 补 `--no-web` → `--no-src` 两次部署（`deploy/ops/deploy.sh:6-19` 已支持） |
| **P2-8** | 表述 | 运维兜底生效期间（`forcedAllow=true`），有效值恒为"放行"，微信访客每过一次 60 秒的通行窗口就要多走一跳。这是兜底期的正常代价，但没写，排障时会被当成新故障。 | §27.3.11 补一句 |
| **P2-9** | 一致性 | 同时存在两个默认值（`DEFAULTS` 的 `"1"` 与 `SettingsOut.wechatBlockEnabled: bool = True`）。不写清分工，第三个人就会在路由或前端再加一个。 | §27.3.7 写明分工与"禁止再造默认值" |
| **P2-10** | 计数 | P0/P1 修复后 §27.4.1（8 → 9）、§27.4.2（12 → 14）、§27.4.3、验收项上限全部失真。 | 已同步（新增 `AC-WX-21` ~ `AC-WX-24`） |
| **P2-11** | 一致性 | `.env.example` 的注释全是英文，v1 给的示例是中文一行注释。 | `.env.example:66-70` 的英文风格、紧跟 `AUTH_RECOVERY_ENABLED` 之后 |
| **P2-12** | 证据引用 | §27.2.3 非目标 1 把「`/api/` 不经过 Next 中间件」的证据写成「E-14 旁证」，但 E-14 是测试基建（中间件单测 + `server-only` 替身 + 整 dict 断言）。真正的证据是 nginx 配置（`deploy/nginx/aragon-trading.conf:47-62`），评审已实测该文件。 | §27.2.3 第 1 条（已换成 nginx 行号） |

### R-4 被否决的替代方案（说明为什么不动 D-1 / D-2）

| 方案 | 否决理由 |
| --- | --- |
| 让中间件自己读开关（`fetch` 端点或读库） | 直接破掉 `web/middleware.ts:6` 的自我约束与 D-1：每个页面请求多一跳，API 抖动会同时拖慢微信与非微信访客。这是 v1 已经正确拒绝的路，评审不再打开它。 |
| 关闭时 redirect 落在带查询标记的路径（`?wx_skip=1` 之类），中间件看到就放行 | 任何微信用户（或任何被分享到的链接）只要自己加上这个参数就永久绕过拦截——用一个可伪造串行化的开关替掉真开关，比现在的 bug 更糟。 |
| 把拦截整体搬到根布局（`layout.tsx` 读开关后决定是否渲染 `children`） | 概念上更干净（无 rewrite、无 `from`、无环），但要重写 D-2、§27.3.3、§27.3.4 与 AC-WX-5/6/8/9/11 六条验收项，并放弃"渲染前拦截"。收益不足以抵消这一轮的重写风险，因此记为 **Q-5** 留待下一轮评估。 |
| 在 nginx 层做 UA 拦截 | nginx 读不到数据库开关（D-2 已论证），会让设置里那个开关变成装饰。 |

---

## 27.0 概述

本轮要做的东西只有一个开关加一条拦截链路：在管理后台「系统设置」里新增一个**微信内置浏览器访问拦截**
开关，**出厂默认开启**；开启时，用微信打开 `aragontrading.online` 的任何页面都会被拦下，看到一屏
"请在浏览器中打开"的指引（含复制链接），而不是被打死成白屏或微信自家的错误插页；关闭后微信内恢复正常访问。
需求原文要的就是这一件事——"开启以后，微信内部打开之后就让它无法正常打开"——因此本轮刻意把范围压到最小：
不加风控、不做设备指纹、不碰 API 层，也不改 nginx 配置。

为什么要专门设计，而不是在页面里塞一段 `if (ua.includes('MicroMessenger')) alert(...)`：本站的报告、
K 线、权限芯片都是**服务端渲染**的，客户端的判断拦不住 HTML 已经流到微信里；同时站点已有一套必须被尊重的
既有纪律——中间件只做"无需网络"的事（`web/middleware.ts:6`）、`web` 不含任何数据源依赖（`CLAUDE.md:38`）、
Service Worker 只缓存 `guest` 导航（`web/public/sw.js:56-60`）。一个看起来只有 20 行的功能，只要落错层，
就会把这三条同时踩坏：在中间件里查库 = 每个请求多一跳且 API 抖动会拖慢全站；在页面里查库 = 违反依赖方向；
忘了通知 SW = 微信里把"被拦截"这一屏写进离线缓存，之后在系统浏览器里被回放。

因此本设计把职责切成三段，各自只有一个输入：**中间件只认 UA（零网络）→ 拦截页只认开关（一次 5 秒缓存的
服务端读取）→ 开关只存在 `settings` KV 里，由一个公开只读端点暴露。** 三段之间没有共享的运行时假设，
每段都能被单独测试、单独回滚；改动不新增数据库迁移、不新增环境变量（运维兜底那一个是可选的），
上线顺序也只要保证"先 API 后 web"。

> **★v2 修订（P0-1）：还必须有第四段——放行。** 中间件既然看不见开关，就一定会把微信请求
> rewrite 到拦截页；那么"开关关闭"这个状态必须有一个**能把用户送回去且不会被再次 rewrite** 的出口。
> v2 加了一条 `/blocked/wechat/release` 路由 + 60 秒通行 Cookie（D-11，§27.3.4b）：它仍然遵守
> "中间件零网络"这条纪律，代价是关闭态下每次放行多两跳（每 60 秒最多一次）。详见「评审记录」P0-1。

### 27.0.1 关键决策（汇总）

| ID | 决策 | 理由（含证据） |
| --- | --- | --- |
| **D-1** | 判定点放在 **Next 中间件**（`web/middleware.ts`），且**只为 UA 判定**，不引入任何网络调用 | 中间件的既有自我约束是「只做两件**无需网络**的事」（`web/middleware.ts:6`）。全站页面请求都经过它（nginx `location /` → `127.0.0.1:3000`，`deploy/nginx/aragon-trading.conf:101-111`），因此它是唯一能"在渲染之前"下判断的地方；而把开关读取留在 RSC 页里，中间件就仍然是零网络的 |
| **D-2** | 拦截方式 = **rewrite 到 `/blocked/wechat`**（不是 403、不是 API 层拒绝、不是 nginx `map`） | rewrite 保留一次请求、不制造重定向链、不触发微信 webview 自己的错误页（微信对非 2xx 常显示「网页包含违规内容」）；403 会让用户以为站点坏了，而我们想让他看到"改用浏览器打开"的指引。nginx `map` 方案要求改配置 + `reload`，且 nginx 读不到数据库里的开关（`deploy/nginx/aragon-trading.conf` 全文只有静态配置） |
| **D-3** | 开关存 `settings` KV，键 **`site.wechat_block_enabled`**，默认 **`"1"`**（开启），**零迁移** | `settings` 表就是 `(key String(64) PK, value Text)` 的 KV（`api/app/models/watchlist.py:22-26`），`site.wechat_block_enabled` 25 字符；既有 `workflow.enabled` 就是同一形态（`api/app/services/settings_service.py:34,46,145-147`） |
| **D-4** | 新增公开只读端点 **`GET /api/v1/site/guard`**，返回 `{wechatBlockEnabled, ttlSec, forcedAllow}` | 拦截页是 RSC，可以直接读库？**不行**：`web` 不含任何数据源依赖（`CLAUDE.md:38`）。所以必须有一个 HTTP 面。它必须 `public`（微信里来的访客通常未登录），且只吐一个布尔，没有信息泄露面 |
| **D-5** | 拦截页侧 **5 秒进程内缓存**，读取失败 **fail-closed**（有旧值用旧值，无旧值按"开启"处理） | 开关的用途就是"拦住"，在 API 抖动时放行等于承诺失效；而"页面读不到开关"本身不是可用性事故（API 挂了微信用户本来也看不到内容）。5 秒让"改完设置"接近即时 |
| **D-6** | 拦 **移动微信 + 桌面微信内置浏览器**；**不拦企业微信（`wxwork`）** | 企业微信 UA 形如 `… wxwork/4.1.6 MicroMessenger/7.0.1 …`，同时含 `MicroMessenger`；企业微信是办公场景，误伤代价高（客户/同事在办公 IM 里点开链接是正常用法）。留 **Q-1** 作为一行可改的开关 |
| **D-7** | 传给拦截页的 `from` **只带 pathname，不带 query** | 站内确有把凭据放进 URL 的场景（run SSE 用 `?token=`，见 `web/lib/siteGuard` 相关既有约定与 `api/app/services/sse_token.py`）。把整条 URL 塞进 `?from=` 会把它写进拦截页、日志与 `Referer`。丢 query 的代价只是"关闭开关后回到没有 tab 的页面"，可接受 |
| **D-8** | 拦截响应打 **`X-Aragon-Guard: wechat`** + `Cache-Control: no-store` + `Vary: Cookie, User-Agent`，并让 SW **见到 `X-Aragon-Guard` 就不缓存** | SW 只缓存 `X-Aragon-Viewer: guest` 的导航（`web/public/sw.js:56-60`），而拦截页恰好是 guest 导航；不挡住它，微信里就会把"被拦截"这一屏写进离线缓存，之后在系统浏览器离线时被翻出来（`web/public/sw.js:147-165` 的 network-first 失败分支） |
| **D-9** | 后台开关 = `SettingsForm` 新增 `WechatGuardSection`，**严格布尔**（`1`/`"true"`/`null` 一律 `422 invalid_setting`），独立保存、写 `settings.update` 审计 | 与既有 `authRecoveryEnabled` 完全同构（`api/app/services/settings_service.py:132,160-163`；前端 `web/components/admin/SettingsForm.tsx:125-165`），零新范式 |
| **D-10** | 运维兜底：环境变量 **`WECHAT_GUARD_FORCE_ALLOW=1`** 强制放行（只影响公开端点的"有效值"，不改库里的设置） | 最坏情况是"管理员在微信里开了开关、又在微信里想关掉"——微信里已经打不开后台了。兜底必须**不依赖数据库改动**：改一个环境变量重启 API 即可（`deploy/ops/deploy.sh` 的常规路径） |
| **D-11** ★v2 修订（P0-1） | 开关**关闭**时的放行 = 一条 `/blocked/wechat/release` 路由 + 60 秒通行 Cookie（`wxguard_pass`），中间件只读 Cookie、仍**零网络** | 中间件看不见开关，所以"关闭时 redirect 回原路径"必然被再次 rewrite ⇒ 无限重定向（评审 P0-1）。放行状态必须由**请求自带的、代价为零的东西**表达。Cookie 由服务端（Route Handler）在**再次确认开关为关闭**之后才签发，所以它不是绕过入口；`Max-Age=60` 把"关→开"的残留放行窗口压到 60 秒，与 D-5 的 5 秒读缓存同一量级。被否决的可伪造方案（`?wx_skip=1`）见评审 R-4 |
| **D-12** ★v2 修订（P1-8） | 中间件 matcher 追加排除 **`py/`** | `web/next.config.ts:13-19`：`ENABLE_PY_REWRITE=1` 时浏览器经 `/py/:path*` 访问 API。这不是页面文档，若被 rewrite 成拦截页 HTML，会让"开关关闭"的站点在该部署模式下所有 XHR/SSE 都拿到 HTML。当前默认关闭该模式，但方案不能只在默认形态下正确 |

---

## 27.1 事实底座（E-1 ~ E-14，均为本次逐条核对的当前工作树）

| ID | 事实 | 证据 |
| --- | --- | --- |
| **E-1** | 设置 KV 的读写与校验都在 `settings_service`：`DEFAULTS` 静态默认、`BOOL_FIELDS` 严格布尔、`validate_field` 分派、`get_all` 出参、`update` 全量校验后写 | `api/app/services/settings_service.py:39-47`（DEFAULTS）、`:132`（`BOOL_FIELDS = {"authRecoveryEnabled": …}`）、`:133`（`SETTING_FIELDS`）、`:150-170`（`validate_field` 严格拒绝 `1`/`"true"`）、`:173-179`（`get_all`）、`:182-202`（`update` 先校验全部字段，再写、返回 `{field:{from,to}}`） |
| **E-2** | 后台设置的出入参模型是 `SettingsOut`（Pydantic），字段与 `get_all` 一一对应 | `api/app/schemas/admin.py:263-269` |
| **E-3** | `GET/PATCH /admin/settings`、权限 `admin.settings.manage`、每次保存写 `settings.update` 审计并 `commit` | `api/app/routers/admin.py:455-474`；`api/app/security/policy.py:238-239` |
| **E-4** | 策略表是**默认拒绝**且与真实路由强一致：任一路由未登记 → 进程起不来 | `api/app/security/policy.py:1-27`（模块文档）、`:65-69`（`_api()` 补 `/api/v1` 前缀、重复即 `RuntimeError`）、`api/app/main.py:489`（`policy.verify_against_app(app)`） |
| **E-5** | 新路由器要在 `create_app()` 里以 `gated=[Depends(deps.enforce)]` 挂载；`/api/v1/{auth,admin,watchlist,me}` 是"带身份、`no-store`"家族 | `api/app/main.py:450-479`、`:96`（`_PRIVATE_PREFIXES`） |
| **E-6** | `web/middleware.ts` 现在只做两件事：打 `X-Aragon-Viewer`、`/admin`+`/account` 无 Cookie 时 307 到 `/login?next=`；matcher 已排除静态资源 / `_next/image` / `favicon.ico` / `sw.js` / `logo/` | `web/middleware.ts:1-53`（docstring 在 `:6`，matcher 在 `:49-52`） |
| **E-7** | `safeNext()` 是唯一的"站内相对路径"守卫（拒绝 `//host`、反斜杠、控制字符、`/login`、`/register`） | `web/lib/safeNext.ts:22-39` |
| **E-8** | SW 只缓存 `ok` + `basic` + 非黑名单 + `X-Aragon-Viewer: guest` 的导航；导航是 network-first，失败回落到缓存，再失败回落 `offlineNotice()` | `web/public/sw.js:45-60`（判定）、`:75-92`（install 预缓存壳）、`:147-165`（`handleNavigate`）、`:29-47`（缓存名与黑名单 `NEVER_CACHE_PREFIXES`） |
| **E-9** | 根布局对所有路由生效，且**每次渲染都尝试取一次 `/me`**（2.5 s 超时，失败降级为游客）；站点级 `robots: {index:false, follow:false}` 已经写了 | `web/app/layout.tsx:25`（robots）、`:41-48`（`loadInitialMe`）、`:50-60`（`RootLayout`） |
| **E-10** | `apiBase()` 在服务端返回 `INTERNAL_API_BASE ?? NEXT_PUBLIC_API_BASE ?? http://127.0.0.1:8000`；`serverApi()` 是 `server-only` 且转发 `aragon_sid` | `web/lib/api.ts:105-106,139-142`；`web/lib/serverApi.ts:1-23` |
| **E-11** | 文案按用途拆模块是**预算纪律**：`copy` 整份进首屏 chunk，所以鉴权/后台各自独立文件 | `web/lib/copy.ts:682-684`（注释原文）、`web/lib/copy.admin.ts:432-492`（后台设置文案块） |
| **E-12** | 后台已有一个"严格布尔开关"的完整先例可抄：独立保存 + `queryClient.setQueryData` + `notify.success` + 后端未返回该键时整区不渲染 | `web/components/admin/SettingsForm.tsx:125-165`（`RecoverySection`）、`:474-506`（`SettingsForm` 装配） |
| **E-13** | 前端镜像类型 `AdminSettings` 与 `adminApi.adminPatchSettings(body: Partial<AdminSettings>)` 已就位 | `web/lib/types.ts:1490-1498`；`web/lib/api.admin.ts:189-192` |
| **E-14** | 既有测试基建可以直接承载"中间件按 UA 拦截"的用例：中间件被直接单元测试、`server-only` 在 vitest 里有空替身；后端设置测试断言的是**整个 dict** | `web/tests/middleware-serverapi.test.ts:1-68`（用 `NextRequest` 直接调 `middleware()`）、`web/vitest.config.ts:11`（`server-only` stub）、`api/tests/test_admin_api.py:1068-1076`（默认值整 dict 断言 → **本轮的修改点**）、`:1122-1126`（逐字段严格校验）、`:1090-1093`（审计 `changes`） |

**被本设计排除的既有假设**（避免实现者走错路）：

* **`/api/` 不经过 Next 中间件。** nginx 把 `/api/` 直连 FastAPI（`deploy/nginx/aragon-trading.conf:47-62`），
  所以"拦微信"只对**页面文档**成立。这是有意的（见 §27.2 非目标），不是遗漏。
* **Next 的边缘中间件不能读库。** 若有人在中间件里直接 `fetch` 数据库或 API，就把 E-6 的自我约束打破了；
  本设计明确禁止，并把开关读取放在 RSC（§27.3.5）。
* **`Server-Timing`/`X-Request-Id` 之类是 API 中间件加的**（`api/app/main.py:390-424`），拦截页不经过这段代码。

---

## 27.2 需求口径（先对齐语义，再谈实现）

### 27.2.1 「微信打开」的判定

| 场景 | UA 特征 | 是否拦截 | 依据 |
| --- | --- | --- | --- |
| 微信 iOS（`Safari/604.1 … MicroMessenger/8.0.44(0x18002c2b) NetType/WIFI Language/zh_CN`） | 含 `MicroMessenger`，不含 `wxwork` | **拦** | 需求主场景 |
| 微信 Android（`… Chrome/107 … MQQBrowser/6.2 … MicroMessenger/8.0.44 …`） | 含 `MicroMessenger` | **拦** | 需求主场景 |
| 微信小程序 webview（`… MicroMessenger/8.0.x miniProgram …`） | 含 `MicroMessenger` | **拦** | 同一渲染内核，交互同样受限；小程序里点开外链本就是"半个网页" |
| 桌面微信内置浏览器（`… MicroMessenger/7.0.20 … WindowsWechat`） | 含 `MicroMessenger` | **拦** | D-6：口径统一为"微信内置浏览器"，避免"手机上拦、电脑上不拦"的口径分裂 |
| 企业微信（`… wxwork/4.1.6 MicroMessenger/7.0.1 …`） | 含 `wxwork` | **不拦** | D-6 / Q-1 |
| 系统浏览器（Safari / Chrome / Edge / Firefox）、App 内其它 webview（支付宝、微博、钉钉） | 无 `MicroMessenger` | **不拦** | 只做需求说的那一件事（Q-3） |
| 空 / 缺失 UA（爬虫、`curl`） | 空 | **不拦** | 空 UA 无法判定；把不可判定当"微信"会把监控和预检一起打死 |

判定函数一律**小写化后子串匹配**：`ua.toLowerCase()` 含 `micromessenger` 且不含 `wxwork`。
不引入正则、不引三方库、不查 IP、不查 Referer —— 后三者都会让"同一台手机同一个链接结果不同"，
运维无法用 `curl` 复现（附录 B 的验收脚本正是靠 UA 复现的）。

### 27.2.2 「默认开启」的准确含义

* 库里**没有** `site.wechat_block_enabled` 这一行时 → 有效值 = **开启**（`DEFAULTS` 给 `"1"`）。
  也就是说：全新数据库、全新部署，**不需要任何人点一下**，微信里就按需求被拦。
* 管理员把它改成关闭（`"0"`）→ 有效值 = 关闭。把这一行**删掉**（`rm` 或 SQL `DELETE`）→ 回到默认**开启**。
  这条语义要写进 `wechat_block_enabled()` 的 docstring 与测试（`AC-WX-20`）。

### 27.2.3 非目标（明确不做，附理由）

1. **不做 API 层 UA 拦截。** `/api/` 在 nginx 直连 API（`deploy/nginx/aragon-trading.conf:47-62`；★v2 修订（P2-12）：v1 此处写"E-14 旁证"，但 E-14 是测试基建，证据应为 nginx 配置行），中间件看不见；而页面已经被拦，
   微信里没有任何可达入口。若连 API 一起拦，会误伤脚本主体（`service`，`Authorization: Bearer`，不带微信 UA 也会被误判风险）与监控探针，收益为零、风险明确。
   *扩展点*：若将来真要拦，正确位置是 `api/app/main.py` 的 `_observability_and_security` 里加一条 UA 判定
   （约 8 行），不要在路由里逐个加。
   *★v2 修订（P1-8）*：这也是为什么中间件的 matcher **必须排除 `/py/`**（D-12）——`ENABLE_PY_REWRITE=1`
   时 `/py/:path*` 是 API 流量而不是页面文档，把它 rewrite 成拦截页只会让"已放行"的站点数据全红。
2. **不做 nginx `map $http_user_agent`。** 它读不到数据库开关（D-2），会让"设置里那个开关"变成骗人的装饰。
3. **不做"关闭后 0 秒生效"，也不做"开回来 0 秒生效"。** 关闭的生效上限 = `ttlSec`（5 秒），写进后台文案（`copy.admin` 的 `wechat.delayHint`），避免"我关了怎么还有人在微信里被拦"的工单。★v2 修订（P0-1）：**反方向**还有一个窗口——已经被签发通行 Cookie 的微信客户端（D-11）最多再放行 **60 秒**；这个数字写进 `copy.admin` 的 `wechat.reEnableHint`，与"5 秒"并列说明，不能让管理员以为开关是二进制瞬时的。
4. **不做 UA 伪造防护。** 浏览器 webview 里普通用户改不了 UA；能改 UA 的人也不是这个开关的目标读者。
5. **不做白名单开关（域名/路径/用户）。** 需求没要，且每加一维就多一处绕过面（Q-2）。

---

## 27.3 技术设计

### 27.3.1 架构与决策链

```
                        ┌──────────────────────────────────────────────┐
 微信内置浏览器          │  nginx  aragontrading.online                 │
 UA 含 MicroMessenger   │  location /  ─────────────► 127.0.0.1:3000    │
        │               └──────────────────────────────────────────────┘
        ▼                                    │
 ┌─────────────────────────────────────────┐ │
 │ Next middleware (web/middleware.ts)      │◄┘  每个页面请求都进这里
 │  ① isWeChatWebView(ua)?                  │
 │     否 → 原有逻辑（Viewer 头 / 307）      │
 │     是 → rewrite /blocked/wechat?from=§  │
 │          + X-Aragon-Guard: wechat        │
 │          + Cache-Control: no-store       │
 └─────────────────────────────────────────┘
        │ rewrite（不是 302，不是 403）
        ▼
 ┌─────────────────────────────────────────┐       ┌────────────────────────────┐
 │ RSC page /blocked/wechat                 │──────►│ GET /api/v1/site/guard     │
 │  siteGuard()  ← 5 s 进程内缓存           │◄──────│ {wechatBlockEnabled,       │
 │  开关=开 → 渲染指引页                     │       │  ttlSec, forcedAllow}      │
 │  开关=关 → redirect(release)             │       └────────────────────────────┘
 └─────────────────────────────────────────┘                    ▲
                                                                │
                                        settings KV: site.wechat_block_enabled
                                        （后台「系统设置」→ PATCH /admin/settings）
```

> **★v2 修订（P0-1）：图里那条 `redirect(release?to=…)` 是 v2 唯一的架构增量。** 开关关闭时，
> 拦截页不再直接跳回原路径（跳回去会被中间件再次 rewrite，形成无限环），而是先到
> `/blocked/wechat/release?to=…`：该 Route Handler **复核开关**，关闭才 `Set-Cookie: wxguard_pass`
> （60 秒）并 307 到目标，开启则 307 回拦截页。中间件见到新鲜的通行 Cookie 就跳过 rewrite
> （纯算术，零网络）。完整时序见 §27.3.4b，决策见 D-11，风险见 R-12。

三条边界（对应 `CLAUDE.md` 的三条不变量，一条都没动）：

* **中间件不联网、不读库**（E-6 的自我约束保持成立）。★v2：通行 Cookie 只做数字比较，没有破坏这条边界（D-11）。
* **前端不读库、不直连数据源**（`CLAUDE.md:38`）：只调 API 的一个公开端点。
* **Schema 真源仍是 Alembic**：本轮**不新增表、不加列**，`settings` KV 天然容纳（`api/app/models/watchlist.py:22-26`）。

### 27.3.2 一次请求的完整时序（开关=开启，微信内）

1. 用户在微信里点开 `https://aragontrading.online/600519.SH?section=risks`。
2. nginx `location /` 转发到 Next（`deploy/nginx/aragon-trading.conf:101-111`）。
3. `middleware()` 判定 `isWeChatWebView(ua) === true` → 构造 rewrite：
   * `pathname = /blocked/wechat`
   * `search = ''`，再 `searchParams.set('from', '/600519.SH')`（**丢掉 query**，D-7）
   * 响应头加 `X-Aragon-Guard: wechat`、`Cache-Control: no-store`、`Vary` 追加 `User-Agent`
4. Next 渲染 `/blocked/wechat`（RSC）。根布局照旧执行（`loadInitialMe` 2.5 s 超时会降级，不影响拦截页内容，E-9）。
5. 页面调 `siteGuard()`：缓存未命中 → `fetch(${apiBase()}/api/v1/site/guard, {cache:'no-store', signal: AbortSignal.timeout(1500)})`。
6. 端点读 KV（`wechat_block_enabled(db)`）→ `{"wechatBlockEnabled": true, "ttlSec": 5, "forcedAllow": false}`。
7. 页面 `wechatBlockEnabled === true` → 渲染指引页（无身份、`no-store`、`X-Robots-Tag` 由根布局的 robots 兜住）。
8. 浏览器执行 SW 的 `handleNavigate`：因为响应带 `X-Aragon-Guard`，**不入缓存**（§27.3.8），但正常展示。

**同一请求在"开关=关闭"时（★v2 / P0-1）**：第 1–5 步完全相同，之后——

6′. 端点 → `{"wechatBlockEnabled": false, "ttlSec": 5, "forcedAllow": false}`。
7′. 页面 `wechatBlockEnabled === false` → `redirect('/blocked/wechat/release?to=%2F600519.SH')`。
8′. `release` 再次 `siteGuard()`（可能命中同一进程缓存）→ 仍为关闭 → `Set-Cookie: wxguard_pass=<epoch>; Max-Age=60` + `307 /600519.SH`。
9′. 浏览器重新请求 `/600519.SH`：中间件看到新鲜的通行 Cookie → **不 rewrite** → 渲染真页面。
    此后 60 秒内同一浏览器的页面导航都是 1 跳；60 秒后再走一次 7′–9′。

### 27.3.3 中间件改造（逐行可实现的伪代码）

`web/lib/wechat.ts`（**新文件，纯函数、零依赖，可在边缘运行时执行**）：

```ts
/** 微信内置浏览器的 UA 令牌（小写比较）。 */
const WECHAT_UA_TOKEN = 'micromessenger';
/** 企业微信的 UA 令牌：同时含 MicroMessenger，必须先排除（D-6）。 */
const ENTERPRISE_WECHAT_UA_TOKEN = 'wxwork';

/** 被拦下之后统一落到这一条路由；中间件、拦截页、放行路由共用一个常量，禁止各写一份字面量。 */
export const WECHAT_BLOCK_PATH = '/blocked/wechat';
/** ★v2 修订（P0-1）：开关关闭时的放行入口（Route Handler，见 §27.3.4b / D-11）。 */
export const WECHAT_RELEASE_PATH = '/blocked/wechat/release';
/**
 * ★v2 修订（P2-1）：被拦下的响应打这个头，SW 见到就不入缓存（D-8）。
 *
 * 常量放在这里而**不是** `web/middleware.ts`：`web/public/sw.js` 是被静态托管的纯 JS，
 * 永远不可能 import 一个 TS 常量，所以"共用一个头名"只能靠测试断言（`sw-isolation.test.ts`
 * 比对两边），把常量留在中间件入口里既不能让 SW 共享，又多出一个不必要的导出面。
 */
export const GUARD_HEADER = 'X-Aragon-Guard';
export const GUARD_WECHAT = 'wechat';
/** ★v2 修订（P0-1）：放行 Cookie 的名与有效期（D-11）。值 = 签发时刻的 epoch 秒。 */
export const GUARD_PASS_COOKIE = 'wxguard_pass';
export const GUARD_PASS_TTL_SEC = 60;

/**
 * 这个 UA 是不是"微信内置浏览器"？
 *
 * 只做小写子串判定，故意不解析版本号：微信 6.x / 7.x / 8.x 都带 `MicroMessenger`，
 * 而任何"版本区间"都只会在下一次微信升级后变成 bug。
 * 空 UA 一律 false —— 不可判定不等于"是微信"，否则监控与预检会被自己的拦截打死。
 */
export function isWeChatWebView(userAgent: string | null | undefined): boolean {
  if (!userAgent) return false;
  const ua = userAgent.toLowerCase();
  if (!ua.includes(WECHAT_UA_TOKEN)) return false;
  return !ua.includes(ENTERPRISE_WECHAT_UA_TOKEN);
}

/**
 * 拦截页要跳回哪里：`?from=` 只带 pathname（D-7），且必须挡住"跳回自己"的死循环。
 */
export function blockedReturnPath(from: string | string[] | null | undefined): string {
  const next = safeNext(from, '/');
  // 落到"拦截页自己"或"放行页自己"都等于跳回自己 → 一律收敛到首页（否则开关关闭时死循环）。
  if (next === WECHAT_BLOCK_PATH || next.startsWith(`${WECHAT_RELEASE_PATH}`)) return '/';
  return next;
}

/**
 * ★v2 修订（P0-1 / D-11）：这份通行 Cookie 还新鲜吗？
 *
 * 值是签发时刻的 **epoch 秒**（十进制字符串）。四类输入一律判"不新鲜"，宁可多拦一次：
 * 空值 / 非纯数字（含负号、小数点、科学计数法）/ 超过 60 秒 / **未来时间超过 30 秒**
 * （时钟漂移或手改；不挡住的话 `999999999999` 就是一张永久通行证）。
 * 纯算术、零网络、无分配之外的开销 —— 中间件里可以用。
 */
export function isGuardPassFresh(value: string | null | undefined, nowMs: number = Date.now()): boolean {
  if (!value || !/^\d{1,12}$/.test(value)) return false;
  const ageSec = nowMs / 1000 - Number(value);
  return ageSec >= -30 && ageSec < GUARD_PASS_TTL_SEC;
}

/** ★v2 修订（P0-1）：签发值。抽成纯函数是为了让单测不必构造 Response / CookieJar。 */
export function guardPassValue(nowMs: number = Date.now()): string {
  return String(Math.floor(nowMs / 1000));
}
```

> `blockedReturnPath` 复用 `safeNext`（`web/lib/safeNext.ts:22-39`）而不是另写一套校验：
> 开放重定向的口径只能有一份。**必须**处理 `from === '/blocked/wechat'`——否则开关关闭后
> 页面会 `redirect('/blocked/wechat')` → 再次渲染 → 再 redirect，浏览器报重定向过多（`AC-WX-8`）。
> ★v2 修订（P0-1）：`/blocked/wechat/release*` 同样收敛到 `/`（它也是"跳回自己"），
> 并且这只是**第二道**保险——真正的终止机制是下面中间件的通行 Cookie。

`web/middleware.ts` 的改动（保留原有全部行为，只插入两段；★v2 修订（P2-1）：头名与 Cookie 名不再从这里导出，统一在 `web/lib/wechat.ts`）：

```ts
import { NextResponse, type NextRequest } from 'next/server';

import { safeNext } from '@/lib/safeNext';
import {
  GUARD_HEADER,
  GUARD_PASS_COOKIE,
  GUARD_WECHAT,
  WECHAT_BLOCK_PATH,
  isGuardPassFresh,
  isWeChatWebView,
} from '@/lib/wechat';

const SESSION_COOKIE_NAME = 'aragon_sid';
const VIEWER_HEADER = 'X-Aragon-Viewer';
const PROTECTED_PREFIXES = ['/admin', '/account'];

function isProtected(pathname: string): boolean { /* 原样保留 */ }

/** 微信内置浏览器 → rewrite 到拦截页；保留 pathname 作为关闭开关后的落点。 */
function blockWeChat(request: NextRequest): NextResponse {
  const target = request.nextUrl.clone();
  target.pathname = WECHAT_BLOCK_PATH;
  target.search = '';
  target.searchParams.set('from', request.nextUrl.pathname);

  const response = NextResponse.rewrite(target);
  response.headers.set(GUARD_HEADER, GUARD_WECHAT);
  // 拦截页与"当前是谁"无关，但也不该被任何缓存留住（微信里缓存一屏拦截页是最坏的结果）。
  response.headers.set(VIEWER_HEADER, 'guest');
  response.headers.set('Cache-Control', 'no-store');
  response.headers.append('Vary', 'Cookie');
  response.headers.append('Vary', 'User-Agent');
  return response;
}

export function middleware(request: NextRequest) {
  const { pathname, search } = request.nextUrl;

  // ① 拦截页与放行路由自身直接放行：即便 rewrite 会被再次经过（不同 Next 版本行为不同），
  //    也绝不递归。★v2 修订（P0-1）：判定从"相等"改成"前缀"，因为下面多了一个
  //    /blocked/wechat/release；它必须能在微信里被访问，否则放行机制自己会被拦。
  if (pathname === WECHAT_BLOCK_PATH || pathname.startsWith(`${WECHAT_BLOCK_PATH}/`)) {
    const passthrough = NextResponse.next();
    passthrough.headers.set(VIEWER_HEADER, 'guest');
    passthrough.headers.set('Cache-Control', 'no-store');
    return passthrough;
  }

  // ② 微信判定**先于**登录重定向：微信里的 /admin 应该看到"请在浏览器打开"，
  //    而不是被 307 送到一个同样打不开的 /login。
  //    ★v2 修订（P0-1）：手持**新鲜**通行 Cookie 时走正常路径 —— 这是终止"开关关闭态
  //    重定向环"的唯一机制（D-11）。它不削弱拦截：Cookie 只在服务端确认开关为关闭之后
  //    才签发，且 60 秒过期。
  if (isWeChatWebView(request.headers.get('user-agent')) && !isGuardPassFresh(request.cookies.get(GUARD_PASS_COOKIE)?.value)) {
    return blockWeChat(request);
  }

  // ③ 以下保持既有逻辑不变（E-6）：无 Cookie 的 /admin、/account → 307 /login?next=
  const hasSession = request.cookies.has(SESSION_COOKIE_NAME);
  if (!hasSession && isProtected(pathname)) { /* 原样保留 */ }

  const response = NextResponse.next();
  response.headers.set(VIEWER_HEADER, hasSession ? 'user' : 'guest');
  response.headers.append('Vary', 'Cookie');
  return response;
}

/**
 * ★v2 修订（P1-8）：`py/` 必须排除。
 *
 * `ENABLE_PY_REWRITE=1`（web/next.config.ts:13-19）时 `/py/:path*` 是浏览器的 **API 流量**，
 * 不是页面文档；把它 rewrite 成拦截页会让"已放行"的站点所有 XHR/SSE 拿到 HTML。
 */
export const config = { matcher: ['/((?!_next/static|_next/image|favicon.ico|sw.js|logo/|py/).*)'] };
```

> **禁止在这个文件里发起任何网络请求（§27 D-1 / R-5）。** 开关的读取一律留在 RSC（§27.3.5）；
> 中间件只允许读 `user-agent` 与 Cookie 这两个**免费**的量。这条注释要原样落进代码，
> `web/tests/middleware-wechat.test.ts` 里留一条锚点注释指向它。

**为什么把拦截页自身那条放在最前**：顺序一旦反过来，`/blocked/wechat` 会被 rewrite 成
`/blocked/wechat?from=/blocked/wechat`，行为随 Next 小版本变化（是否重跑中间件），是那种
"上线当天正常、升级后白屏"的经典坑。放最前 + **前缀**判定，两种情况都安全，而且顺带让
`/blocked/wechat/release` 能被执行。

> **★v2 修订（P0-1）：为什么必须有一条通行 Cookie。** 中间件看不见开关（D-1 有意如此），
> 所以它对微信请求是**无条件** rewrite 的。若"开关关闭"时拦截页直接 `redirect(from)` 回原
> pathname，那次新请求依然带微信 UA ⇒ 又被 rewrite ⇒ 又 redirect ⇒ 浏览器
> `ERR_TOO_MANY_REDIRECTS`。也就是说 v1 的方案里"关闭开关"这一半是**不可用**的。
> 放行状态必须由请求自己携带（Cookie），而不是由服务端"记住"某个跳转。三条被否决的替代
> 方案（中间件查库、可伪造的 `?wx_skip=1`、把拦截搬到根布局）见「评审记录」R-4。

**响应状态码是 200（rewrite 的语义），不是 403。** 理由（D-2）：微信 webview 对 4xx/5xx 常替换成
自家的错误插页，用户看不到我们的指引。这一点必须在评审中被显式接受，并写进 `AC-WX-6`
（断言"rewrite 目标"而不是"403"）。

### 27.3.4 拦截页 `/blocked/wechat`

位置：`web/app/blocked/wechat/page.tsx`（**App Router**，`next ^15.1.7`，`searchParams` 是 Promise）。

```tsx
import type { Metadata } from 'next';
import { redirect } from 'next/navigation';

import { CopyLinkButton } from '@/components/site/CopyLinkButton';
import { copyWechatGuard as t } from '@/lib/copy.wechatGuard';
import { siteGuard } from '@/lib/siteGuard';
import { WECHAT_RELEASE_PATH, blockedReturnPath } from '@/lib/wechat';

/** 开关是运行时读的：这一页**绝不能**被静态预渲染（否则构建期的值会被永久烧进产物）。 */
export const dynamic = 'force-dynamic';
export const revalidate = 0;

export const metadata: Metadata = { title: t.title };

export default async function WeChatBlockedPage({
  searchParams,
}: {
  searchParams: Promise<{ from?: string | string[] }>;
}) {
  const { from } = await searchParams;
  const target = blockedReturnPath(from);

  // 每次进入都读（有 5 秒缓存）：管理员关掉开关后，微信里最多再被拦 5 秒（D-5）。
  const guard = await siteGuard();
  // ★v2 修订（P0-1）：**不能**直接 redirect(target)。中间件看不见开关，会把这次新请求
  // 再 rewrite 回本页 ⇒ 无限重定向。必须先经放行路由（它复核开关并签发 60 秒通行 Cookie），
  // 见 §27.3.4b 与 D-11。
  if (!guard.wechatBlockEnabled) {
    redirect(`${WECHAT_RELEASE_PATH}?to=${encodeURIComponent(target)}`);
  }

  return (
    <main className="flex min-h-dvh items-center justify-center p-6">
      <div className="max-w-[520px] text-center">
        <p className="text-[12px] tracking-[0.14em] text-[var(--text-tertiary)]">ARAGON</p>
        <h1 className="mt-2 text-[18px] font-semibold tracking-tight text-[var(--text-primary)]">{t.title}</h1>
        <p className="mt-2 text-[12.5px] leading-relaxed text-[var(--text-secondary)]">{t.lead}</p>
        <ol className="mt-4 space-y-1.5 text-left text-[12.5px] leading-relaxed text-[var(--text-secondary)]">
          {t.steps.map((step, index) => (
            <li key={step} className="flex gap-2">
              <span className="mono shrink-0 text-[var(--text-tertiary)]">{index + 1}.</span>
              <span>{step}</span>
            </li>
          ))}
        </ol>
        <div className="mt-5 flex items-center justify-center gap-2">
          {/* ★v2 修订（P2-3）：把落点作为 path 传进去，不再依赖 window.location.pathname。 */}
          <CopyLinkButton path={target} label={t.copy} copiedLabel={t.copied} failedLabel={t.failed} />
        </div>
        <p className="mt-5 text-[11.5px] leading-relaxed text-[var(--text-tertiary)]">{t.note}</p>
      </div>
    </main>
  );
}
```

设计要点（每条都有对应验收项）：

1. **无身份**：页面不调 `serverApi()`、不渲染用户名/额度（`AC-WX-12`）。即使有人在微信里带着
   `aragon_sid` 打开，这一屏也不含任何可被肩窥/截图泄露的身份信息。
2. **不回声 `from`**：`from` 只用于算出 `target`，**不作为可见文本渲染**（D-7 的落地）。
   ★v2 修订（P2-3）：它会作为 `CopyLinkButton` 的 `path` prop 出现在 RSC payload 里 —— 那是
   站内路径（无 query、无 token），与"渲染给用户看"是两件事；`AC-WX-12` 的措辞按此改写。
3. **`copy link` 复制的是 `origin + path`**（`path` 由页面传入，天然不含 query），
   低版本 iOS 微信 `navigator.clipboard` 不可用时降级为"长按手动复制"的提示文案。
4. **样式只用既有令牌**（`--text-primary` / `--text-secondary` / `--text-tertiary` / `--accent` 等，
   与 `web/app/error.tsx:15-43` 同一套写法），不新增 CSS 变量、不动 `globals.css`。
5. **文案独立模块** `web/lib/copy.wechatGuard.ts`：`copy` 整份进首屏 chunk（`web/lib/copy.ts:682-684`），
   拦截页文案放进去会白白抬高首屏预算（`AC-WX-16`）。

### 27.3.4b ★v2 新增：放行路由 `/blocked/wechat/release`（P0-1 / D-11）

位置：`web/app/blocked/wechat/release/route.ts`（Route Handler —— **只有它能给同一个响应既
`Set-Cookie` 又 307**；RSC 渲染期 `cookies().set()` 是禁止的，客户端组件 `document.cookie` 方案
会先闪一帧拦截页）。

```ts
import { NextResponse, type NextRequest } from 'next/server';

import { siteGuard } from '@/lib/siteGuard';
import {
  GUARD_PASS_COOKIE,
  GUARD_PASS_TTL_SEC,
  WECHAT_BLOCK_PATH,
  blockedReturnPath,
  guardPassValue,
} from '@/lib/wechat';

/** 开关是运行时读的：这条路由也绝不能进静态化。 */
export const dynamic = 'force-dynamic';

/**
 * 开关**关闭**时的放行一步。中间件只读 Cookie（零网络），所以"开关已关闭"这件事必须由
 * 本路由确认后写进 Cookie —— 否则微信客户端的每一次新请求都会被无条件 rewrite 回拦截页。
 *
 * 安全口径：本路由**不是**绕过入口。它每次都用 `siteGuard()` 复核开关，开关为开启时不发
 * Cookie 并 307 回拦截页；`to` 一律过 `safeNext`（`web/lib/safeNext.ts:22-39`）。
 */
export async function GET(request: NextRequest): Promise<NextResponse> {
  const to = blockedReturnPath(request.nextUrl.searchParams.get('to'));
  const guard = await siteGuard();

  const target = new URL(guard.wechatBlockEnabled ? `${WECHAT_BLOCK_PATH}?from=${encodeURIComponent(to)}` : to, request.nextUrl.origin);
  const response = NextResponse.redirect(target, 307);
  response.headers.set('Cache-Control', 'no-store');

  if (!guard.wechatBlockEnabled) {
    response.cookies.set(GUARD_PASS_COOKIE, guardPassValue(), {
      path: '/',
      maxAge: GUARD_PASS_TTL_SEC,
      sameSite: 'lax',
      httpOnly: false,      // 只用于中间件读取；刻意不是会话凭据
      secure: process.env.NODE_ENV === 'production',
    });
  }
  return response;
}
```

一次"开关关闭"的微信导航（3 跳，最多 60 秒一次）：

```text
GET /600519.SH            → middleware: 微信 + 无新鲜通行 Cookie → rewrite /blocked/wechat?from=/600519.SH
  /blocked/wechat (RSC)   → siteGuard(): enabled=false → 307 /blocked/wechat/release?to=%2F600519.SH
  /blocked/wechat/release → siteGuard(): enabled=false → Set-Cookie wxguard_pass=<epoch> + 307 /600519.SH
GET /600519.SH            → middleware: 通行 Cookie 新鲜 → 直通 → 真页面（这次不再 rewrite）
```

开关**开启**时同一条 URL 的行为：`release` 复核发现 `enabled=true` ⇒ **不发 Cookie**，307 回
`/blocked/wechat`，于是用户看到的还是拦截页 —— 环只有一条边，不可能自激。

`web/components/site/CopyLinkButton.tsx`（客户端小岛，约 40 行）：

```tsx
'use client';
import { useState } from 'react';

type State = 'idle' | 'copied' | 'failed';

/** ★v2 修订（P2-3）：`path` 由服务端页面传入（`blockedReturnPath(from)` 的结果），
 *  不再从 `window.location.pathname` 取 —— 直访 `/blocked/wechat` 时那是拦截页自己的 URL。 */
export function CopyLinkButton(props: { path: string; label: string; copiedLabel: string; failedLabel: string }) {
  const [state, setState] = useState<State>('idle');
  const copy = async () => {
    // 只复制 origin + path：path 里天然没有 query（D-7：?token= 不能跟着走）。
    const url = `${window.location.origin}${props.path}`;
    try {
      await navigator.clipboard.writeText(url);
      setState('copied');
    } catch {
      setState('failed');
    }
  };
  ...
}
```

### 27.3.5 开关读取：`web/lib/siteGuard.ts`（服务端专用，5 秒缓存 + fail-closed）

```ts
import 'server-only';

import { apiBase } from './api';
// ★v2 修订（P1-5）：出参类型是 HTTP 契约，唯一真源在 web/lib/types.ts（镜像 api/app/schemas/site.py）。
import type { SiteGuard } from './types';

const REQUEST_TIMEOUT_MS = 1500;   // 拦截页是微信用户看到的那一屏，绝不能挂在网络等待上
const FALLBACK_TTL_SEC = 5;
const FAILURE_TTL_SEC = 30;        // 读不到开关时的缓存时长（避免每个请求都去撞一个挂掉的 API）

let cached: { value: SiteGuard; expiresAt: number } | null = null;
let lastWarnAt = 0;

/** 读一次开关（`cache:'no-store'`，不经 Next Data Cache）。失败抛错，由调用方决定兜底。 */
async function fetchSiteGuard(): Promise<SiteGuard> {
  const response = await fetch(`${apiBase()}/api/v1/site/guard`, {
    cache: 'no-store',
    headers: { accept: 'application/json' },
    signal: AbortSignal.timeout(REQUEST_TIMEOUT_MS),
  });
  if (!response.ok) throw new Error(`site guard ${response.status}`);
  const data: unknown = await response.json();
  const record = data as Partial<SiteGuard> | null;
  if (!record || typeof record.wechatBlockEnabled !== 'boolean') {
    throw new Error('site guard: unexpected payload');   // 形状不对 = 读不到（fail-closed）
  }
  const ttlSec = typeof record.ttlSec === 'number' && record.ttlSec > 0 ? Math.min(record.ttlSec, 60) : FALLBACK_TTL_SEC;
  return { wechatBlockEnabled: record.wechatBlockEnabled, ttlSec, forcedAllow: record.forcedAllow === true };
}

/**
 * 微信拦截开关的**有效值**（§27 D-5）。
 *
 * 失败策略：有旧值就用旧值（哪怕已过期——"最后一次知道的答案"比"猜"好），
 * 没有旧值则返回 `wechatBlockEnabled: true`。**fail-closed 是刻意的**：这个开关的存在意义就是拦住，
 * API 抖动时放行等于承诺失效；而"读不到开关"并不构成可用性事故——API 挂了微信用户本来也看不到内容。
 *
 * ★v2 修订（P1-1）：**失败值同样进缓存**（`FAILURE_TTL_SEC` = 30 秒）。否则 API 挂掉期间每次渲染
 * 都要再吃一次 1.5 s 超时；缓存失败值之后，抖动期的行为是「30 秒内一次超时 + 其余瞬间返回」。
 */
export async function siteGuard(): Promise<SiteGuard> {
  const now = Date.now();
  if (cached && cached.expiresAt > now) return cached.value;
  try {
    const value = await fetchSiteGuard();
    cached = { value, expiresAt: now + value.ttlSec * 1000 };
    return value;
  } catch (error) {
    // ★v2 修订（P1-1）：没有旧值时，**必须把失败结果也写进缓存**。v1 只 `return` 不赋值，
    // 于是 FAILURE_TTL_SEC=30 是死代码：API 挂掉期间每一次微信页面渲染都会再吃一次 1.5 s
    // 超时（R-4 声称的"30 秒内只撞一次"根本没有发生）。
    if (cached) return cached.value;
    const fallback: SiteGuard = { wechatBlockEnabled: true, ttlSec: FAILURE_TTL_SEC, forcedAllow: false };
    cached = { value: fallback, expiresAt: now + FAILURE_TTL_SEC * 1000 };
    if (now - lastWarnAt > 60_000) {
      lastWarnAt = now;
      console.warn('[aragon] site guard 不可达，按「开启」处理（30 秒内不再重试）', error);
    }
    return fallback;
  }
}

/** 仅供测试：清空进程内缓存。 */
export function resetSiteGuardCache(): void {
  cached = null;
  lastWarnAt = 0;
}
```

为什么是**进程内**缓存而不是 `unstable_cache`/Next Data Cache：Next 的 Data Cache 以 URL 为键、
跨进程共享，而这里要的是"最多 5 秒陈旧"的粗粒度，进程内一个字段就够；且 `unstable_cache`
在测试里需要额外打桩。Next standalone 由单个 `node server.js` 进程承载
（`deploy/systemd/aragon-trading-web.service`），进程内缓存即全站缓存——这一点写进 §27.7 的 R-6。

### 27.3.6 后端：公开只读端点 `GET /api/v1/site/guard`

`api/app/schemas/site.py`（新文件）：

```python
"""站点级访问守卫的出参（spec §27）。"""

from __future__ import annotations

from pydantic import BaseModel


class SiteGuardOut(BaseModel):
    """微信内置浏览器拦截开关的**有效值**。

    `wechatBlockEnabled` 已叠加运维兜底（`WECHAT_GUARD_FORCE_ALLOW`，§27.3.11）；
    `forcedAllow` 只用于排障，让"库里是开、实际放行"这种情况一眼可见（AC-WX-19）。
    """

    wechatBlockEnabled: bool
    ttlSec: int
    forcedAllow: bool = False
```

`api/app/routers/site.py`（新文件）：

```python
"""站点级（与身份无关）的只读端点：`GET /site/guard`（spec §27.3.6）。

为什么需要一个 HTTP 面：拦截页是 Next 的 RSC，而 `web` 不含任何数据源依赖（CLAUDE.md:38）。
这个端点只吐一个布尔，不含任何主体信息，因此登记为 `public`（无认证、无 Cookie、无权限）。
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Response
from sqlalchemy.orm import Session

from ..db.session import get_db
from ..schemas.site import SiteGuardOut
from ..services import settings_service

router = APIRouter(tags=["site"])


@router.get("/site/guard", response_model=SiteGuardOut)
def site_guard(response: Response, db: Session = Depends(get_db)) -> SiteGuardOut:
    effective = settings_service.wechat_block_effective(db)
    response.headers["Cache-Control"] = "no-store"
    return SiteGuardOut(
        wechatBlockEnabled=effective,
        ttlSec=settings_service.WECHAT_GUARD_TTL_SEC,
        forcedAllow=settings_service.wechat_guard_forced_allow(),
    )
```

`api/app/main.py` 追加一行（在 `health` 之后，`gated` 同为 `enforce`）：

```python
    app.include_router(site.router, prefix=api_prefix, dependencies=gated)
```

`api/app/security/policy.py` 追加一行（**不登记就起不来**，E-4）：

```python
_api("GET", "/site/guard", public_note="微信内置浏览器拦截开关（无身份，只含一个布尔）")
```

### 27.3.7 后端：设置项的落点（不新增表、不新增迁移）

`api/app/services/settings_service.py` 的四处改动：

```python
KEY_SITE_WECHAT_BLOCK = "site.wechat_block_enabled"
#: §27：微信内置浏览器拦截。`"1"` 是**出厂默认**——全新库不点任何按钮就已生效（§27.2.2）。
WECHAT_GUARD_TTL_SEC = 5

DEFAULTS: dict[str, str] = {
    ...
    KEY_SITE_WECHAT_BLOCK: "1",
}

#: 布尔设置：wire 字段 → settings key（`"1"` / `"0"`）。新增项自动进入 validate/get_all/update 三条路径。
BOOL_FIELDS: dict[str, str] = {
    "authRecoveryEnabled": KEY_RECOVERY_ENABLED,
    "wechatBlockEnabled": KEY_SITE_WECHAT_BLOCK,   # ★§27 新增
}


def wechat_block_enabled(db: Session) -> bool:
    """库里的开关（**不叠加**运维兜底）：缺行 ⇒ 开启。

    ★v2 修订（P1-2）：**只有明确的假值才算关闭**（`"0"` / `"false"` / `"no"` / `"off"`，
    大小写与空白都容忍），其余一律视为开启。

    为什么不写 `raw == "1"`：`get_str`（`settings_service.py:50-54`）在缺行时回落到
    `DEFAULTS[key]`，所以正常路径拿不到 `None`；而一旦有人用 SQL 把这一行改成 `"true"`
    （很自然的想法——后台面板上显示的就是 `true`），`== "1"` 会**静默变成关闭**，
    与 §27.2.2「默认开启」的需求口径相反，而且没有任何日志。这一段的判据必须与
    「默认开启」同向：**要关就得显式说不**。
    """
    raw = get_str(db, KEY_SITE_WECHAT_BLOCK)
    if raw is None:
        return True
    return raw.strip().lower() not in {"0", "false", "no", "off"}


def wechat_guard_forced_allow() -> bool:
    """运维兜底：`WECHAT_GUARD_FORCE_ALLOW=1` 时强制放行（§27.3.11）。"""
    return bool(get_settings().wechat_guard_force_allow)


def wechat_block_effective(db: Session) -> bool:
    """对外的**有效值** = 库里的开关 且 未被强制放行。端点与拦截页只认这个。"""
    if wechat_guard_forced_allow():
        return False
    return wechat_block_enabled(db)
```

`get_all()` 追加一行（后台面板显示**库里**的值，不是有效值——否则管理员会看到自己刚保存的
"开启"被显示成"关闭"，`AC-WX-19` 有专门断言）：

```python
    out["wechatBlockEnabled"] = wechat_block_enabled(db)
```

`api/app/schemas/admin.py` 的 `SettingsOut` 追加一行：

```python
    wechatBlockEnabled: bool = True
```

> **★v2 修订（P2-9）：这里有两个"默认值"，分工必须写死，禁止再长第三个。**
> `DEFAULTS["site.wechat_block_enabled"] = "1"` 是**存储默认**（决定缺行时的有效值，`AC-WX-20`
> 靠它）；`SettingsOut.wechatBlockEnabled: bool = True` 只是**出参形状的兜底**（万一将来
> `get_all` 漏了这个键，接口形状不至于变形）。**路由、前端、中间件一律不得再自带默认值**：
> 有效值只有 `wechat_block_effective()` 一个出口，前端只在"读不到"时 fail-closed（§27.3.5）。

`api/app/config.py` 追加一个开关（pydantic-settings 自动映射 `WECHAT_GUARD_FORCE_ALLOW`）：

```python
    #: §27.3.11 运维兜底：微信内置浏览器拦截的**强制放行**。只影响对外有效值，不改库里的设置。
    wechat_guard_force_allow: bool = False
```

`validate_field` / `update` **不需要改**：`BOOL_FIELDS` 已是通用机制（E-1），新增键自动获得
"严格布尔 + `422 invalid_setting(detail.field=…))`"与 `{from,to}` 审计（`AC-WX-3`、`AC-WX-4`）。

### 27.3.8 前端：SW 缓存隔离（防守"拦截页被缓存"）

`web/public/sw.js` 的改动（两处，共约 8 行）：

```js
/** ★§27：被访问守卫拦下的导航响应带这个头，一律不入缓存（D-8）。 */
const GUARD_HEADER = 'X-Aragon-Guard';

function shouldCacheNavigation(pathname, response) {
  if (!response || !response.ok || response.type !== 'basic') return false;
  if (isNeverCachePath(pathname)) return false;
  // ★§27：拦截页是 guest 导航，但它是"当前开关状态"的产物，缓存下来就会在关掉开关后
  //  原样回放给离线用户（network-first 的失败分支，sw.js:147-165）。
  if (response.headers && response.headers.get(GUARD_HEADER)) return false;
  const viewer = response.headers && response.headers.get(VIEWER_HEADER);
  return viewer === 'guest';
}
```

同时把 `/blocked/wechat` 加进 `NEVER_CACHE_PREFIXES`（`web/public/sw.js:47`）做纵深防御：
即使将来某条路径漏了 `X-Aragon-Guard` 头，拦截页也进不了缓存。

> **为什么不改 `CACHE_NAME`**：改缓存名会强制所有访客重建离线缓存，而这里没有"结构变化"，
> 只是"多一条拒绝规则"；`web/public/sw.js:20-23` 的注释明确警告过随意改 `sw.js` 的代价。

> **★v2 修订（P2-1）：头名只有字面量一份，靠测试钉住，不靠"共享常量"。** `sw.js` 末尾已有
> `module.exports = { CACHE_NAME, VIEWER_HEADER, NEVER_CACHE_PREFIXES, isNeverCachePath,
> shouldCacheNavigation }`（`web/public/sw.js:220-229`）供 `sw-isolation.test.ts` 用
> `new Function('self','module',SOURCE)` 加载。本轮把 `GUARD_HEADER` 也加进这份导出，
> 并在 `sw-isolation.test.ts` 里加一条断言：`api.GUARD_HEADER === GUARD_HEADER`（后者从
> `@/lib/wechat` import）。这样"中间件与 SW 用同一个头名"才真的被机器盯着——
> v1 说"从 `web/middleware.ts` 导出供 SW 核对"是做不到的：SW 是被静态托管的纯 JS，不经过打包。

### 27.3.9 前端：后台开关 UI

`web/lib/types.ts`（E-13；★v2 修订（P1-5）：这里同时是 `SiteGuard` 契约的唯一真源，
镜像 `api/app/schemas/site.py`，`web/lib/siteGuard.ts` 用 `import type` 消费它）：

```ts
export interface AdminSettings {
  registrationMode: RegistrationMode;
  authRecoveryEnabled?: boolean;
  /** ★§27：微信内置浏览器拦截（严格布尔；后端对 1/"true"/null 回 422 invalid_setting）。 */
  wechatBlockEnabled?: boolean;
  ...
}

/** ★§27 / v2：`GET /api/v1/site/guard` 的出参（镜像 api/app/schemas/site.py::SiteGuardOut）。 */
export interface SiteGuard {
  /** 生效值：库里的开关 AND 未被运维强制放行（§27.3.11）。拦截页与放行页只认它。 */
  wechatBlockEnabled: boolean;
  /** 服务端建议的缓存秒数（端点给 5）；前端在 [1,60] 内夹紧。 */
  ttlSec: number;
  /** 运维兜底（`WECHAT_GUARD_FORCE_ALLOW`）是否把有效值压成了 false；只用于排障。 */
  forcedAllow: boolean;
}
```

`web/lib/copy.admin.ts`（在 `settings` 块内、`recovery` 之后插入；★v2 修订（P2-2）：
`saved` 模板不再以"已"开头，否则会拼出"已已开启"）：

```ts
    wechat: {
      title: '微信内置浏览器',
      body: '开启后，在微信内打开本站会被拦下，并提示改用系统浏览器；关闭后微信内可正常访问。'
        + '开关默认开启，改动写入审计，最多 5 秒后生效，无需重启。',
      label: '拦截微信内置浏览器访问',
      on: '已开启 · 微信内无法打开',
      off: '已关闭 · 微信内可访问',
      saved: '微信内置浏览器拦截：{state}',
      delayHint: '生效上限 5 秒（拦截页有 5 秒的开关缓存）。',
      reEnableHint: '从关闭改回开启时，已经在微信里被放行的访客最多 60 秒后才重新被拦。',
    },
```

`web/components/admin/SettingsForm.tsx` 新增 `WechatGuardSection`（照 `RecoverySection` 抄，
`web/components/admin/SettingsForm.tsx:125-165`），并在 `SettingsForm` 的 `space-y-4` 里插在
`<RecoverySection />` 之后：

```tsx
/** §27：`site.wechat_block_enabled`。严格布尔、独立保存、立即生效，后端未返回该键时不渲染。 */
function WechatGuardSection({ settings }: { settings: AdminSettings }) {
  const queryClient = useQueryClient();
  const current = settings.wechatBlockEnabled;
  const [on, setOn] = useState(current === true);
  useEffect(() => setOn(current === true), [current]);
  const dirty = current !== undefined && on !== current;

  const save = useMutation({
    mutationFn: () => adminApi.adminPatchSettings({ wechatBlockEnabled: on }),
    onSuccess: (next) => {
      queryClient.setQueryData(adminKeys.settings, next);
      notify.success(fill(t.wechat.saved, { state: on ? t.wechat.on : t.wechat.off }));
    },
    onError: notifyFailure,
  });

  if (current === undefined) return null;

  return (
    <AdminCard title={t.wechat.title} headingId="settings-wechat">
      <p className="mb-3 text-[12px] leading-relaxed text-[var(--text-tertiary)]">{t.wechat.body}</p>
      <label htmlFor="settings-wechat-switch" className="flex cursor-pointer items-center gap-3 text-[12.5px] text-[var(--text-primary)]">
        <input
          id="settings-wechat-switch"
          type="checkbox"
          role="switch"
          checked={on}
          onChange={(event) => setOn(event.target.checked)}
          className="size-4 accent-[var(--accent)]"
        />
        <span>{t.wechat.label}</span>
        <span className="text-[11.5px] text-[var(--text-tertiary)]">{on ? t.wechat.on : t.wechat.off}</span>
      </label>
      <p className="mt-2 text-[11px] text-[var(--text-tertiary)]">{t.wechat.delayHint}</p>
      {/* ★v2 修订（P0-1）：反方向的窗口也要说清（见 §27.2.3 第 3 条的 v2 修订）。 */}
      <p className="mt-1 text-[11px] text-[var(--text-tertiary)]">{t.wechat.reEnableHint}</p>
      <div className="mt-4 flex justify-end">
        <Button variant="primary" disabled={!dirty} loading={save.isPending} onClick={() => save.mutate()}>
          {copyAdmin.common.save}
        </Button>
      </div>
    </AdminCard>
  );
}
```

**管理员自救提示（必须写进文案，否则第一次开启就会产生工单）**：开关本身在
`/admin/settings`，而微信里打不开后台。文案已含"如需从微信访问，请联系管理员"，
并在拦截页 `note` 里点明"限制由管理员在系统设置中开启"。运维兜底见 §27.3.11。

### 27.3.10 性能与时延

| 路径 | 增量成本 | 说明 |
| --- | --- | --- |
| 非微信请求（99%+） | **一次小写化 + 两次 `includes`**（纳秒级） | `isWeChatWebView` 无分配、无正则 |
| 微信请求（被拦） | rewrite 一跳 + RSC 渲染 + 一次 API 调用（命中缓存时 0 次） | 页面上没有图表/报告/查询，RSC 只有 3 个静态文本块 + 一个客户端小岛 |
| 微信请求（开关关闭） | ★v2 修订（P0-1）：**3 跳**（原页面 → 拦截页 → release → 原页面），之后 60 秒内同一浏览器直达 | 只在开关关闭期存在，且每 60 秒最多一次额外往返；`AC-WX-21`/`AC-WX-22` 覆盖 |
| API 端点 | 一次 SQLite `SELECT value FROM settings WHERE key=?`（主键点查） | 与 `/admin/settings` 同级 |
| 首屏 JS 预算 | **0 增量**（拦截页文案独立模块，`copyWechatGuard` 只进该路由 chunk） | `node scripts/check-bundle.mjs` 机器化断言（`AC-WX-16`） |

`AbortSignal.timeout(1500)` 是为拦截页专门设的上限：根布局的 `/me` 是 2500 ms（`web/app/layout.tsx:44`），
若 Switch 端点再挂 8 秒（`web/lib/api.ts:107` 的 `TIMEOUT_MS`），微信用户要盯着白屏 10 秒。1.5 秒后
fail-closed 直接出页面，比"等一个大概率不可达的端点"好。

### 27.3.11 运维兜底与排障

| 场景 | 手段 | 生效代价 |
| --- | --- | --- |
| 管理员在微信里被拦住，想关掉开关 | 用电脑/手机系统浏览器打开 `/admin/settings` 关闭 | 0 |
| 后台也进不去（例如忘了密码） | `WECHAT_GUARD_FORCE_ALLOW=1` 写进 `.env` → `systemctl restart aragon-trading-api` | 一次 API 重启（不影响 web） |
| 想确认线上到底什么状态 | `curl -s https://aragontrading.online/api/v1/site/guard` | 0 |
| 想确认某个 UA 会被拦 | 附录 B 的 `curl -A` 脚本 | 0 |
| 想彻底回到"未上线本功能" | 把 `web/` 回滚到上一个构建（拦截只发生在 web 层；API 端点留着也是无害的） | 一次 web 重启 |

`/api/v1/site/guard` 的 `forcedAllow` 字段就是为"库里是开、实际放行"这一刻准备的：排障时不用去翻
`.env` 也能看出兜底是否生效。

> **★v2 修订（P2-8）：兜底期每次 60 秒会多一跳。** `forcedAllow=true` 时有效值恒为"放行"，
> 而通行 Cookie（D-11）只有 60 秒有效期，所以微信访客每过一分钟会再走一次
> `拦截页 → release → 原页面`（3 跳）。**这是兜底期的正常代价，不是新故障**：兜底的目的就是
> "先让人能进"，改完 `.env` 并重启（把 `forcedAllow` 关掉）之后才恢复"零额外往返"。
> 排查时先看 `forcedAllow`，不要先怀疑放行逻辑。

### 27.3.12 上线与回滚顺序（写进 deploy 备注）

> ★v2 修订（P2-7）：分两次上线用脚本既有的开关（`deploy/ops/deploy.sh:6-19`），不要手工搬文件。

0. 前置：`deploy/ops/deploy.sh` 的第 4.5 步已经会在**重启前**`import app` 并生成 OpenAPI
   （`deploy/ops/deploy.sh:129-158`），因此"策略表漏登记"（`AC-WX-17`）会在部署时直接炸在这一步，
   而不是变成一个线上 500。它检查的是**子集**（`need` 列表），新增路由不会误伤。
1. **先上 API**：`sudo bash ops/deploy.sh --no-web`。此时 web 还是旧构建 → 行为完全不变
   （旧 web 不调这个端点）。
2. `alembic upgrade head`：**无需执行**（本轮无迁移）——但部署脚本会照常跑一次，幂等无害。
3. **再上 web**：`sudo bash ops/deploy.sh --no-src`（含新中间件）。构建期无新增环境变量，
   `INTERNAL_API_BASE` 已在 systemd 单元里（`deploy/systemd/aragon-trading-web.service:22`）。
4. 冒烟：**先跑脚本自带的**（`deploy/ops/deploy.sh:205-225` 的首页 / health / reports 零跳转 /
   authMode / 匿名 401），加上本节的新增两条（★v2 修订（P1-7）/ `AC-WX-24`）：
   ```text
   curl -s -o /dev/null -w '%{http_code}\n' https://aragontrading.online/api/v1/site/guard   # 期望 200
   curl -s -A "…MicroMessenger/8.0.44…" https://aragontrading.online/ | grep -c 'blocked/wechat\|请在浏览器中打开'  # 期望 ≥1
   ```
   再手工跑附录 B 的 4 条 `curl -A` 与人肉微信走查（`AC-WX-15`）。
5. 回滚：`systemctl` 回滚 web 到上一版构建即可；API 的新端点无需回滚（多一个只读端点不改变任何既有行为）。
   注意：回滚 web 时，微信客户端手里可能还有最长 60 秒的通行 Cookie（无害，旧构建不读它）。

---

## 27.4 文件 / 模块改动清单

### 27.4.1 新增（9 个；★v2 修订（P0-1）放行路由 +1，★v2 修订（P2-10）计数同步）

| 文件 | 意图 |
| --- | --- |
| `api/app/schemas/site.py` | `SiteGuardOut`（`wechatBlockEnabled` / `ttlSec` / `forcedAllow`） |
| `api/app/routers/site.py` | `GET /site/guard`，`public`，`Cache-Control: no-store` |
| `web/lib/wechat.ts` | `isWeChatWebView()` / `WECHAT_BLOCK_PATH` / `WECHAT_RELEASE_PATH` / `blockedReturnPath()` / `isGuardPassFresh()` / `guardPassValue()`，以及 `GUARD_HEADER` / `GUARD_WECHAT` / `GUARD_PASS_COOKIE` / `GUARD_PASS_TTL_SEC`（纯函数与常量，中间件、拦截页、放行路由共用） |
| `web/lib/siteGuard.ts` | `server-only`；`siteGuard()`（5 秒进程内缓存 + 失败值也入缓存 + fail-closed）与 `resetSiteGuardCache()` |
| `web/lib/copy.wechatGuard.ts` | 拦截页文案（独立模块，守住首屏预算） |
| `web/components/site/CopyLinkButton.tsx` | 客户端小岛：复制 `origin + path`，失败降级文案 |
| `web/app/blocked/wechat/page.tsx` | 拦截页（RSC，`force-dynamic`，开关关闭 → `redirect(/blocked/wechat/release?to=…)`） |
| **`web/app/blocked/wechat/release/route.ts`** | ★v2（P0-1）：放行路由。复核开关 → 关闭则发 60 秒通行 Cookie 并 307 到目标；开启则 307 回拦截页 |
| `docs/plans/wechat-access-guard/spec.md` | 本文档 |

### 27.4.2 修改（14 个）

| 文件 | 改动 |
| --- | --- |
| `api/app/services/settings_service.py` | 加 `KEY_SITE_WECHAT_BLOCK`、`WECHAT_GUARD_TTL_SEC`、`DEFAULTS` 项、`BOOL_FIELDS` 项；加 `wechat_block_enabled` / `wechat_guard_forced_allow` / `wechat_block_effective`；`get_all` 加一行 |
| `api/app/schemas/admin.py` | `SettingsOut` 加 `wechatBlockEnabled: bool = True` |
| `api/app/config.py` | 加 `wechat_guard_force_allow: bool = False` |
| `api/app/security/policy.py` | 加一行 `_api("GET", "/site/guard", …)` |
| `api/app/main.py` | `from .routers import … site …`（`site` 排在 `search` 与 `symbols` 之间，保持 ruff/isort 顺序）+ `app.include_router(site.router, prefix=api_prefix, dependencies=gated)` |
| `api/tests/test_policy_table.py` | ★v2 修订（P1-3）：`:223` 的 `assert len(POLICIES) == 122` → **123**，并注明"+1 条 = `GET /site/guard`" |
| `web/middleware.ts` | 插入 `/blocked/wechat*` 前缀放行分支、`blockWeChat()`、通行 Cookie 短路；matcher 增 `py/`；**不再**导出 `GUARD_HEADER` / `GUARD_WECHAT` |
| `web/public/sw.js` | `shouldCacheNavigation` 增 `X-Aragon-Guard` 拒绝；`NEVER_CACHE_PREFIXES` 增 `/blocked/wechat`；`module.exports` 增 `GUARD_HEADER` |
| `web/lib/types.ts` | `AdminSettings` 加 `wechatBlockEnabled?: boolean`；**新增 `SiteGuard` 接口**（`api/app/schemas/site.py` 的镜像） |
| `web/lib/copy.admin.ts` | `settings.wechat` 文案块（含 `reEnableHint`） |
| `web/components/admin/SettingsForm.tsx` | 新增 `WechatGuardSection` 并装配 |
| `.env.example` | ★v2 修订（P2-11）：加 `WECHAT_GUARD_FORCE_ALLOW=0`（英文一行注释，落在 `AUTH_RECOVERY_ENABLED` 之后，风格同 `.env.example:66-70`） |
| `README.md` | 「用户与权限（v15）」旁加 3 行：微信内置浏览器拦截开关的位置、默认值、运维兜底 |

> §27 是独立增量文件，同 §23–§26 的做法：**不改主 spec**（`docs/plans/investment-research-report/spec.md`）一行，也不改任何既有章节。
| **`deploy/ops/deploy.sh`** | ★v2 修订（P1-7）：§7 冒烟段加两条（`/api/v1/site/guard` 期望 200；微信 UA 期望拿到拦截页标识），失败即 `die` |

### 27.4.3 测试文件

| 文件 | 覆盖 |
| --- | --- |
| `api/tests/test_site_guard.py`（新） | 端点公开、默认开启、`"0"` 关闭、`"true"`/`"yes"` 脏值仍为开启（P1-2）、`no-store`、`forcedAllow` 翻转、缺行回默认（`AC-WX-1/2/13/17/19/20`） |
| `api/tests/test_admin_api.py`（改） | 默认值整 dict（`:1068-1088` 两处）+ 严格布尔参数化（`:1101-1126` 加 `("wechatBlockEnabled", 1)`、`("wechatBlockEnabled","true")`、`("wechatBlockEnabled",None)`） |
| `api/tests/test_policy_table.py`（改） | ★v2（P1-3）：`len(POLICIES)` 122 → 123 |
| `web/tests/wechat-guard.test.ts`（新） | `isWeChatWebView` 附录 A 全表 + `blockedReturnPath`（`/blocked/wechat` 与 `/blocked/wechat/release*` 两个自环）+ `isGuardPassFresh` 五类边界（空 / 非数字 / 61 秒前 / 未来 31 秒 / 正常）+ `guardPassValue` 往返（`AC-WX-7/8/10/21/22`） |
| `web/tests/middleware-wechat.test.ts`（新） | 微信 UA → rewrite 目标/头/Vary；非微信 UA 不受影响；`/admin` 在微信里被拦而不是 307；`/blocked/wechat` 与 `/blocked/wechat/release` 直通；**新鲜通行 Cookie → 不 rewrite**、过期/伪造 Cookie → 仍 rewrite；matcher 排除 `py/`（`AC-WX-5/6/9/11/21`） |
| `web/tests/site-guard-cache.test.ts`（新） | 5 秒缓存、过期重取、失败用旧值、**无旧值时失败值入缓存（第二次调用不再 fetch）**、`resetSiteGuardCache()`（`AC-WX-13`） |
| `web/tests/wechat-release.test.ts`（新） | ★v2（P0-1）：开关关闭 → 307 到 `to` 且**带** `wxguard_pass`；开关开启 → 307 回 `/blocked/wechat` 且**不带** Cookie；`to=//evil.com` → `/`；`Cache-Control: no-store`（`AC-WX-21/23`） |
| `web/tests/wechat-blocked-page.test.tsx`（新） | 开关开 → 渲染指引且不含身份；开关关 → `REDIRECT:/blocked/wechat/release?to=%2Fx`；`from` 不出现在可见文本里、复制按钮拿到收敛后的 `path`（`AC-WX-12/14/21`） |
| `web/tests/sw-isolation.test.ts`（改） | `X-Aragon-Guard` 导航不入缓存；`/blocked/wechat` 在黑名单；`module.exports.GUARD_HEADER === GUARD_HEADER`（P2-1）（`AC-WX-14`） |
| `web/tests/admin-wechat-guard.test.tsx`（新） | 开关渲染、保存发严格布尔、未返回该键时不渲染（`AC-WX-9`） |

> **★v2 修订（P2-5）：两个"异步 RSC + `redirect()`"的测试照抄既有先例，不要自己发明写法。**
> `web/tests/admin-console.test.tsx:30-36` 用 `vi.mock('next/navigation', …)` 把 `redirect` 换成
> `throw new Error(\`REDIRECT:${to}\`)`；`:97` 断言 `rejects.toThrow('REDIRECT:/…')`；`:102` 用
> `render(await AdminLayout({ children }))` 断言渲染结果。`wechat-blocked-page.test.tsx` 走这两条路；
> `wechat-release.test.ts` 测的是 Route Handler，直接 `await GET(new NextRequest(...))` 再读
> `response.headers.get('set-cookie')` 与 `location`，不需要 DOM、也不需要 mock `next/navigation`。

---

## 27.5 接口设计

### 27.5.1 `GET /api/v1/site/guard`

* **认证**：无（`public`，策略表登记；不带 Cookie 也返回 200）。
* **请求**：无参数、无 body。
* **响应头**：`Cache-Control: no-store`；其余（`X-Request-Id`、`Server-Timing`、`Vary: Origin, Cookie`、
  `X-Content-Type-Options`）由既有 API 中间件补上（`api/app/main.py:390-424`）。

```json
{
  "wechatBlockEnabled": true,
  "ttlSec": 5,
  "forcedAllow": false
}
```

| 字段 | 类型 | 语义 |
| --- | --- | --- |
| `wechatBlockEnabled` | `bool` | **有效值**：库里的开关 且 `forcedAllow === false`。拦截页只认它 |
| `ttlSec` | `int` | 建议客户端缓存秒数，固定 `5`（`settings_service.WECHAT_GUARD_TTL_SEC`），前端夹紧到 `[1,60]` |
| `forcedAllow` | `bool` | 运维兜底（`WECHAT_GUARD_FORCE_ALLOW`）是否把有效值压成了 `false`；只用于排障 |

**错误路径**：只有 500（数据库不可用）。前端把它当"读不到"→ fail-closed（§27.3.5）。

### 27.5.1b `GET /blocked/wechat/release?to=<path>`（★v2 新增，P0-1 / D-11）

页面路由而不是 API：它由微信里的浏览器直接请求，且必须能**同时** `Set-Cookie` 与 307。

| 输入 | 开关有效值 | 响应 |
| --- | --- | --- |
| `to` 为合法站内路径 | **关闭** | `307` → `to`，并 `Set-Cookie: wxguard_pass=<epoch秒>; Path=/; Max-Age=60; SameSite=Lax` |
| `to` 为合法站内路径 | **开启** | `307` → `/blocked/wechat?from=<to>`，**不带** Cookie（所以它不是绕过入口） |
| `to` 非法（`//evil.com`、反斜杠、控制字符、`/login`） | 任意 | `307` → `/`（`safeNext` 的 fallback） |
| `to` 指向拦截页或放行页自身 | 任意 | `307` → `/` |
| 缺 `to` | 任意 | 同 `to=/` |

响应恒带 `Cache-Control: no-store`；**不写审计**（这不是设置变更，只是把已有开关状态翻译成一个
短命 Cookie）。`ttlSec`/`forcedAllow` 不参与：这里只认 `wechatBlockEnabled` 一个布尔。

### 27.5.2 `GET` / `PATCH /api/v1/admin/settings`（既有接口的字段扩展）

```jsonc
// GET 响应（新增最后一行）
{
  "registrationMode": "open",
  "defaultDailyReport": 3,
  "defaultDailyDeepAsk": 10,
  "signupBonus": 0,
  "siteDailyCap": 60,
  "authRecoveryEnabled": true,
  "wechatBlockEnabled": true
}

// PATCH 请求（严格布尔：1 / "true" / null 一律 422 invalid_setting）
{ "wechatBlockEnabled": false }
```

| 情况 | 结果 |
| --- | --- |
| `{"wechatBlockEnabled": false}` | `200`，响应是新 `SettingsOut`；写一条 `settings.update`，`detail.changes.wechatBlockEnabled = {"from": true, "to": false}` |
| `{"wechatBlockEnabled": 1}` | `422 invalid_setting`，`detail.field = "wechatBlockEnabled"`，**整批拒绝**（`{"signupBonus":5,"wechatBlockEnabled":1}` 也不会写 5） |
| `{"wechatBlockEnabled": true}` 且当前已 `true` | `200`，**不写审计**（`update()` 只记真正变化的字段，`api/app/services/settings_service.py:199-201`） |
| 权限 | `admin.settings.manage`（`api/app/security/policy.py:238-239`）；`service` 主体 → `403`（`api/tests/test_policy_table.py:242` 同族断言） |

### 27.5.3 前端内部契约

```ts
// web/lib/wechat.ts —— 纯函数与常量，可被边缘运行时、RSC、Route Handler、node 测试共同引用
export const WECHAT_BLOCK_PATH: '/blocked/wechat';
export const WECHAT_RELEASE_PATH: '/blocked/wechat/release';       // ★v2（P0-1）
export const GUARD_HEADER: 'X-Aragon-Guard';                       // ★v2（P2-1）从 middleware.ts 移来
export const GUARD_WECHAT: 'wechat';
export const GUARD_PASS_COOKIE: 'wxguard_pass';                    // ★v2（P0-1）
export const GUARD_PASS_TTL_SEC: 60;
export function isWeChatWebView(userAgent: string | null | undefined): boolean;
export function blockedReturnPath(from: string | string[] | null | undefined): string;
export function isGuardPassFresh(value: string | null | undefined, nowMs?: number): boolean;
export function guardPassValue(nowMs?: number): string;

// web/lib/types.ts —— HTTP 契约的唯一真源（★v2 / P1-5：镜像 api/app/schemas/site.py）
export interface SiteGuard { wechatBlockEnabled: boolean; ttlSec: number; forcedAllow: boolean }

// web/lib/siteGuard.ts —— server-only
export function siteGuard(): Promise<SiteGuard>;
export function resetSiteGuardCache(): void;
```

### 27.5.4 响应头契约（拦截响应）

> ★v2 修订（P1-6）：这里写的是**设计意图**，`AC-WX-11` 的判据必须写成"包含"而不是"逐字相等"——
> 动态 RSC 响应的 `Cache-Control` 可能被 Next 自己写成
> `private, no-cache, no-store, max-age=0, must-revalidate`（同样满足"不许缓存"的意图）。
> 断言 `toLowerCase().includes('no-store')` 才是对**行为**的断言；断言逐字相等只是在断言
> 某个 Next 版本的实现细节。

| 头 | 值 | 谁消费 |
| --- | --- | --- |
| `X-Aragon-Guard` | `wechat` | `web/public/sw.js`（拒绝入缓存）与验收脚本 |
| `X-Aragon-Viewer` | `guest` | SW 的缓存判定（`web/public/sw.js:56-61`）；拦截页不含身份，标 `guest` 是正确语义 |
| `Cache-Control` | 含 `no-store` | nginx（已 `proxy_cache off`，双保险）与浏览器 |
| `Vary` | `Cookie` 与 `User-Agent` **都在** | 任何中间缓存；UA 会改变响应，必须进 `Vary` |

> **★v2 修订（P1-6）附注：如果将来在前面加 CDN，`Vary: User-Agent` 必须同时加到"正常页面"上。**
> 现在只有拦截响应带 `Vary: User-Agent`，正常页面只带 `Vary: Cookie`；两者共用 URL 作缓存键，
> 一个按 UA 分键、一个不分键，会让 CDN 把放行页面回给微信访客（或反过来）。当前 nginx
> `location /` 没有 `proxy_cache`（`deploy/nginx/aragon-trading.conf:101-111`）、页面逐请求动态，
> 所以今天不存在这个风险；写在这里是因为它是那种"加了 CDN 之后才炸、且炸得毫无头绪"的坑。

---

## 27.6 数据模型

### 27.6.1 存储形态：`settings` KV 的一行（**无迁移**）

`api/app/models/watchlist.py:22-26`：

```python
class Setting(Base):
    __tablename__ = "settings"
    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    value: Mapped[str] = mapped_column(Text, nullable=False)
```

| key | value | 出现时机 | 有效值 |
| --- | --- | --- | --- |
| （无此行） | — | 全新库 / 部署后未点过开关 | **开启**（`DEFAULTS["site.wechat_block_enabled"] = "1"`） |
| `site.wechat_block_enabled` | `"1"` | 管理员开启并存过一次 | 开启 |
| `site.wechat_block_enabled` | `"0"` | 管理员关闭并存过一次 | 关闭 |

* 键长 25 字符 < `String(64)`，无需拓宽列。
* 不新增索引：`settings` 已是主键点查。
* 不新增 `updated_at`：既有 KV 就没有（`api/app/models/watchlist.py:22-26`），本轮不为此扩表；
  "谁在何时改的"由 `audit_log` 的 `settings.update` 回答（`api/app/services/audit_service.py`）。

### 27.6.2 读取语义（唯一真源：`settings_service`）

| 函数 | 读什么 | 缺行 | 用途 |
| --- | --- | --- | --- |
| `wechat_block_enabled(db)` | 库里的值 | `True` | 后台面板显示、审计 `from/to` |
| `wechat_guard_forced_allow()` | 环境变量 | `False` | 运维兜底判定 |
| `wechat_block_effective(db)` | 前两者的组合 | `True` | **公开端点**（→ 拦截页） |

### 27.6.3 内存形状

| 位置 | 形状 | 生命周期 |
| --- | --- | --- |
| `web/lib/siteGuard.ts` 模块级 `cached` | `{ value: SiteGuard; expiresAt: number } \| null` | 进程内；`ttlSec * 1000`（5 s）后失效；`resetSiteGuardCache()` 可清 |
| 中间件 | 无状态（每次只读 `user-agent` 与 `wxguard_pass` Cookie） | — |
| 浏览器 Cookie `wxguard_pass` | 纯数字字符串（签发时刻 epoch 秒） | `Max-Age=60`；★v2（P0-1）：只由 `release` 在"开关=关闭"时签发 |
| 前端客户端 | 无状态（`CopyLinkButton` 仅一个 `useState<State>`） | — |

---

## 27.7 测试与验收标准

命令口径（与 `CLAUDE.md:45-52` 一致；★v2 修订（P1-4）：`npm run ci` **不含**首屏预算，最后一行是补上的）：

```text
npm run test        # pytest + vitest 全量
npm run test:api    # node scripts/pytest.mjs
npm run test:web    # npm --prefix web run test
npm run lint        # eslint
npm run typecheck   # tsc --noEmit
npm run ci          # scripts/ci.mjs：ruff + pytest + tsc + eslint + vitest（不含首屏预算）
npm run build       # next build（check-bundle 读 .next 产物，必须先构建）
cd web && node scripts/check-bundle.mjs   # 首屏预算 + 懒加载边界（独立一步，不在 ci 里）
```

判据沿用项目口径：`pytest --collect-only` 与 `vitest` 的实测用例数**不得低于**改动前
（★v2 修订（P2-4）：v1 写的「pytest 972 passed / 3 skipped、vitest 260 passed / 1 skipped」是黑板
`F-IMPL6` 那一轮的记录，**只作量级示意，不是本轮的基线**；本轮以开工时实测为准）。

| ID | 验收项 | 判定方式（可执行） |
| --- | --- | --- |
| **AC-WX-1** | 全新库默认开启 | `pytest api/tests/test_site_guard.py -k default_enabled`：空库 `GET /site/guard` → `{"wechatBlockEnabled": true, ...}` |
| **AC-WX-2** | 关闭后有效值为假，且后台读到的是库里的值 | `admin PATCH {"wechatBlockEnabled": false}` → `GET /site/guard` 为 `false`；`GET /admin/settings.wechatBlockEnabled === false`；★v2（P0-1）：再断言页面层行为由 `AC-WX-21` 覆盖，本条只测值 |
| **AC-WX-3** | 严格布尔 | `pytest -k wechatBlockEnabled` 覆盖 `1` / `"true"` / `None` / `0.0` → 全部 `422 invalid_setting` 且 `detail.field == "wechatBlockEnabled"`；整批拒绝（同时带 `signupBonus` 也不落库） |
| **AC-WX-4** | 写审计、无变化不写 | `last_audit(maker,"settings.update")` 的 `changes.wechatBlockEnabled == {"from":true,"to":false}`；重复 PATCH 同值不新增审计行（同 `api/tests/test_admin_api.py:1090-1098` 的口径） |
| **AC-WX-5** | 非微信 UA 完全不受影响 | `web/tests/middleware-wechat.test.ts`：Safari/Chrome/Edge/`curl`/空 UA → 无 `x-middleware-rewrite`、`X-Aragon-Viewer` 与 `Vary` 与改动前逐字一致；既有 `web/tests/middleware-serverapi.test.ts` 全绿 |
| **AC-WX-6** | 微信 UA 被 rewrite 到拦截页 | 微信 iOS/Android/桌面 UA → `x-middleware-rewrite` 的 pathname 为 `/blocked/wechat`，`from` 恰为原 pathname（**不含 query**） |
| **AC-WX-7** | `from` 只带 pathname、且不可被滥用 | 请求 `/a?token=SECRET` → `from=/a`；`blockedReturnPath('//evil.com') === '/'`、`blockedReturnPath('/%2f/evil') === '/'`（复用 `safeNext` 的既有判定） |
| **AC-WX-8** | 无死循环 | `/blocked/wechat` 与 `/blocked/wechat/release` 请求本身：无 `x-middleware-rewrite`；`blockedReturnPath('/blocked/wechat') === '/'`、`blockedReturnPath('/blocked/wechat/release') === '/'` |
| **AC-WX-9** | 微信里 `/admin` 被拦而不是 307 | 微信 UA + `/admin` → rewrite 到拦截页（`status !== 307`）；非微信 UA 保持 307（既有断言不变）。后台开关：保存时发的是 `{wechatBlockEnabled: true|false}`（**真布尔**，`JSON` 里不是 `1`） |
| **AC-WX-10** | 企业微信不拦 | `wxwork/4.1.6 … MicroMessenger/7.0.1` → 无 rewrite |
| **AC-WX-11** | 拦截响应头齐全 | `X-Aragon-Guard === 'wechat'`；★v2（P1-6）：`Cache-Control.toLowerCase().includes('no-store')`（**不是**逐字相等）；`Vary` 同时含 `User-Agent` 与 `Cookie` |
| **AC-WX-12** | 拦截页无身份信息 | `wechat-blocked-page.test.tsx`：开关开 → 渲染标题/步骤/复制按钮，且组件树中**没有** `serverApi` 调用、没有用户名/额度文案；★v2（P2-3）：`from` 的路径**不作为可见文本出现**（`CopyLinkButton` 的 `path` prop 不算；`query` 一律不进页面） |
| **AC-WX-13** | 读不到开关时 fail-closed | `site-guard-cache.test.ts`：`fetch` reject 且缓存空 → `wechatBlockEnabled === true`；已有旧值 → 用旧值；形状不符（缺字段/非布尔）→ 同上；★v2（P1-1）：无旧值的失败**之后 30 秒内的第二次调用不再 `fetch`**；只打一条 warn（60 s 内不重复） |
| **AC-WX-14** | SW 永不缓存拦截页 | `sw-isolation.test.ts`：带 `X-Aragon-Guard` 的 200 guest 导航 → `shouldCacheNavigation === false`；`/blocked/wechat` 命中 `NEVER_CACHE_PREFIXES`；★v2（P2-1）：`module.exports.GUARD_HEADER === GUARD_HEADER`（从 `@/lib/wechat` 取） |
| **AC-WX-15** | 真机/真域名冒烟 | 部署后在能访问 `aragontrading.online` 的机器上跑附录 B + §27.3.12 第 4 步的两条：微信 UA 拿到拦截页（HTML 含"请在浏览器中打开"），桌面 UA 拿到正常首页 |
| **AC-WX-16** | 首屏预算不涨 | ★v2（P1-4）：`npm run build` 后 `cd web && node scripts/check-bundle.mjs` 通过（**不是** `npm run ci`）；拦截页文案模块未被首屏 chunk 引用（`grep -r "copy.wechatGuard" web/app web/components` 只命中拦截页） |
| **AC-WX-17** | 策略表一致（否则起不来） | `pytest api/tests/test_policy_table.py` 全绿，其中 `len(POLICIES) == 123`（★v2 / P1-3）；`python -c "from app.main import create_app; create_app()"` 不抛 `RuntimeError` |
| **AC-WX-18** | 用例数不下降、四道门禁全绿 | `pytest --collect-only` 计数 ≥ 改动前；`vitest` 同上；`npm run lint` / `npm run typecheck` 干净 |
| **AC-WX-19** | 运维兜底可生效且可观测 | ★v2（P2-6）：用 `monkeypatch.setattr(get_settings(), "wechat_guard_force_allow", True)`（`get_settings()` 是 `@lru_cache(1)`，`monkeypatch.setenv` 不生效；先例 `api/tests/test_recovery.py:441`）→ `GET /site/guard` 得 `{"wechatBlockEnabled": false, "forcedAllow": true}`；`GET /admin/settings.wechatBlockEnabled` 仍是库里的 `true`（两者刻意不同口径） |
| **AC-WX-20** | 删掉 KV 行 = 回到默认开启；脏值也仍是开启 | 测试里 `DELETE FROM settings WHERE key='site.wechat_block_enabled'` → `GET /site/guard` 回到 `true`；★v2（P1-2）：`UPDATE … SET value='true'` / `'yes'` / `' 1 '` → 仍为 `true`，只有 `'0'` / `'false'` / `'no'` / `'off'` 才是 `false` |
| **AC-WX-21** ★v2（P0-1） | **开关关闭后微信内可达，且不产生重定向环** | `wechat-release.test.ts` + `wechat-blocked-page.test.tsx`：开关关 → 页面 `REDIRECT:/blocked/wechat/release?to=%2F600519.SH`；`release` 开关关 → `307` 到 `/600519.SH` 且带 `wxguard_pass`；随后带该 Cookie 的微信请求 `middleware()` **无** `x-middleware-rewrite`。整条链的跳数固定为 3，不存在回到 `/blocked/wechat` 的边 |
| **AC-WX-22** ★v2（P0-1） | 通行 Cookie 的边界 | `isGuardPassFresh`：空 / `'abc'` / `'-1'` / `'1.5'` / 61 秒前 / 未来 31 秒 → `false`；刚刚签发 → `true`；`guardPassValue()` 生成的值自身判定为 `true`。中间件：过期或伪造 Cookie 的微信请求**仍**被 rewrite |
| **AC-WX-23** ★v2（P0-1） | 放行路由不是绕过入口 | `release` 在开关**开启**时：`location` 指向 `/blocked/wechat`，且响应**没有** `set-cookie`；`?to=//evil.com` → `/`；`?to=/blocked/wechat` → `/`；`?to=` 缺失 → `/`；响应 `Cache-Control` 含 `no-store` |
| **AC-WX-24** ★v2（P1-7） | 生产冒烟进自动化 | `deploy/ops/deploy.sh` 的 §7 冒烟段（`:205-225`）新增两条：`/api/v1/site/guard` 必须 200；微信 UA 的首页必须命中拦截页标识。故意把策略表那一行删掉重跑部署 → 第 4.5 步必须 `exit 1`（证明 AC-WX-17 在部署侧也真的被执行） |

**人工走查（不可机器化但必须做）**：把手机接到同一域名，在**真实微信**里点开分享链接，确认看到
指引页；点"复制链接"，在系统浏览器里粘贴打开，确认落到同一页面（不带 query 的差异可接受）。
★v2（P0-1）再加一条：**在系统浏览器里把开关关掉**，再用微信打开任意页面，确认**能正常进入站点**
（`ERR_TOO_MANY_REDIRECTS` 一格都不能出现）——这正是 v1 会翻车的那条路径，必须在真机上过一遍。
截图留档在 `docs/plans/wechat-access-guard/walkthrough/`（与 `docs/plans/user-auth-permissions/walkthrough/` 同层）。

---

## 27.8 风险与缓解

| ID | 风险 | 影响 | 缓解 |
| --- | --- | --- | --- |
| **R-1** | 误伤企业微信用户（客户/同事在办公 IM 里点开） | 一批人突然打不开站点，且他们不一定知道"微信 vs 企业微信"的区别 | D-6 默认排除 `wxwork`；口径写进 `AC-WX-10`；若产品后来要求拦企业微信，改 `isWeChatWebView` 一行并加一条 UA 用例（`Q-1`） |
| **R-2** | 管理员在微信里开了开关 → 微信里再也关不掉 | 自救路径被自己锁死 | 拦截页文案点明"由管理员在系统设置开启"；后台可用任何系统浏览器打开；兜底 `WECHAT_GUARD_FORCE_ALLOW=1`（§27.3.11，`AC-WX-19`）；`PATCH /admin/settings` 也可用 `service` 以外的管理员会话在电脑上完成 |
| **R-3** | 拦截页被 SW 缓存，之后离线/关开关后被回放 | 用户看到"被拦住"这一屏但站点其实已放行，是最难解释的一类工单 | D-8：`X-Aragon-Guard` 头 + 路径黑名单双层拒绝（`AC-WX-14`）；拦截响应 `no-store` |
| **R-4** | API 不可达时行为不一致（有人放行有人拦） | 同一时刻不同用户结果不同 | D-5 统一 fail-closed，并且"有旧值用旧值"让行为在抖动期稳定；`FAILURE_TTL_SEC=30` 避免每请求撞挂掉的 API |
| **R-5** | 中间件里塞网络调用（未来维护者"顺手优化"） | 每个请求多一跳；API 抖动 = 全站变慢，微信与非微信一起受害 | 本设计把开关读取留在 RSC（§27.3.1、E-6）；中间件顶部注释补一句"禁止在此发起网络请求（§27 D-1）"，并在 `AC-WX-5` 的测试文件里留下这条注释的锚点 |
| **R-6** | web 多副本部署时 5 秒缓存不一致 | 某副本放行、某副本拦截 | 现状是单副本（`deploy/systemd/aragon-trading-web.service` 单 `node server.js`）；若将来扩容，把 `siteGuard()` 的缓存换成"按进程 + `ttlSec`"，差异上限仍是 5 秒（可接受，写进代码注释） |
| **R-7** | 用 403 而不是 rewrite 的"直觉实现" | 微信替换自家错误插页，用户看不到指引；且 4xx 会让监控/SW 走不同分支 | `AC-WX-6` 断言的是 **rewrite 目标**；§27.3.3 明确写出"状态码是 200"及其理由 |
| **R-8** | `from` 带上 `?token=` 造成凭据进日志/Referer | 短签名泄漏（SSE 令牌） | D-7 只带 pathname；`AC-WX-7` 用 `?token=SECRET` 直接断言；页面不回声 `from`（`AC-WX-12`） |
| **R-9** | 拦截页被静态预渲染，构建期的开关被烧进产物 | 开关"看起来能点但没效果"，最坏的调试体验 | `export const dynamic = 'force-dynamic'` + `revalidate = 0` + `fetch(cache:'no-store')`；`fetchSiteGuard` 走原生 `fetch` 不经 Data Cache |
| **R-10** | SEO / 爬虫 | 微信 UA 的采集器拿到指引页 | 根布局已 `robots: {index:false, follow:false}`（`web/app/layout.tsx:25`）；站点本就不做搜索收录 |
| **R-11** | 部署顺序颠倒（先上 web 后上 API） | 新中间件调不到端点 → 所有微信请求被 fail-closed 拦下（行为正确但无开关可关），且每个请求等 1.5 s | §27.3.12 固定"先 API 后 web"；fail-closed 的 1.5 s 上限把最坏影响压到一次超时后 30 s 内不再重试（★v2 / P1-1 之后这句话才成立） |
| **R-12** ★v2（P0-1） | 通行 Cookie 被当成"绕过开关"的手段 | 开关被关掉后，任何知道 `/blocked/wechat/release` 的人仍能拿到 60 秒放行 | 三重约束：① `release` 每次都复核开关，开关开启时**不发** Cookie（`AC-WX-23`）；② `Max-Age=60` 且值带签发时刻，`isGuardPassFresh` 挡住未来时间与旧值（`AC-WX-22`）；③ 微信 webview 里没有 devtools，改不了 Cookie。这与 §27.2.3 第 4 条的非目标（不做 UA/Cookie 伪造防护）同一个口径：这是**礼节性拦截**，不是安全边界 |
| **R-13** ★v2（P1-8） | 开启 `ENABLE_PY_REWRITE=1` 后微信里 API 全红 | 供应商/内网环境下才用该模式；一旦打开而 matcher 没排除 `/py/`，页面正常但数据全挂 | D-12 已把 `py/` 加进 matcher 排除；`middleware-wechat.test.ts` 断言 `/py/v1/health` 不产生 rewrite |
| **R-14** ★v2（P1-4） | 把"没跑的检查"当成"通过的检查" | 首屏预算连续几轮没人真的跑，涨了也没人知道 | §27.7 的命令口径已把 `build` + `check-bundle` 单列为一步；`AC-WX-16` 的判据改为可执行的那一条 |

---

## 27.9 实现顺序（M73–M77，每条独立可验证）

**M73 后端：设置项 + 公开端点**

1. `settings_service.py`：`KEY_SITE_WECHAT_BLOCK`、`WECHAT_GUARD_TTL_SEC`、`DEFAULTS` 项、`BOOL_FIELDS` 项、
   `wechat_block_enabled` / `wechat_guard_forced_allow` / `wechat_block_effective`、`get_all` 一行。
2. `config.py`：`wechat_guard_force_allow: bool = False`。
3. `schemas/site.py`：`SiteGuardOut`。`schemas/admin.py`：`SettingsOut.wechatBlockEnabled: bool = True`。
4. `routers/site.py`：`GET /site/guard`；`main.py` 挂载（`site` 插在 `search` 与 `symbols` 之间）；
   `policy.py` 登记；★v2 修订（P1-3）：**同时把 `api/tests/test_policy_table.py:223` 的
   `len(POLICIES) == 122` 改成 123** —— 漏这一步会让最后一步门禁莫名变红。
5. `api/tests/test_site_guard.py` 全套（含 P1-2 的脏值用例）；改 `api/tests/test_admin_api.py` 的默认值 dict 与参数化表。
   验证：`npm run test:api` 全绿 + `python -c "from app.main import create_app; create_app()"`。

**M74 后台开关 UI**

6. `web/lib/types.ts`（`AdminSettings` + **`SiteGuard`**）+ `web/lib/copy.admin.ts`（含 `reEnableHint`）
   + `SettingsForm.tsx` 的 `WechatGuardSection`。
7. `web/tests/admin-wechat-guard.test.tsx`。
   验证：`npm run test:web` 中该文件通过；管理页手动点一次开关，审计里出现 `settings.update`。

**M75 前端守卫、拦截页与放行路由**

8. `web/lib/wechat.ts`（纯函数与常量）+ `web/tests/wechat-guard.test.ts`。
9. `web/lib/siteGuard.ts`（`server-only`，★v2：失败值也入缓存）+ `web/tests/site-guard-cache.test.ts`。
10. `web/middleware.ts`（前缀放行分支 + `blockWeChat()` + 通行 Cookie 短路 + matcher 排除 `py/`）
    + `web/tests/middleware-wechat.test.ts`。
11. `web/lib/copy.wechatGuard.ts` + `web/components/site/CopyLinkButton.tsx` + `web/app/blocked/wechat/page.tsx`
    + **`web/app/blocked/wechat/release/route.ts`**（★v2 / P0-1）+ `web/tests/wechat-blocked-page.test.tsx`
    + `web/tests/wechat-release.test.ts`。
    ★v2 顺序提醒：**先做 release 再做页面的关闭分支**，否则本地一关开关就会看到 `ERR_TOO_MANY_REDIRECTS`。
12. `web/public/sw.js` 三处（拒绝头、路径黑名单、`module.exports`）+ `web/tests/sw-isolation.test.ts` 补断言。
    验证：`npm run test:web`、`npm run lint`、`npm run typecheck` 全绿。

**M76 门禁与真机走查**

13. ★v2 修订（P1-4）：`npm run ci` **然后** `npm run build` + `cd web && node scripts/check-bundle.mjs`；
    用例数核对（`AC-WX-18`）。
14. 本地以 `AGENT_MODE=mock` 起 dev，用 `curl -A` 跑附录 B 的 4 条；加一条：**关掉开关**后再用微信 UA
    连开两次同一路径，确认第二次拿到的是真页面（`AC-WX-21`；这条命令直接复现 P0-1）。
    Chrome DevTools 的设备模拟里覆盖 UA 走一遍（确认"复制链接"在 `navigator.clipboard` 不可用时降级）。
15. 部署到 `aragontrading.online`（`--no-web` → `--no-src` 两次），跑 `AC-WX-24` 的自动化冒烟，
    再真机微信走查并截图到 `walkthrough/`（`AC-WX-15`）。

**M77 文档与收尾**

16. `.env.example` 与 `README.md` 各加 3 行以内；本文档补"上线记录"表。
17. `git status` 确认只动了 §27.4 列出的文件（不新增迁移、不改 nginx）。

---

## 27.10 未决问题（设计上给了默认答案，评审可直接改）

| ID | 问题 | 本文默认 | 改动成本 |
| --- | --- | --- | --- |
| **Q-1** | 企业微信要不要一起拦？ | 不拦（D-6） | 删 `isWeChatWebView` 里的 `wxwork` 排除 + 改 `AC-WX-10` 一条用例 |
| **Q-2** | 要不要给"微信里也能看的白名单链接"（例如分享给客户的单篇报告）？ | 不做（§27.2.3 第 5 条） | 需要新增一条路径级开关与策略，属于另一个迭代 |
| **Q-3** | 支付宝/微博/钉钉等 webview 要不要拦？ | 不拦 | 在 `isWeChatWebView` 旁再加一个判定函数与一组 UA 用例 |
| **Q-4** | 生效延迟 5 秒是否够快？要不要做成 1 秒？ | 5 秒 | 改 `WECHAT_GUARD_TTL_SEC`（后端常量）与 `copy.admin` 的 `delayHint` 文案；1 秒会让 `/site/guard` 的 QPS ×5，仍可承受 |
| **Q-5** ★v2 | 要不要把拦截整体搬到根布局（`layout.tsx` 读开关后决定是否渲染 `children`），彻底去掉 rewrite / `from` / 通行 Cookie？ | 本轮不搬（保持 D-2 与中间件方案，只补 P0-1 的放行路由） | 中：要重写 D-2、§27.3.3、§27.3.4 与 `AC-WX-5/6/8/9/11`，并重新论证"渲染前拦截"是否还成立。**收益是真实的**（少一次 rewrite、`from` 不再存在、没有 Cookie），值得下一轮单独评估 |
| **Q-6** ★v2 | 通行 Cookie 的 60 秒窗口够短吗？ | 60 秒（`GUARD_PASS_TTL_SEC`） | 小：只改一个常量；代价是"关闭态"下微信访客多跳更频繁（30 秒 ⇒ 每 30 秒一次 3 跳）。**不要**改成会话 Cookie：那会让"关→开"的残留放行无限长 |

---

## 附录 A：UA 判定用例表（`web/tests/wechat-guard.test.ts` 的取值来源）

| # | UA（截断） | 期望 |
| --- | --- | --- |
| A1 | `Mozilla/5.0 (iPhone; CPU iPhone OS 17_1 like Mac OS X) AppleWebKit/605.1.15 … Mobile/15E148 MicroMessenger/8.0.44(0x18002c2b) NetType/WIFI Language/zh_CN` | `true` |
| A2 | `Mozilla/5.0 (Linux; Android 13; …) AppleWebKit/537.36 … MQQBrowser/6.2 … MicroMessenger/8.0.44.2500(0x28002C3B) WeChat/arm64` | `true` |
| A3 | `… MicroMessenger/8.0.44 … miniProgram` | `true` |
| A4 | `Mozilla/5.0 (Windows NT 10.0; WOW64) … MicroMessenger/7.0.20 … WindowsWechat` | `true` |
| A5 | `… wxwork/4.1.6 MicroMessenger/7.0.1 …` | `false`（Q-1） |
| A6 | `Mozilla/5.0 (iPhone; …) Version/17.1 Mobile/15E148 Safari/604.1` | `false` |
| A7 | `Mozilla/5.0 (Macintosh; …) Chrome/141.0 Safari/537.36` | `false` |
| A8 | `Mozilla/5.0 (Linux; Android 13) … AlipayClient/10.5.36` | `false` |
| A9 | `curl/8.5.0` | `false` |
| A10 | `''` / `null` / `undefined` | `false` |
| A11 | 大写变体 `MICROMESSENGER/8.0.44` | `true`（小写化后判定） |
| A12 | `… MicroMessenger/6.7.3 …`（老版本） | `true` |

## 附录 B：冒烟脚本（cmd.exe 逐条执行，不依赖 bash 语法）

```text
REM B1 端点：应返回 {"wechatBlockEnabled":true,"ttlSec":5,"forcedAllow":false}
curl -s https://aragontrading.online/api/v1/site/guard

REM B2 微信 iOS UA：应看到拦截页（HTML 含「请在浏览器中打开」）
curl -s -A "Mozilla/5.0 (iPhone; CPU iPhone OS 17_1 like Mac OS X) AppleWebKit/605.1.15 Mobile/15E148 MicroMessenger/8.0.44 NetType/WIFI" https://aragontrading.online/600519.SH

REM B3 桌面 UA：应拿到正常工作台 HTML（不含拦截文案）
curl -s -A "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/141.0 Safari/537.36" https://aragontrading.online/600519.SH

REM B4 企业微信 UA：应拿到正常工作台 HTML（Q-1 的默认口径）
curl -s -A "Mozilla/5.0 (Linux; Android 13) wxwork/4.1.6 MicroMessenger/7.0.1" https://aragontrading.online/600519.SH
```

★v2 修订（P0-1）：加一条**关闭态**的复现命令。先在任何浏览器里把开关关掉，再逐条跑：

```text
REM B5 关闭态下微信 UA 必须能到达真页面，且跳数有限（不能 ERR_TOO_MANY_REDIRECTS）
REM    -L 跟随跳转；%{num_redirects} 应为 2（拦截页 → release → 目标），且最终拿到真页面
curl -s -L -o NUL -w "%{num_redirects} %{http_code}\n" -A "Mozilla/5.0 (iPhone; CPU iPhone OS 17_1 like Mac OS X) MicroMessenger/8.0.44" https://aragontrading.online/600519.SH

REM B6 release 自身：开关关闭时 307 且带 Set-Cookie；开启时 307 回 /blocked/wechat 且不带 Cookie
curl -s -i -o NUL -D - -A "Mozilla/5.0 (iPhone; MicroMessenger/8.0.44)" "https://aragontrading.online/blocked/wechat/release?to=%2F600519.SH"
```

判据：B2 的响应里出现 `blocked/wechat` 的页面标识且不含 `SymbolRail`；B3/B4 反之；
B5 的 `num_redirects` ≤ 2 且 `http_code` 为 200（若出现 `localhost redirected too many times` 或
`num_redirects` 持续增长，说明 P0-1 的修复被回退了）。
（PowerShell 里把 `curl` 换成 `curl.exe`，参数不变；`NUL` 换成 `$null`。）

---

## 评审结论

**有条件通过。**

### 通过的理由

1. **地基是真的，而且经得起复核。** §27.1 的 14 条证据全部回到当前工作树逐条对过（R-0 表），
   `path:line` 没有一条是转述：设置 KV 的四条读写路径、策略表默认拒绝且与真实路由强一致、
   `gated` 挂载、中间件"只做无需网络的事"的自我约束、`safeNext` 作为唯一的站内路径守卫、
   SW 只缓存 `guest` 导航、`INTERNAL_API_BASE` 已在 systemd 单元里 —— 这些前提全部成立，
   方案是建在真地基上，不是建在文档的转述上。
2. **分层切得对。** 中间件只认 UA、拦截页只认开关、开关只存 `settings` KV，三段各自可测可回滚；
   零迁移、零必填环境变量、不碰 nginx。需求就是"一个开关加一条拦截链路"，设计的体量与需求匹配，
   没有过度设计。
3. **范围克制。** 不做 API 层拦截、不做 nginx `map`、不做白名单、不做 UA 伪造防护，
   每条"不做"都给了理由，并且把将来的扩展点写在正确的位置（`_observability_and_security` 一处、
   `isWeChatWebView` 一处），而不是散在路由里。
4. **错误路径想到了。** fail-closed、1.5 s 超时上限、SW 双向拒绝、`from` 丢 query、
   管理员自救、运维兜底可观测 —— 这些正是"上线后不会被打爆"的那部分。

### 通过所附带的条件（全部已落入 v2 正文，实施节点必须遵守）

| # | 条件 | 对应评审项 | 判据 |
| --- | --- | --- | --- |
| **C1** | 关闭态必须有放行路由 + 60 秒通行 Cookie；拦截页**禁止**直接 `redirect(from)` | P0-1 | `AC-WX-21/22/23`、附录 B5 |
| **C2** | `release` 每次复核开关；开关开启时不得签发 Cookie | P0-1 | `AC-WX-23` |
| **C3** | 失败值必须写回 `siteGuard()` 的缓存（`FAILURE_TTL_SEC=30` 不得是死代码） | P1-1 | `AC-WX-13` |
| **C4** | `wechat_block_enabled` 只把**明确假值**判为关闭 | P1-2 | `AC-WX-20` |
| **C5** | `len(POLICIES)` 122 → 123 与策略行同一个改动提交 | P1-3 | `AC-WX-17` |
| **C6** | 首屏预算的判据改为 `npm run build` + `node scripts/check-bundle.mjs` | P1-4 | `AC-WX-16` |
| **C7** | `SiteGuard` 落在 `web/lib/types.ts`；`siteGuard.ts` 只做 `import type` | P1-5 | §27.3.9 代码块 |
| **C8** | `Cache-Control` 断言用"包含 `no-store`"，不得逐字相等 | P1-6 | `AC-WX-11` |
| **C9** | 生产冒烟进 `deploy/ops/deploy.sh` §7，失败即 `die` | P1-7 | `AC-WX-24` |
| **C10** | 中间件 matcher 排除 `py/` | P1-8 | 评审 R-13 |
| **C11** | 头名常量只在 `web/lib/wechat.ts` 一份；SW 侧由测试断言相等 | P2-1 | `AC-WX-14` |
| **C12** | 实施顺序：先 `release` 再页面的关闭分支 | P0-1 | §27.9 M75 第 11 步 |

### 交付前自检（实施节点照下表逐条打勾）

- [ ] `spec.md` 的版本标记是 **v2**，且每条 P0/P1 在正文都有 `v2 修订（Pxx-n）` 落点
- [ ] 关闭态链路只经 `release`，不存在"拦截页 → 原路径"这条边（`AC-WX-21`）
- [ ] `release` 在开关开启时不发 Cookie（`AC-WX-23`）
- [ ] `siteGuard()` 的失败值有写回缓存（`AC-WX-13`）
- [ ] `wechat_block_enabled` 对 `"true"` / `"yes"` / `" 1 "` 仍判开启（`AC-WX-20`）
- [ ] `api/tests/test_policy_table.py` 的总数已从 122 改为 123（`AC-WX-17`）
- [ ] 首屏预算是真的跑过 `build` + `check-bundle.mjs`（`AC-WX-16`）
- [ ] `SiteGuard` 在 `web/lib/types.ts`，与 `api/app/schemas/site.py` 同形（`CLAUDE.md:32-34`）
- [ ] `deploy/ops/deploy.sh` §7 的两条冒烟上线后真的执行过（`AC-WX-24`）
- [ ] 真机微信走查 + **关闭态走查**都做了，截图在 `walkthrough/`（`AC-WX-15`、C1）

### 遗留（不阻塞，已记为 Q-5 / Q-6）

- **Q-5**：把拦截搬到根布局（少一次 rewrite、没有 `from`、没有 Cookie）值得下一轮单独评估；
  本轮不搬是为了不重写 D-2 与 6 条验收项。
- **Q-6**：60 秒通行窗口是否够短属于产品口径，改一个常量即可；**不要**改成会话 Cookie。
- P2 里只有 P2-4（基线数字来源）与 P2-5（测试写法先例）改的是说明，其余已在正文修正。

### 一句话结论

v1 的"开启"这一半是对的；"**关闭**"这一半会以 `ERR_TOO_MANY_REDIRECTS` 的形式彻底失效，
且只在管理员关掉开关之后暴露。补上 P0-1 的放行路由（+ 8 条 P1 收口）之后，它才真正是需求要的那个开关。
**有条件通过**，条件 C1–C12 已全部写进正文与验收矩阵。

---

## 实施过程发现的方案缺陷

> 本节由实施节点追加（任务要求：发现设计有误或不全时不得静默偏离，必须记录后按修正方案实施）。
> 全部为**实施期发现的措辞/口径不一致**，没有一条推翻 §27 的架构或 D-1~D-12 的决策。

| ID | 落点 | 设计怎么写的 | 实际怎么做的 | 为什么 | 严重度 |
| --- | --- | --- | --- | --- | --- |
| **I-107** | §27.3.5 `fetchSiteGuard` 的 `ttlSec` 夹紧 | 代码块只写 `Math.min(record.ttlSec, 60)`（**只有上界**）；而 §27.5.1 的字段表写"前端夹紧到 `[1,60]`" | 实现为 `Math.min(Math.max(Math.round(ttlSec), 1), 60)`，非正数/非数值回落到 `FALLBACK_TTL_SEC = 5` | 两处说法不一致，必须选一个。选 §27.5.1 的 `[1,60]`：只有上界时端点返回 `ttlSec: 0` 会让缓存立即过期（每个请求都打端点，"5 秒缓存"名存实亡）；若将来有人把 0 理解成"不缓存"再改成负数，会得到"永远缓存"——方向相反的两个坑 | P2 |
| **I-108** | §27.3.5 `catch` 分支的 warn 节流 | AC-WX-13 写"只打一条 warn（60 s 内不重复）"，暗示 60 秒后同类失败会再打一条 | 实现按 §27.3.5 代码块原样：`if (cached) return cached.value;` **排在 warn 之前**，所以 P1-1 把失败值写回缓存之后，warn 实际上每进程只在"完全没有缓存"时打一次，`WARN_INTERVAL_MS` 成为纵深防御（缓存被清或跨进程重启时才用得上） | 代码块是唯一可施工的规格，改它会削弱 P1-1（失败值入缓存）的意义。测试按**实际口径**断言（`site-guard-cache.test.ts` 的"warn 每个进程只打一条"），并在注释里写明这条偏离，避免下一个读者以为节流坏了 | P2 |
| **I-109** | §27.3.12 第 4 步 / AC-WX-24 的冒烟判据 | "微信 UA 期望拿到拦截页标识，**失败即 `die`**" | `deploy/ops/deploy.sh` 里 `/site/guard` 的 200 与"企业微信不得被误拦"**失败即 `die`**；"微信 UA 命中拦截页"命中时通过、未命中时打印当前开关状态并**继续**（不 die） | 开关是**运行时可关的**：管理员合法关掉之后，微信 UA 本来就该拿到正常首页，此时"必 die"会让每一次后续部署都失败——一条会自己骗过自己（或自己打死自己）的冒烟项。真正的安全断言是"策略表一致"（第 4.5 步的 import + OpenAPI 自检，漏登记会 `exit 1`）与"企业微信不误拦"（口径固定，可 die） | P1 |
| **I-110** | §27.3.3 中间件的通行 Cookie 判定 | 伪代码把 `isGuardPassFresh(request.cookies.get(...)?.value)` 内联在 `if` 里（单行，超过 120 列） | 提到 `const passValue = ...` 再判定 | 与仓库 ESLint/Prettier 行宽纪律一致，行为零变化 | P2 |
| **I-111** | §27.4.3 测试清单 | 未点名 `/blocked/wechat` 页面的 `dynamic`/`revalidate` 与 `release` 的 `dynamic` 需要被测试钉住 | `wechat-blocked-page.test.tsx` 与 `wechat-release.test.ts` 各加一条运行时不变量断言（`dynamic === 'force-dynamic'`、`revalidate === 0`） | R-9 的整个防线就是这几个导出；删掉它们不会有任何功能测试变红，只会在下一次构建后表现为"开关点了没反应" | P2 |

### 复核结论

* **D-1 ~ D-12 全部按原样落地**：中间件零网络（有源码断言）、拦截页读开关、开关存 KV、放行靠 `release` + 60 秒 Cookie、matcher 排除 `py/`、`wxwork` 放行、`from` 只带 pathname、SW 双层拒绝、`SiteGuard` 落在 `types.ts`。
* **P0-1 的修复在测试里被正向验证**：`wechat-release.test.ts` 断言"开关开启 ⇒ 不发 Cookie"，`wechat-blocked-page.test.tsx` 断言"开关关闭 ⇒ `REDIRECT:/blocked/wechat/release?to=%2F…`"，两条合起来证明**不存在"拦截页 → 原路径"这条边**。
* **首屏预算 0 增量**：`web/.next/static` 全量扫描（100 个客户端 chunk）里没有任何一个包含 `wxguard_pass` / `请在浏览器中打开` / 本站的 `micromessenger` 判定；唯一命中是 echarts 自带的 UA sniffing。`check-bundle.mjs` 实测 232.7 kB ≤ 245 kB。

---

## 终评记录（评审 + 提交节点）

> 评审对象：上一节点交付的 §27 全量改动（`git status` 里的 9 新增 + 14 修改 + 10 个测试文件）。
> 评审维度与设计评审同一套：**覆盖度**（§27.4 清单是否逐条落地）/ **回归风险**（相邻功能是否被改变）/
> **命名·风格·注释**（是否与仓库其余部分同构）。发现的问题**就地修在源码里**，不留下 TODO。

### 覆盖度逐条核对

| §27.4 清单 | 实测 | 结论 |
| --- | --- | --- |
| 新增 9 个（§27.4.1） | `api/app/schemas/site.py`、`api/app/routers/site.py`、`web/lib/wechat.ts`、`web/lib/siteGuard.ts`、`web/lib/copy.wechatGuard.ts`、`web/components/site/CopyLinkButton.tsx`、`web/app/blocked/wechat/page.tsx`、`web/app/blocked/wechat/release/route.ts`、本文件 | 齐全 |
| 修改 14 个（§27.4.2） | `settings_service` / `schemas/admin` / `config` / `policy` / `main` / `test_policy_table` / `middleware` / `sw.js` / `types.ts` / `copy.admin` / `SettingsForm` / `.env.example` / `README.md` / `deploy/ops/deploy.sh` | 齐全 |
| 测试 10 个（§27.4.3） | 6 个新前端文件 + `test_site_guard.py` + 改 `test_admin_api.py` / `test_policy_table.py` / `sw-isolation.test.ts` | 齐全 |
| D-1 ~ D-12 | 逐条在源码里复核（中间件零网络有源码断言；`release` 复核开关才发 Cookie；`wechat_block_enabled` 只把明确假值判关；matcher 排除 `py/`；`SiteGuard` 在 `types.ts`） | 全部落地 |
| 回归风险 | 中间件新分支只匹配 `/blocked/wechat*` 前缀，既有 `/admin`、`/account` 307 与 `X-Aragon-Viewer` 形态逐字未变（`middleware-wechat.test.ts` 与既有 `middleware-serverapi.test.ts` 同时全绿）；SW 只多一条拒绝规则，`CACHE_NAME` 未动；`POLICIES` 122 → 123 与策略行同一次提交 | 无回归 |
| 命名·风格·注释 | `WechatGuardSection` 与 `RecoverySection` 逐行同构；`isWeChatWebView` / `isGuardPassFresh` 布尔查询以 `is` 起头；`pathnameOf` 抽自重复字面量；注释只解释「为什么」，无僵尸代码与孤儿 TODO | 一致 |

### 终评修复的两条（均已就地修正并补测试）

| ID | 位置 | 问题 | 修法 | 严重度 |
| --- | --- | --- | --- | --- |
| **RV-1** | `web/tests/admin-wechat-guard.test.tsx:109` | `patch.mock.calls[0][0] as Record<string, unknown>` 在 `noUncheckedIndexedAccess` 下报 **TS2532（Object is possibly 'undefined'）** ⇒ `npm run typecheck` **红**。这是四道门禁里唯一被"声称全清"却实际没跑通的一条：vitest 不做类型检查，`next build` 又跳过测试文件，所以只有 `tsc --noEmit` 会撞上它。 | `patch.mock.calls[0]![0] as unknown as Record<string, unknown>`（与既有先例 `web/tests/register-form.test.tsx:145` 同一写法） | P1 |
| **RV-2** | `web/lib/wechat.ts::blockedReturnPath` | 自环判定是**整串**比较：`from=/blocked/wechat?from=/x`（手拼 URL 就能造出来，分享链里也常见）不等于 `'/blocked/wechat'`，于是被判成合法落点。开关**关闭**时链路变成 `拦截页 → release?to=/blocked/wechat?from=/x → 307 /blocked/wechat?from=/x → 中间件按前缀直通 → 拦截页 → …` **永久环**——正是 P0-1 花整轮修掉的那一类事故，只是入口从"原路径"搬到了"带查询串的拦截页 URL"。`AC-WX-8` 只覆盖了不带查询串的写法，所以没红。 | 抽出 `pathnameOf()`，自环判定改为**按路径**比较，并用 `isProtected` 的同一惯用法（精确匹配或"前缀 + 边界"，避免误伤 `/blocked/wechat-notes`）。补两条断言：`wechat-guard.test.ts`（`/blocked/wechat?from=/x` → `/`）与 `wechat-blocked-page.test.tsx`（关闭态 ⇒ `REDIRECT:…?to=%2F`）。 | P1 |

> **RV-2 为什么不是"顺手优化"**：它是 §27 唯一还能造出无限重定向的输入。开关默认开启，所以正常使用撞不到；
> 但"管理员关掉开关 + 有人分享过一屏拦截页 URL"就是把它变成全站微信不可达的最小条件，与 P0-1 同级。

### 终评门禁实测（本节点，逐条真跑）

```text
npm run test:api      → exit 0；collect 3063（改动前 3035，+28）
npm run test:web      → 85 files / 1305 passed | 1 skipped（基线 1186；本轮 +2 条 RV-2 断言）
npm run typecheck     → exit 0（修复 RV-1 之前是 exit 2）
npm run lint          → exit 0
cd api && ruff check  → All checks passed
npm run build         → exit 0；/blocked/wechat 641 B / 104 kB 首屏，/blocked/wechat/release 132 B
node scripts/check-bundle.mjs → 首屏 232.7 kB ≤ 245 kB ✓；编辑器路由 221.8 ≤ 230 ✓
python -c "create_app()"      → ok，128 条路由（策略表漏登记会在这里抛 RuntimeError）
grep -r copy.wechatGuard web/app web/components → 只命中 app/blocked/wechat/page.tsx（AC-WX-16）
```

### 仍未执行的两条（诚实记账，不当作已完成）

| 项 | 为什么没做 | 谁来做 |
| --- | --- | --- |
| **AC-WX-15** 真机微信走查 + 关闭态走查（截图入 `walkthrough/`） | 需要**已部署**的构建 + 一台真手机在真实微信里点开，本节点只做评审与提交 | 上线后由人补，截图落 `docs/plans/wechat-access-guard/walkthrough/` |
| **AC-WX-24** 生产冒烟实跑 | 脚本改动已进本轮提交，但执行它意味着真的上线（`deploy.sh` 会重启服务）。本节点不越权部署 | 按 §27.3.12 的 `--no-web` → `--no-src` 两次上线后跑 |

