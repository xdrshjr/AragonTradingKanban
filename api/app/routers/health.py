"""`/health` — liveness plus a real database probe (AC-1)."""

from __future__ import annotations

import os
import time
from pathlib import Path

from fastapi import APIRouter, Depends
from sqlalchemy import text
from sqlalchemy.orm import Session

from .. import __version__
from ..db.session import get_db
from ..schemas.common import HealthResponse

router = APIRouter(tags=["health"])

_STARTED_AT = time.time()

#: 部署期写下的版本指纹（`ops/deploy.sh`）。只读一次：它在一个进程生命周期内不变，
#: 而 `/health` 是最热的探针端点，不该每次都碰文件系统。
_FINGERPRINT: dict[str, str | None] | None = None


def _read_version_file(path: Path) -> dict[str, str]:
    """解析 `VERSION`（`commit=... / build=...`，缺行即缺值；坏文件当空）。"""
    out: dict[str, str] = {}
    try:
        for line in path.read_text(encoding="utf-8").splitlines():
            key, _, value = line.partition("=")
            if key.strip() and value.strip():
                out[key.strip()] = value.strip()
    except OSError:  # 没这个文件是常态（本地/测试）
        return {}
    return out


def _fingerprint() -> dict[str, str | None]:
    """`{commit, build}`：环境变量优先，其次部署期写下的 `VERSION`，都没有就是 `None`。

    为什么要它：生产上"线上到底是哪个提交"过去无从回答 —— 没有 `VERSION`、没有
    git、`web-dist/BUILD_ID` 为空，诊断只能靠 `sha256sum` 反推（diagnoses/
    arena-prod-unusable D8 / F-12）。宁可回 `None` 也不编造。
    """
    global _FINGERPRINT
    if _FINGERPRINT is not None:
        return _FINGERPRINT
    from ..config import get_settings

    api_dir = get_settings().data_dir.parent
    file_values: dict[str, str] = {}
    for candidate in (api_dir / "VERSION", api_dir.parent / "VERSION"):
        file_values = _read_version_file(candidate)
        if file_values:
            break
    _FINGERPRINT = {
        "commit": os.environ.get("BUILD_COMMIT") or file_values.get("commit"),
        "build": os.environ.get("BUILD_ID") or file_values.get("build"),
    }
    return _FINGERPRINT


@router.get("/health", response_model=HealthResponse)
def health(db: Session = Depends(get_db)) -> HealthResponse:
    db_status = "ok"
    try:
        db.execute(text("SELECT 1"))
    except Exception:  # pragma: no cover - only on a broken database
        db_status = "error"
    fingerprint = _fingerprint()
    return HealthResponse(
        status="ok" if db_status == "ok" else "degraded",
        version=__version__,
        db=db_status,
        uptimeSec=round(time.time() - _STARTED_AT, 1),
        commit=fingerprint["commit"],
        build=fingerprint["build"],
    )
