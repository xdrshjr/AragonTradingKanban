"""宏观背景包（spec §10 / §16.1）：相对强度、利率/汇率敏感度、商品联动。

对外只有一个入口 `build_macro_context`。四项都**相对本标的**计算，样本不足 40 日
即该项 `None`，绝不填 0、绝不用合成序列填充——`missingMacro` callout 正是靠
`value is None` 触发，填 0 会让那条 callout 永远不出现，这是最坏的静默失败。

**永不抛异常**：任一外部序列不可得只让该项变 `None`，其余三项照算。
"""

from __future__ import annotations

from .context import (
    COMMODITY_BY_INDUSTRY,
    MIN_SAMPLE,
    build_macro_context,
)

__all__ = [
    "COMMODITY_BY_INDUSTRY",
    "MIN_SAMPLE",
    "build_macro_context",
]
