# 左栏标的列表不随生成历史持久化 / 标星无法置顶 —— 根因分析

- **症状编号**：`symbol-rail-report-history-not-persisted`
- **严重级别**：P1（核心工作台的导航面与用户已投入的生成成果脱钩）
- **涉及模块**：`web/components/shell/`（左栏与工作台编排）、`api/app/routers/watchlist.py`、
  `api/app/services/watchlist_service.py`、`web/lib/types.ts`

---

## 一、问题描述

用户报告（原话）：

> 目前项目在生成研报时，最左侧的标的列表貌似没有根据用户的生成情况进行持久化保存。
> 导致用户下一次进来时，无法看到已经生成好的标的。

拆成两条可验收的需求：

| 编号 | 需求 | 期望的可观察行为 |
|---|---|---|
| R1 | 已生成 / 生成过的标的要出现在左栏 | 昨天给 `600519.SH` 生成过报告，今天打开 `/AAPL`，左栏仍能看到 `600519.SH` 这一行，且能点进去 |
| R2 | 用户能对标星（pin），标星的标的始终在最上方 | 点 ★ 后该行升到列表顶部；刷新页面、换标的、折叠左栏后仍然在最上方 |

实际行为：

- **R1 不成立**。左栏只有「当前打开的那一个标的」+「自选列表」两个来源，与报告/生成历史**没有任何连接**。生成完一份报告，它不会因此出现在左栏；离开该标的后它就消失了。
- **R2 只成立一半**。「★」按钮实际执行的是「加入/移出自选」，自选项确实会浮到顶部 —— 但它不是「标星」这个独立语义，且折叠态、组内排序、后端 `pinned` 列三处都与"标星置顶"不一致（详见 §三 B / C / D）。

> 术语澄清（这是本 bug 最容易误判的地方）：项目里存在**三个**不同的 "pinned"：
> 1. `Report.pinned` —— **报告**被收藏/置顶（`PATCH /reports/{id}`，`WorkspaceClient.tsx:494`）；
> 2. `WatchlistItem.pinned` / `UserWatchlistItem.pinned` —— **标的**在自选表里的置顶位；
> 3. `SymbolRail` 里那个名叫 `pinned` 的局部变量 —— 它实际表示"这一行在不在自选列表里"。
>
> 用户说的"标星"是第 2 个，而代码里顶在最前面的是第 3 个。三者同名不同义，正是缺陷得以长期隐藏的原因。

---

## 二、复现步骤

以下步骤在仓库根目录 `M:\takoAI\AragonTradingKanban` 执行，全程可复制粘贴。

### 步骤 0：准备（一次性）

```cmd
npm run dev
```

等前端 `http://localhost:3000`、后端 `http://localhost:8000` 就绪（`README.md:57-62`）。
记下当前 SQLite 库：`.env:10` → `DATABASE_URL=sqlite:///api/data/app.db`。

### 步骤 1：确认"生成过"的标的确实已落库

```cmd
python -c "import sqlite3;c=sqlite3.connect('file:api/data/app.db?mode=ro',uri=True);print(c.execute('select i.symbol,count(r.id) from instruments i join reports r on r.instrument_id=i.id and r.deleted_at is null group by i.symbol order by 2 desc').fetchall())"
```

本机实测输出（复现时的基线）：

```
[('600519.SH', 9), ('AAPL', 1), ('300750.SZ', 1)]
```

即：`600519.SH` 已经生成过 9 份报告。**这是 R1 的对照物**。

> ★评审补录：`300750.SZ` 与 `AAPL` 都是 1 份，`ORDER BY 2 DESC` 在并列上**没有**第二
> tie-break，所以这两行的先后在不同 SQLite 版本 / 不同库副本上会互换（本次复核实测为
> `AAPL` 在前、本文档初稿记录为 `300750.SZ` 在前）。**只有首行（9 份）是稳定结论**，
> 复现时不要因为并列行顺序不同就怀疑本文档的证据是编造的。

### 步骤 2：确认自选表与"生成历史"是两回事

```cmd
python -c "import sqlite3;c=sqlite3.connect('file:api/data/app.db?mode=ro',uri=True);print('watchlist',c.execute('select count(*) from watchlist').fetchone());print('user_watchlist',c.execute('select count(*) from user_watchlist').fetchone());print(c.execute('select instrument_id,pinned,sort_order from watchlist').fetchall())"
```

本机实测：

```
watchlist (3,)
user_watchlist (0,)
[('CN:600519.SH', 0, 0), ('CN:300750.SZ', 0, 1), ('US:AAPL', 0, 2)]
```

注意三点：`pinned` 全为 `0`（从未被写过）；`user_watchlist` 是空表；`watchlist` 的 3 行恰好与"有报告"的 3 个标的重合 —— **本机这份数据是巧合性地掩盖了 bug**，换成"自选为空 / 自选与报告不重合"的库，缺陷立刻可见（步骤 4 用空自选复现）。

> ★评审更正（必读）：本节初稿把这一行抄成了
> `[('CN:600519.SH', 0, 0), ('CN:300750.SZ', 1, 0), ('US:AAPL', 2, 0)]` —— **列顺序错了**。
> 查询打印的是 `(instrument_id, pinned, sort_order)`，而初稿按 `(id, sort_order, pinned)` 抄写，
> 于是 `sort_order` 的 0/1/2 被记到了 `pinned` 列上，凭空造出"`300750.SZ` 的 pinned=1"。
> 本次以只读方式重跑同一查询，`pinned` 三行**全为 0**，`sort_order` 才是 0/1/2。
> 这不影响结论（`pinned` 恒 0 正是 §三 B 的论点），但**必须改**：一个"证据里写着 pinned=1"的
> 文档会被下游节点当成"有人成功写过 pinned"的反证，直接推翻 §三 B 的整条论证。

### 步骤 3：浏览器复现 R1（主诉）

1. 访问 `http://localhost:3000/600519.SH`，确认左栏有 `600519.SH` 一行。
2. 用左栏搜索框搜 `AAPL` 并回车，进入 `http://localhost:3000/AAPL`。
3. **观察**：左栏刷新后只剩 `AAPL` 一行（未登录 / 自选为空的库上），刚才的 `600519.SH` **不见了** ——
   尽管库里它明明有 9 份报告。
4. 完全关掉浏览器标签页，重新打开 `http://localhost:3000/`（首页）→ 再点「最近标的」里的任意一行：
   `600519.SH` 仍然不在左栏。

**这就是用户说的"下一次进来时看不到已经生成好的标的"。**

### 步骤 4：把 R1 缩成最小复现（不依赖浏览器状态）

左栏的数据源只由两处决定，用 grep 就能证明"生成历史"根本不在其中：

```cmd
python -c "print(open('web/components/shell/WorkspaceClient.tsx',encoding='utf-8').read().splitlines()[290:306])"
```

输出即 `baseRailItems`，全部输入只有 `instrument`（当前标的）与 `items`（`/watchlist` 的响应）：

```
  const baseRailItems = useMemo<RailItem[]>(() => {
    const seen = new Set<string>();
    const out: RailItem[] = [];
    const push = (candidate: Instrument) => {
      if (seen.has(candidate.id)) return;
      seen.add(candidate.id);
      out.push({
        instrument: candidate,
        hasReport: reportsForRail.some((report) => report.instrumentId === candidate.id),
        scheduled: scheduledInstrumentIds.has(candidate.id),
      });
    };
    push(instrument);
    for (const entry of items) push(entry.instrument);
    return out;
  }, [instrument, items, reportsForRail, scheduledInstrumentIds]);
```

`reportsForRail` 只被用来算 `hasReport` 这个**小圆点**，从来不用来**新增一行**。
所以当 `watchlist` 为空时，`baseRailItems.length === 1`，与用户生成过多少份报告无关。

### 步骤 5：复现 R2（标星）

1. 登录（`AUTH_MODE=enforced`，见 `.env.example:33`），悬停左栏任意一行。
2. 出现两个按钮：`生成报告`（Sparkles）与 `★`。点 `★` → 该行升到「自选」组顶部。
3. **这个 ★ 调用的是 `POST /watchlist`（加入自选），不是标星**：
   ```cmd
   python -c "import sqlite3;c=sqlite3.connect('file:api/data/app.db?mode=ro',uri=True);print(c.execute('select instrument_id,pinned from watchlist').fetchall())"
   ```
   点完之后 `pinned` **仍然是 0** —— 后端从未收到过"标星"这个动作。
4. 把左栏拖窄到 <960px（或点收起）→ 折叠态只显示图标条，且取的是 `instruments.slice(0,12)`
   （`SymbolRail.tsx:116`），**不区分标星**；由于 `baseRailItems` 把"当前标的"排在第一位，
   标星的那一个在折叠态下反而可能被挤到后面 —— R2 的"始终最上方"在折叠态**直接失效**。
5. 未登录 / 游客：`readOnlyWatchlist = !canWatchlist`（`AppShell.tsx:346,448`）为真，
   `onToggleWatchlist` 直接传 `undefined` ⇒ **★ 按钮根本不渲染**，游客无法标星。

---

## 三、根因分析

### A. 主因：左栏数据源与"生成历史"解耦（R1 的全部原因）

左栏的渲染输入只有 `RailItem[]`，而 `RailItem[]` 的唯一生产函数是
`WorkspaceClient.tsx:291-306` 的 `baseRailItems`，其输入是
`[当前 instrument] + watchlistQuery.data.items`。

`watchlist` 是**用户手工维护**的列表（`api/app/services/watchlist_service.py:1-20` 的文档明确写了
`user_watchlist` 是"a person's own list"，`watchlist` 是"平台精选"），它**不会**因为生成报告而增加一行：

- 生成入口 `POST /instruments/{id}/reports`（`api/app/routers/reports.py:153` `create_report`）
  的整个函数体里没有任何 `watchlist_service` 调用。全仓 grep 可证：
  ```cmd
  python -c "s=open('api/app/routers/reports.py',encoding='utf-8').read();print('watchlist' in s)"
  ```
  输出 `False`。
- 前端生成完成时的缓存失效列表同样只覆盖报告域（`web/components/generation/useGenerationStream.ts:412-415`）：
  ```
  void queryClient.invalidateQueries({ queryKey: ['reports', instrumentId] });
  void queryClient.invalidateQueries({ queryKey: ['reports', 'library'] });
  ```
  **没有** `['watchlist']`，也没有任何"把该标的塞进左栏"的动作。

结论：从"生成一份报告"到"左栏多一行"，代码里**不存在这条路径**。用户下次进来看不到，不是缓存问题、
不是持久化失败，而是**这个数据流根本没有被实现**。`hasReport` 那个小圆点的存在说明设计者意识到了
"标的有报告"这件事，但只用它做了一个装饰性标记，没有让它成为列表的**成员来源**。

### B. 标星语义在前后端断链（R2 的一半）

`pinned` 这条链路有头有尾，中间整段是空的：

| 环节 | 位置 | 状态 |
|---|---|---|
| 表结构 | `api/app/models/user.py:164-174` `UserWatchlistItem.pinned` | 存在 |
| 读出 | `api/app/services/watchlist_service.py:63-72` `personal_rows` 按 `pinned desc, sort_order asc` 排序并返回 `pinned` | 存在 |
| 下发 | `api/app/routers/watchlist.py:24-58` `WatchlistEntry.pinned` | 存在 |
| 前端类型 | `web/lib/types.ts:1228-1233` `WatchlistEntry.pinned` | 存在 |
| **前端消费** | `WorkspaceClient.tsx:265-266` | **只取 `entry.instrument.id` 建 Set，`pinned` 被丢弃** |
| **写入端点** | `api/app/routers/watchlist.py:61-109` | **只有 GET / POST / DELETE / PATCH `reorder`，没有能写 `pinned` 的接口** |
| **写入值** | `watchlist_service.py:130,148` | **`add()` 两个分支都硬编码 `pinned=0`** |

其中 `add()`：

```
                    payload = ...
                      pinned=0,          # watchlist_service.py:132（featured 分支）
                      pinned=0,          # watchlist_service.py:149（personal 分支）
```

`reorder()`（`:171-186`）只改 `sort_order`，不碰 `pinned`。
而前端的 `api.reorderWatchlist`（`web/lib/api.ts:491`）**零调用者** ——
```cmd
python -c "import subprocess" ; findstr /s /n "reorderWatchlist" web\*.ts web\*.tsx web\components\*.tsx
```
只命中 `api.ts` 的定义行。也就是说 `sort_order` 也永远不会被重排。

于是 `pinned` 列是一列**只写 0 的列**：唯一写到 `1` 的地方是首次播种时从平台精选表复制
（`watchlist_service.py:106` `pinned=1 if item.pinned else 0`），而平台精选表自己的 `pinned`
也只在 `featured_service.py:78` 被写成 `0`。净效果：**`pinned` 恒为 0**，
"标星置顶"靠的是"在不在自选里"这个二值分组，而不是真的置顶字段。

### C. `SymbolRail` 用同名变量掩盖了分组语义（R2 的另一半）

```tsx
// web/components/shell/SymbolRail.tsx:84-85
const pinned = filtered.filter((item) => watchlistIds.has(item.instrument.id));
const rest = filtered.filter((item) => !watchlistIds.has(item.instrument.id));
```

变量名 `pinned`，判据是"在自选里"。同一个文件里 `RailItem` **没有** `pinned` 字段
（`SymbolRail.tsx:16-33`），所以"标星"这个概念在渲染层**根本不存在**，
只有一个"自选 / 其它"的二分。

同一处的两行标签还留着一个死条件：

```tsx
// web/components/shell/SymbolRail.tsx:195
<RailGroup label={pinned.length > 0 ? copy.rail.recent : copy.rail.recent}>
```

三元表达式两个分支**完全相同**（`copy.rail.recent` = `'最近'`，`copy.ts:39`）。这是"最近"这个分组
从未被真正实现过的化石证据：组内既没有按时间排序的依据（`RailItem` 无时间字段），
也和"最近"无关，实际内容是"当前标的 + 自选"。

### C′. 补证：即使在展开态，刚标星的标的也**必然排到自选组最后**（本次评审新增）

§三 B 已证明 `pinned` 恒 0，因此"标星组"的组内顺序完全由 `sort_order` 决定。把四段代码接起来，
就能算出用户实际看到的顺序：

1. 后端按 `pinned desc, sort_order asc, added_at asc` 返回（`watchlist_service.py:68-70`）；
2. `add()` 给新行的 `sort_order = max(已有) + 1`（`watchlist_service.py:140-148`）；
3. `reorder()` 是唯一能改写 `sort_order` 的地方，而它的前端入口 `api.reorderWatchlist`
   （`api.ts:491-492`）**零调用者**（本轮复核：全仓仅命中定义行）⇒ `sort_order` 单调递增、永不重排；
4. 前端 `baseRailItems` 又**强制把当前标的插在第一位**（`WorkspaceClient.tsx:303` `push(instrument)`），
   而 `SymbolRail` 的 `pinned` 组是沿这个顺序**过滤**得出的（`SymbolRail.tsx:84`），不重排。

三条叠加的后果：**用户刚点 ★ 的那一行，会排到自选组的最后一行**（它的 `sort_order` 最大），
除非有人手工重排——而重排入口在前端根本不存在。这与需求 R2 的"标星的标的**始终显示在最上方**"
直接冲突，且它发生在**展开态**，比 §三 D 的折叠态问题更容易被用户撞见。

> 为什么这条必须补：原分析只写了"组内没有时间序"（定性），听起来像"排序不够理想"；
> 而"新标星项必然沉底"（定量）才是用户能复现的现象——点完 ★，那一行跳到列表**末尾**。
> 缺了这条，§六 step 3 的"按最近生成 / 最近加入倒序"就没有可验收的锚点。

### D. 折叠态绕过分组（R2 在窄屏下失效）

```tsx
// web/components/shell/SymbolRail.tsx:116
{instruments.slice(0, 12).map((item) => (
```

折叠态直接对**未分组**的 `instruments` 取前 12 个，`watchlistIds` / `pinned` 一点没用上
（`watchlist` 这个 prop 在折叠分支里完全没有被引用）。而 `baseRailItems` 的第一项恒为
"当前打开的标的"，于是折叠态的第一位永远是**当前标的**，不是标星项 ——
与 R2 的"始终显示在最上方"直接冲突。

### E. 相关放大因素：首次播种一旦跑在空精选表上，个人自选永久为空

```python
# api/app/services/watchlist_service.py:75-90
flag = f"{settings_service.KEY_WATCHLIST_SEEDED_PREFIX}{user_id}"
if not settings_service.insert_if_absent(db, flag, "1"):
    db.rollback(); return False          # 旗标已存在 → 不再播种
already = ...count...                    # 0
if already:
    db.commit(); return False
# 复制 0 行（平台精选为空）→ commit → 返回 True
```

旗标先写、再数、再复制。**如果平台精选表在用户第一次 `GET /watchlist` 时是空的**
（新部署、或管理员清空精选），旗标被置上、复制 0 行，此后 `insert_if_absent` 永远返回 `False`
⇒ 该用户的 `user_watchlist` **永久为空**，左栏只剩"当前标的"一行，即使平台精选后来补齐了。
这把 A 的后果放大成"新用户永远看到 1 行"。

---

## 四、影响面

| 受影响功能 | 影响方式 | 严重度 |
|---|---|---|
| 工作台左栏（`SymbolRail`）—— 主诉 | 已生成过的标的不可见，必须手动"加入自选"才能留住；跨会话完全丢失 | P1 |
| 跨标的导航（`NextSymbol` / `PrevSymbol` 热键） | 热键遍历的是 `railItems`（`WorkspaceClient.tsx:686-695`），rail 缺项 ⇒ 热键也够不到生成过的标的 | P1 |
| 标星（R2） | 无独立语义、无写入端点、折叠态失效、游客完全不可用 | P1 |
| 首页「最近标的」/ 全局搜索空查询兜底 | 都读同一份 watchlist（`app/page.tsx:30-43`、`search_service.py:117-124`），因此同样只反映"手工关注"而非"做过研究" | P2 |
| 首次播种（§E） | 精选表曾为空的那个用户，自选永久空白 | P2 |
| **不受影响** | 报告库 `/reports`（`scope=latest` 走 `report_library._latest_ids()`，与左栏无关）、报告详情/版本切换、K 线、生成流程本身 | — |
| 受影响用户 | 所有登录用户（P1 主诉）；游客按设计只读平台精选（`readOnlyWatchlist`），R2 标星不在游客范围 —— 这是 spec 的有意约束，**不算 bug**，但需在文案上说清 | — |

---

## 五、候选修复方案

| | 方案 A：左栏三段式 + 独立 `pinned` 端点 | **方案 B（推荐）：复用自选表承载标星 + 补"已生成"来源** | 方案 C：`instruments` 物化列 + 迁移回填 |
|---|---|---|---|
| 做法 | 新增 `PATCH /watchlist/{id}`（写 `pinned`）+ 前端 `baseRailItems` 增加"有报告的标的"来源 + 折叠态按分组取前 N | 把 ★ 明确定义为"标星 = 自选"（后端不动），前端补"已生成标的"来源（服务端 RSC 派生）+ 修折叠态分组 + 组内按时间倒序 + 修死条件 | `instruments` 加 `starred` / `last_report_at` 两列 + Alembic 迁移 + 生成完成时回写 + 一次性回填脚本 |
| 后端改动 | 1 个 service 函数 + 1 个路由 + `policy.py` 1 行 + 测试 | **0 行** | 迁移 + 模型 + `create_report` 回写 + 回填脚本 + 测试 |
| 前端改动 | `WorkspaceClient.tsx`、`SymbolRail.tsx`、`api.ts`、`types.ts` | `WorkspaceClient.tsx`、`SymbolRail.tsx`、`page.tsx`（多一次 RSC 取数）、`copy.ts` | 同 B，另加 `types.ts`/`types.py` 镜像 |
| 侵入性 | 中 | **低**（不动 DB、不动权限、不动契约） | 高 |
| 风险 | 中：新增写端点需进 `policy.py`（漏登记 ⇒ 启动即被 `verify_against_app()` 拒绝，`policy.py:21-26`），且 `pinned` 与 `sort_order` 两套排序语义要重新定义 | **低**：纯读派生 + 已有字段排序；不改契约；回滚只需还原 3 个文件 | 高：动 schema 违反"Schema 只有一个真源是 Alembic"的操作成本，回填期双写易漂移 |
| 工期 | 0.5–1 天 | **0.5 天** | 2–3 天 |
| 满足 R1 | ✅ | ✅ | ✅ |
| 满足 R2 | ✅（真正独立的置顶位与顺序） | ✅（"标星=自选"，组内按最近生成/加入倒序） | ✅ |
| 遗留 | 需向用户解释"标星"与"自选"是两件事 | "标星"与"自选"合并为同一概念（多数产品本来如此） | 长期维护两处真源 |

---

## 六、推荐方案

**推荐方案 B**，并把它拆成四步可独立验收的改动。理由：

1. **直击根因 A**。R1 失败的唯一原因是"已生成标的"根本不是左栏的成员来源。补上这一条，
   不需要任何 DB 迁移、不需要新端点、不需要改权限表 —— 因为数据早就在 `reports` 表里，
   `report_library.list_page(scope='latest')`（`report_library.py:93-115`）已经能一次算出
   "每个标的最新一版"，首页就在用（`app/page.tsx:35`）。
2. **不发明第二套真源**。`CLAUDE.md` 的第三条架构不变量是"前后端依赖方向单一"。
   方案 C 会在 `instruments` 上引入 `last_report_at`，与 `reports.generated_at` 构成两份真相，
   这正是本项目已经罚过的漂移模式（`schemas/library.py:1-10` 的注释就在讲这件事）。
3. **R2 的"标星"在语义上就是"我关注的"**，与 `user_watchlist` 完全同义。当前缺的不是存储，
   而是：① 前端把 `pinned` 丢掉（B 表中"前端消费"一行）；② 折叠态绕过分组；③ 组内没有时间序。
   三处都是纯前端修复。
4. **工期与风险最低**，可作为第一阶段上线；如果后续产品上确实要区分"标星"与"自选"，
   再走方案 A 的 `PATCH /watchlist/{id}` 增量演进，届时 `pinned` 列已经在位，不需要迁移。

### 推荐的实施顺序（给下游实现节点）

1. **服务端补一个数据源**：`web/app/[symbol]/page.tsx` 的 `loadWorkspace()`（`:67-95`）里
   追加一次 `api.reportLibrary({ scope: 'latest', limit: 50, withCounts: false })`，
   把去重后的标的按 `report.generatedAt` 倒序作为 `initialGeneratedInstruments` 传给
   `WorkspaceClient`。
   *代价要如实写进注释*：工作台首屏多 1 次 RSC fetch（`report_library.py:5-6` 记着 E-126 的
   请求数预算是 14 次串行 fetch 的上限，本次是 +1，不破线，但必须留痕）。
   `reportLibrary` 能力为假时（`caps.features.reportLibrary !== true`）跳过，退化为现状。
2. **`baseRailItems` 变成三段**（`WorkspaceClient.tsx:291`）：
   `[标星（自选）] → [已生成（步骤 1 的列表，去掉已在自选里的）] → [当前标的]`，
   每行带一个 `origin: 'starred' | 'generated' | 'current'`，供 `SymbolRail` 决定分组标题与
   是否需要"生成过"角标（复用现有 `hasReport` 小圆点 + 新增"最近生成于 X"的 title）。
3. **`SymbolRail` 三处修正**：
   - 删掉 `:195` 的死条件，分组标题用 `copy.rail.watchlist`（标星）/ 新增 `copy.rail.generated`（已生成）；
   - 折叠态（`:116`）改为**先分组再取前 12**：`[...pinned, ...rest].slice(0, 12)`；
   - 组内排序改为按"最近生成 / 最近加入"倒序（`WatchlistEntry.addedAt` 与报告 `generatedAt` 都已在手）。
4. **文案与可发现性**：把 `copy.rail.add`（`'加入自选'`）改成 `'标星'`、`remove` 改成 `'取消标星'`，
   并把 hover 才出现的 ★ 在"标星组为空"时给一行静态提示，否则用户仍然不知道左栏可以标星。
5. **回归测试**（`CLAUDE.md` 第七条要求"修 bug 先写能复现的测试"）：
   - `web/tests/` 新增用例：给定"有 3 份不同标的的报告 + 自选为空"的 props，
     断言左栏渲染出 3+1 行、且"已生成"分组在"当前标的"之前；
   - 断言标星标的在折叠态（`collapsed`）下仍排在第一位 —— 这一条能直接钉住 §三 D；
   - 断言 `WatchlistEntry.pinned` 不再被丢弃（喂 `pinned: true` 的行必须进标星组）。
6. **§E 的播种缺陷单独修**（1 行级别的改动，但不要漏）：`ensure_seeded` 在
   "复制了 0 行"时应**回滚旗标**，使下一次 `GET` 还能重试，避免新用户永久空白自选。

### 明确不推荐

- **不要**把"生成"自动写成"加入自选"。那会让用户的标星列表被自动污染，"标星"失去"我主动关注"的含义，
  而且 `watchlist` 同时被首页「最近标的」与搜索空查询兜底使用（`search_service.py:117`），
  副作用会扩散到两个无关界面。
- **不要**用 `localStorage` 在前端存一份"最近生成"。刷新能活、跨设备/跨浏览器不活，
  且与 AUTH_MODE=enforced 下的多用户模型冲突（`README.md:188` 已经警告过会话/域名的混用问题）。

---

## 七、证据审计（本轮评审逐条复核）

复核方式：只读重跑关键 SQL、逐处核对源码行号、全仓 grep 反向找反例。结论是**主因 A、B、C、D、E
全部成立**，但原稿有 **2 处转录错误**和 **1 条缺失的定量证据**，另推荐方案有 **2 处会在实现阶段
直接卡住的问题**。

| # | 原稿断言 | 复核结果 | 处理 |
|---|---|---|---|
| 1 | `baseRailItems` 只吃"当前标的 + watchlist" | ✅ 成立（`WorkspaceClient.tsx:291-306`，`push(instrument)` 后仅遍历 `items`） | — |
| 2 | `create_report` 不碰 watchlist | ✅ 成立（`routers/reports.py` 全文 `watchlist` 零命中，仅 `pinned` 指报告置顶） | — |
| 3 | 生成完成后前端不失效 watchlist 域 | ✅ 成立（`useGenerationStream.ts:412-415` 只有 `['reports', id]` 与 `['reports','library']`） | — |
| 4 | `pinned` 恒 0、无写入端点 | ✅ 成立（`pinned=0` 硬编码于 `watchlist_service.py:132,149`；`reorder()` 只改 `sort_order`） | — |
| 5 | `api.reorderWatchlist` 零调用者 | ✅ 成立（全仓仅 `api.ts:491` 定义行） | — |
| 6 | `SymbolRail` 的 `pinned` 变量名误导 | ✅ 成立（`SymbolRail.tsx:84-85,207`，判据是 `watchlistIds.has`；`RailItem` 无 `pinned` 字段） | — |
| 7 | `:195` 三元两分支相同 | ✅ 成立（两分支都是 `copy.rail.recent`） | — |
| 8 | 折叠态绕过分组 | ✅ 成立（`SymbolRail.tsx:116` 用未分组的 `instruments`） | — |
| 9 | 游客无法标星 | ✅ 成立且**属设计约束**（`contracts/permissions.json:5-12` guest 无 `watchlist.own` ⇒ `AppShell.tsx:448` `readOnlyWatchlist`） | — |
| 10 | 步骤 1 的 SQL 输出 | ⚠️ **并列行顺序**不稳定（无第二 tie-break） | 已在 §二 步骤 1 加注 |
| 11 | 步骤 2 的 `pinned` 列值 | ❌ **转录错误**：把 `sort_order` 记成了 `pinned` | 已在 §二 步骤 2 更正为 `('...300750.SZ', 0, 1)` |
| 12 | "组内没有时间序" | ⚠️ **不足**：真实后果是"新标星项必然沉底" | 已补 §三 C′ |
| 13 | 修 `pinned` 语义才叫满足 R2 | ✅ 成立，但**不是**必须动后端（见 §八） | 见 §八 |

### 反向核验（有没有被漏掉的替代解释）

- **是不是缓存问题？** 不是。`['reports']` 与 `['watchlist']` 是两套 `queryKey`，
  即使强行 `invalidateQueries(['watchlist'])`，`baseRailItems` 也不会因此多一行——
  它遍历的是 `items` 这个**数组本身**，而 `items` 只由 `/watchlist` 的响应填充（`WorkspaceClient.tsx:265`）。
  失效只会让同一批行重新取价，不会新增成员。
- **是不是 `watchlist` 表没写进去？** 不是。§二 步骤 2 实测 3 行俱在、`user_watchlist` 为 0 行、
  `pinned` 全 0——**持久化本身是好的**，缺的是"谁有资格进这个列表"。
- **是不是 `railItems` 被 `useRailQuotes` 截断了？** 不是。`useRailQuotes` 只截断**行情请求**
  （`MAX_QUOTE_TARGETS = 12`，`useRailQuotes.ts:11,68-71`），返回的 `items` 是**全量 map**，
  行不会凭空消失。这条排除了"第 13 行以后看不见"这个看起来很合理的替代解释。
- **是不是 `hasReport` 小圆点足以让用户"看见"？** 不足以满足 R1。圆点只在**行已存在**时渲染
  （`SymbolRail.tsx:265-267`），而行是否存在由 `baseRailItems` 决定——逻辑上无法自我满足。

---

## 八、评审结论

### 结论一：根因判断正确，证据链补齐后可以定稿

**主因是 A（左栏成员来源与该标的的历史生成记录之间不存在任何数据流）**，这一点已由
"`create_report` 零 `watchlist` 调用 + 生成端零 `['watchlist']` 失效 + `baseRailItems` 输入只有
`instrument` 与 `items`"三段独立证据交叉证明，不存在第二种解释。

R2 的正确表述应拆成**四个**彼此独立的缺陷，而不是原稿的"两个"：

1. `pinned` 列只写 0，无写入端点（§三 B）——**语义断链**；
2. 组内顺序使**新标星项必然沉底**（§三 C′）——**排序倒挂**，展开态即可见；
3. 折叠态绕过分组（§三 D）——**窄屏失效**；
4. 播种跑在空精选表上会永久锁死个人自选（§三 E）——**放大器**。

> 若只修 1 而不修 2，用户点完 ★ 会看到那一行跳到自选组**末尾**——比现在"至少还在组里"更像 bug。
> 所以 2 不是"顺带优化"，它和 1 是同一个验收项。

### 结论二：最终推荐修复 —— 方案 B′（在原方案 B 上改两处）

**推荐方案 B，但步骤 1+2 必须改成下面这个形状**，否则会在实现阶段撞上两个硬问题。

**改动清单（最小集，5 个文件）**

| 文件 | 改动 |
|---|---|
| `web/app/[symbol]/page.tsx` | `loadWorkspace()` 增加一次 `api.reportLibrary({ scope: 'latest', limit: 50, withCounts: false })`，去重成 `initialGeneratedInstruments` 传入 |
| `web/components/shell/WorkspaceClient.tsx` | ① 新增 `useQuery(['reports','library','rail'])`，`initialData` = 上面的 RSC 结果；② `baseRailItems` 改为三段并带 `origin`；③ ★ 操作后**不要**再自己拼 `setQueryData` 以外的乐观逻辑（保持现状即可） |
| `web/components/shell/SymbolRail.tsx` | 折叠态先分组再 `slice(0,12)`；删 `:195` 死条件；组内按"最近生成 / 最近加入"倒序 |
| `web/lib/copy.ts` | 新增 `copy.rail.generated`（如 `'已生成'`） |
| `web/tests/` 新增用例 | 见下方验收锚点 |

**为什么必须把"已生成"做成客户端 query，而不只是 RSC prop（原方案 B 的致命缺陷）**

原方案 step 1 只把列表当 RSC prop 传进来。但生成是**同路由内**发生的：用户在左栏对**另一个**
标的点 ✨（`onGenerate` → `startGeneration`），`router.push` 并不会执行，`WorkspaceClient` 不重新
渲染 RSC 树。于是：

- 新生成完的标的**不会**出现在"已生成"组里，**直到用户手动刷新整页**；
- 这与 R1 要解决的"下一次进来时看不到"是**同一类**缺陷，只是把"下次"从"跨会话"缩成了"跨刷新"。

而 `useGenerationStream.ts:412-415` 已经在 `run.done` 时 `invalidateQueries({ queryKey: ['reports','library'] })`——
TanStack 的失效是**前缀匹配**，所以只要新 query 用 `['reports','library', ...]` 这个前缀，
**无需改生成端一行代码**，rail 就会自动跟着刷新。这是"最小改动"与"正确"重合的那一点。

**验收锚点（必须写进测试，缺一条即为未完成）**

1. 自选为空 + 3 个标的有报告 ⇒ 左栏渲染 4 行（3 已生成 + 1 当前），"已生成"组在"当前标的"之前；
2. `WatchlistEntry.pinned === true` 的行必须进标星组（钉住 §三 B 的"前端丢弃 `pinned`"）；
3. 标星行在 `collapsed` 下仍排第一（钉住 §三 D）；
4. **点 ★ 之后该行排到标星组第一**（钉住 §三 C′，这是原稿没有的锚点）；
5. `caps.features.reportLibrary !== true` 时退化为现状且**不报错**（钉住降级路径）。

### 结论三：两处必须纠正的实现细节

1. **不要顺手改 `copy.rail.add` / `remove` 的文案**（原方案 step 4）。
   `web/tests/permission-trimming.test.tsx:77-78,85` 用 `getByRole('button', { name: '加入自选' })`
   与 `'移出自选'` 断言语义；改成 `'标星'` 会让这两个已存在用例失败。
   若产品确要改名，那是**独立的文案改动**，必须同一提交内改掉这两个用例，且要与
   `copy.library.actions.star`（`'加星标'`，`copy.ts:330`）统一——现在库页叫"加星标"、
   左栏叫"加入自选"，同一个动作两个名字，这件事值得单独决定，别夹在 bug 修复里。

2. **"已生成"是**全站共享**还是"我生成的"——必须先明确，再写代码。**
   `report_library._scope_conditions('latest')`（`report_library.py:124-125`）**没有任何
   `created_by` 过滤**，所以 `scope='latest'` 返回的是**全库**每个标的的最新报告。在
   `AUTH_MODE=enforced`（`config.py:257` 默认值）下，用户 A 的左栏会看到用户 B 研究过的标的。
   这与 `/reports` 库页（默认 `scope='all'`，同样不过滤作者）**语义一致**，所以**不算新引入的漏洞**，
   但 R1 的原话是"用户**已经生成好的**标的"，容易被理解成"我的"。
   **本轮建议**：按既有库语义走（全局），并在分组标题上不要写"我的"；若产品要求个人口径，
   那是新的后端参数（`author=me`），属于后续增量，**不要**在这个 bug 修复里顺手加过滤——
   那会让"首页最近生成的研报"与"左栏已生成"两份列表口径不一致。

### 结论四：方案 A / C 的最终裁定

- **方案 C（`instruments` 加 `starred` / `last_report_at` + 迁移回填）——否决。**
  除了原稿说的"两套真源漂移"，还有一个更硬的理由：它把**用户的**操作写进**标的**表，
  而 `instruments` 是全局共享实体，与 `AUTH_MODE=enforced` 的多用户模型直接冲突
  （除非再加 `(user_id, instrument_id)` 一张表——那就等于重做 `user_watchlist`）。
- **方案 A（新增 `PATCH /watchlist/{id}` 写 `pinned`）——本轮不做，但保留为演进方向。**
  代价被原稿低估了一处：新增写端点必须同时登记 `security/policy.py`（漏登记则
  `verify_against_app()` 抛 `RuntimeError`，`policy.py:601-629`，启动即拒绝），
  且 `pinned` 与 `sort_order` 两套排序语义需要在 `personal_rows()` 的 `ORDER BY` 里
  重新定序（现有 `pinned desc, sort_order asc, added_at asc` 会让"星标但不手动重排"的行
  仍按 `sort_order` 排——也就是**只加端点仍修不好 §三 C′**）。
  这条留给"标星 ≠ 自选"真正被产品确认之后再走；届时 §八 结论二 的第二步
  （组内按时间倒序）已经把 C′ 修掉，增量很干净。

### 一句话总结

**根因是"左栏成员来源"从未包含生成历史，不是缓存也不是持久化失败；R2 的"标星"缺的不是存储
（`user_watchlist` 早就在），而是组内排序与折叠态两处前端逻辑。最终方案：RSC 取一次
`scope=latest` 作首屏、客户端用 `['reports','library','rail']` 承接生成端已有的前缀失效，
`baseRailItems` 改三段、`SymbolRail` 修折叠态与组内倒序，`§E` 的播种旗标单独回滚修复——不改 DB、
不加端点、不动权限表。**」
\n
---

## 实施过程发现的方案缺陷

本节记录实现节点按 §八 结论二落地时**实际撞到**的问题。结论二的整体方向（方案 B′）成立，
下面三条是"照着写会失败"的地方，均已按修正后的做法实现。

### 缺陷 1（致命，已修）：§八 步骤 1 只加 RSC 取数、不传 prop ⇒ R1 首屏完全不生效

§八 的改动清单第一行写的是「`page.tsx` 的 `loadWorkspace()` 增加一次
`api.reportLibrary(...)`，去重成 `initialGeneratedInstruments` 传入」。上一轮实现把
**取数**和**去重函数**都写好了（`loadWorkspace()` 里已有该 fetch，返回值里也有
`generatedInstruments`），但 `<WorkspaceClient ... />` 处**从未把这个字段传进去**：

```
$ python -c "p='web/app/[symbol]/page.tsx'; s=open(p,encoding='utf-8').read(); print('initialGeneratedInstruments' in s)"
False
```

`WorkspaceClient` 已经有 `initialGeneratedInstruments?: GeneratedRailInstrument[]` 这个
prop 且缺省 `[]`，于是 TypeScript **不报错**（可选属性）、`tsc --noEmit` **通过**、
页面**正常渲染**——只是「已生成」组永远是空的。也就是说：一次 RSC fetch 被白发了，
R1 的首屏通路是个静默空转。这与 §三 A 那个 bug 的表现一模一样，只是从"没有数据流"
变成"数据流断在最后一步"。

**修正**：在 `<WorkspaceClient>` 上补 `initialGeneratedInstruments={workspace.generatedInstruments}`。

**教训（写进验收）**：方案里"服务端取数 + 传下去"必须作为**一个**可验收单元，
验收锚点 1 只有在 prop 真的接上时才可能通过。本节点已用 `web/tests/symbol-rail-generated.test.tsx`
的锚点 1（自选为空 + 3 个有报告标的 ⇒ 4 行）钉住排序逻辑，但**prop 接线本身没有被单测覆盖**
（它需要渲染整页 RSC，属于集成测试范畴）——这是本节点留下的已知覆盖缺口，不影响本次修复的正确性。

### 缺陷 2（已修）：§八 验收锚点 3 的断言对象在折叠态下不存在

锚点 3 要求"标星行在 `collapsed` 下仍排第一"。`SymbolRail` 的折叠分支渲染的是
**纯图标 `<button title="名称 代码">`**，没有展开态 `RailRow` 才有的 `data-rail-item`：

```tsx
// SymbolRail.tsx:160-175（折叠分支）
{collapsedRows.map((item) => (
  <button key={item.instrument.id} title={`${item.instrument.name} ${item.instrument.symbol}`} ...>
    {shortSymbol(item.instrument.symbol).slice(0, 5)}
  </button>
))}
```

按展开态的选择器（`[data-rail-item]`）去断言，拿到的是**空数组**，`indexOf` 恒 `-1`，
测试会以"expected -1 to be 0"失败——看起来像实现坏了，其实是断言选错了对象。

**修正**：折叠态改用 `button[title]` 的 `title` 文本定位，并同时断言折叠态仍只有 12 行
（钉住 `slice(0, 12)` 没有被"先分组再截断"改坏）。

### 缺陷 3（未修，属方案边界，需产品决策）：`WatchlistEntry.pinned` 仍然没有被消费

§八 锚点 2 是「`WatchlistEntry.pinned === true` 的行必须进标星组」。实现满足了这个
**可观察行为**，但满足方式是「它在自选里 ⇒ 进标星组」，而不是「读 `pinned` 字段 ⇒ 进标星组」：

```
$ cd web && findstr /n "pinned" lib\library.ts components\shell\SymbolRail.tsx
components\shell\SymbolRail.tsx:117:  const pinned = filtered.filter(isStarred);   ← 变量名，不是字段
```

`isStarred` 的判据是 `item.origin === 'starred' || watchlistIds.has(id)`，`pinned` 字段本身
**依旧被丢弃**。这在方案 B′ 的框架内是**自洽的**（§八 结论二明确裁定"标星 = 自选"，
后端 `pinned` 恒 0 是已知且不修），所以不算实施错误。

但它意味着：**将来如果有人真的把 `pinned` 写成 1（比如走方案 A 的 `PATCH /watchlist/{id}`），
前端不会因此把它升到组首**——顺序仍由 `addedAt` 倒序决定。届时必须回来改 `orderRailEntries`
让 `pinned` 参与排序，否则会出现"字段说置顶、界面没置顶"的新一轮同名不同义。
建议在方案 A 落地时把这一条作为前置条件写进那份分析，不要重复本次 §三 B 的坑。

### 一并说明：§六 step 6 的播种修复（§E）确有必要，且改法与方案一致

`ensure_seeded` 在"复制了 0 行"时回滚旗标。实现时补了一个 `copied` 计数器，
因为原实现只有 `insert_into(...).on_conflict_do_nothing()`、拿不到影响行数，
不计数就无法区分"复制了 0 行"和"复制了 N 行"。`copied == 0` 时 `db.rollback()`
连同旗标一起撤掉，下一次 `GET /watchlist` 仍会重试。

---

## 评审提交前的复核（review 节点）

复核方式：全量门禁实测 + 逐行对照 §八 验收锚点 + 反查相邻代码路径。
**改动方向（方案 B′）成立**，`orderRailEntries` 这个"唯一排序点"是本轮最有价值的结构改动：
它把排序从渲染层拿到可单测的纯函数里，正好补上 §三 C 说的"缺一层负责真正顺序的职责"。
以下 6 条是本轮复核发现、并已在源码里改掉的问题。

### 缺陷 4（已修）：`ensure_seeded()` 撞穿 50 行门禁，`npm run ci` 会红

`node scripts/check-code-budget.mjs` 实测把 `api/app/services/watchlist_service.py:75
ensure_seeded()` 列为「**新增**超限 51 行 > 50」。§E 的修复加完注释与回滚分支后刚好过线，
而这条是基线外新增（`scripts/code-budget-baseline.json` 里没有它），`check:budget` 因此
从 7 处新增违规变成 8 处 —— 也就是说**这个修复自己引入了一次门禁红**。

**修法**：把"复制精选"整段抽成 `_copy_featured(db, user_id) -> int`（返回实际复制的行数），
`ensure_seeded` 只留"取旗标 → 判已存在 → 复制 → 判 0"四步。计数语义原样保留，
`ensure_seeded` 降到 29 行，`check:budget` 回到 7 处（全是历史债基线）。

> 教训：`CLAUDE.md` §二 的 50 行是可机器验证的验收项（AC-A36），不是风格建议。
> 修 bug 时往一个刚好 40 行的函数里加分支，必须先看它离阈值还有几行。

### 缺陷 5（已修）：RSC 那次取数会被客户端第二次请求覆盖成白跑

上一轮的实现是「RSC prop 当缺省值」+「`useQuery` 无 `initialData`」：

```tsx
const generatedRailQuery = useQuery({ queryKey: ['reports','library','rail'], ... });
const generatedInstruments = generatedRailQuery.data ?? initialGeneratedInstruments;
```

`useQuery` 没有 `initialData` ⇒ 挂载即视为 `pending` ⇒ **立刻再发一次同一个请求**，
拿到结果后 `data` 非空，`??` 恒取前者 ⇒ 服务端那次取数一次都没被用上。
这与本文件缺陷 1 记录的是同一种病：**请求花了钱，结论没进入渲染**。
而且它把工作台首屏的"已生成"组多付了一次往返，`§六 step 1` 里"E-126 请求预算 +1"
的代价说明因此与事实不符（实际是 +2）。

**修法**：抽成 `web/lib/useGeneratedRail.ts`，把服务端那份交给 `initialData`：

```ts
useQuery({ queryKey: ['reports','library','rail'], ...,
  initialData: enabled && Array.isArray(initial) ? initial : undefined });
```

`initialData` 会让缓存被视为**新鲜**，`staleTime: 30_000` 期间挂载不再重取，
首屏那份 prop 因此真正进入渲染，总往返回到 +1。抽成 hook 还顺带让"能力降级时
**不发请求**"这件事变成可单测的（见下一条）。

### 缺陷 6（已修）：把"服务端取失败"折成空数组，等于向界面断言"一份报告都没有"

`page.tsx` 原文：`toGeneratedRailInstruments(libraryResult ?? { items: [] })`。
`libraryResult` 为 `null`（超时 / 5xx / 网络断）时，左栏拿到的是一个**空数组**，
而空数组的语义是"确实没有报告"。用户于是看到"已生成"组消失，且没有任何信号说明
这是取数失败 —— 与 §三 A 那个 bug 的外观完全一致，只是成因从"没有数据流"变成
"数据流断在超时上"。

**修法**：`libraryResult === null ? null : toGeneratedRailInstruments(libraryResult)`，
并让 `initialGeneratedInstruments?: GeneratedRailInstrument[] | null` 区分三态：
数组（含空）= 服务端取到了；`null` = 取失败，客户端挂载后补一次；`undefined` =
调用点没给。取失败仍然不抛错（读路径不能拖垮整页），但**不再冒充一个结论**。

### 缺陷 7（已修）：`RailInstrument` / `RailOrigin` 两处各定义一份

`web/lib/library.ts` 与 `web/components/shell/SymbolRail.tsx` 各有一份**完全相同**的
`RailInstrument` / `RailOrigin` 声明。这正是本 bug 的病根形态：同一个词在两处各说一遍，
改一处忘另一处时 TypeScript 不会报错（结构类型相容），漂移只能等下次事故发现。
**修法**：`SymbolRail` 改为 `import type { RailInstrument, RailOrigin } from '@/lib/library'`，
`library.ts` 是唯一真源（排序在那里判 `origin`）。

### 缺陷 8（已修）：`RailItem.origin` 的注释与实现相反

注释写"缺省按 `'generated'` 处理"，而 `SymbolRail` 的实际分法是
`others = filtered.filter((item) => !isStarred(item) && item.origin !== 'generated')`
—— 不设 `origin` 的行落进**最后一组**（与 `'current'` 同组），不是"已生成"。
注释与代码反向是最贵的一类错误：下一个人按注释去改筛选条件，会立刻造出
"既没标星也没报告的行跑进已生成组"的假数据。**修法**：注释改为如实描述，
并说明"标星判定仍以 `watchlist` 为准，不依赖 `origin` 是否给出"。

### 顺带清掉的两处僵尸（已改）

- `copy.rail.recent` 在本轮之后**零引用**（它唯一的用处是那句两支相同的死三元，
  那个死三元已删）⇒ 删掉该键，别留一个永远读不到的文案。
- `orderRailEntries` 里的 `(right.addedAt ?? '').localeCompare(left.addedAt ?? '')`：
  `addedAt` 在 `WatchlistEntry` 与 `RailSources` 里都是必填 `string`，`?? ''` 是
  永远不成立的防御（`CLAUDE.md` §五 明确禁止"为理论上不会发生的分支写防御"）⇒ 去掉。

### 本轮新增的验收覆盖（锚点 5 此前无测试）

§八 锚点 5 是"`reportLibrary` 能力为假时退化为现状且**不报错**"。上一轮的测试只断言了
渲染侧（没有已生成来源时只画 1 行），**钉不住"不发请求"**这个行为本身。
新增 `web/tests/use-generated-rail.test.tsx`（5 条）：

1. 能力为假 ⇒ `reportLibrary` **零调用**、结果为 `[]`、query 停在 `pending`；
2. 首屏 `null`（取失败）⇒ 挂载后自己补一次，且结果进入渲染；
3. 首屏给了数据 ⇒ **不再发第二次请求**（钉住缺陷 5）；
4. 首屏给了空数组 ⇒ 也不发请求（"确实没有"与"没取到"不可混同）；
5. 生成端的 `invalidateQueries(['reports','library'])` 前缀失效能命中这份缓存
   —— 这是"同路由内生成完，左栏自己长出一行"的机理性证明。

### 复核结论

方案 B′ 与四步实施顺序**无需推翻**，§八 五条验收锚点全部成立且都有测试钉住。
本轮补的是三处"照方案写会静默降级"的实现细节（缺陷 4/5/6）与两处一致性/僵尸清理
（缺陷 7/8），没有改变任何对外行为契约：不动 DB、不加端点、不动权限表、不改文案
（`copy.rail.add` / `remove` 保持 `加入自选` / `移出自选`，既有用例照旧通过）。

门禁实测：`tsc --noEmit` 通过、`eslint` 通过、`check:budget` 无本次新增违规、
`vitest` 全量 130 文件 1797 用例通过（改动前 129 文件 1792 用例；新增 5 条即上表）、
`pytest` watchlist 相关 67 用例通过。