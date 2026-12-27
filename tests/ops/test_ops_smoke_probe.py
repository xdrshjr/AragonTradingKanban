"""WP ops ⑤：新增 deploy/ops/smoke.sh 只读冒烟，任一项失败退出码非零。

用本地 stub HTTP 服务真发请求：判据是「四项检查 × 各失败面的退出码」，这是脚本
存在的全部理由 —— 任何一项失败都必须非零退出，否则它不能当发版判据。
"""

from __future__ import annotations

import http.server
import json
import threading
import os
from pathlib import Path

import pytest

from helpers import OPS, python_bin, run_script, to_posix

SMOKE = OPS / "smoke.sh"

HOME_BODY = (
    "<!doctype html><html><head><title>Aragon Research Terminal</title></head>"
    "<body>" + ("x" * 700) + "</body></html>"
)
PRICING_BODY = "<!doctype html><html><body>" + ("y" * 700) + "</body></html>"
HEALTH_OK = {"status": "ok", "db": "ok", "commit": "abc1234"}
CAPS_OK = {"agentMode": "auto", "aragon": {"canStructured": True, "degradedReason": None}}


class _State:
    """每个用例自己改这几个字段，服务端按当前状态应答。"""

    health_code = 200
    health_body = HEALTH_OK
    home_code = 200
    home_body = HOME_BODY
    pricing_code = 200
    pricing_body = PRICING_BODY
    caps_code = 200
    caps_body = CAPS_OK
    seen: list[tuple[str, dict[str, str]]] = []


class _Handler(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *args):  # 静音
        pass

    def do_GET(self):  # noqa: N802
        _State.seen.append((self.path, dict(self.headers)))
        table = {
            "/api/v1/health": (_State.health_code, _State.health_body),
            "/": (_State.home_code, _State.home_body),
            "/pricing": (_State.pricing_code, _State.pricing_body),
            "/api/v1/capabilities": (_State.caps_code, _State.caps_body),
        }
        code, body = table.get(self.path, (404, "not found"))
        payload = body if isinstance(body, str) else json.dumps(body)
        data = payload.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_POST(self):  # noqa: N802 - 出现写请求就记下来，用来验只读
        _State.seen.append(("POST " + self.path, dict(self.headers)))
        self.send_response(405)
        self.send_header("Content-Length", "0")
        self.end_headers()


@pytest.fixture()
def server():
    """本地 stub HTTP 服务；每个用例拿到干净的响应状态。"""
    _State.health_code, _State.health_body = 200, HEALTH_OK
    _State.home_code, _State.home_body = 200, HOME_BODY
    _State.pricing_code, _State.pricing_body = 200, PRICING_BODY
    _State.caps_code, _State.caps_body = 200, CAPS_OK
    _State.seen = []
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    thread = threading.Thread(target=srv.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{srv.server_address[1]}"
    srv.shutdown()
    srv.server_close()


def _smoke(bash, base: str, *extra: str, env_extra: dict[str, str] | None = None):
    env = {"PY": python_bin(), "SMOKE_TIMEOUT": "5"}
    env.update(env_extra or {})
    return run_script(bash, SMOKE, ["--base", base, "--timeout", "5", *extra], env=env)


def test_smoke_passes_when_all_four_checks_are_healthy(bash, server) -> None:
    """四项健康 ⇒ 退出 0、四项各有一条 [✓]、结论说 4/4。"""
    r = _smoke(bash, server)
    assert r.returncode == 0, r.stdout + r.stderr
    # 四项门禁各一行 [✓]（品牌标识命中是额外的提醒行，不算第五项门禁）
    for label in ("/api/v1/health", "首页 /", "/pricing", "/api/v1/capabilities"):
        assert f"[✓] {label}" in r.stdout, f"缺少 {label} 的通过行:\n{r.stdout}"
    assert "4/4" in r.stdout
    paths = [p for p, _ in _State.seen]
    assert paths == ["/api/v1/health", "/", "/pricing", "/api/v1/capabilities"]


def test_smoke_sends_only_get_and_no_credentials(bash, server) -> None:
    """只读：没有写请求；即使环境里有 API_TOKEN，也一个都不发出去。"""
    r = _smoke(bash, server, env_extra={"API_TOKEN": "leak-me-not"})
    assert r.returncode == 0, r.stdout + r.stderr
    assert all(not p.startswith("POST ") for p, _ in _State.seen)
    for path, headers in _State.seen:
        assert "Authorization" not in headers, f"{path} 带了 Authorization"
        assert "leak-me-not" not in json.dumps(headers)


def test_smoke_fails_nonzero_when_health_is_503(bash, server) -> None:
    """api 健康检查失败 ⇒ 非零退出。"""
    _State.health_code = 503
    r = _smoke(bash, server)
    assert r.returncode != 0, r.stdout
    assert "[✗] /api/v1/health" in r.stdout
    assert "503" in r.stdout


def test_smoke_fails_when_health_body_says_degraded(bash, server) -> None:
    """200 但 status/db 不是 ok（半死状态）也必须失败。"""
    _State.health_body = {"status": "degraded", "db": "error", "commit": "abc"}
    r = _smoke(bash, server)
    assert r.returncode != 0, r.stdout
    assert "[✗] /api/v1/health" in r.stdout
    assert "degraded" in r.stdout or "error" in r.stdout


def test_smoke_fails_when_home_is_500(bash, server) -> None:
    _State.home_code = 500
    r = _smoke(bash, server)
    assert r.returncode != 0, r.stdout
    assert "[✗] 首页 /" in r.stdout


def test_smoke_fails_when_home_is_empty_shell(bash, server) -> None:
    """200 但响应体是空壳（< 512 字节）⇒ 不算过。"""
    _State.home_body = "<html></html>"
    r = _smoke(bash, server)
    assert r.returncode != 0, r.stdout
    assert "空壳页面" in r.stdout


def test_smoke_fails_when_pricing_is_404(bash, server) -> None:
    _State.pricing_code = 404
    r = _smoke(bash, server)
    assert r.returncode != 0, r.stdout
    assert "[✗] /pricing" in r.stdout


def test_smoke_fails_when_capabilities_is_not_json(bash, server) -> None:
    _State.caps_code = 200
    _State.caps_body = "not json at all"
    r = _smoke(bash, server)
    assert r.returncode != 0, r.stdout
    assert "[✗] /api/v1/capabilities" in r.stdout
    assert "JSON" in r.stdout.upper()


def test_smoke_fails_when_capabilities_lacks_aragon_object(bash, server) -> None:
    """形状不对（缺 aragon 对象）也必须失败，而不是只看 HTTP 200。"""
    _State.caps_body = {"agentMode": "auto"}
    r = _smoke(bash, server)
    assert r.returncode != 0, r.stdout
    assert "[✗] /api/v1/capabilities" in r.stdout
    assert "missing-aragon-object" in r.stdout


def test_smoke_fails_nonzero_when_nothing_is_listening(bash) -> None:
    """连不上（端口没人听）⇒ 四项全 ✗、非零退出，而不是 set -e 中断在半路。"""
    r = _smoke(bash, "http://127.0.0.1:9", env_extra={"SMOKE_TIMEOUT": "2"})
    assert r.returncode != 0
    assert r.stdout.count("[✗]") == 4, r.stdout
    assert "000" in r.stdout


def test_smoke_rejects_bad_base_url_with_exit_2(bash, server) -> None:
    """参数/环境错误走退出码 2，不混同于「某项检查失败」。"""
    r = _smoke(bash, "ftp://example.com")
    assert r.returncode == 2, r.stdout + r.stderr


def test_smoke_rejects_non_integer_timeout_with_exit_2(bash, server) -> None:
    r = run_script(bash, SMOKE, ["--base", server, "--timeout", "abc"], env={"PY": python_bin()})
    assert r.returncode == 2, r.stdout + r.stderr


def test_smoke_help_exits_zero_without_network(bash) -> None:
    """--help 只打印文件头注释，不发任何请求。"""
    r = run_script(bash, SMOKE, ["--help"], env={"PY": python_bin()})
    assert r.returncode == 0, r.stderr
    assert "/api/v1/health" in r.stdout and "/pricing" in r.stdout
    assert "set -euo" not in r.stdout


def test_smoke_brand_mismatch_is_only_a_reminder(bash, server) -> None:
    """品牌文案没匹配到只是提醒（[!]），不判失败 —— 文案微调不该把冒烟打红。"""
    _State.home_body = "<!doctype html><html><body>" + ("z" * 700) + "</body></html>"
    r = _smoke(bash, server)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "提醒" in r.stdout or "[!]" in r.stdout
    assert "[✓] 首页 /" in r.stdout


def test_smoke_output_says_which_items_failed(bash, server) -> None:
    """失败时结论里给出失败项数量（可被发版/巡检脚本直接消费）。"""
    _State.pricing_code = 500
    _State.home_code = 500
    r = _smoke(bash, server)
    assert r.returncode != 0
    assert "2 项失败" in r.stdout or "2 项失败" in (r.stdout + r.stderr), r.stdout + r.stderr
