"""最小复现用：一个把 `/api/v1/capabilities` 拖慢 9 秒的透明反向代理。

为什么要它：症状 1 的因果链是
    SSR `api.capabilities()`（上限 8000 ms）
      → 后端冷路径 9918 ms
      → `AbortError` → `web/app/[symbol]/page.tsx:39-57` 的 catch 兜底
      → 横幅「示例模式 · 未安装 aragon CLI」

真机上"冷"这个状态由三层缓存 TTL 决定（60s / 600s），不可控；本代理把
"capabilities 很慢"变成一个**确定性**输入，于是可以在同一份构建上做 A/B：

    A: INTERNAL_API_BASE=http://127.0.0.1:8011  (本代理，capabilities 慢 9s) → 期望「示例模式」
    B: INTERNAL_API_BASE=http://127.0.0.1:8000  (直连，热路径 ~11ms)          → 期望「引擎已就绪」

用法（在 API 主机上）::

    python3 /tmp/capslow_proxy.py 8011 9.0        # 监听 127.0.0.1:8011，capabilities 延迟 9s
"""

from __future__ import annotations

import sys
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

UPSTREAM = "http://127.0.0.1:8000"
SLOW_PREFIX = "/api/v1/capabilities"
FORWARD_HEADERS = ("content-type", "cache-control", "set-cookie")


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    delay = 9.0

    def _proxy(self) -> None:
        path = self.path
        if SLOW_PREFIX in path:
            print(f"[stub] delaying {self.delay}s: {path}", flush=True)
            time.sleep(self.delay)
        length = int(self.headers.get("content-length") or 0)
        body = self.rfile.read(length) if length else None
        request = urllib.request.Request(
            f"{UPSTREAM}{path}", data=body, method=self.command
        )
        for name in ("cookie", "content-type", "accept", "authorization"):
            value = self.headers.get(name)
            if value:
                request.add_header(name, value)
        try:
            with urllib.request.urlopen(request, timeout=60) as response:
                payload = response.read()
                status = response.status
                headers = response.headers
        except urllib.error.HTTPError as exc:  # 让 401/404 也原样透传
            payload = exc.read()
            status = exc.code
            headers = exc.headers
        self.send_response(status)
        for name in FORWARD_HEADERS:
            value = headers.get(name) if headers else None
            if value:
                self.send_header(name, value)
        self.send_header("content-length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    do_GET = _proxy
    do_POST = _proxy

    def log_message(self, fmt: str, *args) -> None:  # noqa: A003 - 基类签名
        print(f"[stub] {fmt % args}", flush=True)


def main() -> None:
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8011
    Handler.delay = float(sys.argv[2]) if len(sys.argv) > 2 else 9.0
    print(f"[stub] listening on 127.0.0.1:{port} → {UPSTREAM} (capabilities +{Handler.delay}s)", flush=True)
    ThreadingHTTPServer(("127.0.0.1", port), Handler).serve_forever()


if __name__ == "__main__":
    main()
