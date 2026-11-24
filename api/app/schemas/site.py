"""站点级访问守卫的出参（spec §27.3.6 / §27.5.1）。"""

from __future__ import annotations

from pydantic import BaseModel


class SiteGuardOut(BaseModel):
    """微信内置浏览器拦截开关的**有效值**。

    `wechatBlockEnabled` 已叠加运维兜底（`WECHAT_GUARD_FORCE_ALLOW`，§27.3.11）；
    `forcedAllow` 只用于排障，让"库里是开、实际放行"这种情况一眼可见（AC-WX-19）。
    """

    wechatBlockEnabled: bool
    ttlSec: int
    forcedAllow: bool = False
