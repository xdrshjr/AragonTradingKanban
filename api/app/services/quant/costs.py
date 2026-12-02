"""交易成本与涨跌停阈值——**数据表**（spec §7.2）。

改动这里必须同步“回测假设与口径”的文案（文案由 `facts.assumptions` 模板化，数字不手写）。
核对日期见 `CHECKED_ON`；它是“本表最后一次被人核对”的日期，不是监管生效日。

核对备注（不确定处如实写明，**以券商与交易所公告为准**）：

* CN 卖出印花税 0.05%（2023-08-28 起由 0.1% 减半）——确定。佣金 3 bp 是常见网络券商水平，
  过户费 / 经手费量级 ~0.2 bp，并入滑点假设不单列。
* HK 印花税：2023-11 起由 0.13% 降到 0.10%；2026 财政预算案宣布自 2026-04 起回到 0.13%，
  本表取 **13 bp 买卖各一次**（偏保守，成本高估好过低估）。该后续调整本人只凭预算案公告核对，
  生效细节未在本环境联网复核——不确定，已按偏保守方向取值。
* US 无印花税；SEC / TAF 监管费合计约 1 bp 量级，并入 3 bp 滑点假设。
"""

from __future__ import annotations

import re
from dataclasses import dataclass

CHECKED_ON = "2026-11-25"


@dataclass(frozen=True, slots=True)
class CostModel:
    """单边成本，单位 bp（1 bp = 0.01%）。"""

    market: str
    commission_bp: float
    stamp_buy_bp: float
    stamp_sell_bp: float
    slippage_bp: float

    @property
    def buy_fee(self) -> float:
        """买入费率（小数）：佣金 + 买入印花税。"""
        return (self.commission_bp + self.stamp_buy_bp) / 1e4

    @property
    def sell_fee(self) -> float:
        """卖出费率（小数）：佣金 + 卖出印花税。"""
        return (self.commission_bp + self.stamp_sell_bp) / 1e4

    @property
    def slippage(self) -> float:
        return self.slippage_bp / 1e4


COSTS: dict[str, CostModel] = {
    "CN": CostModel("CN", 3, 0, 5, 5),
    "HK": CostModel("HK", 3, 13, 13, 8),
    "US": CostModel("US", 0, 0, 0, 3),
}

#: 无法识别的市场按最保守的 CN 成本处理。
DEFAULT_MARKET = "CN"

#: `limit_threshold()` 的档位比**真实**涨跌停少算的幅度：9.8% 对 10%、19.8% 对 20%、
#: 29.8% 对 30%、4.8% 对 5% —— 统一 0.2 个百分点。这个偏移是**有意**的（阈值用来判
#: "是不是一字板"时宁可少判），但任何**反推价格带**的调用方（撮合带外拒绝、估值层比价）
#: 都必须把它加回去，否则真实的一字涨停 / 跌停会被判越界。
LIMIT_CONSERVATIVE_MARGIN = 0.002

_ST_NAME = re.compile(r"^[*S]*ST", re.IGNORECASE)


def cost_model(market: str | None) -> CostModel:
    return COSTS.get((market or "").upper(), COSTS[DEFAULT_MARKET])


def limit_threshold(symbol: str, name: str | None, market: str | None) -> float | None:
    """CN 涨跌停近似阈值（小数，如 0.098）；HK / US 无涨跌停返回 None。

    ST（含 *ST）4.8%；科创板 688/689、创业板 300/301 为 19.8%；北交所 8 / 4 / 920 开头 29.8%；
    其余沪深主板 9.8%。不识别新股前 5 日无涨跌幅限制、临时停牌复牌等（已在口径表披露）。
    """
    if (market or "").upper() != "CN":
        return None
    code = (symbol or "").split(".")[0]
    if _ST_NAME.match((name or "").strip()):
        return 0.048
    if code.startswith(("688", "689", "300", "301")):
        return 0.198
    if code.startswith(("920", "8", "4")):
        return 0.298
    return 0.098
