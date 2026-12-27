#!/usr/bin/env bash
# ============================================================================
# ops/status.sh — 一眼看清 aragontrading.online 这套服务现在怎么样
#   只读：不发写请求、不改文件、不重启任何服务。
#   覆盖：systemd 服务 / 端口 / 健康检查（api·web·nginx）/ 认证与安全 /
#         AI 引擎 / 数据 / 备份与 cron / 磁盘与证书。
#   用法：bash ops/status.sh（生产机上以 root 运行可读到 systemd 与磁盘细节）
#   退出码：始终 0（这是诊断输出，不是门禁；门禁是 ops/smoke.sh）
# ============================================================================
set -euo pipefail

# ★v15 用户与权限：写路由、capabilities 全量、/cost、/schedules、/agent/probe 不再对匿名开放。
# 脚本以 `service` 凭据（API_TOKEN）调用：环境变量优先，其次读服务的 .env。令牌只发往 https，
# 绝不明文发往 http://（本脚本里 http://… 只用来验证 301 跳转）。没有令牌就匿名请求，行为同以前的公开读。
# 本脚本在 `set -euo pipefail` 下运行，所以**每一条探针都必须显式容错**（|| true / 空值兜底）：
# 一个读不到的探针应该打印一条 ✗，而不是让整个诊断停在半路。
TOKEN="${API_TOKEN:-$(sed -n 's/^API_TOKEN=//p' /opt/aragon-trading/.env /opt/aragon-trading/api/.env 2>/dev/null | tail -1 || true)}"
curl() {
  local a
  for a in "$@"; do
    case "$a" in
      http://*) command curl "$@"; return 0 ;;
    esac
  done
  command curl ${TOKEN:+-H "Authorization: Bearer $TOKEN"} "$@"
}

D="${DOMAIN:-https://aragontrading.online}"
DIR="${ARAGON_DIR:-/opt/aragon-trading}"
DB="$DIR/api/data/app.db"
BACKUP_DIR="$DIR/.backups"
CRON_FILE="${CRON_FILE:-/etc/cron.d/aragon-trading-backup}"
PY="${PY:-python3}"
if ! "$PY" -c 'import sqlite3, json' >/dev/null 2>&1; then
  if python -c 'import sqlite3, json' >/dev/null 2>&1; then PY=python; fi
fi

hr() { printf '%.0s─' {1..64}; echo; }
row() { printf '  %-26s %s\n' "$1" "$2"; }
ok()  { printf '  [✓] %-22s %s\n' "$1" "$2"; }
bad() { printf '  [✗] %-22s %s\n' "$1" "$2"; }

# 每一条外部探针都走这些包装函数：失败只留空/降级文本，绝不触发 set -e。
# systemctl 读单个属性：读不到返回空串。
showv() { systemctl show -p "$1" --value "$2" 2>/dev/null || true; }
# 状态类（is-active / is-enabled）在"未激活"时退出码非 0，Assignment 会被 set -e 打中。
svc_state() { systemctl "$1" "$2" 2>/dev/null || true; }
# HTTP 状态码：连不上时 curl 退出 7，这里兜成 000（比空串更好读）。
code() { curl -s -o /dev/null -w '%{http_code}' --max-time "${2:-8}" "$1" 2>/dev/null || true; }
# 文件 mtime（epoch 秒）。
mtime() { stat -c %Y "$1" 2>/dev/null || echo ''; }
# 把秒数说成人话。
human_age() {
  local s="$1" d=0 h=0 m=0
  if [ "$s" -lt 0 ]; then s=0; fi
  d=$((s / 86400)); h=$(((s % 86400) / 3600)); m=$(((s % 3600) / 60))
  if [ "$d" -gt 0 ]; then printf '%d 天 %d 小时前' "$d" "$h"
  elif [ "$h" -gt 0 ]; then printf '%d 小时 %d 分钟前' "$h" "$m"
  else printf '%d 分钟前' "$m"; fi
}

FAIL=0   # 异常项计数（只用于结尾的结论行，不影响退出码）

echo "Aragon Trading Kanban · 生产状态（$(date '+%Y-%m-%d %H:%M:%S %Z')）"
hr

# ── 服务 ────────────────────────────────────────────────────────────────────
# 只列本项目自己的 unit 与 nginx；这台机器还有别的项目，本脚本不去动它们。
echo "服务"
for u in aragon-trading-api aragon-trading-web nginx; do
  a=$(svc_state is-active "$u")
  e=$(svc_state is-enabled "$u")
  if [ "$a" = "active" ]; then ok "$u" "$a / ${e:-?}"; else bad "$u" "$a / ${e:-?}"; FAIL=$((FAIL + 1)); fi
done

# ── 进程与端口 ──────────────────────────────────────────────────────────────
echo
echo "进程与端口"
row "api  Main PID" "$(showv MainPID aragon-trading-api)"
row "web  Main PID" "$(showv MainPID aragon-trading-web)"
row "内存 (api / web)" "$(showv MemoryCurrent aragon-trading-api | numfmt --to=iec 2>/dev/null || true) / $(showv MemoryCurrent aragon-trading-web | numfmt --to=iec 2>/dev/null || true)"
{ ss -ltnp 2>/dev/null | grep -E '127\.0\.0\.1:(3000|8000)\b' | sed 's/^/  /'; } || true

# ── 健康检查：api / web / nginx ─────────────────────────────────────────────
echo
echo "健康检查"
h=$(code http://127.0.0.1:8000/api/v1/health 5)
if [ "$h" = "200" ]; then ok "api :8000/health" "$h"; else bad "api :8000/health" "$h"; FAIL=$((FAIL + 1)); fi
w=$(code http://127.0.0.1:3000/ 5)
if [ "$w" = "200" ]; then ok "web :3000/" "$w"; else bad "web :3000/" "$w"; FAIL=$((FAIL + 1)); fi
p=$(code "$D/" 8)
if [ "$p" = "200" ]; then ok "public $D" "$p"; else bad "public $D" "$p"; FAIL=$((FAIL + 1)); fi
a_code=$(code "$D/api/v1/health" 8)
if [ "$a_code" = "200" ]; then ok "public /api/v1/health" "$a_code"; else bad "public /api/v1/health" "$a_code"; FAIL=$((FAIL + 1)); fi
# nginx：unit 活着 + 配置语法自检（nginx -t 只读，不改任何文件）+ 443 有 TLS 监听。
nginx_a=$(svc_state is-active nginx)
if [ "$nginx_a" = "active" ]; then ok "nginx" "$nginx_a"; else bad "nginx" "$nginx_a"; FAIL=$((FAIL + 1)); fi
if nginx -t >/dev/null 2>&1; then ok "nginx -t" "配置语法 ok"
else bad "nginx -t" "配置语法有错（看 nginx -t 原始输出）"; FAIL=$((FAIL + 1)); fi
tls_listen=$(ss -ltn 2>/dev/null | grep -cE ':(443)\b' || true)
if [ "${tls_listen:-0}" -ge 1 ]; then ok "443 监听" "$tls_listen 个入口"; else bad "443 监听" "没有进程监听 443"; FAIL=$((FAIL + 1)); fi

# ── 认证与安全（v15）────────────────────────────────────────────────────────
echo
echo "认证与安全（v15）"
# authMode 取自**正在运行的进程**（/auth/config 公开），不是 .env —— 配置文件说了不算，进程说了才算。
cfg=$(curl -s --max-time 5 http://127.0.0.1:8000/api/v1/auth/config 2>/dev/null || true)
am=$(printf '%s' "$cfg" | "$PY" -c "import json,sys; print(json.load(sys.stdin).get('authMode','?'))" 2>/dev/null || true)
if [ "$am" = "enforced" ]; then ok "auth: enforced" ""; else bad "auth: ${am:-unreachable}" "期望 enforced；open 会让所有访客拥有全部权限"; FAIL=$((FAIL + 1)); fi
# ★v16：自助找回（恢复码）开关，同样取自运行中的进程（管理员可在后台"系统设置"里改）。
rec=$(printf '%s' "$cfg" | "$PY" -c "import json,sys; print('on' if json.load(sys.stdin).get('recoveryEnabled') else 'off')" 2>/dev/null || true)
ok "recovery: ${rec:-?}" "（自助找回密码；关闭后只能找管理员 / 离线 CLI）"
# TRUST_PROXY / COOKIE_SECURE：systemd 单元的 Environment= 优先，其次是 .env（与进程读取顺序一致）。
unit_env() { systemctl show -p Environment --value aragon-trading-api 2>/dev/null | xargs -n1 2>/dev/null | sed -n "s/^$1=//p" | tail -1 || true; }
dot_env() { sed -n "s/^$1=//p" "$DIR/.env" "$DIR/api/.env" 2>/dev/null | tail -1 || true; }
tp=$(unit_env TRUST_PROXY); [ -z "$tp" ] && tp=$(dot_env TRUST_PROXY)
cs=$(unit_env COOKIE_SECURE); [ -z "$cs" ] && cs=$(dot_env COOKIE_SECURE)
case "$tp" in 1|true|yes|on) ok "trust_proxy: 1" "已信任 nginx 的 X-Forwarded-*";; *) bad "trust_proxy: ${tp:-0}" "nginx 之后必须为 1，否则所有访客共用 127.0.0.1 的限速桶"; FAIL=$((FAIL + 1));; esac
case "$cs" in 1|true|yes|on) ok "cookie_secure: 1" "";; *) bad "cookie_secure: ${cs:-auto}" "站点走 https 时建议显式设为 1"; FAIL=$((FAIL + 1));; esac
row "注册模式" "$(printf '%s' "$cfg" | "$PY" -c "import json,sys; print(json.load(sys.stdin).get('registrationMode','?'))" 2>/dev/null || true)"
"$PY" - "$DB" <<'PY' || true
import os
import sqlite3
import sys

db = sys.argv[1]
if not os.path.exists(db):
    print('  %-26s %s' % ('用户表', '（数据库不存在）'))
    raise SystemExit(0)
try:
    c = sqlite3.connect(f'file:{db}?mode=ro', uri=True)
    root = c.execute(
        "select username, password_is_default, must_change_password from users where role='root'"
    ).fetchone()
    if root is None:
        print('  [✗] %-22s %s' % ('root', '库里没有 root（服务启动一次会自动引导）'))
    elif root[1]:
        print('  [✗] %-22s %s' % ('root 仍是默认口令', '%s：请登录后立即修改（%s）' % (
            root[0], '下次登录会被强制改密' if root[2] else '未设强制改密！')))
    else:
        print('  [✓] %-22s %s' % ('root 口令已更换', root[0]))
    users = c.execute("select count(*) from users where status!='deleted'").fetchone()[0]
    print('  %-26s %s' % ('用户数（含管理员）', users))
    c.close()
except Exception as exc:  # 诊断脚本：读不到就说读不到，不中断其余小节
    print('  %-26s (%s)' % ('用户表', exc))
PY

# ── AI 引擎 ─────────────────────────────────────────────────────────────────
echo
echo "AI 引擎"
curl -s --max-time 20 "$D/api/v1/capabilities" 2>/dev/null | "$PY" -c "
import json, sys
try:
    d = json.load(sys.stdin)
except Exception:
    print('  (capabilities 不可读)')
    raise SystemExit(0)
a = d.get('aragon', {}) or {}
print('  %-26s %s' % ('agentMode', d.get('agentMode')))
print('  %-26s %s' % ('aragon 版本', a.get('version')))
print('  %-26s %s / %s' % ('provider / model', a.get('provider'), a.get('model')))
print('  %-26s %s' % ('结构化结果可用', a.get('canStructured')))
print('  %-26s %s' % ('submit_result 已注册', a.get('hasSubmitResult')))
print('  %-26s %s' % ('keySource', a.get('keySource')))
print('  %-26s %s' % ('降级原因', a.get('degradedReason') or '（无）'))
" 2>/dev/null || echo "  (capabilities 不可读)"

# ── 数据 ────────────────────────────────────────────────────────────────────
echo
echo "数据"
"$PY" - "$DB" <<'PY' || true
import os
import sqlite3
import sys

db = sys.argv[1]
if not os.path.exists(db):
    print('  (数据库不存在)')
    raise SystemExit(0)
c = sqlite3.connect(f'file:{db}?mode=ro', uri=True)
for label, q in [('instrument', 'select count(*) from instruments'),
                 ('watchlist', 'select count(*) from watchlist'),
                 ('report', 'select count(*) from reports'),
                 ('run', 'select count(*) from runs'),
                 ('run 失败', "select count(*) from runs where status='failed'"),
                 ('成本已估($)', 'select coalesce(round(sum(usd_est),4),0) from cost_ledger'),
                 ('成本已核($)', 'select coalesce(round(sum(usd),4),0) from cost_ledger')]:
    try:
        print('  %-26s %s' % (label, c.execute(q).fetchone()[0]))
    except Exception as exc:
        print('  %-26s (%s)' % (label, exc))
c.close()
print('  %-26s %s' % ('db 大小', '%.1f MB' % (os.path.getsize(db) / 1048576)))
PY

# ── 备份与定时任务 ──────────────────────────────────────────────────────────
# ★本轮新增：备份的**新鲜度**过去完全没人看 —— 一条静默失效的 cron 可以三个月不吭声，
#   直到真要恢复那天才发现 .backups 里最后一份是三个月前的。这里把三件事说清楚：
#   最近一份备份是什么时候、它有多旧、以及 /etc/cron.d 里那条定时任务还在不在。
echo
echo "备份与定时任务"
MAX_AGE_H="${BACKUP_MAX_AGE_HOURS:-36}"
# 环境变量可被写错（非数字会让算术展开直接失败并触发 set -e）：在边界一次校验。
case "$MAX_AGE_H" in ''|*[!0-9]*) MAX_AGE_H=36 ;; esac
lat=""
if [ -d "$BACKUP_DIR" ]; then lat=$(ls -dt "$BACKUP_DIR"/*/ 2>/dev/null | head -1 || true); fi
if [ -z "$lat" ] || [ ! -d "$lat" ]; then
  bad "最近备份" "没有（$BACKUP_DIR 下没有任何备份目录）"
  FAIL=$((FAIL + 1))
else
  bts=$(basename "${lat%/}")
  epoch=""
  if [ -f "$lat/created_at.txt" ]; then
    epoch=$(date -d "$(cat "$lat/created_at.txt")" +%s 2>/dev/null || true)
  fi
  [ -n "$epoch" ] || epoch=$(mtime "$lat")
  # epoch 必须能被算术展开安全使用（非数字在任何 shell 里都是硬错误）。
  case "$epoch" in ''|*[!0-9]*) epoch="" ;; esac
  if [ -z "$epoch" ]; then
    bad "最近备份" "$bts（读不到时间戳）"
    FAIL=$((FAIL + 1))
  else
    age=$(( $(date +%s) - epoch ))
    when=$(date -d "@$epoch" '+%Y-%m-%d %H:%M:%S' 2>/dev/null || echo "$bts")
    if [ "$age" -gt $((MAX_AGE_H * 3600)) ]; then
      bad "最近备份" "$when（$(human_age "$age")，超过 ${MAX_AGE_H}h 阈值）—— 检查 cron 与 $CRON_FILE"
      FAIL=$((FAIL + 1))
    else
      ok "最近备份" "$when（$(human_age "$age")）"
    fi
  fi
  row "备份目录" "$bts"
  if [ -f "$lat/app.db" ] && [ -s "$lat/app.db" ]; then
    # 只读校验最新那一份：坏备份和没有备份一样糟，而今天就是检查它的最好时机。
    ic=$(printf 'PRAGMA integrity_check;\n' | sqlite3 -readonly "$lat/app.db" 2>/dev/null || true)
    if [ -z "$ic" ]; then
      # 没有 sqlite3 命令行就退到 python
      ic=$("$PY" - "$lat/app.db" <<'PY' 2>/dev/null || true
import sqlite3
import sys
try:
    c = sqlite3.connect(f'file:{sys.argv[1]}?mode=ro', uri=True)
    print('; '.join(str(r[0]) for r in c.execute('PRAGMA integrity_check').fetchall()))
    c.close()
except Exception as exc:
    print('error: %s' % exc)
PY
)
    fi
    if [ "$ic" = "ok" ]; then ok "备份库完整性" "integrity_check ok"
    else
      # 损坏时 PRAGMA 会吐几十行：行内只放第一条 + 总行数，其余缩进另起，保住版式。
      ic_first=$(printf '%s\n' "${ic:-}" | head -1 || true)
      ic_lines=$(printf '%s\n' "${ic:-}" | grep -c . || true)
      bad "备份库完整性" "integrity_check: ${ic_first:-不可读}（共 ${ic_lines:-0} 行，明细见下）"
      if [ "${ic_lines:-0}" -gt 1 ]; then
        printf '%s\n' "$ic" | tail -n +2 | head -20 | sed 's/^/      /' || true
      fi
      FAIL=$((FAIL + 1))
    fi
    row "备份库大小" "$(du -h "$lat/app.db" 2>/dev/null | awk '{print $1}' || true)"
  else
    bad "备份库" "$lat/app.db 缺失或为空"
    FAIL=$((FAIL + 1))
  fi
  total=0
  if [ -d "$BACKUP_DIR" ]; then total=$(ls -d "$BACKUP_DIR"/*/ 2>/dev/null | wc -l || true); fi
  row "备份份数" "${total:-0}（backup.sh 默认保留 7 份）"
fi

if [ -f "$CRON_FILE" ]; then
  # 只数**生效**的备份行：被注释掉的备份行不是备份（否则一行注释会让这里报
  # 「1 条」的假绿灯，实务上等于一条 cron 都没有）。
  cron_lines=$(grep 'ops/backup\.sh' "$CRON_FILE" 2>/dev/null | grep -vc '^[[:space:]]*#' || true)
  cron_spec=$(grep 'ops/backup\.sh' "$CRON_FILE" 2>/dev/null | grep -v '^[[:space:]]*#' | head -1 || true)
  if [ "${cron_lines:-0}" -eq 0 ]; then
    bad "cron" "$CRON_FILE 存在但没有备份行（bash ops/install.sh 重装）"
    FAIL=$((FAIL + 1))
  elif [ "$cron_lines" -gt 1 ]; then
    bad "cron" "$CRON_FILE 里有 $cron_lines 条备份行（重复执行会一天备份多次）"
    FAIL=$((FAIL + 1))
  else
    ok "cron" "1 条：$(printf '%s' "$cron_spec" | sed 's/[[:space:]]\{1,\}/ /g' | cut -c1-84)"
    case "$cron_spec" in
      *flock*) ok "cron 防重入" "flock 在命令行里" ;;
      *) bad "cron 防重入" "命令行里没有 flock —— 重叠执行会互相踩备份目录"; FAIL=$((FAIL + 1)) ;;
    esac
  fi
else
  bad "cron" "缺少 $CRON_FILE（bash ops/install.sh 安装）"
  FAIL=$((FAIL + 1))
fi
cron_daemon=""
for svc in cron crond; do
  if [ "$(svc_state is-active "$svc")" = "active" ]; then cron_daemon="$svc"; break; fi
done
if [ -n "$cron_daemon" ]; then ok "cron 守护进程" "$cron_daemon active"
else bad "cron 守护进程" "cron / crond 都不在跑 —— /etc/cron.d 不会被执行"; FAIL=$((FAIL + 1)); fi

# ── 磁盘 / 证书 ─────────────────────────────────────────────────────────────
echo
echo "磁盘 / 证书"
row "根分区" "$(df -h / 2>/dev/null | tail -1 | awk '{print $3" used / "$2" ("$5")"}' || true)"
row "项目目录" "$(du -sh "$DIR" 2>/dev/null | awk '{print $1}' || true)"
row "备份占用" "$(du -sh "$BACKUP_DIR" 2>/dev/null | awk '{print $1}' || true)"
row "代码包版本" "$(git -C "$DIR" rev-parse --short HEAD 2>/dev/null || echo '（未用 git 部署）')"
ce=$(openssl x509 -enddate -noout -in /etc/letsencrypt/live/aragontrading.online/fullchain.pem 2>/dev/null | cut -d= -f2 || true)
row "TLS 到期" "${ce:-（读不到证书）}"
row "主机" "$(hostname 2>/dev/null || echo '?') · $(hostname -I 2>/dev/null | awk '{print $1}' || true)"
hr
if [ "$FAIL" -eq 0 ]; then
  echo "结论：全部检查项正常（0 项异常）"
else
  echo "结论：$FAIL 项异常（上面带 [✗] 的行）"
fi
echo "日志：journalctl -u aragon-trading-api -f   /   -u aragon-trading-web -f"
echo "nginx：tail -f /var/log/nginx/aragon-trading.error.log"
echo "只读冒烟（任一失败非零退出）：bash $DIR/ops/smoke.sh"
