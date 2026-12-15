# 拼音首字母被当美股代码：`gzmt` 首推虚构 `GZMT`，`zzzzqqqq` 生成可进入的合成标的页

- **诊断对象**：生产 `https://aragontrading.online` 落地页搜索 → `/GZMT` 工作台
- **一句话结论**：`symbol_resolver.canonicalize()` 把**任意 1–8 个字母**按「美股 ticker 形状」规范化，而 `resolve()` 在查别名/名称/拼音**之前**就按这个形状落库一只 `US:GZMT`（名称 = 代码），`/search` 又给它精确代码分 `1.0`，把真正对应的贵州茅台（拼音命中，`0.7`）挤到第二位；回车进 `/GZMT`，页面把这只虚构标的当正常标的渲染，K 线来自合成数据源 `synthetic`。
- **同一根因的第二个症状**：输入 `zzzzqqqq` → `US:ZZZZQQQQ`，`/ZZZZQQQQ` 返回 200 并展示合成行情。

---

## 1. 问题描述与复现

### 1.1 生产实测（修复前，2026-12-15）

```text
GET /api/v1/search?q=gzmt
{"query":"gzmt","instruments":[
  {"symbol":"GZMT","name":"GZMT","market":"US","currency":"USD","score":1.0,"existing":false},
  {"symbol":"600519.SH","name":"贵州茅台","market":"CN","currency":"CNY","score":0.7,"existing":true}
],"reports":[],"tookMs":9,"degraded":false}

GET /api/v1/symbols/search?q=gzmt&limit=8
{"hits":[{"symbol":"GZMT","name":"GZMT","market":"US","currency":"USD","score":1.0,"existing":true}]}
```

生产库里已经落了两只占位标的（`name = symbol`，只有合成行情，没有任何报告）：

```text
sqlite> select id,symbol,name,market,created_at from instruments where market='US';
US:AAPL|AAPL|Apple Inc.|US|2026-11-17T12:44:51Z
US:NVDA|NVDA|NVIDIA Corp.|US|2026-11-17T12:48:44Z
US:SONY|SONY|SONY|US|2026-12-02T11:36:11Z     ← 真实标的（yfinance 行情、2 份报告、1 条自选）
US:GZMT|GZMT|GZMT|US|2026-12-14T14:30:57Z     ← 虚构占位（synthetic-v2 行情、0 份报告）
US:XYZ|XYZ|Block, Inc.|US|2026-12-14T14:30:57Z
US:ZZZZQQQQ|ZZZZQQQQ|ZZZZQQQQ|US|2026-12-15T11:38:56Z ← 虚构占位（synthetic-v2 行情、0 份报告）

sqlite> select alias,instrument_id from symbol_aliases where instrument_id in (...);
gzmt|US:GZMT
zzzzqqqq|US:ZZZZQQQQ
```

## 2. 根因

### 2.1 根因 A：`canonicalize()` 把裸字母形状直接当美股代码

`api/app/services/symbol_resolver.py::canonicalize()`：

```python
_TICKER = re.compile(r"^[A-Z][A-Z.\-]{0,7}(?:\.US)?$")
...
ticker = _TICKER.match(raw)
if ticker:
    return raw[: -len(".US")] if raw.endswith(".US") else raw
```

`gzmt` / `zzzzqqqq` 都满足该形状，规范化成 `GZMT` / `ZZZZQQQQ`。**形状只证明「看起来像
ticker」，不证明这只股票存在**——同一串字母可能是拼音首字母（`gzmt` = 贵州茅台），
也可能只是乱码。

### 2.2 根因 B：`resolve()` 在「本地名称/拼音匹配」之前就按形状落库

`resolve()` 旧顺序是：

1. 精确 id / symbol；
2. **`canonicalize()` → 若 `canonical` 非空且库中无同名 code，直接 `_row_to_instrument`
   造一只 `US:<canonical>`（name = symbol = canonical）并 `add_alias(raw)`**；
3. 别名 / 名称 / `search_local` 模糊匹配；
4. provider 链。

第 2 步对裸字母**无条件造行**，于是 `gzmt` 永远走不到第 3 步（贵州茅台的拼音命中），
`zzzzqqqq` 也永远走不到第 4 步（数据源查无此标的 → 应该 404）。

被造出的行还顺带写了 `instrument_fts`（pinyin 维度）与 `symbol_aliases`（把用户输入
记成别名），所以**下一次**再搜 `gzmt`，别名匹配又会把它召回。

### 2.3 根因 C：`/search` 给精确代码 `1.0` 分，而拼音维度只有固定 `0.7`

`api/app/services/symbol_resolver.py::search_local()` 对 `get_symbol` 的精确匹配给 `1.0`；
`api/app/services/search_service.py::_instrument_hits()` 对 `instrument_fts` 命中的拼音维度
写死 `score=0.7`。虚构的 `GZMT` 拿到 `1.0`，贵州茅台 `0.7` → 排序把伪造标的放在真实
标的前面。

### 2.4 为什么落到「合成行情 + 200 页面」

虚构的 `US:GZMT` 落库后，工作台按正常标的请求 `/instruments/US:GZMT/bars`：数据源链
`akshare → yfinance → synthetic` 前两环都没有这只标的，最后一环 `SyntheticProvider`
对**任意** symbol 都能按 `blake2b(symbol)` 播种出行情（`base_price` 对未知 symbol 抽
随机基数），于是 K 线出数、`meta.source='synthetic'`，页面渲染成 200 的「正常标的」。
`/ZZZZQQQQ` 同理（生产实测 200 + 412.33 合成价）。

## 3. 修复

### 3.1 核心：裸字母形状必须被「确认」才落库（`api/app/services/symbol_resolver.py`）

- 新增 `_BARE_TICKER = re.compile(r"^[A-Z][A-Z.\-]{0,7}$")`。`resolve()` 第 2 步遇到
  `canonical` 是裸字母形状时**不再**直接造行：先走别名 / `search_local`（含拼音）/ 数据源
  确认；全部无果 → `InstrumentNotFound`（HTTP 404）。
- **数字代码形状不受影响**（`600519` → `600519.SH`、`00700` → `0700.HK`）：交易所由形状
  本身唯一决定，保持原有先落占位行、再等数据源补名称的既有行为。
- `search_local()` 接入 `instrument_fts` 的拼音维度（`_pinyin_hits`，固定分
  `PINYIN_HIT_SCORE = 0.7`），并抽 `_keep()` 保证同一代码只保留最高分（不同维度不互相
  覆盖成更低分）。这样 `/symbols/search`（下拉框）与 `/search` 看到同一份拼音答案。
- 抽出 `_exact_row()` / `_alias_row()` 两个小函数，`resolve()` 可读性提高、行数下降。
- `resolve()` 里原先「`len(local)==1` 或 `local[0].score>=0.9`」改为先要求
  `local[0].score >= RESOLVE_MIN_SCORE (0.7)`——低分相似度是噪声，宁可 404 也不把用户
  带进一只猜出来的标的。

### 3.2 数据清理：迁移 `0018_symbol_placeholder_cleanup`

代码侧不再造占位标的还不够——生产库**已经落库**的两行 `US:GZMT` / `US:ZZZZQQQQ` 仍在，
`resolve()` 第一步的精确代码匹配仍会命中它们。迁移按「占位判据」清理：

- `market='US'` 且 `name = symbol`；
- **且** 没有被 `reports` / `runs` / `watchlist` / `user_watchlist` / `schedules` /
  `workflow_trials` 引用（`US:SONY` 名称也等于代码，但它有 2 份报告 + 1 条自选 → 保留）；
- 命中时删除：`instrument_fts` 行（虚表）、`symbol_aliases`（复发入口）、`bars` / `quotes`
  （合成行情缓存），最后删 `instruments` 行（**显式**按子表顺序删，不依赖 SQLite 的
  `ON DELETE CASCADE`——迁移连接不保证开 `foreign_keys`）。
- `downgrade()` 为 no-op（被删的是虚构标的与合成行情，无可还原的真实信息）。

### 3.3 测试（新增 13 条）

| 文件 | 覆盖 |
| --- | --- |
| `api/tests/test_symbol_resolver.py` | `resolve("gzmt")` → 600519.SH 且不产生 `GZMT`；`search_local("gzmt")` 拼音首推 600519.SH；`resolve("zzzzqqqq")` → `InstrumentNotFound` 且不落库；数据源确认时 `AAPL` 仍可解析（反控）；数据源失败时演示目录不得凭空补 `zzzzqqqq` |
| `api/tests/test_search.py` | `/search?q=gzmt` 首选 600519.SH 且无 `GZMT`；`/symbols/search?q=gzmt` 首选 600519.SH；`/symbols/resolve` `gzmt` → 600519.SH；`/symbols/resolve` `zzzzqqqq` → 404 `instrument_not_found` 且不落库 |
| `api/tests/test_migration_0018.py` | 迁移只删未被引用的占位（`US:GZMT` / `US:ZZZZQQQQ`），保留有报告的 `US:SONY`（含其别名/行情/FTS 行）；空库幂等；downgrade 为 no-op；迁移链单 head |

> 拼音投影在测试里用 `pinyin_projection` 夹具钉成线上实测值 `guizhoumaotai gzmt`，
> 不依赖 `pypinyin` 是否安装（缺它时该维度关闭，AC-32 的降级路径照旧成立）。
> 迁移 head 断言（8 个迁移测试文件）同步为 `0018_symbol_placeholder_cleanup`。

## 4. 验收

| 判据 | 验证 |
| --- | --- |
| 输入 `gzmt` 首选为贵州茅台 600519.SH，不出现虚构 `GZMT` | 新增 pytest + 部署后生产 `curl /api/v1/search?q=gzmt`、`/api/v1/symbols/search?q=gzmt` |
| 对无法解析的字符串不生成可访问的合成标的页 | 新增 pytest + 部署后生产 `curl -X POST /api/v1/symbols/resolve -d '{"query":"zzzzqqqq"}'` → 404，`curl /ZZZZQQQQ` → 404 |
| 生产已落库的虚构标的被清理 | 迁移 `0018` + 部署后查 `instruments` 不再有 `US:GZMT` / `US:ZZZZQQQQ`，`US:SONY` 仍在 |
| 既有真实标的解析不受影响 | 既有 38+ 条 `test_symbol_resolver.py` 全绿；`600519` / `AAPL` / `0700` 仍可解析 |
