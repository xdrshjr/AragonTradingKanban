"""AC-RD-8 + `build_news_pack` 的降级矩阵（§5.1 / §5.9）。全部用 fake，不联网。"""

from __future__ import annotations

import asyncio
import time
from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any

import pytest

from app.services import news as news_pkg
from app.services.market_data import akshare_provider as ak_mod
from app.services.market_data.akshare_provider import (
    AkshareProvider,
    announcement_rows_from_records,
    news_rows_from_records,
    research_rows_from_records,
    run_with_deadline,
)
from app.services.market_data.base import NewsRow, ProviderError, ProviderErrorKind
from app.services.market_data.registry import ProviderRegistry
from app.services.market_data.synthetic_provider import SyntheticProvider
from app.services.market_data.yfinance_provider import YFinanceProvider, news_row_from_item
from app.services.news import cache

AS_OF = datetime(2026, 11, 25, 8, 0, tzinfo=UTC)
NOW = int(AS_OF.timestamp())
DAY = 86400


class FakeFrame:
    def __init__(self, records: list[dict[str, Any]]) -> None:
        self._records = records

    def to_dict(self, orient: str) -> list[dict[str, Any]]:
        assert orient == "records"
        return list(self._records)


NEWS_RECORDS = [
    {"关键词": "600519", "新闻标题": "贵州茅台前三季度净利润同比增长15%", "新闻内容": "摘要A",
     "发布时间": "2026-11-24 14:19:28", "文章来源": "证券时报",
     "新闻链接": "http://finance.eastmoney.com/a/1.html"},
    {"关键词": "600519", "新闻标题": "", "新闻内容": "x", "发布时间": "2026-11-24 14:19:28",
     "文章来源": "x", "新闻链接": ""},
    {"关键词": "600519", "新闻标题": "时间坏掉的新闻", "新闻内容": "x", "发布时间": "not-a-date",
     "文章来源": "x", "新闻链接": ""},
]
ANNOUNCE_RECORDS = [
    {"代码": "600519", "简称": "贵州茅台", "公告标题": "贵州茅台关于召开业绩说明会的公告", "公告时间": "2026-11-03",
     "公告链接": "http://www.cninfo.com.cn/new/disclosure/detail?stockCode=600519"},
]
RESEARCH_RECORDS = [
    {"序号": 1, "报告名称": "业绩符合预期，盈利能力稳健", "机构": "华创证券", "日期": datetime(2026, 11, 19).date(),
     "报告PDF链接": "https://pdf.dfcfw.com/pdf/H3_AP1.pdf"},
]


# ── akshare 适配 ─────────────────────────────────────────────────────────


def test_akshare_news_columns_are_adapted_and_bad_rows_dropped() -> None:
    rows = news_rows_from_records(NEWS_RECORDS)
    assert len(rows) == 1
    row = rows[0]
    assert (row.title, row.publisher, row.kind, row.summary) == (
        "贵州茅台前三季度净利润同比增长15%", "证券时报", "news", "摘要A",
    )
    # 发布时间是东八区墙钟：14:19:28 CST = 06:19:28 UTC
    assert datetime.fromtimestamp(row.published_at, tz=UTC).isoformat() == "2026-11-24T06:19:28+00:00"


def test_akshare_announcement_and_research_columns() -> None:
    (ann,) = announcement_rows_from_records(ANNOUNCE_RECORDS)
    assert ann.kind == "announcement" and ann.publisher == "巨潮资讯" and ann.url.startswith("http://www.cninfo")
    (rep,) = research_rows_from_records(RESEARCH_RECORDS)
    assert rep.kind == "research" and rep.publisher == "华创证券" and rep.title.startswith("业绩符合预期")


def _fake_ak(**overrides: Any) -> SimpleNamespace:
    return SimpleNamespace(**{
        "stock_news_em": lambda symbol: FakeFrame(NEWS_RECORDS),
        "stock_zh_a_disclosure_report_cninfo": lambda **kw: FakeFrame(ANNOUNCE_RECORDS),
        "stock_research_report_em": lambda symbol: FakeFrame(RESEARCH_RECORDS),
        **overrides,
    })


def _provider(monkeypatch: pytest.MonkeyPatch, ak: SimpleNamespace) -> AkshareProvider:
    monkeypatch.setattr(ak_mod, "_LATE", {})
    provider = AkshareProvider()
    monkeypatch.setattr(provider, "_ak", lambda: ak)
    return provider


def test_akshare_provider_merges_three_sources_newest_first(monkeypatch: pytest.MonkeyPatch) -> None:
    rows = _provider(monkeypatch, _fake_ak()).news("600519.SH", 60, 0)
    assert [row.kind for row in rows] == ["news", "research", "announcement"]
    assert all(rows[i].published_at >= rows[i + 1].published_at for i in range(len(rows) - 1))


def test_akshare_provider_respects_limit_and_since(monkeypatch: pytest.MonkeyPatch) -> None:
    provider = _provider(monkeypatch, _fake_ak())
    assert len(provider.news("600519.SH", 1, 0)) == 1
    since = int(datetime(2026, 11, 20, tzinfo=UTC).timestamp())
    assert [row.kind for row in provider.news("600519.SH", 60, since)] == ["news"]


def test_akshare_provider_survives_one_failing_source(monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(**_: Any) -> None:
        raise RuntimeError("cninfo down")

    rows = _provider(monkeypatch, _fake_ak(stock_zh_a_disclosure_report_cninfo=boom)).news("600519.SH", 60, 0)
    assert {row.kind for row in rows} == {"news", "research"}


def test_akshare_provider_raises_when_everything_fails(monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(*_: Any, **__: Any) -> None:
        raise RuntimeError("down")

    ak = _fake_ak(stock_news_em=boom, stock_zh_a_disclosure_report_cninfo=boom, stock_research_report_em=boom)
    with pytest.raises(ProviderError) as info:
        _provider(monkeypatch, ak).news("600519.SH", 60, 0)
    assert info.value.kind is ProviderErrorKind.network


@pytest.mark.parametrize("symbol", ["AAPL", "0700.HK"])
def test_akshare_provider_declines_non_a_share(monkeypatch: pytest.MonkeyPatch, symbol: str) -> None:
    with pytest.raises(ProviderError) as info:
        _provider(monkeypatch, _fake_ak()).news(symbol, 60, 0)
    assert info.value.kind is ProviderErrorKind.notfound


def test_slow_source_does_not_block_fast_ones_and_lands_in_late_cache(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(ak_mod, "_news_deadline", lambda: 0.3)

    def slow(**_: Any) -> FakeFrame:
        time.sleep(0.8)
        return FakeFrame(ANNOUNCE_RECORDS)

    provider = _provider(monkeypatch, _fake_ak(stock_zh_a_disclosure_report_cninfo=slow))
    started = time.monotonic()
    first = provider.news("600519.SH", 60, 0)
    assert time.monotonic() - started < 0.7
    assert "announcement" not in {row.kind for row in first}
    time.sleep(0.8)  # 掉队的调用完成后，下一次同标的请求直接拿到它
    assert "announcement" in {row.kind for row in provider.news("600519.SH", 60, 0)}


def test_run_with_deadline_reports_results_and_errors() -> None:
    def fail() -> None:
        raise ValueError("x")

    results, errors = run_with_deadline({"ok": lambda: 1, "bad": fail}, 2.0)
    assert results == {"ok": 1} and isinstance(errors["bad"], ValueError)


# ── yfinance 适配（新旧两形）─────────────────────────────────────────────


def test_yfinance_old_shape() -> None:
    row = news_row_from_item({"title": "Apple beats estimates", "publisher": "Reuters",
                              "link": "https://example.com/a", "providerPublishTime": 1795000000})
    assert row == NewsRow("Apple beats estimates", 1795000000, "Reuters", "", "https://example.com/a", "news")


def test_yfinance_new_shape() -> None:
    row = news_row_from_item({"id": "x", "content": {
        "title": "Apple unveils new chip", "summary": "Short summary", "pubDate": "2026-11-24T14:30:00Z",
        "provider": {"displayName": "Yahoo Finance"}, "canonicalUrl": {"url": "https://finance.yahoo.com/n/1"},
    }})
    assert row is not None
    assert (row.title, row.publisher, row.summary, row.url) == (
        "Apple unveils new chip", "Yahoo Finance", "Short summary", "https://finance.yahoo.com/n/1")
    assert datetime.fromtimestamp(row.published_at, tz=UTC).isoformat() == "2026-11-24T14:30:00+00:00"


@pytest.mark.parametrize("item", [
    None, "str", {}, {"title": "no time"}, {"content": {"title": "", "pubDate": "2026-11-24T00:00:00Z"}},
    {"content": {"title": "bad time", "pubDate": "garbage"}}, {"content": "x"},
])
def test_yfinance_unparsable_items_are_dropped(item: Any) -> None:
    assert news_row_from_item(item) is None


def test_yfinance_provider_news_filters_and_sorts(monkeypatch: pytest.MonkeyPatch) -> None:
    raw = [
        {"title": "Older story about growth", "providerPublishTime": NOW - 3 * DAY, "publisher": "A"},
        {"content": {"title": "Newer story about shares", "pubDate": "2026-11-24T10:00:00Z",
                     "provider": {"displayName": "B"}}},
        {"title": "Ancient story", "providerPublishTime": NOW - 90 * DAY},
        {"bogus": True},
    ]
    fake_yf = SimpleNamespace(Ticker=lambda symbol: SimpleNamespace(news=raw))
    provider = YFinanceProvider()
    monkeypatch.setattr(provider, "_yf", lambda: fake_yf)
    rows = provider.news("AAPL", 60, NOW - 30 * DAY)
    assert [row.title for row in rows] == ["Newer story about shares", "Older story about growth"]


def test_yfinance_provider_empty_news_raises_notfound(monkeypatch: pytest.MonkeyPatch) -> None:
    provider = YFinanceProvider()
    monkeypatch.setattr(provider, "_yf", lambda: SimpleNamespace(Ticker=lambda s: SimpleNamespace(news=[])))
    with pytest.raises(ProviderError) as info:
        provider.news("AAPL", 60, 0)
    assert info.value.kind is ProviderErrorKind.notfound


# ── registry ─────────────────────────────────────────────────────────────


class _NoNews:
    """实现了行情方法、没实现 `news` 的 provider：不是故障，不应出现在 warnings 里。"""

    name = "nonews"

    def available(self) -> bool:
        return True


class _FakeNews:
    name = "fakenews"

    def __init__(self, rows: list[NewsRow] | Exception) -> None:
        self.rows = rows

    def available(self) -> bool:
        return True

    def news(self, symbol: str, limit: int, since_ts: int) -> list[NewsRow]:
        if isinstance(self.rows, Exception):
            raise self.rows
        return self.rows


def _registry(instances: dict[str, Any], *, allow_synthetic: bool = True) -> ProviderRegistry:
    registry = ProviderRegistry(timeout=2.0)
    registry._instances = instances
    registry.allow_synthetic = allow_synthetic
    return registry


def test_registry_skips_providers_without_news_silently() -> None:
    rows = [NewsRow("某公司发布公告", NOW)]
    result = asyncio.run(_registry({"nonews": _NoNews(), "fakenews": _FakeNews(rows)}).news("600519.SH"))
    assert result.source == "fakenews" and result.value == rows and result.warnings == []


def test_registry_falls_through_a_failing_provider() -> None:
    bad = _FakeNews(ProviderError(ProviderErrorKind.network, "boom", provider="a"))
    result = asyncio.run(_registry({"a": bad, "synthetic": SyntheticProvider()}).news("600519.SH"))
    assert result.source == "synthetic"
    # 原文进 `issues`（折叠展示），页脚只留用户语言（analysis.md §8.5-D′）。
    assert result.issues and result.issues[0].provider == "a"
    assert result.issues[0].kind == "network"
    assert "boom" in result.issues[0].detail
    assert not any("boom" in warning for warning in result.warnings)


def test_registry_all_failed_raises_provider_error() -> None:
    bad = _FakeNews(ProviderError(ProviderErrorKind.network, "boom", provider="a"))
    with pytest.raises(ProviderError):
        asyncio.run(_registry({"a": bad}).news("600519.SH"))


def test_registry_empty_result_counts_as_failure() -> None:
    with pytest.raises(ProviderError):
        asyncio.run(_registry({"a": _FakeNews([])}).news("600519.SH"))


def test_allow_synthetic_off_yields_no_demo_news() -> None:
    registry = _registry({"nonews": _NoNews(), "synthetic": SyntheticProvider()}, allow_synthetic=False)
    with pytest.raises(ProviderError):
        asyncio.run(registry.news("600519.SH"))


def test_synthetic_news_is_deterministic_and_marked_as_demo() -> None:
    provider = SyntheticProvider()
    first, second = provider.news("600519.SH", 60, 0), provider.news("600519.SH", 60, 0)
    assert [r.title for r in first] == [r.title for r in second]
    assert 4 <= len(first) <= 6
    assert all(r.title.startswith("【示例】") and r.publisher == "示例数据" and r.url is None for r in first)


def test_registry_news_timeout_comes_from_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.services.market_data import registry as registry_mod

    class Slow(_FakeNews):
        def news(self, symbol: str, limit: int, since_ts: int) -> list[NewsRow]:
            time.sleep(1.0)
            return [NewsRow("某公司发布公告", NOW)]

    monkeypatch.setattr(registry_mod, "get_settings",
                        lambda: SimpleNamespace(news_timeout_sec=0.2, provider_chain=["x"], allow_synthetic=True,
                                                provider_timeout_sec=5.0))
    with pytest.raises(ProviderError) as info:
        asyncio.run(_registry({"slow": Slow([])}).news("600519.SH"))
    assert "超时" in str(info.value)


# ── build_news_pack ──────────────────────────────────────────────────────


class _FakeRegistry:
    def __init__(self, rows: list[NewsRow] | Exception, source: str = "akshare") -> None:
        self.rows, self.source, self.calls = rows, source, 0

    async def news(self, symbol: str, limit: int = 60, since_ts: int = 0) -> Any:
        self.calls += 1
        if isinstance(self.rows, Exception):
            raise self.rows
        return SimpleNamespace(value=self.rows, source=self.source, warnings=[])


def _install(monkeypatch: pytest.MonkeyPatch, registry: _FakeRegistry, **settings: Any) -> None:
    cache.clear()
    monkeypatch.setattr(news_pkg, "get_registry", lambda: registry)
    base = {"news_enabled": True, "news_window_days": 30, "news_cache_ttl_sec": 900, "news_keep": 10}
    monkeypatch.setattr(news_pkg, "get_settings", lambda: SimpleNamespace(**{**base, **settings}))


def _rows(n: int = 8) -> list[NewsRow]:
    return [
        NewsRow(f"公司披露第{i}项经营进展公告", NOW - i * 4 * 3600, "巨潮资讯", kind="announcement")
        for i in range(1, n + 1)
    ]


def _build(**kw: Any):
    return asyncio.run(news_pkg.build_news_pack("600519.SH", market="CN", as_of=AS_OF, **kw))


def test_disabled_makes_no_external_request(monkeypatch: pytest.MonkeyPatch) -> None:
    registry = _FakeRegistry(_rows())
    _install(monkeypatch, registry, news_enabled=False)
    pack = _build()
    assert registry.calls == 0
    assert pack.status == "unavailable" and pack.snapshot["reason"] == "disabled"


@pytest.mark.parametrize(("error", "reason"), [
    (ProviderError(ProviderErrorKind.unavailable, "所有数据源都失败了: akshare: 超时（>8s）"), "timeout"),
    (ProviderError(ProviderErrorKind.unavailable, "所有数据源都失败了: akshare: 空结果"), "no_data"),
    (RuntimeError("kaboom"), "error"),
    (TimeoutError(), "timeout"),
])
def test_failures_never_raise_and_map_to_reasons(
    monkeypatch: pytest.MonkeyPatch, error: Exception, reason: str,
) -> None:
    _install(monkeypatch, _FakeRegistry(error))
    pack = _build()
    assert pack.status == "unavailable" and pack.snapshot["reason"] == reason
    assert pack.snapshot["items"] == [] and pack.markdown.startswith("# 资讯摘要")


def test_success_returns_ok_pack(monkeypatch: pytest.MonkeyPatch) -> None:
    _install(monkeypatch, _FakeRegistry(_rows()))
    pack = _build()
    assert pack.status == "ok" and pack.snapshot["source"] == "akshare" and pack.snapshot["stats"]["kept"] == 8


def test_cache_hits_within_ttl_and_force_bypasses(monkeypatch: pytest.MonkeyPatch) -> None:
    registry = _FakeRegistry(_rows())
    _install(monkeypatch, registry)
    _build()
    _build()
    assert registry.calls == 1
    _build(force=True)
    assert registry.calls == 2


def test_failures_are_not_cached(monkeypatch: pytest.MonkeyPatch) -> None:
    registry = _FakeRegistry(RuntimeError("x"))
    _install(monkeypatch, registry)
    _build()
    _build()
    assert registry.calls == 2


def test_cache_expiry() -> None:
    cache.clear()
    clock = iter([100.0, 200.0, 2000.0])
    cache.put(("a", "d"), "v", clock=lambda: next(clock))
    assert cache.get(("a", "d"), 900, clock=lambda: next(clock)) == "v"
    assert cache.get(("a", "d"), 900, clock=lambda: next(clock)) is None
    cache.clear()


def test_synthetic_source_is_flagged_demo_end_to_end(monkeypatch: pytest.MonkeyPatch) -> None:
    # `SyntheticProvider.news` 的 `published_at` 是相对**真实当前时刻**生成的，写死的
    # `AS_OF`（2026-11-25）在日期推进后会把合成行整体挤出 30 天窗口 ⇒ 包退化成
    # `no_data`、`demo` 为 False。这里用真实 as_of，语义（合成源 ⇒ demo、不进融合）不变。
    _install(monkeypatch, _FakeRegistry(SyntheticProvider().news("600519.SH", 60, 0), source="synthetic"))
    pack = asyncio.run(
        news_pkg.build_news_pack("600519.SH", market="CN", as_of=datetime.now(UTC)),
    )
    assert pack.snapshot["demo"] is True and pack.snapshot["fusion"] is False


def test_defaults_apply_when_settings_lack_news_fields(monkeypatch: pytest.MonkeyPatch) -> None:
    cache.clear()
    monkeypatch.setattr(news_pkg, "get_registry", lambda: _FakeRegistry(_rows()))
    monkeypatch.setattr(news_pkg, "get_settings", lambda: SimpleNamespace())
    assert _build().status == "ok"
