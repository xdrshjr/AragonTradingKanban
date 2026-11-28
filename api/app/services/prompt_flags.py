"""Template switches for the depth sections (spec §9.3, review RV-3).

One gate decides "eight sections or five": whether the frozen snapshot carries a
`quant` pack at all (any `status`). `snapshot.render_prompt` forwards these flags
to `research_task.md.j2`; when they are all false the rendered prompt is
byte-identical to the pre-depth one.
"""

from __future__ import annotations

from typing import Any

QUANT_VERSION = "quant/v1"
NEWS_VERSION = "news/v1"


def _pack(snapshot: dict[str, Any], key: str) -> dict[str, Any]:
    value = snapshot.get(key)
    return value if isinstance(value, dict) else {}


def depth_flags(snapshot: dict[str, Any]) -> dict[str, bool]:
    """`has_depth` ⇔ the quant pack exists; the two data flags need usable content."""
    quant, news = _pack(snapshot, "quant"), _pack(snapshot, "news")
    has_depth = quant.get("version") == QUANT_VERSION
    return {
        "has_quant_pack": has_depth and quant.get("status") != "unavailable",
        "has_news": has_depth and news.get("version") == NEWS_VERSION and news.get("status") != "unavailable",
        "has_depth": has_depth,
    }


def depth_level(snapshot: dict[str, Any]) -> int:
    """★本轮：模板要用的 0/1/2 档位。

    与校验侧共用同一个判据（`report_evidence.common.snapshot_depth_level`）：
    两处各写一份"这次是几章"的规则，必然在某次改动后分叉，而分叉的表现是
    「提示词让模型写 12 章、校验按 8 章收」——静默丢 4 章。
    """
    from ..services.report_evidence.common import snapshot_depth_level

    return snapshot_depth_level(snapshot)
