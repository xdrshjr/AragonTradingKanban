"""量化域：纯函数，无 IO（spec §2.2 / §6-§8）。

对外只有四个入口（impl-contract §2.1）；其余模块是实现细节。
"""

from .render_md import quant_json, render_quant_md
from .runtime import VERSION, attach_to_snapshot, build_quant_pack

__all__ = ["VERSION", "attach_to_snapshot", "build_quant_pack", "quant_json", "render_quant_md"]
