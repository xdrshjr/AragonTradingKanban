"""akshare provider — A-share / HK daily bars and financial abstracts (spec §9).

Imported lazily: akshare pulls in pandas and a pile of scrapers, so the API must
boot fine without it. Any missing dependency or network hiccup surfaces as a
classified ``ProviderError`` and the registry moves on.
"""

from __future__ import annotations

import threading
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from typing import Any

from .base import (
    BarRow,
    FundamentalPeriod,
    NewsRow,
    ProviderError,
    ProviderErrorKind,
    ProviderUnavailable,
    QuoteRow,
    SymbolHit,
)


def _normalize_symbol(symbol: str) -> str:
    return symbol.strip().upper()


#: `news()` fans out three upstream calls and answers with whatever has arrived by its deadline.
#: Measured on 2026-11-25 (E-RD-1..3): 东财新闻 3–5 s, 巨潮公告 ≈10 s, 东财研报 17–29 s. A single
#: shared budget therefore cannot wait for everything — a slow call must not take the fast ones
#: down with it, but its eventual result is kept in `_LATE` so the *next* run for the same stock
#: gets it for free instead of never seeing announcements at all.
DEADLINE_FRACTION = 0.85
DEFAULT_NEWS_BUDGET_SEC = 8.0
LATE_TTL_SEC = 1800.0
_LATE: dict[tuple[str, str], tuple[float, list[NewsRow]]] = {}


def _news_deadline() -> float:
    from ...config import get_settings

    budget = float(getattr(get_settings(), "news_timeout_sec", DEFAULT_NEWS_BUDGET_SEC))
    return max(1.0, budget * DEADLINE_FRACTION)


def _remember_late(code: str, name: str, job: Callable[[], list[NewsRow]]) -> Callable[[], list[NewsRow]]:
    def run() -> list[NewsRow]:
        rows = job()
        _LATE[(code, name)] = (datetime.now(UTC).timestamp(), rows)
        return rows

    return run


def _late_rows(code: str, name: str) -> list[NewsRow] | None:
    stored = _LATE.get((code, name))
    if stored is None or datetime.now(UTC).timestamp() - stored[0] > LATE_TTL_SEC:
        return None
    return stored[1]


_CST = timedelta(hours=8)


def _epoch_from_cst(value: Any, *, midday: bool = False) -> int | None:
    """East-Asia wall-clock (`2026-11-23 19:55:00` or a bare date) → UTC epoch seconds."""
    if isinstance(value, datetime):
        moment = value
    elif isinstance(value, date):
        moment = datetime(value.year, value.month, value.day, 12 if midday else 0)
    else:
        text = str(value or "").strip()
        try:
            moment = datetime.fromisoformat(text[:19].replace("/", "-"))
        except ValueError:
            return None
        if len(text) <= 10 and midday:
            moment = moment.replace(hour=12)
    if moment.tzinfo is not None:
        return int(moment.timestamp())
    return int((moment - _CST).replace(tzinfo=UTC).timestamp())


def _text(value: Any) -> str:
    if value is None:
        return ""
    try:
        if value != value:  # NaN
            return ""
    except TypeError:  # pandas.NA refuses a truth test
        return ""
    return str(value).strip()


def news_rows_from_records(records: list[dict[str, Any]]) -> list[NewsRow]:
    """`stock_news_em` records (关键词 / 新闻标题 / 新闻内容 / 发布时间 / 文章来源 / 新闻链接)."""
    rows: list[NewsRow] = []
    for record in records:
        stamp = _epoch_from_cst(record.get("发布时间"))
        title = _text(record.get("新闻标题"))
        if stamp is None or not title:
            continue
        rows.append(NewsRow(
            title=title, published_at=stamp, publisher=_text(record.get("文章来源")),
            summary=_text(record.get("新闻内容")), url=_text(record.get("新闻链接")) or None, kind="news",
        ))
    return rows


def announcement_rows_from_records(records: list[dict[str, Any]]) -> list[NewsRow]:
    """cninfo `stock_zh_a_disclosure_report_cninfo` records (公告标题 / 公告时间 / 公告链接)."""
    rows: list[NewsRow] = []
    for record in records:
        stamp = _epoch_from_cst(record.get("公告时间"), midday=True)
        title = _text(record.get("公告标题"))
        if stamp is None or not title:
            continue
        rows.append(NewsRow(
            title=title, published_at=stamp, publisher="巨潮资讯",
            url=_text(record.get("公告链接")) or None, kind="announcement",
        ))
    return rows


def research_rows_from_records(records: list[dict[str, Any]]) -> list[NewsRow]:
    """`stock_research_report_em` records (报告名称 / 机构 / 日期 / 报告PDF链接)."""
    rows: list[NewsRow] = []
    for record in records:
        stamp = _epoch_from_cst(record.get("日期"), midday=True)
        title = _text(record.get("报告名称"))
        if stamp is None or not title:
            continue
        rows.append(NewsRow(
            title=title, published_at=stamp, publisher=_text(record.get("机构")),
            url=_text(record.get("报告PDF链接")) or None, kind="research",
        ))
    return rows


def run_with_deadline(
    jobs: dict[str, Callable[[], Any]], deadline: float,
) -> tuple[dict[str, Any], dict[str, BaseException]]:
    """Run independent jobs on daemon threads; return whatever finished within `deadline`.

    Daemon threads rather than a `ThreadPoolExecutor`: a straggler (the research-report call)
    must not keep the interpreter — or the API's shutdown — waiting for it.
    """
    results: dict[str, Any] = {}
    errors: dict[str, BaseException] = {}
    lock = threading.Lock()

    def worker(name: str, job: Callable[[], Any]) -> None:
        try:
            value = job()
        except BaseException as exc:  # noqa: BLE001 - reported, never raised from a thread
            with lock:
                errors[name] = exc
            return
        with lock:
            results[name] = value

    threads = [threading.Thread(target=worker, args=item, daemon=True) for item in jobs.items()]
    for thread in threads:
        thread.start()
    end = datetime.now(UTC).timestamp() + deadline
    for thread in threads:
        thread.join(max(0.0, end - datetime.now(UTC).timestamp()))
    with lock:
        return dict(results), dict(errors)


class AkshareProvider:
    name = "akshare"

    def __init__(self, timeout: float = 10.0) -> None:
        self.timeout = timeout

    def available(self) -> bool:
        try:
            import akshare  # noqa: F401
        except Exception:  # pragma: no cover - optional dependency
            return False
        return True

    def _ak(self) -> Any:
        try:
            import akshare
        except Exception as exc:  # pragma: no cover - optional dependency
            raise ProviderUnavailable(
                "akshare is not installed (pip install -e '.[data]')", provider=self.name
            ) from exc
        return akshare

    # ── search ───────────────────────────────────────────────────────────
    def search(self, query: str, limit: int) -> list[SymbolHit]:
        ak = self._ak()
        try:
            frame = ak.stock_info_a_code_name()
        except Exception as exc:
            raise ProviderError(ProviderErrorKind.network, str(exc)[:200], provider=self.name) from exc
        needle = query.strip().lower()
        hits: list[SymbolHit] = []
        for _, row in frame.iterrows():
            code = str(row.get("code", ""))
            name = str(row.get("name", ""))
            if needle in code.lower() or needle in name.lower():
                suffix = ".SH" if code.startswith(("6", "9")) else ".SZ"
                hits.append(SymbolHit(f"{code}{suffix}", name, "CN", "CNY", 0.9))
                if len(hits) >= limit:
                    break
        return hits

    # ── bars ─────────────────────────────────────────────────────────────
    def bars(self, symbol: str, *, timeframe: str, start_ts: int, adjust: str) -> list[BarRow]:
        if timeframe != "1d":
            return []
        ak = self._ak()
        clean = _normalize_symbol(symbol)
        code, _, suffix = clean.partition(".")
        if suffix not in ("SH", "SZ"):
            raise ProviderError(ProviderErrorKind.notfound, f"{symbol} is not an A-share", provider=self.name)
        start = datetime.fromtimestamp(start_ts, tz=UTC).strftime("%Y%m%d")
        try:
            frame = ak.stock_zh_a_hist(
                symbol=code,
                period="daily",
                start_date=start,
                end_date=datetime.now(UTC).strftime("%Y%m%d"),
                adjust="" if adjust == "none" else adjust,
            )
        except Exception as exc:
            raise ProviderError(ProviderErrorKind.network, str(exc)[:200], provider=self.name) from exc
        if frame is None or len(frame) == 0:
            raise ProviderError(ProviderErrorKind.notfound, f"no bars for {symbol}", provider=self.name)

        rows: list[BarRow] = []
        for _, item in frame.iterrows():
            trade_date = item.get("日期") or item.get("date")
            moment = datetime.fromisoformat(str(trade_date)[:10]).replace(hour=7, tzinfo=UTC)
            rows.append(
                BarRow(
                    ts=int(moment.timestamp()),
                    open=float(item.get("开盘", 0) or 0),
                    high=float(item.get("最高", 0) or 0),
                    low=float(item.get("最低", 0) or 0),
                    close=float(item.get("收盘", 0) or 0),
                    volume=float(item.get("成交量", 0) or 0),
                    amount=float(item["成交额"]) if item.get("成交额") is not None else None,
                )
            )
        return rows

    # ── quote ────────────────────────────────────────────────────────────
    def quote(self, symbol: str) -> QuoteRow:
        bars = self.bars(
            symbol,
            timeframe="1d",
            start_ts=int(datetime.now(UTC).timestamp()) - 14 * 86400,
            adjust="qfq",
        )
        if not bars:
            raise ProviderError(ProviderErrorKind.notfound, f"no quote for {symbol}", provider=self.name)
        last_row, prev_row = bars[-1], bars[-2] if len(bars) > 1 else bars[-1]
        change = (last_row.close / prev_row.close - 1) * 100 if prev_row.close else 0.0
        return QuoteRow(
            last=last_row.close,
            change_pct=round(change, 2),
            prev_close=prev_row.close,
            day_high=last_row.high,
            day_low=last_row.low,
            volume=last_row.volume,
            # ★I-5 / BUG-8: `updated_at` means "when we fetched this", like
            # `SyntheticProvider` writes it. Stamping the bar's own close moment made
            # the row immortal while the session was open (07:00 UTC vs 03:00 UTC now
            # => `now - stamped` was negative), so the rail could keep a price the
            # chart had already left behind.
            updated_at=datetime.now(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z"),
            source=self.name,
        )

    # ── fundamentals ─────────────────────────────────────────────────────
    def fundamentals(self, symbol: str, periods: int) -> list[FundamentalPeriod]:
        ak = self._ak()
        code, _, suffix = _normalize_symbol(symbol).partition(".")
        if suffix not in ("SH", "SZ"):
            return []
        prefix = "SH" if suffix == "SH" else "SZ"
        try:
            frame = ak.stock_financial_abstract(symbol=f"{prefix}{code}")
        except Exception as exc:
            raise ProviderError(ProviderErrorKind.network, str(exc)[:200], provider=self.name) from exc
        if frame is None or len(frame) == 0:
            return []
        out: list[FundamentalPeriod] = []
        columns = [column for column in frame.columns if str(column).startswith("20")][:periods]
        for column in columns:
            try:
                revenue_row = frame[frame["指标"].astype(str).str.contains("营业总收入")]
                profit_row = frame[frame["指标"].astype(str).str.contains("归母净利润")]
                revenue = float(revenue_row[column].iloc[0]) if len(revenue_row) else None
                profit = float(profit_row[column].iloc[0]) if len(profit_row) else None
            except Exception:  # pragma: no cover - shape drift in the upstream lib
                continue
            out.append(
                FundamentalPeriod(
                    period=str(column),
                    revenue=revenue,
                    net_profit=profit,
                    net_margin=round(profit / revenue * 100, 1) if revenue and profit else None,
                )
            )
        return out

    # ── news ─────────────────────────────────────────────────────────────
    def news(self, symbol: str, limit: int, since_ts: int) -> list[NewsRow]:
        """Headlines (东财) + announcements (巨潮) + broker reports (东财), best effort.

        A-shares only. HK is deliberately declined: `stock_news_em` *does* accept `00700`, but
        the hits are market-wide turnover tables that merely mention the code (E-RD-4), which
        would read as company news. Declining lets yfinance answer instead.
        """
        code, _, suffix = _normalize_symbol(symbol).partition(".")
        if suffix not in ("SH", "SZ", "BJ"):
            raise ProviderError(ProviderErrorKind.notfound, f"{symbol} is not an A-share", provider=self.name)
        ak = self._ak()
        now = datetime.now(UTC)
        window = (datetime.fromtimestamp(since_ts, tz=UTC).strftime("%Y%m%d"), now.strftime("%Y%m%d"))
        jobs: dict[str, Callable[[], list[NewsRow]]] = {
            "news": lambda: news_rows_from_records(ak.stock_news_em(symbol=code).to_dict("records")),
            "announcement": lambda: announcement_rows_from_records(
                ak.stock_zh_a_disclosure_report_cninfo(
                    symbol=code, market="沪深京", start_date=window[0], end_date=window[1],
                ).to_dict("records")
            ),
            "research": lambda: research_rows_from_records(
                ak.stock_research_report_em(symbol=code).to_dict("records")
            ),
        }
        wrapped = {name: _remember_late(code, name, job) for name, job in jobs.items()}
        results, errors = run_with_deadline(wrapped, _news_deadline())
        for name in jobs:
            if name not in results and name not in errors and (late := _late_rows(code, name)) is not None:
                results[name] = late
        rows = [row for part in results.values() for row in part if row.published_at >= since_ts]
        if not rows:
            detail = "; ".join(f"{k}: {type(v).__name__}" for k, v in errors.items())
            late_names = [name for name in jobs if name not in results and name not in errors]
            kind = ProviderErrorKind.network if late_names or errors else ProviderErrorKind.notfound
            raise ProviderError(
                kind, f"no headlines for {symbol}" + (f"（超时：{','.join(late_names)}）" if late_names else "")
                + (f" {detail}" if detail else ""), provider=self.name,
            )
        rows.sort(key=lambda row: row.published_at, reverse=True)
        return rows[:limit]
