"""站点级（与身份无关）的只读端点：`GET /site/guard`（spec §27.3.6）。

为什么需要一个 HTTP 面：拦截页是 Next 的 RSC，而 `web` 不含任何数据源依赖
（`CLAUDE.md:38`）。这个端点只吐一个布尔，不含任何主体信息，因此登记为 `public`
（无认证、无 Cookie、无权限）。
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Response
from sqlalchemy.orm import Session

from ..db.session import get_db
from ..schemas.site import SiteGuardOut
from ..services import settings_service

router = APIRouter(tags=["site"])


@router.get("/site/guard", response_model=SiteGuardOut)
def site_guard(response: Response, db: Session = Depends(get_db)) -> SiteGuardOut:
    """微信内置浏览器拦截的**有效值**（库里的开关 AND 未被运维强制放行）。

    Args:
        response: 注入的响应对象，只用来钉 `Cache-Control: no-store`——这个值随管理员
            点一下开关就变，被任何一层缓存住都会变成"开关点了没反应"。
        db: 请求级会话。

    Returns:
        有效值、建议缓存秒数与运维兜底标记三个字段（见 `SiteGuardOut`）。
    """
    effective = settings_service.wechat_block_effective(db)
    response.headers["Cache-Control"] = "no-store"
    return SiteGuardOut(
        wechatBlockEnabled=effective,
        ttlSec=settings_service.WECHAT_GUARD_TTL_SEC,
        forcedAllow=settings_service.wechat_guard_forced_allow(),
    )
