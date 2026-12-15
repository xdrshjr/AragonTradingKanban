"""Symbol resolution: the single entry point from "a thing a user typed" to an
`Instrument` row (spec §6.2 / §3.1).

Resolution order, cheapest first:
1. exact id (``CN:600519.SH``) — no network, no guess;
2. unambiguous exchange code shapes (``600519`` → ``600519.SH``,
   ``00700`` → ``0700.HK``) — the shape itself carries the venue;
3. normalised alias / name / **pinyin** match inside the DB (``difflib`` fuzzy,
   ``rapidfuzz`` when installed);
4. the provider chain's ``search``, which may create the instrument.

★ A bare-alpha shape (``gzmt`` / ``ZZZZQQQQ``) is **not** treated as a US
ticker on shape alone. The same letters can be pinyin initials (``gzmt`` is
贵州茅台) or plain gibberish, and shape-only canonicalisation used to mint a
fabricated ``US:GZMT`` row and alias that outranked the real instrument — a
fake symbol with synthetic bars behind a 200 page. Alpha input therefore has
to be *confirmed* by a local match or by a provider hit whose symbol equals
the canonical ticker; otherwise it is a miss (``InstrumentNotFound``).
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from datetime import UTC, datetime
from difflib import SequenceMatcher

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..errors import InstrumentNotFound, Unavailable
from ..logging import get_logger
from ..models import Instrument, SymbolAlias
from . import search_index
from .market_data.base import ProviderError, SymbolHit
from .market_data.registry import get_registry
from .market_data.synthetic_provider import KNOWN_SYMBOLS, SECTOR_BY_SYMBOL, TZ_BY_MARKET

logger = get_logger("symbol_resolver")

MARKET_BY_SUFFIX = {"SH": "CN", "SZ": "CN", "HK": "HK", "US": "US"}
CURRENCY_BY_MARKET = {"CN": "CNY", "HK": "HKD", "US": "USD"}
EXCHANGE_BY_SUFFIX = {"SH": "SSE", "SZ": "SZSE", "HK": "HKEX", "US": "NASDAQ"}

_CN_CODE = re.compile(r"^(?P<code>\d{6})(?:\.(?P<suffix>SH|SZ|SS))?$")
_HK_CODE = re.compile(r"^(?P<code>\d{1,5})(?:\.HK)?$")
_TICKER = re.compile(r"^[A-Z][A-Z.\-]{0,7}(?:\.US)?$")
_ID_SHAPE = re.compile(r"^(?P<market>CN|HK|US):(?P<symbol>[A-Z0-9.\-]+)$")
#: 规范化之后"只有字母"的美股 ticker 形状。它**只**证明输入看起来像 ticker，
#: 不证明一只这样的股票存在（`gzmt` 是拼音首字母，`zzzzqqqq` 是乱码）。
_BARE_TICKER = re.compile(r"^[A-Z][A-Z.\-]{0,7}$")

#: 拼音/名称 FTS 命中的固定分。低于"名称前缀/片段"(0.85–0.92)与精确匹配(1.0)，
#: 高于模糊相似度的噪声区间（`不存在的公司xyz` 对 `xyz` 只有 0.5）——它是一条
#: 确定的维度命中，不是猜。
PINYIN_HIT_SCORE = 0.7

#: `resolve()` 接受"本地唯一命中"的最低分。低于它的相似度是噪声，宁可报
#: `InstrumentNotFound` 也不能把用户带进一只猜出来的标的（0.7 = 拼音/演示表命中）。
RESOLVE_MIN_SCORE = 0.7


def normalize_text(value: str) -> str:
    """Fold whitespace, case and full-width forms before any comparison."""
    normalized = unicodedata.normalize("NFKC", value or "")
    return re.sub(r"\s+", " ", normalized).strip().lower()


def instrument_id(symbol: str, market: str) -> str:
    return f"{market}:{symbol}"


def infer_market_from_symbol(symbol: str) -> str | None:
    upper = symbol.upper()
    if upper.endswith((".SH", ".SZ")):
        return "CN"
    if upper.endswith(".HK"):
        return "HK"
    if upper.endswith(".US"):
        return "US"
    if re.fullmatch(r"\d{6}", upper):
        return "CN"
    if re.fullmatch(r"[A-Z][A-Z.\-]{0,7}", upper):
        return "US"
    return None


def canonicalize(value: str) -> str | None:
    """Rule-based symbol canonicalisation, no IO.

    ``600519`` → ``600519.SH`` · ``600519.SS`` → ``600519.SH`` ·
    ``00700``/``0700.HK`` → ``0700.HK`` · ``aapl``/``AAPL.US`` → ``AAPL``.
    Returns ``None`` when the shape says nothing usable.
    """
    raw = (value or "").strip().upper()
    if not raw:
        return None
    if _ID_SHAPE.match(raw):
        return _ID_SHAPE.match(raw)["symbol"]  # type: ignore[index]

    cn = _CN_CODE.match(raw)
    if cn:
        code = cn.group("code")
        suffix = cn.group("suffix")
        if suffix in ("SH", "SS"):
            return f"{code}.SH"
        if suffix == "SZ":
            return f"{code}.SZ"
        # No suffix: exchange follows the code prefix (SSE for 6/9, SZSE otherwise).
        return f"{code}.SH" if code[0] in ("6", "9") else f"{code}.SZ"

    hk = _HK_CODE.match(raw)
    if hk and (raw.endswith(".HK") or len(raw) <= 5):
        # HK tickers are 4 digits: 00700 / 0700 / 700 all mean 0700.HK.
        digits = hk.group("code").lstrip("0") or "0"
        return f"{digits.zfill(4)}.HK"

    ticker = _TICKER.match(raw)
    if ticker:
        return raw[: -len(".US")] if raw.endswith(".US") else raw
    return None


@dataclass(slots=True)
class Resolution:
    instrument: Instrument
    created: bool = False
    candidates: list[SymbolHit] = field(default_factory=list)


def _row_to_instrument(session: Session, hit: SymbolHit) -> tuple[Instrument, bool]:
    existing = session.execute(select(Instrument).where(Instrument.symbol == hit.symbol)).scalar_one_or_none()
    if existing is not None:
        return existing, False
    now = datetime.now(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")
    record = Instrument(
        id=instrument_id(hit.symbol, hit.market),
        symbol=hit.symbol,
        name=hit.name,
        market=hit.market,
        exchange=EXCHANGE_BY_SUFFIX.get(hit.symbol.rsplit(".", 1)[-1]),
        currency=hit.currency or CURRENCY_BY_MARKET.get(hit.market, "CNY"),
        sector=SECTOR_BY_SYMBOL.get(hit.symbol),
        tz=TZ_BY_MARKET.get(hit.market, "Asia/Shanghai"),
        created_at=now,
        updated_at=now,
    )
    session.add(record)
    session.flush()
    # ★ Keep `instrument_fts` in step with the row it indexes. Only the migration
    # backfill used to call this, so every instrument looked up *after* the upgrade
    # was invisible to the pinyin/name dimension forever.
    try:
        search_index.reindex_instrument(session, record)
    except Exception:  # pragma: no cover - search must never block a lookup
        logger.exception("instrument_fts 写入失败 symbol=%s", hit.symbol)
    return record, True


def add_alias(session: Session, instrument_row: Instrument, alias: str) -> None:
    key = normalize_text(alias)
    if not key:
        return
    existing = session.get(SymbolAlias, key)
    if existing is not None:
        return
    session.add(SymbolAlias(alias=key, instrument_id=instrument_row.id))
    session.flush()


def _score(query: str, candidate: str) -> float:
    if not candidate:
        return 0.0
    if candidate == query:
        return 1.0
    if candidate.startswith(query):
        return 0.92
    if query in candidate:
        return 0.85
    return SequenceMatcher(None, query, candidate).ratio()


def _exact_row(session: Session, raw: str) -> Instrument | None:
    """`CN:600519.SH` / `600519.SH` 这类精确 id 或代码行——不猜，直接认。"""
    id_match = _ID_SHAPE.match(raw.upper())
    if id_match:
        row = session.get(Instrument, f"{id_match['market']}:{id_match['symbol']}")
        if row is not None:
            return row
    return session.execute(select(Instrument).where(func.upper(Instrument.symbol) == raw.upper())).scalar_one_or_none()


def _alias_row(session: Session, needle: str) -> Instrument | None:
    alias = session.get(SymbolAlias, needle)
    if alias is None:
        return None
    return session.get(Instrument, alias.instrument_id)


def _pinyin_hits(session: Session, needle: str, limit: int) -> list[SymbolHit]:
    """`instrument_fts` 的代码 / 名称 / 拼音维度命中（`gzmt` → 贵州茅台）。

    这条维度曾经只在 `/search` 里被读到（`search_service` 的第二段循环），
    `symbol_resolver.search_local` 看不到它 ⇒ 下拉框与回车各说各话：下拉把
    `gzmt` 首推给虚构的 `GZMT`，而贵州茅台只在 `/search` 的第二位。
    """
    hits: list[SymbolHit] = []
    for instrument_key in search_index.search_instruments(session, needle, limit=limit):
        row = session.get(Instrument, instrument_key)
        if row is None:
            continue
        hits.append(SymbolHit(row.symbol, row.name, row.market, row.currency, PINYIN_HIT_SCORE))
    return hits


def search_local(session: Session, query: str, limit: int = 8) -> list[SymbolHit]:
    """DB-only search over symbol, name, aliases and pinyin — no provider, never raises."""
    needle = normalize_text(query)
    if not needle:
        return []
    hits: dict[str, SymbolHit] = {}
    for row in session.execute(select(Instrument)).scalars():
        score = max(_score(needle, normalize_text(row.symbol)), _score(needle, normalize_text(row.name)))
        if score >= 0.45:
            hits[row.symbol] = SymbolHit(row.symbol, row.name, row.market, row.currency, round(score, 3))
    for alias in session.execute(
        select(SymbolAlias).where(SymbolAlias.alias.like(f"%{needle}%")).limit(limit * 3)
    ).scalars():
        instrument_row = session.get(Instrument, alias.instrument_id)
        if instrument_row is None:
            continue
        score = max(_score(needle, alias.alias), 0.8)
        _keep(hits, SymbolHit(
            instrument_row.symbol,
            instrument_row.name,
            instrument_row.market,
            instrument_row.currency,
            round(score, 3),
        ))
    for pinyin_hit in _pinyin_hits(session, needle, limit):
        _keep(hits, pinyin_hit)
    return sorted(hits.values(), key=lambda hit: hit.score, reverse=True)[:limit]


def _keep(hits: dict[str, SymbolHit], candidate: SymbolHit) -> None:
    """同一代码只留最高分的那条（维度之间不互相覆盖成更低分）。"""
    current = hits.get(candidate.symbol)
    if current is None or current.score < candidate.score:
        hits[candidate.symbol] = candidate


def _synthetic_search(query: str, limit: int) -> list[SymbolHit]:
    """Offline fallback so a cold database still resolves the demo symbols."""
    needle = normalize_text(query)
    out: list[SymbolHit] = []
    for symbol, name, market, currency, _exchange in KNOWN_SYMBOLS:
        if needle and (needle in normalize_text(symbol) or needle in normalize_text(name)):
            out.append(SymbolHit(symbol, name, market, currency, 0.7))
    return out[:limit]


async def search(session: Session, query: str, limit: int = 8) -> list[SymbolHit]:
    """Search for the typeahead: local rows first, then the live provider chain."""
    needle = (query or "").strip()
    if not needle:
        return []
    local = search_local(session, needle, limit)
    if len(local) >= limit:
        return local[:limit]

    remote: list[SymbolHit] = []
    try:
        chain = await get_registry().search(needle, limit)
        remote = chain.value
    except ProviderError as exc:
        logger.info("provider search failed, falling back to synthetic: %s", exc)
        remote = _synthetic_search(needle, limit)

    merged: dict[str, SymbolHit] = {hit.symbol: hit for hit in local}
    for hit in remote:
        if hit.symbol not in merged:
            merged[hit.symbol] = hit
    return sorted(merged.values(), key=lambda hit: hit.score, reverse=True)[:limit]


async def resolve(session: Session, query: str) -> Resolution:
    """Turn any user input into a persisted `Instrument`.

    Raises ``InstrumentNotFound`` when nothing plausible matches.
    """
    raw = (query or "").strip()
    if not raw:
        raise InstrumentNotFound("请输入投资标的代码或名称")

    # 1. exact row by id or symbol
    row = _exact_row(session, raw)
    if row is not None:
        return Resolution(instrument=row)

    # 2. rule-based canonical form
    canonical = canonicalize(raw)
    if canonical:
        row = session.execute(select(Instrument).where(Instrument.symbol == canonical)).scalar_one_or_none()
        if row is not None:
            return Resolution(instrument=row)
        # Known-name lookup keeps the pretty Chinese name for demo symbols.
        for symbol, name, known_market, currency, _exchange in KNOWN_SYMBOLS:
            if symbol == canonical:
                hit = SymbolHit(symbol, name, known_market, currency, 1.0)
                created_row, created = _row_to_instrument(session, hit)
                add_alias(session, created_row, raw)
                return Resolution(instrument=created_row, created=created)
        if not _BARE_TICKER.match(canonical):
            # 数字代码形状自带交易所（600519 → 600519.SH、00700 → 0700.HK），
            # 先落一行占位标的再等数据源补全名称，是既有行为。
            market = infer_market_from_symbol(canonical) or "CN"
            hit = SymbolHit(
                canonical,
                canonical,
                market,
                CURRENCY_BY_MARKET.get(market, "CNY"),
                0.75,
            )
            created_row, created = _row_to_instrument(session, hit)
            add_alias(session, created_row, raw)
            return Resolution(instrument=created_row, created=created)
        # ★ 裸字母 ticker 只有形状、没有证据：`gzmt` 是拼音首字母，
        # `zzzzqqqq` 是乱码，两者都不该被造出一只美股。交给下面本地/数据源确认。

    # 3. alias / pinyin / name match in the database
    needle = normalize_text(raw)
    row = _alias_row(session, needle)
    if row is not None:
        return Resolution(instrument=row)

    local = search_local(session, raw, 5)
    if not local:
        local = _synthetic_search(raw, 5)
    confirmed = local and local[0].score >= RESOLVE_MIN_SCORE
    if confirmed and (len(local) == 1 or local[0].score >= 0.9):
        best = local[0]
        created_row, created = _row_to_instrument(session, best)
        add_alias(session, created_row, raw)
        return Resolution(instrument=created_row, created=created, candidates=local[1:])

    # 4. provider chain — a hit here is the confirmation a bare ticker needs
    try:
        hits = await search(session, raw, 5)
    except (ProviderError, Unavailable) as exc:
        raise InstrumentNotFound(f"无法解析「{raw}」") from exc

    if not hits:
        raise InstrumentNotFound(f"无法解析「{raw}」，试试股票代码或完整名称")
    best = hits[0]
    created_row, created = _row_to_instrument(session, best)
    add_alias(session, created_row, raw)
    return Resolution(instrument=created_row, created=created, candidates=hits[1:])
