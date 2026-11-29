"""收口取证：404 语义 / 静态资源缓存 / 安全响应头 / 首屏预算。

只发 GET，不带凭证。用法：
    python docs/diagnoses/page-shell-hardening/probe_final.py
"""

from __future__ import annotations

import re
import socket
import ssl
import time
import http.client

HOST = "aragontrading.online"
CTX = ssl.create_default_context()


def fetch(path: str, extra: dict[str, str] | None = None):
    """一次 GET，返回 (状态, 耗时ms, 头字典, 正文bytes)。"""
    headers = {"Accept": "*/*", "User-Agent": "aragon-diagnose/1.0"}
    headers.update(extra or {})
    conn = http.client.HTTPSConnection(HOST, timeout=60)
    conn.sock = CTX.wrap_socket(
        socket.create_connection((HOST, 443), timeout=60), server_hostname=HOST
    )
    started = time.perf_counter()
    conn.request("GET", path, headers=headers)
    response = conn.getresponse()
    body = response.read()
    elapsed = round((time.perf_counter() - started) * 1000)
    lowered = {k.lower(): v for k, v in response.getheaders()}
    conn.close()
    return response.status, elapsed, lowered, body


def section(title: str) -> None:
    print(f"\n===== {title} =====")


def probe_404_semantics() -> None:
    """未知路径到底是不是 404，以及它渲染的是哪一份文档。"""
    section("404 语义")
    for path in (
        "/definitely-not-a-page",
        "/a/b/c",
        "/reports/does-not-exist",
        "/ZZZZZZ",
        "/blocked/wechat",
    ):
        status, ms, headers, body = fetch(path)
        text = body.decode("utf-8", "replace")
        title = re.search(r"<title>(.*?)</title>", text)
        marker = re.search(r"(404|notFound|not-found|页面不存在|找不到)", text)
        print(
            f"{path:<28} status={status} {ms:>5}ms {len(body):>7}B "
            f"title={title.group(1)[:40] if title else '<无>'} "
            f"marker={marker.group(1) if marker else '<无>'}"
        )


def probe_static_assets() -> None:
    """首屏引用的静态资源是否可长缓存、是否有内容指纹。"""
    section("静态资源")
    _, _, _, body = fetch("/", {"Accept-Encoding": "gzip"})
    text = body.decode("latin-1")
    assets = sorted(set(re.findall(r"/_next/static/[A-Za-z0-9_./@~-]+", text)))
    print(f"首屏引用静态资源 {len(assets)} 个")
    for asset in assets[:5]:
        status, ms, headers, payload = fetch(asset, {"Accept-Encoding": "gzip"})
        print(
            f"  {asset[:56]:<58} {status} {len(payload):>7}B "
            f"cache={headers.get('cache-control', '<缺失>')} "
            f"etag={'有' if headers.get('etag') else '无'} "
            f"enc={headers.get('content-encoding', 'identity')}"
        )


def probe_security_headers() -> None:
    """生产站点的安全响应头基线（含鉴权 Cookie 的站点尤其关键）。"""
    section("安全响应头")
    wanted = (
        "strict-transport-security",
        "content-security-policy",
        "x-content-type-options",
        "x-frame-options",
        "referrer-policy",
        "permissions-policy",
        "cross-origin-opener-policy",
        "cross-origin-embedder-policy",
    )
    for path in ("/", "/login", "/reports"):
        _, _, headers, _ = fetch(path)
        present = [k for k in wanted if k in headers]
        missing = [k for k in wanted if k not in headers]
        print(f"{path:<12} 有={len(present)} 缺={','.join(missing)}")


def probe_page_budget() -> None:
    """首屏字节预算：HTML 压缩前后、以及 API 冷热差异。"""
    section("首屏预算 / 冷热")
    for path in ("/", "/login", "/reports"):
        _, _, _, raw = fetch(path, {"Accept-Encoding": "identity"})
        _, _, _, gz = fetch(path, {"Accept-Encoding": "gzip"})
        _, _, headers, _ = fetch(path)
        print(
            f"{path:<10} identity={len(raw):>7}B gzip={len(gz):>6}B "
            f"ratio={len(gz) / max(len(raw), 1):.2%} "
            f"cc={headers.get('cache-control', '<缺失>')[:46]}"
        )


def probe_redirects() -> None:
    """规范化：尾斜杠与 www 是否收敛到唯一 URL。"""
    section("URL 规范化")
    for path in ("/api/v1/health/", "/reports/", "/login/"):
        status, ms, headers, body = fetch(path)
        print(
            f"{path:<20} status={status} {len(body):>6}B "
            f"location={headers.get('location', '<无>')}"
        )


def main() -> int:
    for step in (
        probe_404_semantics,
        probe_static_assets,
        probe_security_headers,
        probe_page_budget,
        probe_redirects,
    ):
        try:
            step()
        except Exception as exc:
            print(f"[{step.__name__}] 失败: {exc!r}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
