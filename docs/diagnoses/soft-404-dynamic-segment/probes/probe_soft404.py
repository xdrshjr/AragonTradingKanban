"""定性取证：soft-404 页面到底渲染了「骨架」还是「404 文案」，以及标题为何不一致。

只发 GET，不带凭证。用法：
    python docs/diagnoses/page-shell-hardening/probe_soft404.py
"""

from __future__ import annotations

import http.client
import socket
import ssl

HOST = "aragontrading.online"
CTX = ssl.create_default_context()

# 骨架屏（web/app/[symbol]/loading.tsx）与 404 文案（web/app/[symbol]/not-found.tsx）
# 各自独有的锚点，用来判断响应体里出现的究竟是哪一个。
SKELETON_MARKERS = ("animate-pulse", "skeleton")
NOT_FOUND_MARKERS = ("404", "notFound", "页面不存在", "找不到")


def fetch(path: str) -> tuple[int, str]:
    """按 identity 取一次，返回 (状态码, 正文字符串)。"""
    conn = http.client.HTTPSConnection(HOST, timeout=60)
    conn.sock = CTX.wrap_socket(
        socket.create_connection((HOST, 443), timeout=60), server_hostname=HOST
    )
    conn.request("GET", path, headers={"Accept-Encoding": "identity"})
    response = conn.getresponse()
    body = response.read().decode("utf-8", "replace")
    status = response.status
    conn.close()
    return status, body


def describe(path: str) -> None:
    status, body = fetch(path)
    skeleton = [m for m in SKELETON_MARKERS if m in body]
    missing = [m for m in NOT_FOUND_MARKERS if m in body]
    import re

    title = re.search(r"<title>(.*?)</title>", body)
    heading = re.search(r"<h1[^>]*>(.*?)</h1>", body, re.S)
    print(f"{path}")
    print(f"  status      = {status}")
    print(f"  长度        = {len(body)}B")
    print(f"  title       = {title.group(1) if title else '<无>'}")
    print(f"  h1          = {re.sub('<[^>]+>', '', heading.group(1)).strip()[:60] if heading else '<无>'}")
    print(f"  骨架锚点    = {skeleton}")
    print(f"  404 锚点    = {missing}")
    print()


def main() -> int:
    for path in (
        "/definitely-not-a-page",
        "/ZZZZZZ",
        "/a/b/c",
        "/reports/does-not-exist",
    ):
        describe(path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
