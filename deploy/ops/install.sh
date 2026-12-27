#!/usr/bin/env bash
# ============================================================================
# ops/install.sh — 幂等安装：运维脚本 + 每日备份 cron + systemd units + nginx site
#   首次部署和重装都跑它；已存在的 unit / nginx site 先备份再覆盖。
#   每日备份 cron（/etc/cron.d/aragon-trading-backup）是**内容级幂等**的：
#   整份渲染后与现有文件逐字节比较，相同就不重写（mtime 不变），重复执行
#   不会产生重复行；不同则整份替换（不是追加）。
#   只碰本项目自己的 unit / nginx site / cron 文件，不碰同机其它项目。
#   用法：sudo bash ops/install.sh [--no-nginx] [--no-units] [--no-cron]
#   回归自检：bash ops/install.sh --self-test
#             （在临时目录里跑真实的安装函数，验 cron 幂等与脚本落盘；不用 root、不碰 /etc）
# ============================================================================
set -euo pipefail

DIR="${ARAGON_DIR:-/opt/aragon-trading}"
DOMAIN="${ARAGON_DOMAIN:-aragontrading.online}"
WWW="www.$DOMAIN"
CRON_FILE="${CRON_FILE:-/etc/cron.d/aragon-trading-backup}"
CRON_LOCK="${CRON_LOCK:-/run/aragon-trading-backup.lock}"
CRON_LOG="${CRON_LOG:-/var/log/aragon-trading-backup.log}"
BACKUP_KEEP="${BACKUP_KEEP:-7}"
DO_UNITS=1; DO_NGINX=1; DO_CRON=1; SELF_TEST=0
for arg in "$@"; do
  case "$arg" in
    --no-nginx)  DO_NGINX=0 ;;
    --no-units)  DO_UNITS=0 ;;
    --no-cron)   DO_CRON=0 ;;
    --self-test) SELF_TEST=1 ;;
    *) echo "未知参数: $arg"; exit 2 ;;
  esac
done
log() { printf '\n\033[1m==> %s\033[0m\n' "$*"; }
die() { printf '\n\033[31m!! %s\033[0m\n' "$*" >&2; exit 1; }

# ── 0. 运维脚本落盘：$DIR/deploy/ops → $DIR/ops ─────────────────────────────
# cron 指向 $DIR/ops/backup.sh，而部署包解开的是 $DIR/deploy/ops/，两边路径不同：
# 这里先装一份过去（与 deploy.sh 自装逻辑同一约定），否则 cron 会指向不存在的文件。
# 用「装到临时文件再 rename」而不是原地覆盖：本脚本自己可能正从 $DIR/ops/install.sh
# 运行，原地截断正在执行的脚本会让 bash 读到半截文件。rename 只换 inode，安全。
# 参数：$1 = 目标根目录（默认 $DIR）。
sync_ops_scripts() {
  local dir="$1" s src dest src_real dst_real
  mkdir -p "$dir/ops"
  # 六个都在 ops/ 里被文档/别的脚本直接调用：cron 用 backup.sh，日常命令表用
  # status.sh / logs.sh，发版与巡检用 smoke.sh / deploy.sh。少装一个就是文档里
  # 写着「bash /opt/aragon-trading/ops/logs.sh」而文件不在的静默失效。
  for s in install.sh status.sh backup.sh smoke.sh deploy.sh logs.sh; do
    src="$dir/deploy/ops/$s"
    dest="$dir/ops/$s"
    [ -f "$src" ] || continue
    src_real=$(readlink -f "$src" 2>/dev/null || printf '%s' "$src")
    dst_real=$(readlink -f "$dest" 2>/dev/null || printf '%s' "$dest")
    if [ "$src_real" = "$dst_real" ]; then
      echo "  $s（就是当前这份）"
      continue
    fi
    install -m 0755 "$src" "$dest.new"
    mv -f "$dest.new" "$dest"
    echo "  $s"
  done
}

# ── 1. 每日备份 cron 的渲染 / 写入 / 断言（幂等判据在这里）──────────────────
# 为什么用 /etc/cron.d 而不是 `crontab -e`：cron.d 是一个可被安装脚本**整份重写**的
# 文件，重复执行的结果逐字节一致（天然幂等、不会追加出第二行）；而往 root 的
# crontab 里追加一行是"备份一天跑 N 次"最常见的来源。
# 为什么用 `flock -n`：备份是 SQLite 热备 + 打包，机器慢时可能超过一天；-n（非阻塞）
# 保证同一时刻只有一份在跑，重叠的一次直接退出，不排队、不堆积。
# 参数：$1 = 输出文件。
render_cron() {
  local target="$1"
  cat > "$target" <<EOF
# Managed by $DIR/ops/install.sh —— 每次安装整份重写，请勿手工编辑
# （要改这一行请改 deploy/ops/install.sh，它是唯一真源）。
# 每天 03:30（服务器本地时区）备份 SQLite + .env + nginx site + systemd units，
# 保留 $BACKUP_KEEP 份；flock -n $CRON_LOCK 防重入（非阻塞，重叠的那次直接退出）。
SHELL=/bin/sh
PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin
30 3 * * * root flock -n $CRON_LOCK /bin/bash $DIR/ops/backup.sh $BACKUP_KEEP >> $CRON_LOG 2>&1
EOF
}

# 把渲染结果落成 $1：内容相同就不动（mtime 不变），不同才整份替换。
# 比较是字节级 cmp —— 幂等的判据是「重复执行后文件逐字节不变」。
write_cron_file() {
  local target="$1" tmp
  tmp=$(mktemp)
  render_cron "$tmp"
  if [ -f "$target" ] && cmp -s "$tmp" "$target"; then
    rm -f "$tmp"
    echo "  内容未变化（幂等，不重写）"
    return 0
  fi
  install -m 0644 "$tmp" "$target"
  rm -f "$tmp"
  echo "  已写入 $target"
}

# 备份行的条数必须是 1：重复行意味着备份一天跑多次（flock 挡住并发，但会白占
# .backups 并冲掉保留窗口），必须在安装时就被拦住。
assert_one_backup_line() {
  local target="$1" n
  n=$(grep -c 'ops/backup\.sh' "$target" || true)
  [ "$n" -eq 1 ] || die "$target 里备份行有 $n 条（期望 1）—— 检查是否有别的脚本在追加"
  grep -q '^30 3 \* \* \* ' "$target" || die "$target 里没有 30 3 * * * 的备份行"
  grep -q 'flock -n ' "$target" || die "$target 的备份行没有 flock -n —— 防重入缺失"
}

# ── 回归自检（--self-test）：在临时目录里跑上面这几个真实函数 ───────────────
self_test() {
  local tmp rc=0
  tmp=$(mktemp -d)
  trap 'rm -rf "$tmp"' RETURN

  # ① 脚本落盘：deploy/ops/*.sh → ops/*.sh，带可执行位；重复执行结果一致
  mkdir -p "$tmp/deploy/ops"
  for s in install.sh status.sh backup.sh smoke.sh; do
    printf '#!/usr/bin/env bash\nexit 0\n' > "$tmp/deploy/ops/$s"
    chmod 0644 "$tmp/deploy/ops/$s"
  done
  sync_ops_scripts "$tmp" >/dev/null
  for s in install.sh status.sh backup.sh smoke.sh; do
    [ -x "$tmp/ops/$s" ] || { echo "  x ops/$s 没有可执行位"; rc=1; }
  done
  sync_ops_scripts "$tmp" >/dev/null && echo "  ✓ 脚本落盘幂等（重复执行不改变结果）" || rc=1

  # ② 新装：写一次，备份行恰好 1 条，含 30 3 * * * 与 flock -n
  write_cron_file "$tmp/cron" >/dev/null
  assert_one_backup_line "$tmp/cron" || rc=1
  cp "$tmp/cron" "$tmp/first"

  # ③ 重复执行：逐字节不变（幂等）
  write_cron_file "$tmp/cron" >/dev/null
  cmp -s "$tmp/first" "$tmp/cron" || { echo "  x 重复执行后 cron 内容发生变化"; rc=1; }

  # ④ 历史遗留的重复行：整份替换后收敛回一条
  { cat "$tmp/first"; grep 'ops/backup\.sh' "$tmp/first"; } > "$tmp/cron.dup"
  [ "$(grep -c 'ops/backup\.sh' "$tmp/cron.dup")" -eq 2 ] \
    || { echo "  x 自检构造的重复样本不对"; rc=1; }
  # 断言先拦住这份重复样本（坏文件必须在安装时就被拒，不是先写进去再说）
  if ( assert_one_backup_line "$tmp/cron.dup" ) 2>/dev/null; then
    echo "  x 重复行没有被断言拦住"; rc=1
  fi
  write_cron_file "$tmp/cron.dup" >/dev/null
  cmp -s "$tmp/first" "$tmp/cron.dup" || { echo "  x 重复行没有被收敛回单行"; rc=1; }

  # ⑤ 权限必须是 0644：cron 会拒读组可写的 cron.d 文件
  [ "$(stat -c %a "$tmp/cron")" = "644" ] || { echo "  x cron 文件权限不是 644"; rc=1; }

  # ⑥ 断言也要拦住缺 flock 的样本（防重入被误删）
  sed 's/flock -n //' "$tmp/first" > "$tmp/cron.noflock"
  if ( assert_one_backup_line "$tmp/cron.noflock" ) 2>/dev/null; then
    echo "  x 缺 flock 的 cron 没有被拦住"; rc=1
  fi

  [ "$rc" -eq 0 ] && echo "  ✓ cron 自检通过：逐字节幂等、重复行收敛为一条、权限 644、含 30 3 * * * + flock -n，坏文件会被拦住"
  return "$rc"
}

if [ "$SELF_TEST" = "1" ]; then
  log "ops/install.sh 自检 (--self-test)"
  self_test
  exit 0
fi

[ "$(id -u)" -eq 0 ] || { echo "请用 root 运行"; exit 1; }

TS=$(date +%Y%m%d_%H%M%S)

log "运维脚本 → $DIR/ops"
sync_ops_scripts "$DIR"

if [ "$DO_CRON" = "1" ]; then
  log "cron: 每日备份 $CRON_FILE"
  [ -x "$DIR/ops/backup.sh" ] \
    || die "缺少可执行的 $DIR/ops/backup.sh（$DIR/deploy/ops/backup.sh 也没装上？）—— 装一个指向不存在文件的 cron 只会静默不备份"
  command -v flock >/dev/null 2>&1 \
    || die "缺少 flock（util-linux）—— 防重入依赖它，拒绝安装一个不会防重入的 cron"
  [ -d "$(dirname "$CRON_FILE")" ] || mkdir -p "$(dirname "$CRON_FILE")"

  write_cron_file "$CRON_FILE"
  assert_one_backup_line "$CRON_FILE"
  echo "  备份行 1 条：30 3 * * * · flock -n · 保留 $BACKUP_KEEP 份"
  [ -f "$CRON_LOG" ] || : > "$CRON_LOG"
  chmod 0644 "$CRON_LOG" 2>/dev/null || true
  echo "  日志：$CRON_LOG"

  # 旧手册让运维手工 `crontab -e` 加过一行 03:30 的备份；那一行会和 cron.d 重复
  # 执行。这里只做只读检查并提示 —— root 的 crontab 不是本脚本该改的文件。
  if crontab -l 2>/dev/null | grep -q 'ops/backup\.sh'; then
    echo "  ⚠ root crontab 里还有旧的备份行：请 crontab -e 删掉它，否则备份一天跑两次"
  fi

  cron_state=""
  for svc in cron crond; do
    if systemctl is-active "$svc" >/dev/null 2>&1; then cron_state="$svc active"; break; fi
  done
  if [ -n "$cron_state" ]; then echo "  守护进程：$cron_state"
  else echo "  ⚠ 没有检测到 cron/crond 在跑 —— /etc/cron.d 不会被执行"; fi
fi

# ── 2. systemd units ────────────────────────────────────────────────────────
if [ "$DO_UNITS" = "1" ]; then
  log "systemd units"
  for u in aragon-trading-api aragon-trading-web; do
    if [ -f "/etc/systemd/system/$u.service" ]; then
      cp "/etc/systemd/system/$u.service" "/etc/systemd/system/$u.service.bak.$TS"
    fi
    install -m 644 "$DIR/deploy/systemd/$u.service" "/etc/systemd/system/$u.service"
    echo "  $u"
  done
  systemctl daemon-reload
  systemctl enable aragon-trading-api.service aragon-trading-web.service
  echo "  enabled"
fi

# ── 3. nginx site（只写本项目自己的 aragon-trading.conf） ───────────────────
if [ "$DO_NGINX" = "1" ]; then
  log "nginx site"
  A=/etc/nginx/sites-available/aragon-trading.conf
  if [ -f "$A" ]; then cp "$A" "$A.bak.$TS"; fi
  install -m 644 "$DIR/deploy/nginx/aragon-trading.conf" "$A"
  ln -sfn "$A" /etc/nginx/sites-enabled/aragon-trading.conf
  nginx -t
  systemctl reload nginx
  echo "  reloaded"

  log "TLS 证书"
  CERT=/etc/letsencrypt/live/$DOMAIN/fullchain.pem
  if [ -f "$CERT" ]; then
    openssl x509 -enddate -noout -in "$CERT" || echo "  （证书到期时间读取失败）"
  else
    echo "  未找到证书，签发中…"
    certbot --nginx -d "$DOMAIN" -d "$WWW" --agree-tos \
      --register-unsafely-without-email --redirect --non-interactive
  fi
  # 续期：certbot 的 systemd timer 会自己续；这里只确认它开着。
  systemctl list-timers 'certbot*' --no-pager 2>/dev/null | sed 's/^/  /' || true
fi

log "完成 —— 验收：bash $DIR/ops/status.sh；只读冒烟：bash $DIR/ops/smoke.sh"
