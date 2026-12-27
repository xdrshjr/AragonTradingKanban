"""WP-quality 验收：校准层映射 / 受限漂移 / 机构级数据域并行（① ~ ④）。

这些用例钉住的是本轮修复点的**可判定判据**，而不是实现细节：

1. 校准层文字由 `forecast.CALIB_LEVELS` 与 `cover95/80/50` 的映射生成，
   53.3% 的 80% 覆盖绝不会被写成 95% 覆盖，且新口径出现 95% 层；
2. `build_forecast(drift=...)` 默认 `0.0`（逐字节确定、`pUp` 仍近 50%），
   非零漂移被 `DRIFT_CAP` 封顶并让 `pUp` 明显偏离 50%，同时在 `note` 标注非承诺；
3. 运行期先算 fusion 再按 `fusion.score` 推导受限漂移，两次调用逐字节一致；
4. 机构级三域并行、每域独立 `SessionLocal` 与独立超时，`report_pro_timeout_sec`
   默认 25；有 professional 载荷时 `snapshot_depth_level == 2` 且 12 章含 outlook。

⑤ ~ ⑧（RV-1 只标不改、边界与异常路径、返工护栏、跨模块边界）在
`test_quality_v2_boundaries.py`；共用常量/助手/补丁在 `quality_v2_support.py`。
（本文件原与后者合计 878 行，越过 `CLAUDE.md` §二 的 800 行阈值，本轮按职责拆分。）
"""

from __future__ import annotations

import json
import time
from typing import Any

import pytest
from quality_v2_support import INSTRUMENT, VERSION, _closes, _forecast, _pack, stub_technical_patch
from quant_pack_fixtures import SNAPSHOT, stub_technical, synthetic_bars

from app.config import get_settings
from app.services import depth_runtime
from app.services.quant import forecast as F
from app.services.quant import runtime as runtime_mod
from app.services.quant.render_md import _calibration_part
from app.services.report_evidence import common, sections


@pytest.fixture()
def stubbed(monkeypatch):
    """把技术面的加载换成桩（`quality_v2_support.stub_technical_patch` 的唯一实现）。"""
    stub_technical_patch(monkeypatch)


# ── ① 校准层映射（95→cover95 / 80→cover80 / 50→cover50）─────────────────────


def test_calib_levels_map_one_to_one_to_cover_fields():
    """契约：`CALIB_LEVELS=(95,80,50)` 与 `cover95/cover80/cover50` 一一对应。"""
    assert F.CALIB_LEVELS == (95, 80, 50)
    assert F.CALIB_LAYER_KEYS == ("cover95", "cover80", "cover50")
    assert F.CALIB_COVER_KEYS == {95: "cover95", 80: "cover80", 50: "cover50"}
    layers = F.calib_layers(list(F.CALIB_LEVELS))
    assert [(row["level"], row["coverKey"]) for row in layers] == [
        (95, "cover95"), (80, "cover80"), (50, "cover50"),
    ]
    assert "P2.5" in layers[0]["interval"] and "P97.5" in layers[0]["interval"]


def test_calib_layers_never_invents_the_95_layer_for_legacy_facts():
    """老报告 / 旧夹具只有 80/50 两层：不许给它们补一个从未被检验的 95% 层。"""
    assert [row["level"] for row in F.calib_layers(None)] == [80, 50]
    assert [row["level"] for row in F.calib_layers([80, 50])] == [80, 50]
    assert [row["level"] for row in F.calib_layers([95, 80, 50])] == [95, 80, 50]


def test_render_md_maps_each_layer_to_its_own_cover_field_and_shows_95():
    """quant.md 的 95/80/50 三层各自取自己的覆盖率，绝不把 cover80 标成 95%。"""
    facts = {
        "calibration": {
            "status": "ok", "h": 21, "origins": 48, "levels": [95, 80, 50],
            "cover95": 97.9, "cover80": 53.3, "cover50": 30.0,
            "verdict": "narrow", "text": "区间偏窄（低估风险）",
        }
    }
    line = "\n".join(_calibration_part(facts))
    assert "95% 区间覆盖 97.9%" in line
    assert "80% 区间覆盖 53.3%" in line
    assert "50% 区间覆盖 30.0%" in line
    assert "95% 区间覆盖 53.3%" not in line
    assert "80% 区间覆盖 97.9%" not in line


def test_render_md_legacy_calibration_keeps_two_layers():
    facts = {
        "calibration": {
            "status": "ok", "h": 21, "origins": 48, "cover80": 77.0, "cover50": 52.0,
            "verdict": "well", "text": "校准良好",
        }
    }
    line = "\n".join(_calibration_part(facts))
    assert "80% 区间覆盖 77.0%" in line and "50% 区间覆盖 52.0%" in line
    assert "95% 区间覆盖" not in line


def test_calibrate_labels_53_3_cover80_as_narrow_and_not_as_95():
    """acceptance：cover80=53.3 时 `calibrate().verdict == 'narrow'` 且文案为区间偏窄。"""
    assert F._verdict(53.3) == ("narrow", "区间偏窄（低估风险）")

    # 用 _origin_hits 的桩驱动真实 calibrate()：48 个起点里 95% 层全中、80% 层中一半
    # （cover80=50.0 < 65 ⇒ narrow）、50% 层全不中。三层共用同一循环，各自计数独立。
    origins = F.calibration_origins(742)
    assert len(origins) == 48
    hits = iter(
        [[True, True, False]] * 24  # 95 内、80 内、50 外
        + [[True, False, False]] * 24  # 95 内、80 外、50 外
    )

    def fake_hits(closes, origin, seed):
        return next(hits)

    original = F._origin_hits
    F._origin_hits = fake_hits  # type: ignore[assignment]
    try:
        result = F.calibrate(_closes(742), symbol="600519", last_date="2026-11-24", version=VERSION)
    finally:
        F._origin_hits = original  # type: ignore[assignment]
    assert result["status"] == "ok"
    assert result["levels"] == [95, 80, 50]
    assert [row["level"] for row in result["layers"]] == [95, 80, 50]
    assert result["cover95"] == 100.0
    assert result["cover80"] == 50.0
    assert result["cover50"] == 0.0
    assert result["verdict"] == "narrow"
    assert result["text"] == "区间偏窄（低估风险）"
    # 渲染层按映射取数：53.3% 这种值只会挂在它自己的 80% 层上
    line = "\n".join(_calibration_part({"calibration": {**result, "cover80": 53.3}}))
    assert "80% 区间覆盖 53.3%" in line and "95% 区间覆盖 53.3%" not in line


def test_calibrate_through_the_public_entry_turns_53_3_into_narrow():
    """acceptance 原句：**cover80 = 53.3** 时 `calibrate().verdict == 'narrow'` 且文案为区间偏窄。

    48 个起点按步长 10 凑不出 53.3%，但 15 个起点恰好能：8/15 = 53.3%。这里走真实
    `calibrate()` 入口（只桩掉 `_origin_hits` 这一个 IO 层常量），把「判读—渲染」两段
    串起来：verdict 是 narrow，且 quant.md 的 80% 行写的就是 53.3、95% 行绝不借它。
    """
    closes = _closes(412)
    origins = F.calibration_origins(min(len(closes), F.MAX_WINDOW))
    assert len(origins) == 15
    hits = iter([[True, True, False]] * 8 + [[True, False, False]] * 7)

    original = F._origin_hits
    F._origin_hits = lambda *_a, **_k: next(hits)  # type: ignore[assignment]
    try:
        result = F.calibrate(closes, symbol="600519", last_date="2026-11-24", version=VERSION)
    finally:
        F._origin_hits = original  # type: ignore[assignment]
    assert result["status"] == "ok" and result["origins"] == 15
    assert result["cover80"] == 53.3
    assert result["verdict"] == "narrow"
    assert result["text"] == "区间偏窄（低估风险）"
    line = "\n".join(_calibration_part({"calibration": result}))
    assert "80% 区间覆盖 53.3%" in line
    assert "95% 区间覆盖 53.3%" not in line
    assert "95% 区间覆盖 100.0%" in line  # 95 层自己的数字（15/15）


def test_calibrate_output_carries_layers_so_render_md_can_trace_them():
    result = F.calibrate(_closes(742), symbol="600519", last_date="2026-11-24", version=VERSION)
    assert result["status"] == "ok"
    assert result["cover95"] is not None and result["cover95"] >= result["cover80"] >= result["cover50"]
    line = "\n".join(_calibration_part({"calibration": result}))
    assert f"95% 区间覆盖 {result['cover95']:.1f}%" in line
    assert f"80% 区间覆盖 {result['cover80']:.1f}%" in line
    assert f"50% 区间覆盖 {result['cover50']:.1f}%" in line


# ── ② build_forecast 的可选 drift（默认 0.0，确定性不变）────────────────────


def test_drift_defaults_to_zero_and_keeps_neutral_result_byte_identical():
    closes = _closes()
    default = _forecast(closes, paths=800)
    zero = _forecast(closes, paths=800, drift=0.0)
    assert json.dumps(default, sort_keys=True) == json.dumps(zero, sort_keys=True)
    assert "note" not in default["forecast"] and "drift" not in default["forecast"]
    for row in default["forecast"]["horizons"]:
        assert abs(row["pUp"] - 50.0) < 8.0
    assert default["forecast"]["driftWarning"] is False


def test_nonzero_drift_moves_pUp_away_from_fifty_and_is_deterministic():
    closes = _closes()
    up = _forecast(closes, paths=1000, drift=F.DRIFT_CAP)
    down = _forecast(closes, paths=1000, drift=-F.DRIFT_CAP)
    neutral = _forecast(closes, paths=1000)
    assert up["forecast"]["drift"] == F.DRIFT_CAP
    assert down["forecast"]["drift"] == -F.DRIFT_CAP
    assert up["forecast"]["horizons"][-1]["pUp"] > neutral["forecast"]["horizons"][-1]["pUp"] + 10.0
    assert down["forecast"]["horizons"][-1]["pUp"] < neutral["forecast"]["horizons"][-1]["pUp"] - 10.0
    # 同一输入两次调用逐字节一致（内容去重的前提）
    again = _forecast(closes, paths=1000, drift=F.DRIFT_CAP)
    assert json.dumps(up, sort_keys=True) == json.dumps(again, sort_keys=True)


def test_nonzero_drift_writes_a_non_commitment_note_and_keeps_rv1():
    result = _forecast(_closes(), paths=300, drift=0.10)
    facts = result["forecast"]
    assert facts["note"] == F.DRIFT_NOTE
    assert "非承诺" in facts["note"]
    assert "不改写" in facts["note"]
    # 漂移是“分布定位”，不是方向承诺：不得把 drift 写成保证或目标价
    assert not any(word in facts["note"] for word in ("必涨", "稳赚", "保证"))


def test_drift_is_clamped_to_the_cap():
    closes = _closes()
    huge = _forecast(closes, paths=500, drift=99.0)
    assert huge["forecast"]["drift"] == F.DRIFT_CAP
    neg = _forecast(closes, paths=500, drift=-99.0)
    assert neg["forecast"]["drift"] == -F.DRIFT_CAP
    # 非数值/NaN 一律按中性处理，绝不把分布推飞
    for bad in (float("nan"), float("inf"), "0.2", None, True):
        assert F._clamp_drift(bad) == 0.0


def test_drift_warning_checks_deviation_from_the_declared_drift():
    """守卫测的是「实现有没有多推/少推」，不是把已声明的漂移当 bug。"""
    result = _forecast(_closes(), paths=1500, drift=0.25)
    assert result["forecast"]["driftWarning"] is False
    row = result["forecast"]["horizons"][-1]
    assert row["p50"] > result["forecast"]["s0"]  # 正漂移把中位推到现价之上


# ── ③ 运行期由 fusion.score 推导受限漂移 ────────────────────────────────────


def test_drift_from_score_is_bounded_and_requires_coverage():
    assert F.drift_from_score(None, 100.0) == 0.0
    assert F.drift_from_score(0.0, 100.0) == 0.0
    assert F.drift_from_score(1.0, 80.0) == 0.125
    assert F.drift_from_score(-1.0, 80.0) == -0.125
    assert F.drift_from_score(100.0, 100.0) == F.DRIFT_CAP
    assert F.drift_from_score(-100.0, 100.0) == -F.DRIFT_CAP
    assert abs(F.drift_from_score(1.5, 100.0)) <= F.DRIFT_CAP
    assert F.drift_from_score(1.0, 10.0) == 0.0  # 覆盖不足 ⇒ 中性
    assert F.drift_from_score(float("nan"), 100.0) == 0.0
    assert F.drift_from_score(1.0, None) == 0.125


def test_runtime_derives_drift_from_fusion_score_and_records_the_note(stubbed):
    pack = _pack()
    facts = pack["facts"]
    fusion, forecast = facts["fusion"], facts["forecast"]
    expected = F.drift_from_score(fusion["score"], fusion["coverage"])
    assert expected != 0.0
    assert forecast["drift"] == expected
    assert abs(forecast["drift"]) <= F.DRIFT_CAP
    assert forecast["note"] == F.DRIFT_NOTE
    assert "非承诺" in forecast["note"]
    assert forecast["horizons"][-1]["pUp"] > 55.0  # 不再是 47–50% 的恒定值


def test_runtime_pack_is_byte_identical_across_two_calls_with_drift(stubbed):
    first, second = _pack(paths=300), _pack(paths=300)
    assert runtime_mod_quant_json(first) == runtime_mod_quant_json(second)
    from app.services.quant import render_quant_md

    assert render_quant_md(first) == render_quant_md(second)


def runtime_mod_quant_json(pack: dict) -> str:
    from app.services.quant import quant_json

    return quant_json(pack)


def test_quant_json_is_single_line_compact_and_round_trips(stubbed):
    """`quant.json` 的形态是契约的一部分：紧凑单行、仍 ≤ 48 KB、`json.loads` 回读相等。

    `render_md.quant_json` 换成 `separators=(",", ":")` 曾是一处**未被任何用例钉住**的
    序列化变更（`tests/test_quant_pack.py` 只断言体积与确定性）。这里把形态本身钉住：
    直接比对紧凑序列化的逐字节结果（而不是搜 `", "` —— 那会命中正文串里的
    `[117.14, 136.80]` 造成假红），并断言回读相等与体积上限。
    """
    pack = _pack(paths=300)
    text = runtime_mod_quant_json(pack)
    assert "\n" not in text
    assert text == json.dumps(pack, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    assert len(text.encode("utf-8")) <= 48 * 1024
    assert json.loads(text) == json.loads(json.dumps(pack, allow_nan=False))


def test_runtime_without_fusion_score_falls_back_to_neutral_forecast(monkeypatch):
    """融合没有可用维度（score 为 None）⇒ drift=0、无 note，行为与现状一致。"""
    monkeypatch.setattr(runtime_mod, "_load_technical", lambda: stub_technical)
    neutral = {
        "dims": [], "score": None, "coverage": 0.0, "dispersion": None,
        "lean": "watch", "suggestedConviction": 1,
    }
    monkeypatch.setattr(runtime_mod.fusion_mod, "build_fusion", lambda *a, **k: dict(neutral))
    pack = runtime_mod.build_quant_pack(
        instrument=INSTRUMENT, bars=synthetic_bars(742, 0), snapshot=SNAPSHOT,
        news=None, prior_ledgers=None, paths=300,
    )
    forecast = pack["facts"]["forecast"]
    assert pack["facts"]["fusion"]["score"] is None
    assert "drift" not in forecast and "note" not in forecast
    for row in forecast["horizons"]:
        assert abs(row["pUp"] - 50.0) < 8.0


def test_quant_md_drift_line_uses_the_note_and_no_new_numbers(stubbed):
    from app.services import numeric_claims
    from app.services.quant import render_quant_md

    pack = _pack()
    text = render_quant_md(pack)
    assert F.DRIFT_NOTE in text
    # 同一份 quant.md 里不得再出现「中性漂移」：第 5 段、目标空间对照段与假设段
    # 出自同一批带漂移的模拟路径，两套口径并列就是互相矛盾。
    assert "中性漂移" not in text
    corpus = numeric_claims.snapshot_number_corpus({"quant": pack, "instrument": INSTRUMENT})
    missing = [
        token for token in numeric_claims.numbers_in_text(text)
        if (key := numeric_claims.canonical_number(token)) and key not in corpus and key.lstrip("-") not in corpus
    ]
    assert missing == []


# ── ④ 机构级三域并行 / 每域独立会话 / 独立超时 / 默认 25s ──────────────────


class _RecordingSession:
    """测试替身：只记录「被谁开关过」。这不是生产占位——生产会话在 `_with_own_session`
    里由 `app.db.SessionLocal` 真建真关；这里替代 `SessionLocal` 才能断言「每域拿到的
    是不同对象且都被 `close()` 了」（真实 ORM 会话跨线程会抛
    `Instance is not bound to a Session`，拿不到这个判定）。
    """

    def __init__(self, tag: str) -> None:
        self.tag = tag
        self.closed = False
        self.closed_on: str | None = None

    def close(self) -> None:
        import threading

        self.closed = True
        self.closed_on = threading.current_thread().name


@pytest.fixture()
def fake_sessions(monkeypatch) -> list[_RecordingSession]:
    """把 `SessionLocal` 换成 `_RecordingSession` 工厂；返回按创建顺序排好的清单。"""
    import app.db as db_pkg

    created: list[_RecordingSession] = []

    def factory() -> _RecordingSession:
        session = _RecordingSession(f"s{len(created)}")
        created.append(session)
        return session

    monkeypatch.setattr(db_pkg, "SessionLocal", factory)
    return created


def test_report_pro_timeout_defaults_to_25_and_is_bounded():
    field = get_settings().model_fields["report_pro_timeout_sec"]
    assert field.default == 25
    assert get_settings().report_pro_timeout_sec in range(1, 121)


def test_three_domains_run_in_parallel_with_their_own_sessions(fake_sessions):
    created = fake_sessions
    threads: list[str] = []

    seen: dict[str, Any] = {}

    def slow(name: str, delay: float):
        def run(session):
            import threading

            threads.append(threading.current_thread().name)
            seen[name] = session
            time.sleep(delay)
            return {name: {"ok": True}, **({"sentiment": None, "rotation": None} if name == "flows" else {})}

        return run

    loaders = {
        "flows": slow("flows", 0.30),
        "peers": slow("peers", 0.30),
        "macro": slow("macro", 0.30),
    }
    started = time.perf_counter()
    results = depth_runtime._run_domains(loaders, symbol="600519.SH", budget=3.0)
    elapsed = time.perf_counter() - started
    assert elapsed < 0.75, f"三域看起来是串行跑的（{elapsed:.2f}s ≥ 3×0.30s）"
    assert all(results[name] for name in ("flows", "peers", "macro"))
    # 每域独立会话：三个不同的对象，且都在**各自的线程**里按时关闭
    assert len(created) == 3 and len({id(s) for s in created}) == 3
    assert all(session.closed for session in created)
    assert len({session.closed_on for session in created}) == 3
    assert seen["flows"] is not seen["peers"] is not seen["macro"]
    assert len({name for name in threads if name != "MainThread"}) >= 2 or len(set(threads)) >= 2


def test_one_slow_domain_times_out_alone_and_others_still_succeed(fake_sessions):
    def slow(_session):
        time.sleep(1.5)
        return {"flows": {"ok": True}, "sentiment": None, "rotation": None}

    def fast(session):
        return {"peers": {"available": False}, "macro": {"available": False}}

    loaders = {"flows": slow, "peers": fast, "macro": fast}
    started = time.perf_counter()
    results = depth_runtime._run_domains(loaders, symbol="600519.SH", budget=0.6)
    elapsed = time.perf_counter() - started
    assert results["flows"] is None  # 超时只让这一域降级
    assert results["peers"] and results["macro"]
    assert elapsed < 1.4, f"超时没有按单域预算收敛（{elapsed:.2f}s）"
    # 阻塞的线程仍在跑，但它那一域已经降级；会话仍会被 `_with_own_session` 关掉。
    deadline = time.perf_counter() + 2.5
    while time.perf_counter() < deadline and not all(s.closed for s in fake_sessions):
        time.sleep(0.05)
    assert all(session.closed for session in fake_sessions)


def test_domain_exception_is_isolated_and_payload_still_has_all_keys(fake_sessions):
    def boom(_session):
        raise RuntimeError("上游炸了")

    def ok(session):
        return {"macro": {"available": True}}

    payload = depth_runtime._run_domains({"flows": boom, "peers": boom, "macro": ok}, symbol="600519.SH", budget=2.0)
    assert payload["flows"] is None and payload["peers"] is None
    assert payload["macro"] == {"macro": {"available": True}}
    # 抛异常的域也必须把自己的会话关掉（`_with_own_session` 的 finally）。
    assert all(session.closed for session in fake_sessions)


def test_build_professional_payload_returns_all_keys_even_when_domains_fail(fake_sessions, monkeypatch):
    monkeypatch.setattr(depth_runtime, "_network_data_allowed", lambda: True)

    from app.services import flow as flow_pkg
    from app.services import fundamentals as fund_pkg
    from app.services import macro as macro_pkg

    monkeypatch.setattr(flow_pkg, "build_flows", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("x")))
    monkeypatch.setattr(fund_pkg, "build_fundamentals", lambda *a, **k: {"peers": None})
    monkeypatch.setattr(macro_pkg, "build_macro_context", lambda *a, **k: {"available": False, "reason": ""})

    class InstrumentStub:
        symbol = "600519.SH"
        market = "CN"
        sector = "食品饮料"

    payload = depth_runtime.build_professional_payload(
        InstrumentStub(), SNAPSHOT, synthetic_bars(120, 0), None,
    )
    assert isinstance(payload, dict)
    for key in ("flows", "sentiment", "rotation", "peers", "macro"):
        assert key in payload, key
    assert payload["enable_flows"] is True and payload["enable_peers"] is True and payload["enable_macro"] is True


def test_professional_payload_marks_depth_level_two_and_twelve_sections_with_outlook():
    snapshot: dict[str, Any] = {
        "asOf": "2026-11-28T15:00:00+08:00",
        "instrument": {"market": "CN", "symbol": "600519.SH", "name": "贵州茅台"},
        "sources": [],
        "quote": {"last": 100.0},
        "quant": {"version": "quant/v1", "status": "ok", "facts": {}},
        "professional": {
            "flows": {"available": False, "reason": "未取到"},
            "sentiment": None,
            "rotation": None,
            "peers": None,
            "macro": {"available": False, "reason": "样本不足"},
            "enable_flows": True,
            "enable_peers": True,
            "enable_macro": True,
        },
    }
    assert common.snapshot_depth_level(snapshot) == 2
    doc: dict[str, Any] = {
        "sections": [{"id": "thesis", "title": "t", "blocks": []}],
        "rating": {"stance": "hold"},
        "summary": "",
    }
    sections.ensure_sections(doc, depth_level=2)
    ids = [section["id"] for section in doc["sections"]]
    assert len(ids) == 12
    assert "outlook" in ids
    assert set(ids) >= {"macro", "peers", "flows", "disclosure"}


def test_snapshot_depth_level_stays_one_without_professional_payload():
    snapshot = {"quant": {"version": "quant/v1", "status": "ok", "facts": {}}}
    assert common.snapshot_depth_level(snapshot) == 1
