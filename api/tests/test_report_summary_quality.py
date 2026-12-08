"""`report_service.summarize()` 必须把 `quality` **整块**透传到响应（E-9 / 评审 R-04）。

为什么这条守卫非有不可：这段代码曾经是**手写白名单**，只搬 8 个键，于是
`cost` / `prompt` 整整丢过两个版本，`clamp` / `salvage` / `workflow` / `depthLevel` /
`professionalCoverage` 至今没到过前端（`DepthBadge` / `CoverageBadge` / `SalvageNotice` /
`WorkflowMeta` 四个组件因此在线上永不渲染）。本轮新增的 `degradeReasons` 若照旧，
会在 **pydantic 之前**被静默吞掉 —— 这是同一个坑的第四次出现。

两条用例：

1. **每一个 `ReportQuality` 字段都必须活着到达响应**：键集合由
   `len(ReportQuality.model_fields)` **派生**（不写死数字，评审 R-12），
   逐键填哨兵值再比对输出。
2. **透传不得改写 payload 里已有的键**（评审 R-04）：`quality_json` 里存的
   `groundedRatio` 是 `round(ratio, 4)` 的真值（0.9983）；用列上的
   `0.9983000001` 覆盖它，会让前端的"唯一取整实现"重新去算一个脏输入。
"""

from __future__ import annotations

import copy
import json
from typing import Any

import pytest

from app.models import Report
from app.schemas.report import ReportQuality
from app.services import report_service

#: 每个字段的哨兵值。子模型用「只有一个必填键」的最小合法载荷，标量用显眼的值。
SENTINELS: dict[str, Any] = {
    "groundedRatio": 0.9983,
    "missingSections": ["valuation"],
    "prunedBlocks": 2,
    "ungroundedCount": 1,
    "source": "aragon",
    "grounding": {
        "factClaims": 602,
        "factMissing": 1,
        "totalMissing": 1,
        "projectionClaims": 0,
        "derivedClaims": 0,
        "identifierClaims": 0,
        "skipped": None,
        "samples": [],
        "rules": "claims-v3",
    },
    "engine": {"fingerprint": "fp-sentinel"},
    "cost": {"source": "reported", "reportedUsd": 0.21},
    "prompt": {"version": 14, "sha1": "abc123", "bytes": 1024},
    "salvage": {"used": True, "how": "json"},
    "clamp": {"count": 1, "fields": ["summary"]},
    "workflow": {"templateName": "内置研究流程", "hash": "wf-sentinel"},
    "quant": {"version": "quant-v1", "status": "ok"},
    "depthLevel": 2,
    "professionalCoverage": {
        "sectionsExpected": 12,
        "sectionsPresent": 11,
        "missing": ["flows"],
        "blocksExpected": 24,
        "blocksPresent": 22,
        "score": 0.9167,
    },
    "degradeReasons": ["clamped_fields"],
}


def _make(session, instrument, sample, *, quality: dict[str, Any]) -> Report:
    doc = copy.deepcopy(sample)
    return report_service.create_version(
        session, instrument, doc, status="degraded", quality=quality
    )


def test_sentinels_cover_every_declared_field() -> None:
    """哨兵表必须覆盖**全部**声明字段。

    这条先红时，正确的动作是给新字段补哨兵，而不是把断言放宽 ——
    否则新字段会"合法地"缺席，又变成一次静默丢失。
    """
    declared = set(ReportQuality.model_fields)
    assert set(SENTINELS) == declared, declared - set(SENTINELS) or set(SENTINELS) - declared


def test_summarize_keeps_every_quality_key(session, instrument, sample_report) -> None:
    """`len(ReportQuality.model_fields)` 个键全部填上 ⇒ 输出里一个不少（守 E-9）。"""
    declared = ReportQuality.model_fields
    assert len(SENTINELS) == len(declared), (len(SENTINELS), len(declared))

    report = _make(session, instrument, sample_report, quality=dict(SENTINELS))
    summary = report_service.summarize(report)
    dumped = summary.quality.model_dump()

    missing = [key for key in declared if key not in dumped]
    assert missing == [], f"这些键在 summarize() 里被吞掉了：{missing}"

    for key, sentinel in SENTINELS.items():
        if isinstance(sentinel, dict):
            produced = dumped[key]
            assert produced is not None, f"{key} 变成了 None"
            for inner, value in sentinel.items():
                assert produced[inner] == value, (key, inner, produced[inner], value)
        elif key == "degradeReasons":
            assert dumped[key] == sentinel
        else:
            assert dumped[key] == sentinel, (key, dumped[key], sentinel)


def test_summarize_does_not_round_the_stored_ratio(session, instrument, sample_report) -> None:
    """payload 里已有的 `groundedRatio` **不许**被列值覆盖（守评审 R-04）。

    `quality_json["groundedRatio"]` 是 `round(ratio, 4)` 的真值；列上的
    `0.9983000001` 是未取整的浮点。若用列值覆盖，前端算出的 `99.8%` 会先被弄脏一次。
    """
    stored = {"groundedRatio": 0.9983, "missingSections": [], "prunedBlocks": 0, "source": "aragon"}
    doc = copy.deepcopy(sample_report)
    report = report_service.create_version(
        session, instrument, doc, status="degraded", quality=stored
    )
    # 直接改列值来模拟"列与 payload 精度不一致"（落库时两者来自同一个 ratio，
    # 但历史行与后面的迁移都可能让它们不同步 —— 这正是 R-04 要防的形态）。
    report.grounded_ratio = 0.9983000001
    session.flush()

    summary = report_service.summarize(report)

    assert summary.quality.groundedRatio == 0.9983
    assert summary.quality.groundedRatio != report.grounded_ratio


def test_summarize_falls_back_to_the_column_when_payload_is_empty(
    session, instrument, sample_report
) -> None:
    """payload 没有 `groundedRatio` 时**才**用列值兜底（`setdefault` 的语义）。"""
    report = _make(session, instrument, sample_report, quality=None)
    report.grounded_ratio = 0.75
    session.flush()

    summary = report_service.summarize(report)

    assert summary.quality.groundedRatio == 0.75


def test_summarize_survives_explicit_nulls_in_stored_quality(
    session, instrument, sample_report
) -> None:
    """历史行里显式的 `null` 不能让读路径 500（★评审补丁）。

    换机械透传之前，白名单对 `missingSections` / `prunedBlocks` / `ungroundedCount`
    都用了 `or <默认值>`，于是 `{"missingSections": null}` 被静默吃掉。透传之后
    每个键都会交给 pydantic，`None` 会变成 `ValidationError` —— 也就是说，
    **一条老报告就足以把 `GET /reports` 整条列表打成 500**。

    这里同时钉住两件事：不抛错，且不可为空的键回落到模型默认值。
    """
    stored = {
        "groundedRatio": 0.9,
        "missingSections": None,
        "prunedBlocks": None,
        "ungroundedCount": None,
        "source": None,
        "degradeReasons": None,
    }
    report = _make(session, instrument, sample_report, quality=stored)

    summary = report_service.summarize(report)

    assert summary.quality.missingSections == []
    assert summary.quality.prunedBlocks == 0
    assert summary.quality.ungroundedCount == 0
    assert summary.quality.source == "aragon"
    assert summary.quality.groundedRatio == 0.9
    assert summary.quality.degradeReasons is None


@pytest.mark.parametrize("reason", ["clamped_fields", "grounding_below_threshold"])
def test_summarize_carries_degrade_reasons(
    session, instrument, sample_report, reason: str
) -> None:
    """本轮新增的键必须真的到得了前端（这是缺陷 3 的整条链路终点）。"""
    quality = {"groundedRatio": 1.0, "missingSections": [], "prunedBlocks": 0,
               "source": "aragon", "degradeReasons": [reason]}
    report = _make(session, instrument, sample_report, quality=quality)

    summary = report_service.summarize(report)

    assert summary.quality.degradeReasons == [reason]
    # 序列化后也得在（前端读的是 JSON，不是 pydantic 对象）。
    assert json.loads(summary.quality.model_dump_json())["degradeReasons"] == [reason]
