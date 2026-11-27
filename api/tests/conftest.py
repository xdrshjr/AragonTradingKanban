"""Test fixtures: a throwaway SQLite database, a fake runner, and a fixed clock.

★P1-2 / R-14: `create_all` is allowed **only** here — the application itself is
migrated by Alembic and never creates tables.
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session, sessionmaker

# Environment must be set before `app.config` is imported anywhere.
_TMP_DIR = Path(tempfile.mkdtemp(prefix="aragon-test-"))
_DB_PATH = _TMP_DIR / "test.db"
_WORKSPACE = _TMP_DIR / "workspace"

# Assigned, not `setdefault`: the ambient shell may already export
# `AGENT_MODE=auto` (the `.env` default), and `setdefault` would then let the suite
# spawn a *paid* `aragon exec`. Tests must be deterministic and offline (AC-15);
# the tests that need a real/fake CLI build their own runner explicitly.
os.environ["DATABASE_URL"] = f"sqlite:///{_DB_PATH.as_posix()}"
os.environ["WORKSPACE_ROOT"] = str(_WORKSPACE)
os.environ["AGENT_MODE"] = "mock"
os.environ["DATA_PROVIDERS"] = "synthetic"
os.environ["ALLOW_SYNTHETIC"] = "1"
os.environ["API_TOKEN"] = ""
os.environ["LOG_LEVEL"] = "WARNING"
os.environ["SCHEDULER_ENABLED"] = "0"  # the ticker is driven explicitly in tests
# ★v7（I-61）：`aragon doctor` + `aragon models` 实测合计 11.1s。整套测试每次 preflight
# 都付这笔账毫无意义（结论十分钟内不会变），所以默认关掉；需要断言这两项的测试自己打开。
os.environ["ARAGON_SELF_CHECK"] = "0"
# ★v9（K4）：runner 层重试在测试里默认关掉（`AGENT_ATTEMPTS=1`）。
# 两个理由：①一次重试带 1.5s+ 的退避，会把整套测试拖慢；②既有 AC-74 断言的是
# "CLI 的 8 条 retry 事件一条不丢"，而 runner 重试会让它变成 16 条 —— 那条用例
# 测的是 CLI 词汇的转发，不该被本服务自己的重试改写。需要重试语义的用例
# （AC-100 / AC-101）自己把它 monkeypatch 回 2。
os.environ["AGENT_ATTEMPTS"] = "1"
# 引擎自检在测试里**永不联网**：需要探针的用例显式注入假引擎（tests/test_agent_probe.py）。
os.environ["AGENT_PROBE_ENABLED"] = "1"
# ★v15（D-8 / §24）：既有 972+ 条用例是在"无鉴权"的世界里写的，所以测试默认 `AUTH_MODE=open`
# （所有请求都是 service 主体）。需要真实鉴权的用例用 `auth_client` / `auth_mode_enforced`。
# 其余几项同样显式赋值而不是 setdefault：宿主机的 .env / shell 不许改变测试的确定性。
os.environ["AUTH_MODE"] = "open"
os.environ["TRUST_PROXY"] = "0"
os.environ["COOKIE_SECURE"] = "auto"
os.environ["RATE_LIMIT_ENABLED"] = "1"
os.environ["AUTH_TEST_HOOKS"] = "0"
os.environ["SESSION_SECRET"] = ""
os.environ["ROOT_ADMIN_USERNAME"] = "jdqqjr"
os.environ["ROOT_ADMIN_PASSWORD"] = "13519126390"
os.environ["AUTH_FORCE_ROOT_PASSWORD_CHANGE"] = "1"

from app.db.base import Base  # noqa: E402
from app.db.session import build_engine  # noqa: E402
from app.models import Instrument  # noqa: E402

FIXTURES_DIR = Path(__file__).parent / "fixtures"


@pytest.fixture(scope="session")
def fake_aragon_bin() -> Path:
    """An executable launcher for `fake_aragon.py` on this platform.

    Windows refuses to exec a `.py` directly, so tests get a `.cmd` shim; POSIX
    gets a chmod-ed shell script. `ARAGON_BIN` points at whichever applies.
    """
    script = FIXTURES_DIR / "fake_aragon.py"
    python = sys.executable
    if os.name == "nt":
        shim = _TMP_DIR / "fake_aragon.cmd"
        shim.write_text(f'@echo off\r\n"{python}" "{script}" %*\r\n', encoding="ascii")
    else:  # pragma: no cover - exercised on CI runners
        shim = _TMP_DIR / "fake_aragon.sh"
        shim.write_text(f'#!/bin/sh\nexec "{python}" "{script}" "$@"\n', encoding="utf-8")
        shim.chmod(0o755)
    return shim


@pytest.fixture(scope="session")
def fixtures_dir() -> Path:
    return FIXTURES_DIR


@pytest.fixture(scope="session")
def sample_report() -> dict:
    return json.loads((FIXTURES_DIR / "sample_report.json").read_text(encoding="utf-8"))


def _drop_all(test_engine) -> None:  # noqa: ANN001
    """`drop_all` with SQLite foreign keys **off**.

    ★v15：`reports` ↔ `runs` is a deliberate FK cycle, so SQLAlchemy cannot topologically
    sort the DROPs ("Can't sort tables for DROP", filtered in pyproject). With FKs on, SQLite
    runs an implicit `DELETE` on the dropped parent and trips over any child whose *other*
    parent is already gone — `user_watchlist` (parents: `users` **and** `instruments`) is the
    first table in the schema with two such parents. The pragma only affects this teardown
    connection, and is switched back on before it returns to the pool.
    """
    with test_engine.connect() as connection:
        connection.exec_driver_sql("PRAGMA foreign_keys=OFF")
        Base.metadata.drop_all(connection)
        connection.commit()
        connection.exec_driver_sql("PRAGMA foreign_keys=ON")


def _seed_billing_plans(connection) -> None:  # noqa: ANN001
    """Seed the plan rows the migrations would have inserted (§28.1.2 + §28.10.5).

    `create_all` builds the tables but runs **no** migration, so without this every test that
    needs `basic`/`pro` would see an empty catalogue. The values come from
    `services.billing_plans.BUILTIN_PLANS` / `BUILTIN_CREDIT_PACKS` — the same constants the
    fallback path uses — so there is exactly one source for them (a second hard-coded copy
    here would drift).

    ★§28.10.5：这里同时种 3 个 `kind='credit'` 的额度包，否则每个测试都看不到充值商品，
    而 `features` 里的 `cap:export` / `cap:concurrency:2` 也必须随常量一起进来 ——
    它们是 `require_feature()` 的唯一授权来源（没有它们，闸门对所有套餐都返回 False）。
    """
    from app.services.billing_plans import BUILTIN_CREDIT_PACKS, BUILTIN_PLANS, dumps_features

    now = "2026-01-01T00:00:00Z"
    rows = [
        {
            "id": plan.id,
            "name": plan.name,
            "kind": plan.kind,
            "tier": plan.tier,
            "price_cents": plan.price_cents,
            "period_days": plan.period_days,
            "daily_report_limit": plan.daily_report_limit,
            "daily_deep_ask_limit": plan.daily_deep_ask_limit,
            "period_grant_report": plan.period_grant_report,
            "period_grant_deep_ask": plan.period_grant_deep_ask,
            "features_json": dumps_features(list(plan.features)),
            "is_active": 1,
            "sort_order": plan.tier if plan.kind == "plan" else 100 + plan.tier,
            "created_at": now,
            "updated_at": now,
        }
        for plan in (*BUILTIN_PLANS.values(), *BUILTIN_CREDIT_PACKS.values())
    ]
    connection.execute(Base.metadata.tables["plans"].insert(), rows)


@pytest.fixture()
def engine():
    """A fresh schema per test — `create_all` is a test-only convenience.

    ★V4-P1-7: `create_all` cannot build an FTS5 virtual table, so the shared
    `ensure_fts_schema()` runs right after it. Without this the whole search test
    layer would be silently indexing into nothing (AC-33 would be permanently false).
    """
    from app.services.search_index import drop_fts_schema, ensure_fts_schema

    test_engine = build_engine(f"sqlite:///{_DB_PATH.as_posix()}")
    _drop_all(test_engine)
    with test_engine.begin() as connection:
        drop_fts_schema(connection)  # virtual tables are invisible to drop_all
        Base.metadata.create_all(connection)
        ensure_fts_schema(connection)
        _seed_billing_plans(connection)
    yield test_engine
    with test_engine.begin() as connection:
        drop_fts_schema(connection)
    _drop_all(test_engine)
    test_engine.dispose()


@pytest.fixture()
def session(engine) -> Iterator[Session]:
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    db = factory()
    try:
        yield db
    finally:
        db.close()


def _wire_app(engine, monkeypatch):  # noqa: ANN001, ANN202
    """Point the app's `SessionLocal` / `engine` at the per-test engine; returns `main`."""
    from app.db import session as session_module

    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    monkeypatch.setattr(session_module, "SessionLocal", factory)
    monkeypatch.setattr(session_module, "engine", engine)

    import app.main as main_module

    monkeypatch.setattr(main_module, "SessionLocal", factory, raising=False)
    # Tests own the schema: create_all above already built it, so the startup
    # migration would collide. Alembic stays the production path (R-14).
    monkeypatch.setattr(main_module, "run_migrations", lambda: None, raising=False)
    return main_module


@pytest.fixture()
def client(engine, monkeypatch) -> Iterator[TestClient]:
    """TestClient wired to the per-test engine."""
    main_module = _wire_app(engine, monkeypatch)

    from app.services import run_manager as run_manager_module

    run_manager_module.reset_manager()
    # The capability cache is deliberately NOT reset here: tests that assert on a
    # specific verdict reset it themselves (test_capabilities_api.py), and doing it
    # per test made the suite spawn `aragon info --json` on every request.

    with TestClient(main_module.app) as test_client:
        yield test_client
    run_manager_module.reset_manager()


# ── ★v15（§24）：鉴权相关夹具 ──────────────────────────────────────────────────

#: A password that satisfies the policy and is not on the weak list. Hashing it per user
#: would cost ~80 ms each, so `make_user` hashes each distinct password once per session.
DEFAULT_TEST_PASSWORD = "Aragon-Test-9x"
_HASH_CACHE: dict[str, str] = {}


@pytest.fixture(autouse=True)
def _reset_security_state() -> Iterator[None]:
    """Every in-memory §24 store starts empty and the clock starts real, for every test.

    The limiter buckets, shadow throttle, captcha store and SSE secret cache are all
    process-global (single-worker invariant), so without this one test's failed logins
    would lock the next test's user out.
    """
    from app.security import clock, deps, ratelimit
    from app.services import sse_token
    from app.services.captcha import get_captcha_provider

    def _clean() -> None:
        ratelimit.reset_all()
        provider = get_captcha_provider()
        provider.reset()
        deps.reset_warning_state()
        sse_token.reset_secret_cache()
        clock.set_clock(None)

    _clean()
    get_captcha_provider().set_debug_answers(True)  # tests read answers instead of OCR-ing
    yield
    get_captcha_provider().set_debug_answers(False)
    _clean()


class FrozenClock:
    """A settable clock for `app.security.clock` (sessions, lockouts, captchas, limiters)."""

    def __init__(self, start: datetime) -> None:
        self.current = start

    def __call__(self) -> datetime:
        return self.current

    def set(self, moment: datetime) -> None:
        self.current = moment

    def advance(self, seconds: float = 0, **kwargs: float) -> datetime:
        self.current = self.current + timedelta(seconds=seconds, **kwargs)
        return self.current


@pytest.fixture()
def frozen_now() -> Iterator[FrozenClock]:
    """Freeze the §24 clock at "now"; `frozen_now.advance(seconds=…)` moves it."""
    from app.security import clock

    frozen = FrozenClock(datetime.now(UTC).replace(microsecond=0))
    clock.set_clock(frozen)
    yield frozen
    clock.set_clock(None)


@pytest.fixture()
def auth_mode_enforced(monkeypatch):  # noqa: ANN001, ANN201
    """Flip the *running settings object* to `AUTH_MODE=enforced` (read per request, D-8)."""
    from app.config import get_settings

    monkeypatch.setattr(get_settings(), "auth_mode", "enforced", raising=False)
    return get_settings()


@pytest.fixture()
def auth_client(engine, monkeypatch, auth_mode_enforced) -> Iterator[TestClient]:  # noqa: ANN001
    """A `TestClient` with real authentication (`enforced`) — the lifespan bootstraps root."""
    main_module = _wire_app(engine, monkeypatch)

    from app.services import run_manager as run_manager_module

    run_manager_module.reset_manager()
    with TestClient(main_module.app) as test_client:
        yield test_client
    run_manager_module.reset_manager()


@pytest.fixture()
def client_from(auth_client):  # noqa: ANN001, ANN201
    """`client_from("203.0.113.7")` → another client (own cookie jar) of the same app, whose
    peer address is that IP. No lifespan is entered; `auth_client` already ran it."""
    import app.main as main_module

    def _make(host: str) -> TestClient:
        return TestClient(main_module.app, client=(host, 50000))

    return _make


@dataclass
class UserRecord:
    id: str
    username: str
    password: str
    role: str


@pytest.fixture()
def make_user(engine):  # noqa: ANN001, ANN201
    """`make_user("alice", role="admin")` → a committed `UserRecord` (id, username, password)."""
    from app.security.passwords import hash_password
    from app.services import user_service

    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    counter = {"n": 0}

    def _make(
        username: str | None = None,
        *,
        role: str = "user",
        password: str = DEFAULT_TEST_PASSWORD,
        status: str = "active",
        must_change_password: bool = False,
        **overrides,  # noqa: ANN003
    ) -> UserRecord:
        counter["n"] += 1
        name = username or f"user_{counter['n']:03d}"
        if password not in _HASH_CACHE:
            _HASH_CACHE[password] = hash_password(password)
        db = factory()
        try:
            user = user_service.create_user(
                db,
                username=name,
                password_hash=_HASH_CACHE[password],
                role=role,
                must_change_password=must_change_password,
                allow_reserved=True,
            )
            user.status = status
            for key, value in overrides.items():
                setattr(user, key, value)
            db.commit()
            return UserRecord(id=user.id, username=user.username, password=password, role=role)
        finally:
            db.close()

    return _make


@pytest.fixture()
def login_as():  # noqa: ANN201
    """`login_as(client, user, remember=False)` → POST /auth/login, asserts 200, returns the response."""

    def _login(test_client: TestClient, user: UserRecord, *, remember: bool = False):  # noqa: ANN202
        response = test_client.post(
            "/api/v1/auth/login",
            json={"username": user.username, "password": user.password, "remember": remember},
        )
        assert response.status_code == 200, response.text
        return response

    return _login


@pytest.fixture()
def solve_captcha():  # noqa: ANN201
    """`solve_captcha(client, purpose="register")` → `(challengeId, answer)`.

    Fetches a real challenge through the API and reads the plaintext answer from the
    test-only side table. If the clock is frozen it also advances it past the 1.2 s
    anti-script floor, so a freshly issued challenge is immediately answerable.
    """
    from app.security import clock
    from app.services.captcha import get_captcha_provider

    def _solve(test_client: TestClient, purpose: str = "register", *, settle: bool = True) -> tuple[str, str]:
        response = test_client.get("/api/v1/auth/captcha", params={"purpose": purpose})
        assert response.status_code == 200, response.text
        challenge_id = response.json()["challengeId"]
        answer = get_captcha_provider().debug_answer(challenge_id)
        assert answer, "the test-only answer table is empty — is `_reset_security_state` active?"
        if settle:
            override = clock._override  # noqa: SLF001 - the fixture owns the clock
            if isinstance(override, FrozenClock):
                override.advance(seconds=2)
        return challenge_id, answer

    return _solve


@pytest.fixture()
def instrument(session: Session) -> Instrument:
    row = Instrument(
        id="CN:600519.SH",
        symbol="600519.SH",
        name="贵州茅台",
        market="CN",
        exchange="SSE",
        currency="CNY",
        sector="食品饮料",
        tz="Asia/Shanghai",
        created_at="2026-02-10T00:00:00Z",
        updated_at="2026-02-10T00:00:00Z",
    )
    session.add(row)
    session.commit()
    return row


@pytest.fixture()
def fixed_now() -> datetime:
    return datetime(2026, 2, 10, 1, 0, 0, tzinfo=UTC)


@pytest.fixture()
def snapshot_payload() -> dict:
    """A compact but complete §8.4 snapshot, matching what `build_snapshot` emits."""
    return {
        "instrument": {
            "symbol": "600519.SH",
            "name": "贵州茅台",
            "market": "CN",
            "currency": "CNY",
            "sector": "食品饮料",
            "tz": "Asia/Shanghai",
        },
        "asOf": "2026-02-10T01:00:00Z",
        "quote": {"last": 1672.0, "changePct": 1.24, "prevClose": 1651.5, "volume": 3120000},
        "performance": {
            "ret1w": 2.1,
            "ret1m": -3.4,
            "ret3m": 6.8,
            "ret1y": 12.3,
            "maxDrawdown1y": -18.2,
            "volAnnualized": 24.6,
        },
        "valuation": {"peTtm": 24.1, "pePercentile3y": 31.0, "pb": 7.2, "dividendYield": 2.1, "marketCap": 2.1e12},
        "financials": [
            {
                "period": "2025Q3",
                "revenue": 123456000000.0,
                "revenueYoY": 15.2,
                "netProfit": 60800000000.0,
                "netProfitYoY": 16.1,
                "ocf": 58200000000.0,
                "grossMargin": 91.3,
            }
        ],
        "technicals": {"ma5": 1650.2, "ma20": 1622.7, "ma60": 1598.4, "rsi14": 56.2, "macd": 12.4},
        "peers": [{"symbol": "000858.SZ", "name": "五粮液", "peTtm": 18.2, "pb": 4.1, "revenueYoY": 8.1}],
        "sources": [
            {"id": "S1", "title": "行情与估值快照", "publisher": "akshare", "publishedAt": "2026-02-10"},
            {"id": "S2", "title": "2025 年三季报", "publisher": "上交所", "publishedAt": "2025-10-28"},
        ],
        "dataQuality": {
            "source": "synthetic",
            "barsCount": 730,
            "lastBarTs": 1770681600,
            "stale": False,
            "warnings": [],
        },
    }
