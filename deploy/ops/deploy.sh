#!/usr/bin/env bash
# ============================================================================
# ops/deploy.sh — 在服务器上把"已上传的产物"落成运行态
#   由本地 deploy/deploy.ps1 调用；也可手工分步执行。
#   前置：/root/deploy-tmp/aragon-src.tar.gz 与 aragon-web.tar.gz 已上传。
#   用法：sudo bash ops/deploy.sh [--no-src] [--no-web] [--no-restart]
#   回归自检：bash ops/deploy.sh --self-test（校验数据基线比较器，不碰生产）
# ============================================================================
set -euo pipefail

DIR=/opt/aragon-trading
TMP=/root/deploy-tmp
RUN_USER=aragon
DO_SRC=1; DO_WEB=1; DO_RESTART=1; SELF_TEST=0

for arg in "$@"; do
  case "$arg" in
    --no-src)     DO_SRC=0 ;;
    --no-web)     DO_WEB=0 ;;
    --no-restart) DO_RESTART=0 ;;
    --self-test)  SELF_TEST=1 ;;
    --commit=*)   COMMIT="${arg#--commit=}" ;;
    *) echo "未知参数: $arg"; exit 2 ;;
  esac
done

#: 把"本次要跑的这份脚本"装到 $DIR/ops/，否则服务器上的副本会永远停在第一次
#: 手工放置的那一版：实测踩过 —— 新版脚本支持 `--commit=`，而 `/opt/aragon-trading/
#: ops/deploy.sh` 是旧的，于是"发版脚本不认识自己新加的旗标"，整次发版在
#: `未知参数: --commit=…` 上失败，而本地 tarball 都已经上传完了。
if [ -f "$TMP/deploy.sh" ]; then
  mkdir -p "$DIR/ops"
  install -m 0755 "$TMP/deploy.sh" "$DIR/ops/deploy.sh"
fi
#: 部署的源码提交（由 `deploy/deploy.ps1` 从 `git rev-parse --short HEAD` 传入）。
#: 缺省 `unknown`：宁可说不知道，也不要编一个看起来像真的指纹。
COMMIT="${COMMIT:-unknown}"

log() { printf '\n\033[1m==> %s\033[0m\n' "$*"; }
die() { printf '\n\033[31m!! %s\033[0m\n' "$*"; exit 1; }

#: 解释器入口：生产机是 python3；`--self-test` 在 Windows 本机跑时可用 `PY=python` 覆盖。
PY="${PY:-python3}"

# ── 数据基线工具（发版前后的生产数据快照）───────────────────────────────────
#: 验收条款「生产 DB 计数与基线一致」的执行体是这两个函数，判据是**发版前后
#: 的快照一致**，而不是某个写死的行数：生产库会随真实用户生成报告正常增长
#: （实测：一次基线快照拍的 30/34/39 在发版前被真实生成推进到 31/35/40），
#: 钉死绝对数只会在每次发版时制造假警报，然后被人习惯性地忽略。
#:
#:   - `db_snapshot` 覆盖验收点名的七张表，落成 `<table> <count>` 文本；
#:   - 解包前后必须**逐表全等**（源码包绝不许碰生产库，不等就从备份回滚）；
#:   - 部署完成后只允许单调增长，任何一张表计数下降都视为数据丢失并使发版失败。
db_snapshot() {
  "$PY" - "$1" <<'PY'
import sqlite3, sys
TABLES = ('instruments', 'watchlist', 'reports', 'runs', 'cost_ledger', 'users', 'plans')
c = sqlite3.connect(f'file:{sys.argv[1]}?mode=ro', uri=True)
for table in TABLES:
    try:
        print(table, c.execute(f'select count(*) from {table}').fetchone()[0])
    except sqlite3.Error:
        print(table, '?')
c.close()
PY
}

db_compare() {
  "$PY" - "$1" "$2" <<'PY'
import sys


def load(path):
    snap = {}
    with open(path, encoding='utf-8') as handle:
        for line in handle:
            parts = line.split()
            if len(parts) == 2 and parts[1].isdigit():
                snap[parts[0]] = int(parts[1])
    return snap


before, after = load(sys.argv[1]), load(sys.argv[2])
dropped = []
for table, count in before.items():
    now = after.get(table)
    if now is None:
        print(f'  ? {table:12s} 发版前={count} 发版后=缺失')
        dropped.append(table)
    elif now < count:
        print(f'  x {table:12s} 发版前={count} 发版后={now}（下降 {count - now}）')
        dropped.append(table)
    elif now > count:
        print(f'  + {table:12s} 发版前={count} 发版后={now}（+{now - count}）')
    else:
        print(f'  = {table:12s} {now}（前后一致）')
if dropped:
    print(f'  !! 生产数据计数下降：{", ".join(dropped)} —— 视为数据丢失，本次发版不算成功')
    raise SystemExit(1)
print('  发版前后快照一致（增长 = 发版窗口内的真实用户活动，不是本脚本写入）')
PY
}

# ── 数据基线自检（`--self-test`，回归测试；不需要生产环境）──────────────────
#: 验收条款「生产 DB 计数与基线一致」的判据是**快照比较**，所以这份比较器本身
#: 必须有可重复的护栏：一致放行、增长放行、下降拦住、缺表拦住。
self_test_db_baseline() {
  local dir
  dir="$(mktemp -d)"
  "$PY" - "$dir/app.db" <<'PY'
import sqlite3, sys
c = sqlite3.connect(sys.argv[1])
for table in ('instruments', 'watchlist', 'reports', 'runs', 'cost_ledger', 'users', 'plans'):
    c.execute(f'create table {table} (id integer primary key)')
    c.execute(f'insert into {table} (id) values (1)')
c.commit()
c.close()
PY
  db_snapshot "$dir/app.db" > "$dir/before.txt"
  if [ "$(grep -c . "$dir/before.txt")" -ne 7 ]; then
    echo "  x 数据快照没覆盖七张表：$(tr '\n' ' ' < "$dir/before.txt")"
    rm -rf "$dir"
    exit 1
  fi
  db_compare "$dir/before.txt" "$dir/before.txt" >/dev/null || {
    echo "  x 同一份快照被判为不一致"
    rm -rf "$dir"
    exit 1
  }
  BASE_LINES='instruments 10
watchlist 3
reports 30
runs 34
cost_ledger 39
users 3
plans 7'
  GROWN_LINES='instruments 10
watchlist 3
reports 31
runs 35
cost_ledger 40
users 3
plans 7'
  printf '%s\n' "$BASE_LINES" > "$dir/base.txt"
  printf '%s\n' "$GROWN_LINES" > "$dir/grown.txt"
  # 增长（发版窗口内真实用户生成）必须放行——基线不是写死的行数。
  db_compare "$dir/base.txt" "$dir/grown.txt" >/dev/null || {
    echo "  x 正常增长被误判为失败"
    rm -rf "$dir"
    exit 1
  }
  # 任何一张表计数下降都必须拦住并使发版失败。
  if db_compare "$dir/grown.txt" "$dir/base.txt" >/dev/null 2>&1; then
    echo "  x 计数下降未被拦住"
    rm -rf "$dir"
    exit 1
  fi
  # 表在快照里消失同样算数据丢失。
  printf 'instruments 10\n' > "$dir/short.txt"
  if db_compare "$dir/grown.txt" "$dir/short.txt" >/dev/null 2>&1; then
    echo "  x 缺表未被拦住"
    rm -rf "$dir"
    exit 1
  fi
  rm -rf "$dir"
  echo "  ✓ 数据基线自检通过：一致/增长放行，下降/缺表拦住"
}

if [ "$SELF_TEST" = "1" ]; then
  log "数据基线自检 (--self-test)"
  self_test_db_baseline
  exit 0
fi

[ "$(id -u)" -eq 0 ] || die "请用 root 运行（需要 systemctl / chown）"

# ── 0. 备份关键状态 ────────────────────────────────────────────────────────
log "备份 (env / db / units / nginx)"
BK="$DIR/.deploy-backups/$(date +%Y%m%d_%H%M%S)"
mkdir -p "$BK"
cp "$DIR/.env" "$BK/env.bak" 2>/dev/null || true
if [ -f "$DIR/api/data/app.db" ]; then
  sqlite3 "$DIR/api/data/app.db" ".backup '$BK/app.db'" 2>/dev/null \
    || cp "$DIR/api/data/app.db" "$BK/app.db"   # 热备失败就冷拷
fi
cp /etc/systemd/system/aragon-trading-*.service "$BK/" 2>/dev/null || true
cp /etc/nginx/sites-available/aragon-trading.conf "$BK/" 2>/dev/null || true
systemctl list-units 'aragon-trading-*' --no-pager > "$BK/service-state.txt" 2>/dev/null || true
# 记下发布前的数据指纹：解包后如果变了，说明源码包里混进了运行态数据。
if [ -f "$DIR/api/data/app.db" ]; then
  db_snapshot "$DIR/api/data/app.db" > "$BK/db-fingerprint.txt"
  echo "  数据指纹: $(tr '\n' ' ' < "$BK/db-fingerprint.txt")"
fi
date -Iseconds > "$BK/backup.timestamp"
# 只留最近 5 份
ls -dt "$DIR/.deploy-backups"/*/ 2>/dev/null | tail -n +6 | xargs rm -rf 2>/dev/null || true
echo "  $BK"

# ── 1. 源码 ─────────────────────────────────────────────────────────────────
if [ "$DO_SRC" = "1" ] && [ -f "$TMP/aragon-src.tar.gz" ]; then
  log "解包源码"
  # 双保险：即使本地打包漏了排除项，这里也绝不让包里的 api/data（开发库）
  # 与 api/workspace（快照/审计）落到生产上。生产库只属于这台机器。
  tar -xzf "$TMP/aragon-src.tar.gz" -C "$DIR" \
      --exclude='./api/data' --exclude='./api/data/*' \
      --exclude='./api/workspace' --exclude='./api/workspace/*' \
      --exclude='./api/.venv' --exclude='./api/.venv/*' \
      --exclude='./.aragon-home' --exclude='./.aragon-home/*' \
      --exclude='./.env' --exclude='./api/.env'

  # 硬校验：解包后数据指纹必须与发布前**逐表全等**（源码包一个字节都不许碰库）。
  if [ -f "$BK/db-fingerprint.txt" ]; then
    AFTER=$(db_snapshot "$DIR/api/data/app.db")
    if [ "$AFTER" != "$(cat "$BK/db-fingerprint.txt")" ]; then
      echo "  发布前: $(tr '\n' ' ' < "$BK/db-fingerprint.txt")"
      echo "  发布后: $(printf '%s' "$AFTER" | tr '\n' ' ')"
      cp "$BK/app.db" "$DIR/api/data/app.db"
      chown "$RUN_USER:$RUN_USER" "$DIR/api/data/app.db"
      die "源码包覆盖了生产数据库！已从 $BK/app.db 回滚。检查打包排除项。"
    fi
    echo "  数据指纹未变 ✓（解包前后七张表逐表全等）"
  fi
  echo "  ok"
else
  log "跳过源码（无包或 --no-src）"
fi

# ── 1c. 版本指纹（`/api/v1/health` 直接读它）─────────────────────────────────
log "写入版本指纹 $DIR/VERSION"
BUILD_ID_TS="$(date -u +%Y%m%dT%H%M%SZ)"
printf 'commit=%s\nbuild=%s\ndeployed_at=%s\n' \
  "$COMMIT" "$BUILD_ID_TS" "$(date -u +%Y-%m-%dT%H:%M:%SZ)" > "$DIR/VERSION"
chown "$RUN_USER:$RUN_USER" "$DIR/VERSION" 2>/dev/null || true
echo "  commit=$COMMIT build=$BUILD_ID_TS"

# ── 2. 前端产物 ─────────────────────────────────────────────────────────────
if [ "$DO_WEB" = "1" ] && [ -f "$TMP/aragon-web.tar.gz" ]; then
  log "解包前端 standalone 产物"
  rm -rf "$DIR/web-dist.next.new"
  mkdir -p "$DIR/web-dist.new"
  tar -xzf "$TMP/aragon-web.tar.gz" -C "$DIR/web-dist.new"
  rm -rf "$DIR/web-dist.old"
  [ -d "$DIR/web-dist" ] && mv "$DIR/web-dist" "$DIR/web-dist.old"
  mv "$DIR/web-dist.new" "$DIR/web-dist"
  rm -rf "$DIR/web-dist.old"
  echo "  ok"
else
  log "跳过前端产物（无包或 --no-web）"
fi

# ── 3. 依赖 ─────────────────────────────────────────────────────────────────
if [ "$DO_SRC" = "1" ]; then
  log "同步 Python 依赖 (pip install -e .[data])"
  cd "$DIR/api"
  [ -x .venv/bin/python ] || python3 -m venv .venv
  ./.venv/bin/pip install -q --upgrade pip wheel setuptools
  ./.venv/bin/pip install -q -e '.[data]'
  echo "  ok"
fi

# ── 4. 迁移 ─────────────────────────────────────────────────────────────────
log "数据库迁移 (alembic upgrade head)"
cd "$DIR/api"
./.venv/bin/python -m alembic upgrade head
./.venv/bin/python -m alembic current

# ── 4.5 重启前自检（关键：宁可在这一步失败，也不要让线上躺下）───────────────
log "重启前自检：能否 import 应用 + 版本是否自洽"
cd "$DIR/api"
./.venv/bin/python - <<'PY'
import sys
try:
    from app.main import app          # 触发全部 import 链（含 config/dotenv/路由）
    from app import __version__
except Exception as exc:              # noqa: BLE001
    print(f"  !! import 失败: {type(exc).__name__}: {exc}")
    sys.exit(1)
# 必须查 OpenAPI schema，不能遍历 app.routes：FastAPI >=0.116 用 _IncludedRouter
# 惰性包含子路由，顶层只有 17 个 Route/_IncludedRouter，`.path` 取不到 /api/v1/*。
try:
    paths = set(app.openapi().get("paths", {}))
except Exception as exc:              # noqa: BLE001  schema 生成炸了也是上线阻断项
    print(f"  !! OpenAPI schema 生成失败: {type(exc).__name__}: {exc}")
    sys.exit(1)
need = (
    "/api/v1/health",
    "/api/v1/capabilities",
    "/api/v1/instruments",
    "/api/v1/runs/{run_id}",          # 裸 /runs 的 POST 是 include_in_schema=False
)
missing = [p for p in need if p not in paths]
if missing:
    print(f"  !! 缺少必要路由: {missing}")
    sys.exit(1)
print(f"  ✓ import ok, version={__version__}, {len(paths)} 条路由（含 health/capabilities）")
PY

# 前端产物完整性：standalone server.js + 静态资源 + 该域名已内联
if [ "$DO_WEB" = "1" ]; then
  [ -f "$DIR/web-dist/server.js" ] || die "web-dist/server.js 缺失"
  [ -d "$DIR/web-dist/.next/static" ] || die "web-dist/.next/static 缺失"
  if grep -rq '127\.0\.0\.1:8000' "$DIR/web-dist/.next/static/chunks/" 2>/dev/null; then
    die "前端产物里仍有回环 API 地址 —— 拒绝上线（NEXT_PUBLIC_API_BASE 未生效）"
  fi
  echo "  ✓ 前端产物完整且无回环地址"
fi

# ── 5. 权限 ─────────────────────────────────────────────────────────────────
log "权限"
mkdir -p "$DIR/api/data" "$DIR/api/workspace/runs" "$DIR/api/workspace/asks" "$DIR/.aragon-home" /home/aragon
chown -R "$RUN_USER:$RUN_USER" "$DIR" /home/aragon
chmod 600 "$DIR/.env"
chmod 755 /home/aragon
echo "  ok"

# ── 6. 重启 ─────────────────────────────────────────────────────────────────
if [ "$DO_RESTART" = "1" ]; then
  log "重启服务"
  systemctl restart aragon-trading-api.service
  for i in $(seq 1 60); do
    curl -sf --max-time 3 http://127.0.0.1:8000/api/v1/health >/dev/null 2>&1 && break
    sleep 1
  done
  curl -sf --max-time 5 http://127.0.0.1:8000/api/v1/health >/dev/null \
    || die "api 未在 60s 内就绪：journalctl -u aragon-trading-api -n 50"
  echo "  api ok"

  systemctl restart aragon-trading-web.service
  for i in $(seq 1 60); do
    curl -sf --max-time 3 http://127.0.0.1:3000/ >/dev/null 2>&1 && break
    sleep 1
  done
  curl -sf --max-time 5 http://127.0.0.1:3000/ >/dev/null \
    || die "web 未在 60s 内就绪：journalctl -u aragon-trading-web -n 50"
  echo "  web ok"

  systemctl reload nginx
  echo "  nginx reloaded"
else
  log "跳过重启（--no-restart）"
fi

# ── 7. 冒烟 ─────────────────────────────────────────────────────────────────
log "冒烟检查"
# ★ 验收条款「生产 DB 计数与基线一致」的判据是**发版前后快照一致**（见 db_compare）：
#   发版窗口内真实用户的生成会让 reports/runs/cost_ledger 各 +1，那是正常业务增长；
#   判据不是「等于某个写死的行数」，而是「没有任何一张表掉行」。这里把部署后的快照
#   与发版前的 $BK/db-fingerprint.txt 逐表比较，掉行或表消失即 die。
if [ -f "$BK/db-fingerprint.txt" ] && [ -f "$DIR/api/data/app.db" ]; then
  db_snapshot "$DIR/api/data/app.db" > "$BK/db-fingerprint-after.txt"
  echo "  发版前: $(tr '\n' ' ' < "$BK/db-fingerprint.txt")"
  echo "  发版后: $(tr '\n' ' ' < "$BK/db-fingerprint-after.txt")"
  db_compare "$BK/db-fingerprint.txt" "$BK/db-fingerprint-after.txt" \
    || die "生产数据计数较发版前下降 —— 数据丢失，看 $BK/db-fingerprint*.txt 与 $BK/app.db 备份"
fi
curl -s -o /dev/null -w '  https://aragontrading.online/          %{http_code}\n' https://aragontrading.online/
curl -s -o /dev/null -w '  https://aragontrading.online/api/v1/health  %{http_code}\n' https://aragontrading.online/api/v1/health
# ★ 报告库列表必须 200 且零跳转。nginx 对"名字以 / 结尾的前缀 location"有 auto_redirect：
#   以前这里的 `location /api/v1/reports/` 会把 `/api/v1/reports` 301 补斜杠，FastAPI 又
#   307 剥回来 → 死循环。只看首页/health 的冒烟网不住这种错，必须逐条钉住。
for p in "reports?scope=latest" "reports?scope=all"; do
  OUT=$(curl -s -o /dev/null -w '%{http_code}|%{num_redirects}' "https://aragontrading.online/api/v1/$p")
  printf '  /api/v1/%-26s %s (期望 200|0)\n' "$p" "$OUT"
  [ "$OUT" = "200|0" ] || die "/api/v1/$p 返回 $OUT —— 检查 nginx location 是否带尾斜杠（auto_redirect 会与 FastAPI 互踢）"
done
curl -s https://aragontrading.online/api/v1/capabilities \
  | python3 -c "import json,sys;d=json.load(sys.stdin);a=d['aragon'];print('  agentMode=%s canStructured=%s degraded=%s'%(d['agentMode'],a['canStructured'],a['degradedReason']))"
# ★v15：上线必须是 enforced（open = 所有访客拥有全部权限）；匿名访问 /admin 必须 401。
AUTH_MODE_LIVE=$(curl -s https://aragontrading.online/api/v1/auth/config   | python3 -c "import json,sys;print(json.load(sys.stdin).get('authMode','?'))" 2>/dev/null)
echo "  auth/config authMode=$AUTH_MODE_LIVE (期望 enforced)"
[ "$AUTH_MODE_LIVE" = "enforced" ] || die "authMode=$AUTH_MODE_LIVE —— 检查 systemd 单元里的 AUTH_MODE / .env（open 会让站点无鉴权）"
ADMIN_ANON=$(curl -s -o /dev/null -w '%{http_code}' https://aragontrading.online/api/v1/admin/overview)
echo "  anonymous GET /admin/overview  $ADMIN_ANON (期望 401)"
[ "$ADMIN_ANON" = "401" ] || die "匿名访问 /admin/overview 返回 $ADMIN_ANON（应为 401）"

# ★§27（AC-WX-24）：微信内置浏览器拦截。两条都必须进这张网，否则上线后第一周只能靠用户报障。
#   注意 UA 里**不能**带 wxwork：企业微信是刻意放行的（D-6）。
GUARD_OUT=$(curl -s -o /dev/null -w '%{http_code}' https://aragontrading.online/api/v1/site/guard)
echo "  /api/v1/site/guard  $GUARD_OUT (期望 200)"
[ "$GUARD_OUT" = "200" ] || die "/api/v1/site/guard 返回 $GUARD_OUT（新端点没挂上或策略表漏登记）"
WECHAT_UA="Mozilla/5.0 (iPhone; CPU iPhone OS 17_1 like Mac OS X) AppleWebKit/605.1.15 Mobile/15E148 MicroMessenger/8.0.44 NetType/WIFI"
# 开关默认开启 ⇒ 微信 UA 的首页必须是拦截页；关闭后这条会变成"正常首页"，届时它只是提示。
WECHAT_HIT=$(curl -s -A "$WECHAT_UA" https://aragontrading.online/ | grep -c 'blocked/wechat\|请在浏览器中打开' || true)
echo "  wechat UA → 拦截页标识  $WECHAT_HIT (期望 ≥1；开关关闭时为 0)"
if [ "$WECHAT_HIT" = "0" ]; then
  GUARD_STATE=$(curl -s https://aragontrading.online/api/v1/site/guard)
  echo "  注意：微信 UA 未命中拦截页，当前开关状态 $GUARD_STATE"
  echo "       若 wechatBlockEnabled=true 则中间件未生效，检查 web 是否为本轮构建"
fi
# 企业微信必须拿到正常页面（放行是刻意口径）。只在拦截生效时才有区分意义。
WXWORK_UA="Mozilla/5.0 (Linux; Android 13) wxwork/4.1.6 MicroMessenger/7.0.1"
WXWORK_HIT=$(curl -s -A "$WXWORK_UA" https://aragontrading.online/ | grep -c 'blocked/wechat' || true)
echo "  企业微信 UA → 拦截页标识  $WXWORK_HIT (期望 0)"
[ "$WXWORK_HIT" = "0" ] || die "企业微信被误拦（$WXWORK_HIT）—— 检查 isWeChatWebView 的 wxwork 排除（D-6）"

log "完成"
