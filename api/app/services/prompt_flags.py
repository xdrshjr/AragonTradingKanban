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
