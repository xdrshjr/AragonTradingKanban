# E-RD-5 yfinance `Ticker.news`

- **未实测**：本机未安装 yfinance（`ModuleNotFoundError`），且未擅自 `pip install`（不改环境）。
- 适配层按 spec 的两种已知形态实现并以 fake 数据测试（`api/tests/test_news_providers.py`）：
  - 旧形：`{title, publisher, link, providerPublishTime}`（epoch 秒）；
  - 新形：`{content: {title, summary, pubDate(ISO8601, Z), provider: {displayName}, canonicalUrl: {url}}}`。
- 解析失败（缺标题 / 缺时间 / 非 dict）的条目静默丢弃；整体无可用条目抛 `notfound`，由 registry 继续下一个 provider。
- 待办：装好 `data` extra 后用真机补一次探针，确认新形字段名（尤其 `pubDate` / `displayTime`）；适配层两个字段都接受。
