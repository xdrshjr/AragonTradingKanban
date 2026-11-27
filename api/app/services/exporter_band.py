"""`chart.kind = "band"` 的导出降级：内联 SVG（带状多边形 + 折线），不依赖脚本（spec §4.4 / §11.5）。

约定见 `docs/plans/research-report-depth/spec.md` §4.4：series 按名称取用
（`历史收盘` / `P5` / `P25` / `P50` / `P75` / `P95`），历史段 `P*` 为 `null`，未来段 `历史收盘` 为 `null`。
"""

from __future__ import annotations

import html
from typing import Any

WIDTH, HEIGHT = 640, 260
PAD = {"top": 28, "right": 16, "bottom": 34, "left": 56}
BAND_NAMES = ("P5", "P25", "P50", "P75", "P95")


def _by_name(chart: dict[str, Any]) -> dict[str, list[Any]]:
    return {str(s.get("name")): list(s.get("data") or []) for s in chart.get("series") or []}


def _polygon(upper: list[Any], lower: list[Any], x_at: Any, y_at: Any) -> str:
    idx = [i for i in range(min(len(upper), len(lower))) if upper[i] is not None and lower[i] is not None]
    if len(idx) < 2:
        return ""
    forward = [f"{x_at(i):.1f},{y_at(float(upper[i])):.1f}" for i in idx]
    backward = [f"{x_at(i):.1f},{y_at(float(lower[i])):.1f}" for i in reversed(idx)]
    return " ".join(forward + backward)


def _polyline(data: list[Any], x_at: Any, y_at: Any) -> str:
    points = [f"{x_at(i):.1f},{y_at(float(v)):.1f}" for i, v in enumerate(data) if v is not None]
    return " ".join(points)


def render_band_svg(chart: dict[str, Any]) -> str:
    """价格扇形图：P5–P95 浅带、P25–P75 深带、P50 与历史收盘实线。无可用数据时给一句说明。"""
    title = html.escape(str(chart.get("title") or ""), quote=True)
    named = _by_name(chart)
    labels = [str(x) for x in (chart.get("xAxis") or {}).get("labels") or []]
    values = [float(v) for data in named.values() for v in data if v is not None]
    length = max((len(data) for data in named.values()), default=0)
    if not values or length < 2:
        return f'<p class="chart-empty">图表「{title}」没有可用数据。</p>'
    low, high = min(values), max(values)
    span = (high - low) or 1.0
    low, high = low - span * 0.08, high + span * 0.08
    plot_w, plot_h = WIDTH - PAD["left"] - PAD["right"], HEIGHT - PAD["top"] - PAD["bottom"]

    def x_at(i: int) -> float:
        return PAD["left"] + plot_w * i / (length - 1)

    def y_at(v: float) -> float:
        return PAD["top"] + plot_h * (1 - (v - low) / (high - low))

    parts = [
        f'<svg class="chart" viewBox="0 0 {WIDTH} {HEIGHT}" role="img" aria-label="{title}" xmlns="http://www.w3.org/2000/svg">'
    ]
    for tick in range(5):
        value = low + (high - low) * tick / 4
        y = y_at(value)
        parts.append(
            f'<line x1="{PAD["left"]}" y1="{y:.1f}" x2="{WIDTH - PAD["right"]}" y2="{y:.1f}" stroke="rgba(255,255,255,0.08)"/>'  # noqa: E501
        )
        parts.append(
            f'<text x="{PAD["left"] - 8}" y="{y + 4:.1f}" text-anchor="end" fill="#8a9099" font-size="10">{value:,.0f}</text>'  # noqa: E501
        )
    for index in range(0, length, max(1, length // 6)):
        label = html.escape(labels[index][:8] if index < len(labels) else str(index + 1))
        parts.append(
            f'<text x="{x_at(index):.1f}" y="{HEIGHT - 12}" text-anchor="middle" fill="#8a9099" font-size="10">{label}</text>'  # noqa: E501
        )
    for upper, lower, opacity in (("P95", "P5", "0.14"), ("P75", "P25", "0.28")):
        points = _polygon(named.get(upper, []), named.get(lower, []), x_at, y_at)
        if points:
            parts.append(f'<polygon points="{points}" fill="#4c9aff" opacity="{opacity}"/>')
    for name, color in (("历史收盘", "#c9ced6"), ("P50", "#4c9aff")):
        line = _polyline(named.get(name, []), x_at, y_at)
        if line:
            parts.append(
                f'<polyline points="{line}" fill="none" stroke="{color}" stroke-width="2" stroke-linejoin="round"/>'
            )
    parts.append("</svg>")
    note = html.escape(str(chart.get("note") or ""))
    caption = f"<figcaption>{title}{('｜' + note) if note else ''}</figcaption>"
    return f'<figure class="chart-figure">{"".join(parts)}{caption}</figure>'


def band_rows(chart: dict[str, Any]) -> list[int]:
    """Markdown 导出只保留带分位的行（历史段另有价格图），返回行下标。"""
    named = _by_name(chart)
    length = max((len(data) for data in named.values()), default=0)
    return [i for i in range(length) if any(i < len(named.get(n, [])) and named[n][i] is not None for n in BAND_NAMES)]
