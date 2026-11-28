"""来源分级 S/A/B 与权重（spec §4.1）。

只做**确定性映射**，不做模型判断：同一条资讯在任何进程、任何时间都得到同一个等级。

三条判据，按优先级自上而下（早返回，不做「综合打分」）：

1. **`url is None` → 强制 `B`。** 无法核验的源永远进不了 S/A。这条放在最前面，
   因为它是唯一与 provider 名称无关的硬边界：一个自称 `cninfo` 但没有 url 的条目
   既无法核对也无法点开，给它 S 级等于用来源名背书一条无人能查的消息。
2. **S = 交易所公告 / 监管披露 / 公司公告。** provider 命中交易所披露渠道
   （`sse_disclosure` / `szse_disclosure` / `cninfo`），或 `kind == "announcement"`
   且 url 存在。`kind` 是采集侧给的原始标签（见 `pack._to_item`），不是模型的判断。
3. **A = 主流财经媒体**（`eastmoney` / `sina_finance` / `cls` / `yicai`）。
4. 其余一律 `B`。

权重（`S=1.0 / A=0.6 / B=0.25`）的**真源是契约文件** `contracts/report_evidence.json`
的 `newsGrading.weights`——前后端共用同一份，避免"后端算 1.0、前端画 0.8"这种
只在截图里才对得上的分叉。契约读不到（部署裁剪 / JSON 损坏）时退回同值常量：
分级是展示与计权用的增强，不该让整份研报失败。这与 `market_extra` 的
"缓存读失败返回 None"是同一条取舍，不是吞异常。
"""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Any

#: 等级 → 序数（S 最高）。**不要**用它排序后当成权重：权重是另一张表（见下）。
SOURCE_GRADES: dict[str, int] = {"S": 3, "A": 2, "B": 1}

#: 契约读不到时的兜底权重，与 `contracts/report_evidence.json::newsGrading.weights` 同值。
FALLBACK_WEIGHTS: dict[str, float] = {"S": 1.0, "A": 0.6, "B": 0.25}

#: 交易所公告 / 监管披露 / 公司公告渠道。
GRADE_S_PROVIDERS: tuple[str, ...] = ("sse_disclosure", "szse_disclosure", "cninfo")

#: 主流财经媒体。比的是 **provider**（采集渠道），不是 publisher（署名）——
#: publisher 是上游自己写的字符串，谁都能写「证券时报」，provider 才是我们真的调了谁。
GRADE_A_PROVIDERS: tuple[str, ...] = ("eastmoney", "sina_finance", "cls", "yicai")

#: 契约文件位置：`api/app/services/news/grading.py` → 仓库根 `contracts/`。
_CONTRACT_PATH = Path(__file__).resolve().parents[4] / "contracts" / "report_evidence.json"


@lru_cache(maxsize=1)
def _contract_weights() -> dict[str, float]:
    """从契约文件读 `newsGrading.weights`；任何不可用都退回 `FALLBACK_WEIGHTS`。

    返回值是**拷贝**的副本（每次都新建 dict 给调用方改），lru_cache 只缓存解析结果。
    """
    try:
        payload: Any = json.loads(_CONTRACT_PATH.read_text(encoding="utf-8"))
        raw = payload["newsGrading"]["weights"]
        weights = {grade: float(raw[grade]) for grade in SOURCE_GRADES}
    except (OSError, ValueError, KeyError, TypeError):
        return dict(FALLBACK_WEIGHTS)
    return weights


def _provider_matches(provider: str, candidates: tuple[str, ...]) -> bool:
    """provider 是否命中候选渠道。

    用**前缀/包含**匹配而不是相等：真实 provider 名带后缀（`eastmoney_news`、
    `cninfo_announcements`），而 `cninfo` 这种短名用相等比较会漏掉全部真实数据。
    """
    name = (provider or "").strip().lower()
    return bool(name) and any(candidate in name for candidate in candidates)


def grade_source(*, provider: str, url: str | None, publisher: str | None) -> str:
    """返回 `'S' | 'A' | 'B'`（spec §4.1 的确定性映射）。

    Args:
        provider: 采集渠道名（`market_data` 注册表里的源标识）。
        url: 条目原文地址；`None` / 空串一律强制 `B`（无法核验源）。
        publisher: 署名发布方。当前规则**不**用它定级（见模块 docstring：
            署名是上游自报的字符串），保留形参是因为契约与调用方都按三元组传参，
            且它是将来"券商研究所公开摘要"判据的唯一可用输入。

    Returns:
        `"S"` / `"A"` / `"B"`。
    """
    if not url:
        return "B"
    if _provider_matches(provider, GRADE_S_PROVIDERS):
        return "S"
    if _provider_matches(provider, GRADE_A_PROVIDERS):
        return "A"
    return "B"


def grade_source_for_item(kind: str, *, provider: str, url: str | None, publisher: str | None) -> str:
    """`grade_source` 的条目级入口：把 `NewsItem.kind` 的公告判据一并纳入。

    单独一层的理由：`grade_source` 的契约签名（§4.1）只有 provider/url/publisher
    三元组，而"S = 公司公告"这条判据的输入是 `kind`。把它拆成两层比往契约签名里
    多塞一个形参更诚实——两个函数的判据边界各自完整、各自可测。

    Args:
        kind: `news` | `announcement` | `research`。
        provider: 采集渠道名。
        url: 原文地址。
        publisher: 署名发布方。

    Returns:
        `"S"` / `"A"` / `"B"`。
    """
    grade = grade_source(provider=provider, url=url, publisher=publisher)
    # 公告要升 S，前提仍是**有 url**：`grade_source` 在无 url 时返回 B，这里若不再判一次
    # url，就等于把「无法核验的公告」也升成 S 级——正是 §4.1 那条硬规则要挡的情形。
    if grade == "B" and kind == "announcement" and url:
        return "S"
    return grade


def grade_weight(grade: str) -> float:
    """等级 → 计权系数（S=1.0 / A=0.6 / B=0.25，真源是契约文件）。

    未知等级按 `B` 计权：宁可低估一条来源可疑的资讯，也不要让它凭一个拼错的
    等级字符串拿到满权。
    """
    weights = _contract_weights()
    return weights.get(str(grade or "").strip().upper(), weights["B"])


def grading_rule() -> str:
    """契约里那条**人话**的定级规则（渲染进 `snapshot["grading"]["rule"]`）。

    从契约读而不是在这里重写一遍：规则文案是给读者看的承诺，两处写法一旦分叉，
    报告里那句说明就和代码实际做的事不是一回事了。
    """
    try:
        payload: Any = json.loads(_CONTRACT_PATH.read_text(encoding="utf-8"))
        rule = payload["newsGrading"]["rule"]
        if isinstance(rule, str) and rule.strip():
            return rule
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return "无 url 的资讯强制判 B；其余按采集渠道与条目类型映射"


def weighted_quality(levels: list[str]) -> float:
    """「资讯质量分」= Σ grade_weight / n（无条目时为 0.0）。

    为什么用算术平均而不是 Σw：条数会变。Σw 在 5 条 A 级与 20 条 A 级下相差 4 倍，
    而"这批资讯整体有多可信"不该随条数漂移。取值域因此是 `[0.25, 1.0]`。
    """
    if not levels:
        return 0.0
    return sum(grade_weight(level) for level in levels) / len(levels)


def quality_summary(levels: list[str]) -> dict[str, Any]:
    """`snapshot["grading"]` 的完整结构（counts / weightedQuality / rule）。"""
    counts = {grade: sum(1 for level in levels if str(level).upper() == grade) for grade in SOURCE_GRADES}
    return {
        "counts": counts,
        "weightedQuality": round(weighted_quality(levels), 2),
        "rule": grading_rule(),
    }


def empty_quality() -> dict[str, Any]:
    """无条目/不可用时的空结构。**键永远在**，只是计数全零（见 `pack` 的注释）。"""
    return quality_summary([])


__all__ = [
    "FALLBACK_WEIGHTS",
    "GRADE_A_PROVIDERS",
    "GRADE_S_PROVIDERS",
    "SOURCE_GRADES",
    "grade_source",
    "grade_source_for_item",
    "grade_weight",
]
