#!/usr/bin/env bash
# ============================================================================
# ops/smoke.sh — 只读冒烟（不发写请求、不改任何文件、不重启任何服务）
#   检查四件事，任一失败即非零退出（退出码可被发版/巡检脚本直接消费）：
#     1. GET /api/v1/health        → 200 且 status=ok、db=ok
#     2. GET /                    → 200（首页可渲染）
#     3. GET /pricing             → 200（定价页可渲染）
#     4. GET /api/v1/capabilities → 200 且是合法 JSON（含 agentMode / aragon）
#   为什么匿名：这四条都在公开读面上（policy.py 里 /health、/capabilities 是
#   public，/ 与 /pricing 是页面路由）。冒烟因此**不读也不发送 API_TOKEN** ——
#   一个只读健康检查不需要凭据，少一处凭据传递就少一处泄露面。
#   用法：bash ops/smoke.sh [--base https://aragontrading.online] [--timeout 15]
#         SMOKE_BASE=http://127.0.0.1:3000 bash ops/smoke.sh   # 本机直连 web
# ============================================================================
set -euo pipefail

BASE="${SMOKE_BASE:-${DOMAIN:-https://aragontrading.online}}"
TIMEOUT="${SMOKE_TIMEOUT:-15}"
BRAND="${SMOKE_BRAND:-Aragon Research Terminal}"

while [ $# -gt 0 ]; do
  case "$1" in
    --base)
      # 缺参数必须也是 2（参数/环境错误），而不是 shift 失败后落到 1（会被当成"某项
      # 检查失败"误读）。先验个位数再 shift，报错文本里能说清缺的是什么。
      [ $# -ge 2 ] || { echo "--base 需要一个 URL（http:// 或 https:// 开头）" >&2; exit 2; }
      BASE="$2"; shift 2 ;;
    --timeout)
      [ $# -ge 2 ] || { echo "--timeout 需要一个整数秒" >&2; exit 2; }
      TIMEOUT="$2"; shift 2 ;;
    -h|--help)
      # 只打印文件头的注释块（以 # 开头的连续行），不要把代码本身当文档吐出来。
      awk 'NR == 1 { next } /^#/ { sub(/^# ?/, ""); print; next } { exit }' "$0"
      exit 0 ;;
    *) echo "未知参数: $1（--base / --timeout / --help）" >&2; exit 2 ;;
  esac
done

case "$BASE" in
  http://*|https://*) : ;;
  *) echo "base 必须以 http:// 或 https:// 开头（收到: $BASE）" >&2; exit 2 ;;
esac
BASE="${BASE%/}"
case "$TIMEOUT" in ''|*[!0-9]*) echo "timeout 必须是整数秒（收到: $TIMEOUT）" >&2; exit 2 ;; esac

command -v curl >/dev/null 2>&1 || { echo "缺少 curl —— 无法执行只读冒烟" >&2; exit 2; }
PY="${PY:-python3}"
if ! "$PY" -c 'import json' >/dev/null 2>&1; then
  if python -c 'import json' >/dev/null 2>&1; then PY=python; else
    echo "缺少可用的 Python（用于解析 JSON 响应）" >&2; exit 2
  fi
fi

TMPDIR_SMOKE=$(mktemp -d)
cleanup() { rm -rf "$TMPDIR_SMOKE"; }
trap cleanup EXIT

FAIL=0
ok()  { printf '  [✓] %-28s %s\n' "$1" "$2"; }
bad() { printf '  [✗] %-28s %s\n' "$1" "$2"; FAIL=$((FAIL + 1)); }

# 只读 GET：把 body 落到临时文件并把 HTTP 状态码打到 stdout。
# 连不上（curl 退出码 7 / 超时 28）时把状态码兜成 000，而不是让 set -e 中断整轮检查
# —— "三项过了、一项连不上"比"什么都没查"有用得多。
fetch() {
  local url="$1" out="$2"
  curl -sS -o "$out" -w '%{http_code}' --max-time "$TIMEOUT" "$url" 2>/dev/null || true
}

echo "Aragon Trading Kanban · 只读冒烟"
echo "  base = $BASE   timeout = ${TIMEOUT}s"
echo "────────────────────────────────────────────────────────────────"

# ── 1. /api/v1/health ───────────────────────────────────────────────────────
HC=$(fetch "$BASE/api/v1/health" "$TMPDIR_SMOKE/health.json")
if [ "$HC" != "200" ]; then
  bad "/api/v1/health" "HTTP ${HC:-000}（期望 200）"
  [ -s "$TMPDIR_SMOKE/health.json" ] && sed -n '1,5p' "$TMPDIR_SMOKE/health.json" | sed 's/^/      /'
else
  HCHECK=$("$PY" - "$TMPDIR_SMOKE/health.json" <<'PY' 2>/dev/null || true
import json
import sys

try:
    with open(sys.argv[1], encoding='utf-8') as handle:
        data = json.load(handle)
except Exception as exc:
    print('unparseable:%s' % exc)
    raise SystemExit(0)
status = data.get('status')
db = data.get('db')
commit = data.get('commit')
print('%s|%s|%s' % (status, db, commit))
PY
)
  STATUS="${HCHECK%%|*}"; REST="${HCHECK#*|}"
  DB_STATE="${REST%%|*}"; COMMIT="${REST#*|}"
  if [ "$STATUS" = "ok" ] && [ "$DB_STATE" = "ok" ]; then
    ok "/api/v1/health" "HTTP 200 status=$STATUS db=$DB_STATE commit=${COMMIT:-None}"
  else
    bad "/api/v1/health" "HTTP 200 但 status=${STATUS:-?} db=${DB_STATE:-?}（期望 ok/ok）"
  fi
fi

# ── 2. 首页 ─────────────────────────────────────────────────────────────────
WC=$(fetch "$BASE/" "$TMPDIR_SMOKE/home.html")
if [ "$WC" != "200" ]; then
  bad "首页 /" "HTTP ${WC:-000}（期望 200）"
else
  BYTES=$(wc -c < "$TMPDIR_SMOKE/home.html" | tr -d ' ')
  if [ "${BYTES:-0}" -lt 512 ]; then
    bad "首页 /" "HTTP 200 但响应只有 ${BYTES:-0} 字节（空壳页面）"
  else
    ok "首页 /" "HTTP 200（${BYTES} 字节）"
    if grep -qi "$BRAND" "$TMPDIR_SMOKE/home.html"; then
      ok "首页品牌标识" "命中「$BRAND」"
    else
      # 文案微调不该把冒烟打红：提醒但不判失败。
      echo "  [!] 首页没匹配到「$BRAND」—— 只是提醒，检查 web 产物是否为本次构建"
    fi
  fi
fi

# ── 3. /pricing ─────────────────────────────────────────────────────────────
PC=$(fetch "$BASE/pricing" "$TMPDIR_SMOKE/pricing.html")
if [ "$PC" != "200" ]; then
  bad "/pricing" "HTTP ${PC:-000}（期望 200）"
else
  PBYTES=$(wc -c < "$TMPDIR_SMOKE/pricing.html" | tr -d ' ')
  if [ "${PBYTES:-0}" -lt 512 ]; then
    bad "/pricing" "HTTP 200 但响应只有 ${PBYTES:-0} 字节（空壳页面）"
  else
    ok "/pricing" "HTTP 200（${PBYTES} 字节）"
  fi
fi

# ── 4. /api/v1/capabilities ─────────────────────────────────────────────────
CC=$(fetch "$BASE/api/v1/capabilities" "$TMPDIR_SMOKE/capabilities.json")
if [ "$CC" != "200" ]; then
  bad "/api/v1/capabilities" "HTTP ${CC:-000}（期望 200）"
else
  CHECK=$("$PY" - "$TMPDIR_SMOKE/capabilities.json" <<'PY' 2>/dev/null || true
import json
import sys

try:
    with open(sys.argv[1], encoding='utf-8') as handle:
        data = json.load(handle)
except Exception as exc:
    print('unparseable:%s' % exc)
    raise SystemExit(0)
if not isinstance(data, dict):
    print('not-an-object')
    raise SystemExit(0)
agent = data.get('aragon')
mode = data.get('agentMode')
if not isinstance(agent, dict):
    print('missing-aragon-object')
    raise SystemExit(0)
print('ok|%s|%s|%s' % (mode, agent.get('canStructured'), agent.get('degradedReason')))
PY
)
  case "$CHECK" in
    ok\|*)
      REST="${CHECK#ok|}"
      MODE="${REST%%|*}"; REST="${REST#*|}"
      CAN="${REST%%|*}"; DEGRADED="${REST#*|}"
      ok "/api/v1/capabilities" "HTTP 200 agentMode=$MODE canStructured=$CAN degraded=${DEGRADED:-None}" ;;
    unparseable:*)
      bad "/api/v1/capabilities" "HTTP 200 但响应不是合法 JSON（${CHECK#unparseable:}）" ;;
    *)
      bad "/api/v1/capabilities" "HTTP 200 但响应形状不对（${CHECK:-空}）" ;;
  esac
fi

echo "────────────────────────────────────────────────────────────────"
if [ "$FAIL" -eq 0 ]; then
  echo "结论：只读冒烟全部通过（4/4）"
  exit 0
fi
echo "结论：$FAIL 项失败 —— 只读冒烟不通过" >&2
exit 1
