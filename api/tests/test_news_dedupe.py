"""去重（§5.5）：归一化、精确与近似重复、保留可信度更高者。"""

from __future__ import annotations

from app.services.news.dedupe import dedupe, item_key, jaccard, normalize_title, shingles
from app.services.news.models import NewsItem

DAY = 86400
T0 = 1_795_000_000


def _item(title: str, *, at: int = T0, credibility: float = 0.6, kind: str = "news") -> NewsItem:
    return NewsItem(
        key=item_key(title, at), title=title, summary="", publisher="", published_at=at, url=None,
        kind=kind, credibility=credibility,
    )


def test_normalize_title_drops_prefix_suffix_and_punctuation() -> None:
    assert normalize_title("【快讯】贵州茅台：净利润增长！ - 新浪财经") == "贵州茅台净利润增长"
    assert normalize_title("[Breaking] Apple Beats Estimates") == "applebeatsestimates"


def test_exact_duplicates_merge_and_count() -> None:
    titles = ["公司发布年度业绩预告", "公司发布年度业绩预告！", "【独家】公司发布年度业绩预告"]
    kept = dedupe([_item(title) for title in titles])
    assert len(kept) == 1
    assert kept[0].dup_count == 2


def test_near_duplicates_in_same_day_merge() -> None:
    a = _item("贵州茅台第三季度净利润同比增长百分之十五超出市场预期")
    b = _item("贵州茅台第三季度净利润同比增长百分之十五，超出市场普遍预期")
    assert jaccard(shingles(normalize_title(a.title)), shingles(normalize_title(b.title))) >= 0.7
    assert len(dedupe([a, b])) == 1


def test_unrelated_titles_survive() -> None:
    assert len(dedupe([_item("公司中标重大订单"), _item("公司收到监管问询函")])) == 2


def test_same_title_three_days_apart_is_not_merged() -> None:
    kept = dedupe([_item("公司发布业绩预告", at=T0), _item("公司发布业绩预告", at=T0 + 3 * DAY)])
    assert len(kept) == 2


def test_adjacent_day_duplicates_merge() -> None:
    assert len(dedupe([_item("公司发布业绩预告", at=T0), _item("公司发布业绩预告", at=T0 + DAY)])) == 1


def test_higher_credibility_survives_then_earlier() -> None:
    low = _item("公司签署重大合同公告", credibility=0.6, at=T0)
    high = _item("公司签署重大合同公告", credibility=1.0, at=T0 + 3600, kind="announcement")
    assert dedupe([low, high])[0].kind == "announcement"
    early, late = _item("公司签署重大合同公告", at=T0), _item("公司签署重大合同公告", at=T0 + 3600)
    assert dedupe([late, early])[0].published_at == T0


def test_short_titles_do_not_crash() -> None:
    assert len(dedupe([_item("利好"), _item("利空")])) == 2
