"""事件 → 影响通道映射与聚合（spec §4.2）。

一条资讯告诉你的不是一个「情绪分」，而是**它可能改变哪个财务通道**。「公司提价」作用于
收入与毛利率，「收到立案告知书」作用于风险溢价——把这两条都压成 `+0.4` 的情绪分，等于
丢掉了投研里唯一能往下推一步的信息。

本模块做三件事，全部是确定性映射：

1. **事件 → 通道**：用 `classify.py` 的 `event_key` 查 `impact_lexicon.json`（数据而非代码）。
2. **方向翻转**：资讯文本命中 lexicon 的 `negators`（「下调」「不及预期」…）则 `direction *= -1`。
3. **按来源等级计权**：`Σ grade_weight × strength / Σ grade_weight`，并夹在 `[1, 3]`。

诚实边界（这几条比功能本身重要）：

* **`other` / `research` 的 `paths` 为空是刻意的。** `other` 是「未识别事件」，给它编一条
  路径等于凭空断言因果；`research` 是券商研报摘要，本身是二手观点，不是独立事件。两者
  计入 `coverage.itemsTotal` 但不进 `itemsWithPath`——**缺口可见**，而不是被静默补齐。
* **数字只允许来自快照。** `rationale` 里的每个 `{占位符}` 都必须在 `snapshot` 里有对应
  数值，且该数值在本项目既有的数字接地语料（`numeric_claims.snapshot_number_corpus`）里
  有合法写法；填不上就**降级为不带数字的定性描述**，绝不编一个数上去（§4.2 算法第 4 步）。
* **覆盖度是启动期断言，不是运行时兜底。** `assert_lexicon_covers_classifier()` 真遍历
  `news/lexicon.json` 的 `events[].id ∪ {otherEvent.id, researchEvent.id}`。写一个永真的
  空断言比断言失败更糟：它会让「影响路径表永远只有几行」这种假完善骗过评审（AC-PR-6）。
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

from ..numeric_claims import canonical_number, snapshot_number_corpus
from . import classify
from .grading import grade_weight
from .models import NewsItem

#: 六个影响通道（顺序即 `channelSummary` 的输出顺序，保证确定性）。
CHANNELS: tuple[str, ...] = (
    "revenue", "cost", "margin", "multiple", "risk_premium", "liquidity",
)

#: 只允许这三个期限：短（一周）/ 中（一个月）/ 长（一个季度）。
HORIZONS: tuple[int, ...] = (5, 20, 60)

#: `weightedStrength` 的合法区间（与 `strength` 的 1..3 同一标度）。
STRENGTH_RANGE: tuple[float, float] = (1.0, 3.0)

_LEXICON_PATH = Path(__file__).with_name("impact_lexicon.json")
#: 占位符 = 快照里的**字段路径**，允许下标（`{financials[0].grossMargin}`）。
#: 只写裸字段名（`{grossMargin}`）会在 `_resolve` 那里必然取不到值，
#: 于是每一行都降级成定性描述——"数字永远填不上"看起来像数据缺失，其实是模板写错了。
_PLACEHOLDER = re.compile(r"\{([A-Za-z_][A-Za-z0-9_.\[\]]*)\}")

#: 降级文案用中文数字（**不写 ASCII 数字**）：rationale 会被别的模块放进 table 单元格，
#: 而表格里的裸数字会被 `numeric_claims` 当成「必须能接地的事实 claim」。用「高/中/低」
#: 与「五个交易日」描述等级与期限，就不会平白制造一条无法接地的缺口。
_STRENGTH_WORD = {1: "低", 2: "中", 3: "高"}
_HORIZON_WORD = {5: "五个交易日内", 20: "约一个月", 60: "约一个季度"}
_DIRECTION_WORD = {1: "正向", -1: "负向", 0: "中性"}


class UngroundedNumber(ValueError):
    """一个 rationale 占位符在快照里找不到可核对的数字。

    单独一个异常类型而不是裸 `ValueError`：调用方（`build_impact`）要靠它区分
    「数字填不上，该降级为定性描述」与「词典坏了，该炸」。
    """


@dataclass(frozen=True, slots=True)
class ImpactPath:
    """一条「事件 → 财务通道」的影响路径（spec §4.2）。

    字段与 spec 一一对应；`rationale_template` 必须含至少一个 `{占位符}`，
    占位符名是快照里的字段名（支持 `financials[0].revenue` 这样的下标路径）。
    """

    event_key: str
    channel: str
    direction: int
    strength: int
    horizon_days: int
    rationale_template: str


@lru_cache(maxsize=1)
def load_impact_lexicon() -> dict[str, Any]:
    """读并校验 `impact_lexicon.json`（校验失败即 `ValueError`，不静默降级）。

    在**加载期**校验的理由：词典是数据，一处写错（通道名拼错、强度写成 4）会让整张影响
    路径表静默失真，而这类错误只有在加载时看全表才认得出来。

    Raises:
        ValueError: 结构缺键、通道/方向/强度/期限越界、或模板不含占位符。
    """
    payload: Any = json.loads(_LEXICON_PATH.read_text(encoding="utf-8"))
    _validate_lexicon(payload)
    return payload


def _validate_lexicon(payload: Any) -> None:
    """结构与取值范围校验（见 `load_impact_lexicon`）。"""
    if not isinstance(payload, dict) or not isinstance(payload.get("events"), dict):
        raise ValueError("impact_lexicon.json 缺少 events 映射")
    if not isinstance(payload.get("negators"), list):
        raise ValueError("impact_lexicon.json 缺少 negators 列表")
    for event_key, entry in payload["events"].items():
        paths = (entry or {}).get("paths")
        if not isinstance(paths, list):
            raise ValueError(f"impact_lexicon.json 的 {event_key!r} 缺少 paths 列表")
        for path in paths:
            _validate_path(event_key, path)


def _validate_path(event_key: str, path: Any) -> None:
    """单条路径的取值范围校验。"""
    if not isinstance(path, dict):
        raise ValueError(f"impact_lexicon.json 的 {event_key!r} 有一条路径不是对象")
    where = f"impact_lexicon.json 的 {event_key!r}"
    if path.get("channel") not in CHANNELS:
        raise ValueError(f"{where} 含未知通道 {path.get('channel')!r}")
    if path.get("direction") not in (-1, 0, 1):
        raise ValueError(f"{where} 含非法方向 {path.get('direction')!r}")
    if path.get("strength") not in (1, 2, 3):
        raise ValueError(f"{where} 含非法强度 {path.get('strength')!r}")
    if path.get("horizon_days") not in HORIZONS:
        raise ValueError(f"{where} 含非法期限 {path.get('horizon_days')!r}")
    template = str(path.get("rationale_template") or _headline_template(path) or "")
    for candidate in _all_templates(path):
        if not _PLACEHOLDER.search(candidate):
            raise ValueError(f"{where} 的模板 {candidate!r} 不含任何 {{占位符}}")
    if not template:
        raise ValueError(f"{where} 完全没有模板文案")


def _all_templates(entry: dict[str, Any]) -> tuple[str, ...]:
    """条目里所有模板文案（`templates.*` 或单数 `rationale_template`）。"""
    found: list[str] = []
    templates = entry.get("templates")
    if isinstance(templates, dict):
        found.extend(str(text) for text in templates.values())
    if isinstance(entry.get("rationale_template"), str):
        found.append(entry["rationale_template"])
    return tuple(found)


def _headline_template(entry: dict[str, Any]) -> str:
    """从 `templates` 里取默认模板（`headline` 优先，否则第一个，按字母序保证确定性）。"""
    templates = entry.get("templates")
    if not isinstance(templates, dict) or not templates:
        return ""
    if isinstance(templates.get("headline"), str):
        return templates["headline"]
    return str(templates[sorted(templates)[0]])


def _to_path(event_key: str, entry: dict[str, Any], kind: str) -> ImpactPath:
    """词典里的一条原始路径 + 条目类型 → `ImpactPath`（模板已按类型挑好）。"""
    return ImpactPath(
        event_key=event_key,
        channel=str(entry["channel"]),
        direction=int(entry["direction"]),
        strength=int(entry["strength"]),
        horizon_days=int(entry["horizon_days"]),
        rationale_template=_template_for(entry, kind),
    )


def _template_for(path: dict[str, Any], kind: str) -> str:
    """按条目类型挑模板：`filing`（公告/定期报告）优先，退回 `headline`。

    两类文案的差别是**语气而非内容**：公告是本公司口径，可以说「披露」；新闻是二手转述，
    只能说「指向」。把它们写成同一句会让公告读起来像传闻。
    """
    templates = path.get("templates")
    if not isinstance(templates, dict) or not templates:
        return _headline_template(path)
    if kind == "announcement" and isinstance(templates.get("filing"), str):
        return templates["filing"]
    return _headline_template(path)


def _resolve(snapshot: Any, path: str) -> Any:
    """按点分路径取值，支持 `financials[0].revenue` 这样的下标；取不到返回 `None`。"""
    node = snapshot
    for part in (path or "").split("."):
        if not part:
            return None
        name, bracket, rest = part.partition("[")
        if not isinstance(node, dict):
            return None
        node = node.get(name)
        if not bracket:
            continue
        index = rest.rstrip("]")
        if not index.isdigit() or not isinstance(node, list) or int(index) >= len(node):
            return None
        node = node[int(index)]
    return node


def _finite(value: Any) -> float | None:
    """只接受有限的非布尔数值（快照里 `None` / `"n/a"` / 布尔都真实存在）。"""
    if isinstance(value, bool) or value is None:
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if number != number or number in (float("inf"), float("-inf")):
        return None
    return number


def _same_field(origin_path: str, name: str) -> bool:
    """语料条目的字段路径是否就是占位符所指的那个字段。

    占位符本身就是快照路径，所以主体是相等比较；后缀比较只为容忍
    `quote.last` 对 `last` 这种省略写法的**别名**模板（词典里一律写全路径）。
    """
    return bool(origin_path) and (origin_path == name or origin_path.endswith(f".{name}"))


def _literal_for(name: str, snapshot: Any, corpus: dict[str, Any]) -> str:
    """把一个占位符换成**快照里真有**的数字（含单位），换不出就抛 `UngroundedNumber`。

    挑选规则：在语料里取「同一字段、数值一致」的所有合法写法，选**最短**的那个
    （`1.23 亿元` 比 `123456789` 好读，两者都是语料的合法写法）。「数值一致」的比较用
    语料条目自带的 `scale` 还原，所以 `亿元` 写法与元写法是同一个数，不会互相冒充。
    """
    number = _finite(_resolve(snapshot, name))
    if number is None:
        raise UngroundedNumber(f"快照缺少占位符 {name!r} 对应的数值")
    best: tuple[int, str, str] | None = None
    for literal, origin in corpus.items():
        if not _same_field(getattr(origin, "path", ""), name):
            continue
        try:
            scaled = float(literal) / (getattr(origin, "scale", 1.0) or 1.0)
        except (TypeError, ValueError):
            continue
        if abs(scaled - number) > 1e-6 * max(1.0, abs(number)):
            continue
        unit = getattr(origin, "unit", "") or ""
        candidate = (len(literal), literal, f" {unit}" if unit else "")
        if best is None or candidate[0] < best[0]:
            best = candidate
    if best is None:
        raise UngroundedNumber(f"占位符 {name!r} 的数值 {number} 在快照数字语料里没有合法写法")
    return f"{canonical_number(best[1])}{best[2]}"


def _render_template(template: str, snapshot: Any, corpus: dict[str, Any]) -> str:
    """填充模板里的全部占位符；任一填不上就抛 `UngroundedNumber`（由上层降级）。"""
    pieces: list[str] = []
    cursor = 0
    for match in _PLACEHOLDER.finditer(template):
        pieces.append(template[cursor: match.start()])
        pieces.append(_literal_for(match.group(1), snapshot, corpus))
        cursor = match.end()
    pieces.append(template[cursor:])
    return "".join(pieces)


def _qualitative(path: ImpactPath, direction: int, channel_label: str) -> str:
    """无数字的定性描述（降级文案）。**不写 ASCII 数字**，理由见 `_STRENGTH_WORD`。"""
    return (
        f"事件指向{channel_label}通道，方向{_DIRECTION_WORD.get(direction, '中性')}，"
        f"强度{_STRENGTH_WORD.get(path.strength, '中')}，作用于{_HORIZON_WORD.get(path.horizon_days, '近期')}；"
        f"本次快照缺少可引用的数值，故不给数字。"
    )


def _is_negated(text: str, negators: list[str]) -> bool:
    """文本里是否出现词典的否定词（命中即视为整条资讯的方向被反转）。

    判据刻意粗糙且**只做子串匹配**：这是「否定词前缀」的确定性近似，不是语义理解。
    粗糙在这里是安全的——它的作用只是让方向取反，而方向与强度都写在词典里，
    评审能逐条对照；真正的语义判断不归本模块。
    """
    haystack = (text or "").lower()
    return any(term and term.lower() in haystack for term in negators)


def _channel_labels(lexicon: dict[str, Any]) -> dict[str, str]:
    """通道中文名（lexicon 自带的 `channels` 是唯一真源，缺键时退回通道 id）。"""
    labels = lexicon.get("channels")
    if not isinstance(labels, dict):
        return {channel: channel for channel in CHANNELS}
    return {channel: str(labels.get(channel) or channel) for channel in CHANNELS}


def _summarise(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """按通道聚合出合计行：方向取加权符号，强度取等级加权均值并夹在 `[1, 3]`。

    为什么方向不取「多数票」：两条 A 级（权重 0.6）的 +1 与一条 S 级（权重 1.0）的 -1
    在多数票下是 +1，在加权下是 -0.2 ⇒ 负。权重更大的源本该更能定方向。
    """
    totals: dict[str, list[float]] = {channel: [0.0, 0.0, 0.0] for channel in CHANNELS}
    for row in rows:
        bucket = totals.get(str(row["channel"]))
        if bucket is None:
            continue
        weight = float(row["gradeWeight"])
        bucket[0] += weight * float(row["direction"])
        bucket[1] += weight * float(row["strength"])
        bucket[2] += weight
    summary: list[dict[str, Any]] = []
    for channel in CHANNELS:
        signed, weighted, weight_total = totals[channel]
        if weight_total <= 0:
            continue
        strength = round(weighted / weight_total, 1)
        summary.append({
            "channel": channel,
            "netDirection": 0 if abs(signed) < 1e-9 else (1 if signed > 0 else -1),
            "weightedStrength": min(max(strength, STRENGTH_RANGE[0]), STRENGTH_RANGE[1]),
            "count": sum(1 for row in rows if row["channel"] == channel),
        })
    return summary


def _item_grade(item: NewsItem) -> str:
    """条目来源等级：`pack` 写入的 `grade` 优先，缺失时按公告判据退回。

    `grade` 是**派生字段**（见 `models.NewsItem`），由 `pack.assemble_pack` 统一赋值；
    这里读它而不是重算，是为了让「表里那一行的等级角标」与「实际参与计权的等级」同源。
    """
    grade = str(getattr(item, "grade", "") or "").strip().upper()
    return grade if grade in {"S", "A", "B"} else "B"


def _row(path: ImpactPath, item: NewsItem, grade: str, *, direction: int,
         rationale: str, grounded: bool) -> dict[str, Any]:
    """组装一行（字段名遵循 spec §4.2 的 camelCase 契约）。"""
    return {
        "itemKey": item.key,
        "title": item.title,
        "grade": grade,
        "eventKey": item.event,
        "channel": path.channel,
        "direction": direction,
        "strength": path.strength,
        "horizonDays": path.horizon_days,
        "rationale": rationale,
        "grounded": grounded,
        "gradeWeight": grade_weight(grade),
    }


def build_impact(items: list[NewsItem], snapshot: dict[str, Any]) -> dict[str, Any]:
    """把资讯列表折成「影响路径表」（spec §4.2 的返回结构）。

    Args:
        items: 本次产出的资讯条目（已由 `pack` 赋好 `event` 与 `grade`）。
        snapshot: 完整研究快照；`rationale` 的数值只能从这里取。

    Returns:
        `{"rows": [...], "channelSummary": [...], "coverage": {...}}`。
        `rows` 每行 = 一条资讯 × 一条路径；`other` / `research` 产生 0 行（缺口可见）。
        行内 `gradeWeight` 与 `grounded` 是给上层渲染用的附加字段：
        `grounded=False` 表示该行已降级为定性描述（不含数字）。
    """
    lexicon = load_impact_lexicon()
    events = lexicon["events"]
    negators = [str(term) for term in lexicon["negators"]]
    labels = _channel_labels(lexicon)
    source = snapshot if isinstance(snapshot, dict) else {}
    corpus = snapshot_number_corpus(source)

    rows: list[dict[str, Any]] = []
    items_with_path = 0
    graded_s = 0
    for item in items:
        grade = _item_grade(item)
        graded_s += 1 if grade == "S" else 0
        entry = events.get(item.event) or {}
        paths = [_to_path(item.event, raw, item.kind) for raw in entry.get("paths") or []]
        if paths:
            items_with_path += 1
        text = f"{item.title} {item.summary}"
        for path in paths:
            direction = -path.direction if _is_negated(text, negators) else path.direction
            try:
                rationale, grounded = _render_template(path.rationale_template, source, corpus), True
            except UngroundedNumber:
                rationale, grounded = _qualitative(path, direction, labels[path.channel]), False
            rows.append(_row(path, item, grade, direction=direction, rationale=rationale, grounded=grounded))

    return {
        "rows": rows,
        "channelSummary": _summarise(rows),
        "coverage": {
            "itemsTotal": len(items),
            "itemsWithPath": items_with_path,
            "gradedS": graded_s,
        },
    }


def empty_impact() -> dict[str, Any]:
    """空结构：无资讯（或不可用）时的 `impact` 键。

    **键永远存在**，只是内容为空——`snapshot` 少一个键会让下游 `snapshot["impact"]`
    在异常路径上抛 `KeyError`，而"没有资讯"是正常状态，不是异常。
    """
    return {
        "rows": [],
        "channelSummary": [],
        "coverage": {"itemsTotal": 0, "itemsWithPath": 0, "gradedS": 0},
    }


def classifier_event_ids() -> tuple[str, ...]:
    """`classify.py` 一侧的**全部 14 个事件槽位**（12 个语义事件 + `other` + `research`）。

    这才是 AC-PR-6 的分母：**遍历真实词典**，不抄设计文档里的示例列表。

    ★实测差异（必须写进 docstring，否则下一个人会以为这里少了一个）：
    设计文档 §4.2 与任务书都写「`researchEvent.id = "research"`」，据此得出 14 个 id。
    真实 `lexicon.json` 里 `researchEvent` 是**字符串 `"rating"`**，与已有的 `rating`
    事件同键。所以：

    * 本函数返回 **14 个槽位**（按「12 + other + research」逐个走一遍，一个不漏，
      保持位置与来源可追溯）；
    * 这 14 个槽位里只有 **13 个不同值** —— 第 14 个（`research`）与第 11 个（`rating`）
      重合。重合本身就是事实：它意味着研报永远被分类成「机构评级」，没有独立事件键。

    不做 `dict.fromkeys` 去重：去重会让「14 个槽位」变成「13 个槽位」，断言的分母就
    悄悄少了一个，而这正是 AC-PR-6 要防的"静默没映射"。重复值由
    `research_event_collision()` 显式报告，不靠悄悄去重掩盖。
    """
    lexicon = classify.load_lexicon()
    ids = [str(item["id"]) for item in lexicon["events"]]
    other = lexicon["otherEvent"]
    ids.append(str(other["id"] if isinstance(other, dict) else other))
    research = lexicon["researchEvent"]
    ids.append(str(research["id"] if isinstance(research, dict) else research))
    return tuple(ids)


def research_event_collision() -> str | None:
    """`researchEvent` 的键若与某个语义事件重合，返回被重合的那个 id；否则 `None`。

    单独的查询而非在断言里内联判断：这件事要能被测试、能被报告、也能被上层渲染成
    「研报恒归类为机构评级」的一句说明。当前真实数据返回 `"rating"`。
    """
    lexicon = classify.load_lexicon()
    research = lexicon["researchEvent"]
    key = str(research["id"] if isinstance(research, dict) else research)
    semantic = {str(item["id"]) for item in lexicon["events"]}
    return key if key in semantic else None


def assert_lexicon_covers_classifier() -> None:
    """启动期断言：`classify.py` 的每个事件 id 在 `impact_lexicon.json` 里都有键。

    允许空 `paths`（`other` / `research` 就是空的），但**不允许缺键**：缺键意味着某个
    事件永远不会出现在影响路径表里，而表面上一切正常——这正是 PR-P0-5 要消灭的静默失效。

    Raises:
        ValueError: 有事件缺键（错误信息带上缺失的 id 列表，便于一眼定位）。
    """
    covered = load_impact_lexicon()["events"]
    missing = [event_id for event_id in classifier_event_ids() if event_id not in covered]
    if missing:
        raise ValueError(
            "impact_lexicon.json 未覆盖 classify.py 的事件 id："
            f"{', '.join(missing)}（AC-PR-6）。补键即可，允许 paths 为空。"
        )


__all__ = [
    "CHANNELS",
    "HORIZONS",
    "STRENGTH_RANGE",
    "ImpactPath",
    "UngroundedNumber",
    "assert_lexicon_covers_classifier",
    "build_impact",
    "classifier_event_ids",
    "empty_impact",
    "load_impact_lexicon",
    "research_event_collision",
]
