"""取证：/reports 首屏 HTML 为何 143KB —— 数一数内联了多少行。

只发 GET，不带凭证。用法：
    python docs/diagnoses/page-shell-hardening/probe_reports_rows.py
"""

from __future__ import annotations

import re
import socket
import ssl
import http.client

HOST = "aragontrading.online"
CTX = ssl.create_default_context()


def fetch(path: str):
    """按 identity 编码取一次，返回 (状态, 头字典, 正文)。"""
    conn = http.client.HTTPSConnection(HOST, timeout=60)
    conn.sock = CTX.wrap_socket(
        socket.create_connection((HOST, 443), timeout=60), server_hostname=HOST
    )
    conn.request("GET", path, headers={"Accept-Encoding": "identity"})
    response = conn.getresponse()
    body = response.read()
    headers = {k.lower(): v for k, v in response.getheaders()}
    conn.close()
    return response.status, headers, body


def main() -> int:
    status, headers, body = fetch("/reports")
    text = body.decode("utf-8", "replace")
    print(f"/reports status={status} bytes={len(body)}")

    # 服务端渲染的报告链接数量 = 首屏真正铺了多少行
    links = set(re.findall(r'href="/\?report=([0-9a-f-]{8,})"', text))
    alt = set(re.findall(r'/reports/([0-9a-f-]{8,})', text))
    print(f"  唯一报告深链 {len(links)} 个；/reports/<id> 形式 {len(alt)} 个")

    rows = re.findall(r'data-report-row|role="row"|<tr', text)
    print(f"  行标记出现 {len(rows)} 次")

    # 分页控件是否存在（有则说明首屏只铺一页）
    for marker in ("下一页", "上一页", "next", "cursor", "page="):
        print(f"  含 {marker!r}: {marker in text}")

    print(f"  cache-control={headers.get('cache-control')}")
    print(f"  vary={headers.get('vary', '<缺失>')}")
    print(f"  content-encoding={headers.get('content-encoding', 'identity')}")

    # 首屏 HTML 里内联的 JSON 负载有多大（RSC flight data）
    flights = re.findall(r'self\.__next_f\.push\((.{0,80})', text)
    print(f"  __next_f.push 片段 {len(flights)} 个")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
