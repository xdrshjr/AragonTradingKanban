"""示例模式的八章（research-report-depth §9.6）：只写模型该写的六个短块。

`agent/` 不得 import `services/`，所以这里只读工作区里的 `quant.json` / `news.json`（字典），
用模板写解读；表、图、指标卡由 `validate_doc` 里的 `report_evidence` 统一拼装——
mock 与真实生成走同一条拼装路径。文件缺失 = 该能力未启用 / 不可用，退回五章。
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

GRADE_TEXT = {"robust": "稳健", "mixed": "分化", "weak": "偏弱"}
SCENARIO_TEXT = {
    "bear": "示例：需求或估值明显走弱，价格落入模拟分布的下端。",
    "base": "示例：基本面与价格行为大体延续，价格停留在模拟分布中心。",
    "bull": "示例：业绩与情绪同时超预期，价格进入模拟分布的上端。",
}


def _read_json(path: Path) -> dict[str, Any] | None:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return payload if isinstance(payload, dict) else None


def load_depth_files(workspace: Path) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    """`(quant, news)`：news 为审计形，只取 id 以 `S` 开头（入选并编号）的条目。"""
    quant = _read_json(workspace / "quant.json")
    if not quant or quant.get("version") != "quant/v1":
        return None, None
    audit = _read_json(workspace / "news.json")
    if not audit:
        return quant, None
    items = [i for i in audit.get("items") or [] if str(i.get("id", "")).startswith("S")]
    news = {
        **audit,
        "items": items,
        "plot": {"daily": (audit.get("plot") or {}).get("daily") or audit.get("daily") or []},
    }
    return quant, (news if items else None)


def _signed(value: Any) -> str:
    return f"{value:+.2f}" if isinstance(value, (int, float)) else "n/a"


def _callout(title: str, text: str) -> dict[str, Any]:
    return {"type": "callout", "tone": "insight", "title": title, "text": text}


def _news_blocks(news: dict[str, Any] | None) -> list[dict[str, Any]]:
    if not news or not news.get("items"):
        return []
    stats = news.get("stats") or {}
    top = (news.get("events") or [{}])[0].get("label") or "其他"
    text = (
        f"示例模式：近期资讯以{top}为主，情绪指数 {_signed(stats.get('si'))}（词典法，粗粒度），"
        f"样本有限，需结合基本面与价格行为判断。[{news['items'][0]['id']}]"
    )
    return [_callout("资讯解读", text)]


def _technical_blocks(facts: dict[str, Any]) -> list[dict[str, Any]]:
    tech, backtest = facts.get("tech") or {}, facts.get("backtest") or {}
    blocks: list[dict[str, Any]] = []
    if tech.get("score") is not None:
        text = f"示例模式：技术评分 {_signed(tech['score'])}（{tech.get('label')}），各维度同向程度见评分卡，关键价位见下表。[S4]"  # noqa: E501
        blocks.append(_callout("技术面解读", text))
    if backtest.get("status") == "ok":
        grade = GRADE_TEXT.get(backtest.get("grade"), "未评级")
        text = f"示例模式：六条规则策略整体判级为{grade}；回测是历史假设而不是预测，请结合样本外夏普与 DSR 判断可信度。[S4]"  # noqa: E501
        blocks.append(_callout("回测解读", text))
    return blocks


def _falsifier_blocks(facts: dict[str, Any]) -> list[dict[str, Any]]:
    levels = facts.get("levels") or []
    support = next((r for r in levels if r.get("kind") == "support"), None)
    resistance = next((r for r in levels if r.get("kind") == "resistance"), None)
    items = []
    if support:
        items.append(f"收盘价有效跌破 {support['price']:,.2f} 则偏多判断失效。")
    if resistance:
        items.append(f"收盘价受阻 {resistance['price']:,.2f} 且量能萎缩则上行判断失效。")
    score = (facts.get("fusion") or {}).get("score")
    if score is not None:
        items.append(f"综合评分由 {_signed(score)} 回落到零轴以下则整体判断失效。")
    if len(items) < 3:
        return []
    return [
        {"type": "heading", "level": 3, "text": "证伪条件"},
        {"type": "bullets", "items": [{"text": text, "sourceRefs": ["S4"]} for text in items]},
    ]


def _outlook_blocks(facts: dict[str, Any]) -> list[dict[str, Any]]:
    fusion = facts.get("fusion") or {}
    if fusion.get("score") is None:
        return []
    text = (
        f"示例模式：综合评分 {_signed(fusion['score'])}，证据覆盖 {fusion.get('coverage', 0):.1f}%，"
        f"分歧度 {fusion.get('dispersion', 0):.2f}；预测为概率分布，不是目标价。[S4]"
    )
    scenario = facts.get("scenario") or {}
    blocks = [_callout("综合研判", text), *_falsifier_blocks(facts)]
    if scenario:
        blocks.append(
            {
                "type": "scenario",
                "scenarios": [
                    {
                        "name": name,
                        "targetPrice": scenario[name]["price"],
                        "probability": scenario[name]["probability"],
                        "assumptions": SCENARIO_TEXT[name],
                    }
                    for name in ("bear", "base", "bull")
                ],
            }
        )
    return blocks


def depth_sections(quant: dict[str, Any] | None, news: dict[str, Any] | None) -> list[dict[str, Any]]:
    """三个深度章节（只含模型该写的块）。`quant` 为 `None` ⇒ 空列表（五章）。"""
    if quant is None:
        return []
    facts = quant.get("facts") or {}
    return [
        {"id": "news", "title": "资讯与舆情", "blocks": _news_blocks(news)},
        {"id": "technicals", "title": "技术面与回测", "blocks": _technical_blocks(facts)},
        {"id": "outlook", "title": "综合研判与预测", "blocks": _outlook_blocks(facts)},
    ]
