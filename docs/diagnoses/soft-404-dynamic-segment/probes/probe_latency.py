"""分阶段测量生产端点耗时：DNS / TCP / TLS / TTFB / 总时长。

诊断用脚手架（read-only，只发 GET，不带任何凭证）。用法：
    python docs/diagnoses/health-check-latency/probe_phases.py [path ...]
"""

from __future__ import annotations

import socket
import ssl
import sys
import time
import http.client

HOST = "aragontrading.online"
DEFAULT_PATHS = ("/api/v1/health",)


def measure_once(host: str, path: str, *, reuse: bool = False) -> dict[str, object]:
    """测量一次 GET 的四个阶段耗时（毫秒），连接不复用。"""
    result: dict[str, object] = {"path": path}

    started = time.perf_counter()
    try:
        infos = socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)
        addr = infos[0][4][0]
    except OSError as exc:  # DNS 失败就是结论本身
        result.update(ok=False, stage="dns", error=str(exc))
        return result
    result["dns_ms"] = round((time.perf_counter() - started) * 1000)

    raw = socket.create_connection((addr, 443), timeout=30)
    result["tcp_ms"] = round((time.perf_counter() - started) * 1000)

    ctx = ssl.create_default_context()
    tls_started = time.perf_counter()
    try:
        tls = ctx.wrap_socket(raw, server_hostname=host)
    except ssl.SSLError as exc:
        result.update(ok=False, stage="tls", error=str(exc))
        return result
    result["tls_ms"] = round((time.perf_counter() - tls_started) * 1000)

    conn = http.client.HTTPSConnection(host, timeout=30)
    conn.sock = tls
    request_started = time.perf_counter()
    try:
        conn.request("GET", path, headers={"Accept": "application/json"})
        response = conn.getresponse()
        body = response.read()
    except OSError as exc:
        result.update(ok=False, stage="http", error=str(exc))
        return result
    finally:
        conn.close()

    result.update(
        ok=True,
        status=response.status,
        ttfb_ms=round((time.perf_counter() - request_started) * 1000),
        total_ms=round((time.perf_counter() - started) * 1000),
        bytes=len(body),
        body=body[:200].decode("utf-8", "replace"),
    )
    return result


def main(argv: list[str]) -> int:
    paths = tuple(argv[1:]) or DEFAULT_PATHS
    for path in paths:
        for attempt in range(3):
            row = measure_once(HOST, path)
            print(
                f"{path} #{attempt} status={row.get('status')} "
                f"dns={row.get('dns_ms')} tcp={row.get('tcp_ms')} "
                f"tls={row.get('tls_ms')} ttfb={row.get('ttfb_ms')} "
                f"total={row.get('total_ms')}ms err={row.get('error')}"
            )
        print("-" * 72)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
