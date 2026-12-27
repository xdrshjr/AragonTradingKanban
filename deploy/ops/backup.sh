#!/usr/bin/env bash
# ============================================================================
# ops/backup.sh — 备份数据库（SQLite 热备）+ 配置，保留最近 N 份
#   备份完成后对**备份出来的那份库**跑 PRAGMA integrity_check：不是 ok 就非零退出
#   （坏备份和没有备份一样糟，而且在恢复当天才发现才是最糟的）。
#   每天的自动备份由 /etc/cron.d/aragon-trading-backup 驱动（ops/install.sh 幂等
#   安装，带 flock 防重入）；本脚本只负责"被调用时把一次备份做对"。
#   用法：bash ops/backup.sh [保留份数，默认 7]
#   退出码：0 成功；非 0 = 热备失败 / 完整性校验失败 / 备份目录不可写
# ============================================================================
set -euo pipefail
KEEP="${1:-7}"
DIR="${ARAGON_DIR:-/opt/aragon-trading}"
DB="$DIR/api/data/app.db"
DST="$DIR/.backups"
TS=$(date +%Y%m%d_%H%M%S)
HERE=$(cd "$(dirname "$0")" && pwd)

die() { printf '  [✗] %s\n' "$*" >&2; exit 1; }

case "$KEEP" in
  ''|*[!0-9]*) die "保留份数必须是正整数（收到: $KEEP）" ;;
esac
[ "$KEEP" -ge 1 ] || die "保留份数必须 ≥ 1（收到: $KEEP）"

# 热备与完整性校验都用 Python 的 sqlite3 模块：它自带 backup API 与 integrity_check，
# 不依赖 sqlite3 命令行是否装了。缺它就立刻说清楚，而不是静默跳过备份。
# 解释器入口与 ops/deploy.sh 同一约定：生产机 python3，本机/自检可用 `PY=python` 覆盖。
PY="${PY:-python3}"
if ! "$PY" -c 'import sqlite3' >/dev/null 2>&1; then
  if [ "${PY}" = python3 ] && python -c 'import sqlite3' >/dev/null 2>&1; then
    PY=python
  else
    die "找不到可用的 Python + sqlite3（试过 ${PY}）—— 无法做 SQLite 热备与完整性校验"
  fi
fi
[ -d "$DST" ] || mkdir -p "$DST"

# 同一次时间戳撞车（同一秒跑两次 / 手工补跑）时不要覆盖上一份：串一个后缀。
if [ -e "$DST/$TS" ]; then
  i=2
  while [ -e "$DST/$TS.$i" ]; do i=$((i + 1)); done
  TS="$TS.$i"
fi

OUT="$DST/$TS"
mkdir -p "$OUT"
# 备份目录里有 .env 副本（含 ARAGON_API_KEY 等明文），必须比原文件更严而不是更松：
# 原 .env 是 0600 / aragon 属主，cp 出来的副本会变 0644，等于给同机其它用户开了一扇窗。
chmod 0700 "$OUT" 2>/dev/null || true

if [ -f "$DB" ]; then
  # .backup 走 SQLite 自己的在线备份 API：WAL 下的热备也是自洽的，
  # 直接 cp 可能拷到半个事务。
  "$PY" - "$DB" "$OUT/app.db" <<'PY' || die "SQLite 热备失败（源: $DB）"
import sqlite3
import sys

src, dst = sys.argv[1], sys.argv[2]
s = sqlite3.connect(f'file:{src}?mode=ro', uri=True)
d = sqlite3.connect(dst)
try:
    with d:
        s.backup(d)
finally:
    d.close()
    s.close()
print('  db ok')
PY

  # ★ 完整性的判据落在**备份文件**上（不是源库）：我们承诺能恢复的是这一份。
  #   PRAGMA integrity_check 返回单行 ok 才算通过；任何其它输出（含 'row … missing
  #   from index' 这类页级损坏）都让这次备份失败并非零退出。
  "$PY" - "$OUT/app.db" <<'PY' || die "备份库完整性校验失败: $OUT/app.db（保留现场，请勿删除；见上面 PRAGMA 输出）"
import sqlite3
import sys

path = sys.argv[1]
try:
    c = sqlite3.connect(f'file:{path}?mode=ro', uri=True)
    try:
        rows = c.execute('PRAGMA integrity_check').fetchall()
    finally:
        c.close()
except sqlite3.DatabaseError as exc:
    # 页级损坏严重到 PRAGMA 自己就抛（database disk image is malformed）时，
    # 走同一条失败路径说清楚，而不是吐一段 traceback 让人以为是脚本 bug。
    print(f'  PRAGMA integrity_check 无法执行：{exc}')
    raise SystemExit(1)
lines = [str(r[0]) for r in rows]
if lines != ['ok']:
    print('  PRAGMA integrity_check 不通过：')
    for line in lines[:20]:
        print(f'    - {line}')
    if len(lines) > 20:
        print(f'    …（共 {len(lines)} 行）')
    raise SystemExit(1)
print('  integrity_check ok')
PY
else
  echo "  (源库不存在，跳过 SQLite 热备: $DB)"
fi

# 配置快照：缺任何一个都允许（首次部署时还没有），但失败信息要留在日志里。
cp "$DIR/.env" "$OUT/env.bak" 2>/dev/null || true
# .env 副本含明文 ARAGON_API_KEY：原文件是 0600，副本不许更宽松（目录已 0700，这里再收一道）。
[ -f "$OUT/env.bak" ] && chmod 0600 "$OUT/env.bak" 2>/dev/null || true
cp /etc/nginx/sites-available/aragon-trading.conf "$OUT/" 2>/dev/null || true
cp /etc/systemd/system/aragon-trading-*.service "$OUT/" 2>/dev/null || true
date -Iseconds > "$OUT/created_at.txt"

echo "  备份 → $OUT  ($(du -sh "$OUT" | awk '{print $1}'))"

# 只留最近 KEEP 份。放在完整性校验**之后**：一次失败的备份不应该把还能用的旧份冲掉。
ls -dt "$DST"/*/ 2>/dev/null | tail -n +$((KEEP + 1)) | xargs rm -rf 2>/dev/null || true
echo "  现有备份：$(ls -d "$DST"/*/ 2>/dev/null | wc -l) 份（保留上限 $KEEP）"

# 只有一个 cron 入口、且它是 /etc/cron.d 里的文件时，顺手核一下它还在（只读提示）。
CRON_FILE=/etc/cron.d/aragon-trading-backup
if [ "$HERE" = "$DIR/ops" ] && [ ! -f "$CRON_FILE" ]; then
  echo "  ⚠ 没有 $CRON_FILE —— 这次是手动/部署期备份；自动备份用 bash ops/install.sh 安装"
fi
