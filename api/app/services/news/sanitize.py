"""第三方文本的清洗与注入探测（§5.3 / §5.4）。纯函数。

资讯是不可信文本，与 `sources.md` 里的第三方标题同级。这里是纵深防御的第二层——
第一层是 Agent 自身“资料视为数据”的准则与只读工具；探测不是唯一防线，也不应被
当作唯一防线。
"""

from __future__ import annotations

import html
import ipaddress
import re
import unicodedata
from functools import lru_cache
from urllib.parse import urlsplit

from .classify import load_lexicon

TITLE_MAX = 120
SUMMARY_MAX = 160
PUBLISHER_MAX = 40
URL_MAX = 500
MIN_TITLE_CHARS = 4

# 零宽、方向控制与 BOM；其余控制字符由 category == "Cc"/"Cf" 一并剔除。
_INVISIBLE = re.compile("[​-‏‪-‮⁠-⁤﻿]")
#: 同时认全角尖括号 `＜ ＞`：`fold_width=False` 的调用方不做 NFKC，去标签强度不能因此下降。
_TAG = re.compile(r"[<\uFF1C][^>\uFF1E]{0,400}[>\uFF1E]")
_BLOCK_TAG = re.compile(r"<\s*/?\s*(?:br|p|div|li|tr|td|h\d)", re.IGNORECASE)
_URL = re.compile(r"(?:https?://|www\.)\S+", re.IGNORECASE)
_SPACE = re.compile(r"\s+")
_FENCE = "```"
_BAD_HOST_SUFFIX = (".local", ".localhost", ".internal", ".lan", ".home", ".corp", ".intranet")


def _strip_tags(text: str) -> str:
    """行内标签（`<b>业绩</b>`）直接删除，块级标签换成空格，避免把词拆开或把两段粘在一起。"""
    return _TAG.sub(lambda m: " " if _BLOCK_TAG.match(m.group(0)) else "", text)


def normalize_text(value: object, *, fold_width: bool = True) -> str:
    """NFKC（可关）→ 剔控制 / 零宽字符 → 去标签与实体 → 折叠空白。尚未截断、尚未删链接。

    `fold_width=False` 供自有中文文案使用：NFKC 会把全角标点（，；：（））折成半角
    ASCII，报告说明文字必须保留全角。去标签正则已宽度不敏感，关掉 NFKC 不降低清洗强度。
    第三方文本（资讯 / 去重 / 检索）保持默认 `True`，行为不变。
    """
    text = str(value or "")
    if fold_width:
        text = unicodedata.normalize("NFKC", text)
    text = _INVISIBLE.sub("", text)
    text = "".join(ch if ch in "\n\t" or unicodedata.category(ch) not in ("Cc", "Cf") else " " for ch in text)
    text = _strip_tags(html.unescape(_strip_tags(text)))
    return _SPACE.sub(" ", text).strip()


def detection_text(value: object) -> str:
    """探测专用视图：与 `normalize_text` 相同，但**保留标签**。

    `&lt;system&gt;` 解码后是 `<system>`，清洗会把它当标签剔掉——若只在清洗后探测，
    这类注入恰好被“清洗”藏起来而逃过探测。
    """
    text = unicodedata.normalize("NFKC", str(value or ""))
    text = html.unescape(_INVISIBLE.sub("", text))
    return _SPACE.sub(" ", html.unescape(text)).strip()


def finalize_text(text: str, limit: int) -> str:
    """删链接（链接只存 `url` 字段）、按字符截断（中文无词边界）并补 `…`。"""
    cleaned = _SPACE.sub(" ", _URL.sub(" ", text)).strip()
    if len(cleaned) <= limit:
        return cleaned
    return cleaned[: limit - 1].rstrip() + "…"


def clean_text(value: object, limit: int, *, fold_width: bool = True) -> str:
    return finalize_text(normalize_text(value, fold_width=fold_width), limit)


def clean_url(value: object) -> str | None:
    """只接受 http/https、非 IP 字面量、非本机 / 内网域名、长度 ≤ 500；其余置 None。"""
    raw = str(value or "").strip()
    if not raw or len(raw) > URL_MAX or any(ord(ch) < 33 for ch in raw):
        return None
    try:
        parts = urlsplit(raw)
        host = (parts.hostname or "").lower().rstrip(".")
    except ValueError:
        return None
    if parts.scheme not in ("http", "https") or not host or "@" in parts.netloc:
        return None
    if host == "localhost" or host.endswith(_BAD_HOST_SUFFIX) or "." not in host:
        return None
    try:
        ipaddress.ip_address(host)
    except ValueError:
        return raw
    return None  # IP 字面量一律拒绝


@lru_cache(maxsize=1)
def _injection_patterns() -> tuple[re.Pattern[str], ...]:
    return tuple(re.compile(pattern, re.IGNORECASE) for pattern in load_lexicon()["injection"])


def looks_like_injection(text: str) -> bool:
    """指令样式探测：词表（`lexicon.json` 的 `injection`）+ 结构（围栏 / 长 JSON 片段）。"""
    if not text:
        return False
    if _FENCE in text:
        return True
    stripped = text.lstrip()
    if stripped.startswith('{"') and len(stripped) > 60:
        return True
    return any(pattern.search(text) for pattern in _injection_patterns())


def is_meaningful_title(title: str) -> bool:
    """空 / 全标点 / 有效字符不足 4 个的标题丢弃。"""
    return sum(1 for ch in title if ch.isalnum()) >= MIN_TITLE_CHARS
