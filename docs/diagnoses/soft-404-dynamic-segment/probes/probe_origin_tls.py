"""补充取证：静态资源缓存头 / www 与 apex 规范化 / 首屏资源数量。

只发 GET，不带凭证。用法：
    python docs/diagnoses/page-shell-hardening/probe_assets.py
"""

from __future__ import annotations

import re
import socket
import ssl
import time
import http.client

CTX = ssl.create_default_context()


def fetch(host: str, path: str, extra: dict[str, str] | None = None):
    """按指定 SNI/Host 取一次，返回 (状态, 耗时ms, 头字典, 正文bytes)。"""
    headers = {"Accept": "*/*", "User-Agent": "aragon-diagnose/1.0", "Host": host}
    headers.update(extra or {})
    conn = http.client.HTTPSConnection(host, timeout=60)
    conn.sock = CTX.wrap_socket(
        socket.create_connection((host, 443), timeout=60), server_hostname=host
    )
    started = time.perf_counter()
    conn.request("GET", path, headers=headers)
    response = conn.getresponse()
    body = response.read()
    elapsed = round((time.perf_counter() - started) * 1000)
    lowered = {k.lower(): v for k, v in response.getheaders()}
    conn.close()
    return response.status, elapsed, lowered, body


def probe_static_assets() -> None:
    """首屏静态资源：是否有内容指纹、是否长缓存、是否压缩。"""
    print("===== 静态资源（identity 编码下抽取，避免 gzip 二进制误判）=====")
    _, _, _, body = fetch("aragontrading.online", "/")
    text = body.decode("utf-8", "replace")
    assets = sorted(set(re.findall(r"/_next/static/[A-Za-z0-9_./~-]+", text)))
    print(f"首屏引用 /_next/static 资源 {len(assets)} 个，长度 {len(body)}B")
    for asset in assets[:6]:
        status, ms, headers, payload = fetch(
            "aragontrading.online", asset, {"Accept-Encoding": "gzip"}
        )
        print(
            f"  {asset[:60]:<62} {status} {len(payload):>7}B "
            f"cache={headers.get('cache-control', '<缺失>')} "
            f"etag={'有' if headers.get('etag') else '无'} "
            f"enc={headers.get('content-encoding', 'identity')}"
        )


def probe_www() -> None:
    """www 与 apex 是否是同一个站点（重复内容 / Cookie 作用域）。"""
    print("\n===== www 与 apex 规范化 =====")
    for host in ("aragontrading.online", "www.aragontrading.online"):
        try:
            status, ms, headers, body = fetch(host, "/")
            print(
                f"{host:<30} {status} {ms:>5}ms {len(body):>7}B "
                f"location={headers.get('location', '<无>')} "
                f"hsts={headers.get('strict-transport-security', '<缺失>')}"
            )
        except OSError as exc:
            print(f"{host:<30} 连接失败 {exc!r}")


def probe_tls() -> None:
    """TLS 版本与证书主体（有无 HSTS 决定是否值得强制）。"""
    print("\n===== TLS =====")
    ctx = ssl.create_default_context()
    with socket.create_connection(("aragontrading.online", 443), timeout=30) as raw:
        with ctx.wrap_socket(raw, server_hostname="aragontrading.online") as tls:
            cert = tls.getpeercert()
            print(f"  协议={tls.version()} 加密={tls.cipher()[0]}")
            san = [v for k, v in cert.get("subjectAltName", ()) if k == "DNS"]
            print(f"  证书域名={san}")
            print(f"  有效期至={cert.get('notAfter')}")


def main() -> int:
    for step in (probe_static_assets, probe_www, probe_tls):
        try:
            step()
        except Exception as exc:
            print(f"[{step.__name__}] 失败: {exc!r}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
