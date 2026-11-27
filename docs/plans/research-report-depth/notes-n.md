# 实施者 N（资讯域）· 对 spec / contract 的发现与偏离

## 偏离（均已在代码注释里写明理由）

1. **资讯预算不与 `provider_timeout_sec` 取小**（spec §5.1 写“取更小者”）。实测 E-RD-1..3：东财新闻 3–5 s、巨潮公告 ≈10 s、东财研报 17–29 s。`registry.news()` 直接用 `NEWS_TIMEOUT_SEC`。
   - **需要主线 / W2 配合**：`config.news_timeout_sec` 默认 8 s、且 `Settings.news_timeout()` 与 `provider_timeout_sec`(10) 取小，会让公告（≈10 s）永远赶不上。建议默认改 **15 s**，并让 `registry.news()` 读 `news_timeout_sec`（已这样做）；`news_timeout()` 辅助函数若仍被别处使用，别让它再套 10 s 上限。
2. **akshare provider 内部三路并发 + 截止时间**（`NEWS_DEADLINE`＝预算×0.85）：新闻 / 公告 / 研报各开守护线程，到点就用已到的结果应答；掉队的结果落进 `_LATE`（30 min TTL），**同一标的的下一次请求直接拿到**。否则一个 29 s 的研报调用会让新闻也一起超时。
3. **事件优先级**：`guidance`（业绩预告）排在 `earnings` 之前（spec 表里 earnings 在前）。否则“净利润预增 80%”会因命中“净利润”而归为业绩而不是业绩预告。`kind=research` 恒归 `rating`（spec 写“默认归此”）。
4. **港股不走 akshare**：见 E-RD-4。
5. **NFKC 会把全角标点（，：！）折成 ASCII**——spec 要求 NFKC，这是它的副作用；对阅读无碍，对去重反而有益。

## 对合同的补充 / 发现

- `snapshot.news.stats` 除合同列出的键外没有新增；`announcementShare` 在“本次没取到任何公告行”时为 `null`（合同已允许 null）。
- `snapshot.news.items[*].event` 是**中文标签**（“业绩”），`eventId` 是英文 id；E 做表格时用 `event`，做分类聚合时用 `eventId`。
- `NewsPack.unavailable(reason, as_of, stats)`：`no_data` 时 `stats` 里保留 `fetched / dropped / flagged` 计数（其余为零），便于 `run.log` 写“抓取 N 条，保留 0”。
- `NewsPack.markdown` 对 `unavailable` 也有内容（“本次未获得资讯（原因）…请不要在报告中编造任何新闻或情绪数字”），接线层可以照常写 `news.md`。
- 热门股的 `stock_news_em` 只有 10 条 / 约 2 天（E-RD-1），所以 **`kept ≥ 5 且 n_eff ≥ 3` 的融合资格对热门股主要靠公告 + 研报达成**；若公告 / 研报都超时，热门股会因 kept 不足而“资讯情绪：数据不足”。这是诚实降级，不是缺陷，但验收时要有预期。
- 既有问题（非本期）：`ProviderRegistry._try_chain` 对 `provider.available()` 只给 2 s，冷启动后第一次 `import akshare` 常超过 2 s，会被判“依赖不可用”并落到合成源——实测第一次 `registry.news()` 就是这样。对 bars / quote 同样存在。建议主线在应用启动时预热 `import akshare`（或把该超时放宽到 10 s）。

## 测试

`api/tests/test_news_{sanitize,dedupe,classify,aggregate,providers}.py`，见交付报告。
