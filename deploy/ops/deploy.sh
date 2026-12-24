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
DO_SRC=1; DO_WEB=1; DO_RESTART=1; SELF_TEST=0; DB_AUDIT=0

for arg in "$@"; do
  case "$arg" in
    --no-src)     DO_SRC=0 ;;
    --no-web)     DO_WEB=0 ;;
    --no-restart) DO_RESTART=0 ;;
    --self-test)  SELF_TEST=1 ;;
    --db-audit)   DB_AUDIT=1 ;;
    --db-audit-from=*) DB_AUDIT_FROM="${arg#--db-audit-from=}" ;;
    --db-audit-db=*)   DB_AUDIT_DB="${arg#--db-audit-db=}" ;;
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

# ── 数据基线审计（`--db-audit`，只读）─────────────────────────────────────────
#: 验收条款「生产 DB 计数 instruments=10 watchlist=3 reports=30 runs=34
#: cost_ledger=39 users=3 plans=7 与基线一致」的逐行执行体。
#:
#: 判据不是「今天还得数到 30/34/39」——生产库会随真实用户生成正常增长（实测
#: 2026-12-24 一天内有 3 次真实生成：三个账号在手机端登录后各生成一份报告，
#: reports/runs/cost_ledger 各 +3，cost_ledger id 40/41/42）。把绝对数钉死只会
#: 制造假警报，然后被人习惯性忽略；反过来只看总数又查不出「表被改」这种静默
#: 异常。所以这条审计把「与基线一致」拆成五条可判定的不变量，任一不成立即
#: exit 1：
#:   1. 七张表齐全，且没有一张表掉到基线以下（掉行 = 数据丢失）；
#:   2. 四张配置/账号表（instruments / watchlist / plans / users）的**基线行**
#:      必须都还在，且它们**真正不可变的列**与基线一致；新增行允许并逐行打印；
#:   3. 活动表（reports / runs / cost_ledger）里基线存在的每一行都还在；
#:   4. 新增行可归因：活动表新增行 owner 非空且指向真实用户，逐行打印 owner 与
#:      时间戳；
#:   5. 引用链自洽：reports↔runs、cost_ledger↔reports/runs、owner↔users 无孤儿。
#:
#: 为什么第 2 条不能拿整表 hash 全等当判据：这四张表**都有正常业务写路径**，
#: 整表 hash 全等会在正常流量下把发版门变红（已复现三次，rc=1）：
#:   - users：user_service.record_login_success 每次成功登录都写 last_login_at /
#:     last_login_ip / failed_logins / locked_until / updated_at；
#:     record_login_failure / set_password / set_display_name / disable / enable /
#:     set_role / anonymize 也都改行（都是正常账号运营）；
#:   - instruments：symbol_resolver._row_to_instrument 在用户解析新标的时 insert，
#:     routers/symbols.py resolve 随即 commit；
#:   - watchlist：featured_service.add_featured（routers/admin.py 加精选）insert；
#:   - plans：routers/admin_billing.py create_plan / PATCH /plans/{plan_id} 增改行。
#: 所以「不可变」收敛到**列级**：users 只比身份与授权字段，instruments 只比标识/
#: 名称/市场/币种/创建时间，watchlist 只比 added_at（pinned/sort_order 由管理员
#: 调整），plans 只比主键还在（管理员可改名/改价/软下架）。新增行一律放行并逐行
#: 打印归因（列缺字段才算异常）。掉基线行、改不可变列、断引用链仍然 die。
#: 参数：$1 生产库路径；$2 发版前基线库路径（可空 —— 缺省时退化为计数级审计，
#: 只校验七张表计数不低于基线，并明确告知降级）。
db_baseline_audit() {
  "$PY" - "$1" "${2:-}" <<'PY'
import sqlite3
import sys

# Windows 本机（GBK 控制台）跑自检时，✓/→/↔ 这类字符会让 print 直接抛
# UnicodeEncodeError；统一把 stdout 切到 UTF-8 并容错，远程 UTF-8 主机不受影响。
try:
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')
except (AttributeError, ValueError):
    pass

BASELINE = {'instruments': 10, 'watchlist': 3, 'reports': 30, 'runs': 34,
            'cost_ledger': 39, 'users': 3, 'plans': 7}
SEED = ('instruments', 'watchlist', 'plans', 'users')
ACTIVITY = ('reports', 'runs', 'cost_ledger')
PK = {'instruments': 'id', 'watchlist': 'instrument_id', 'reports': 'id',
      'runs': 'id', 'cost_ledger': 'id', 'users': 'id', 'plans': 'id'}
OWNER = {'reports': 'created_by', 'runs': 'created_by', 'cost_ledger': 'user_id'}
WHEN = {'reports': 'generated_at', 'runs': 'started_at', 'cost_ledger': 'created_at'}
INVARIANTS = (
    ('reports.run_id → runs',
     'select count(*) from reports r where r.run_id is not null '
     'and not exists (select 1 from runs u where u.id = r.run_id)'),
    ('reports.created_by → users',
     'select count(*) from reports r where r.created_by is not null '
     'and not exists (select 1 from users p where p.id = r.created_by)'),
    ('runs.report_id → reports',
     'select count(*) from runs u where u.report_id is not null '
     'and not exists (select 1 from reports r where r.id = u.report_id)'),
    ('runs.created_by → users',
     'select count(*) from runs u where u.created_by is not null '
     'and not exists (select 1 from users p where p.id = u.created_by)'),
    ('cost_ledger.report_id → reports',
     'select count(*) from cost_ledger l where l.report_id is not null '
     'and not exists (select 1 from reports r where r.id = l.report_id)'),
    ('cost_ledger(kind=run).ref_id → runs',
     "select count(*) from cost_ledger l where l.kind = 'run' "
     'and (l.ref_id is null or not exists '
     '(select 1 from runs u where u.id = l.ref_id))'),
    ('cost_ledger.user_id → users',
     'select count(*) from cost_ledger l where l.user_id is not null '
     'and not exists (select 1 from users p where p.id = l.user_id)'),
)

live_path, from_path = sys.argv[1], sys.argv[2]
problems = []


def connect(path):
    return sqlite3.connect(f'file:{path}?mode=ro', uri=True)


def count(conn, table):
    return conn.execute(f'select count(*) from "{table}"').fetchone()[0]


#: 四张配置/账号表里**真正不可变**的列（第一列必须是主键）。有正常业务写路径的列
#: 一律不在此列，钉死它们只会在正常流量下把发版门变红：
#:   users：last_login_at / last_login_ip / failed_logins / locked_until / updated_at
#:     每次成功登录都写（user_service.record_login_success），record_login_failure /
#:     set_password / set_display_name / disable / enable / set_role / anonymize 也改行；
#:     display_name / password_hash / password_changed_at / must_change_password /
#:     recovery_* / disabled_* 都是账号运营的正常写面，所以只比身份与授权字段；
#:   instruments：updated_at 随解析刷新，新标的还会 insert（symbol_resolver +
#:     routers/symbols.py resolve）；
#:   watchlist：pinned / sort_order 由管理员调整（featured_service.add_featured 还会 insert）；
#:   plans：整行都能被后台改名 / 改价 / 软下架（admin_billing create_plan / patch_plan），
#:     所以只钉基线主键还在。
IMMUTABLE = {
    'users': ('id', 'username', 'username_lc', 'role', 'status',
              'quota_daily_limit', 'quota_deep_daily_limit', 'invite_id',
              'created_by', 'created_at'),
    'instruments': ('id', 'symbol', 'name', 'market', 'currency', 'created_at'),
    'watchlist': ('instrument_id', 'added_at'),
    'plans': ('id',),
}
#: 新增行的归因线索（只打印，不参与判定）。
ATTR_COLS = {
    'users': ('created_by', 'role', 'status', 'created_at'),
    'instruments': ('market', 'created_at', 'updated_at'),
    'watchlist': ('added_at',),
    'plans': ('kind', 'created_at', 'updated_at'),
}


def columns(conn, table):
    """表上真实存在的列名；先读出来再比，旧基线缺列也不会误判成「列被改写」。"""
    return {r[1] for r in conn.execute(f'pragma table_info("{table}")')}


def rows_by_key(conn, table, cols):
    """按主键读指定列 → {pk: {col: value}}。"""
    picked = ', '.join(f'"{c}"' for c in cols)
    out = {}
    for row in conn.execute(f'select {picked} from "{table}"').fetchall():
        out[row[0]] = dict(zip(cols, row))
    return out


def audit_config_tables(live, from_db, counts, problems):
    """四张配置/账号表：基线行必须在、不可变列必须一致、新增行允许并逐行打印。"""
    for table in SEED:
        if counts[table] is None:
            continue
        pk = IMMUTABLE[table][0]
        live_cols, base_cols = columns(live, table), columns(from_db, table)
        shared = [c for c in IMMUTABLE[table] if c in live_cols and c in base_cols]
        if pk not in shared:
            problems.append(f'{table} 缺少可比对的主键列 {pk} —— 结构异常')
            continue
        base = rows_by_key(from_db, table, shared)
        now = rows_by_key(live, table, shared)
        gone = sorted(set(base) - set(now), key=str)
        if gone:
            sample = ', '.join(str(k) for k in gone[:5])
            problems.append(f'{table} 少了基线里的 {len(gone)} 行：{sample}')
            continue
        drift = [f'{key}({",".join(c for c in shared if base[key][c] != now[key][c])})'
                 for key in sorted(base, key=str)
                 if any(base[key][c] != now[key][c] for c in shared)]
        if drift:
            problems.append(f'{table} 基线行的不可变列被改写 {len(drift)} 行：'
                            + '; '.join(drift[:5]))
        added = sorted(set(now) - set(base), key=str)
        mark = '+' if added else '='
        extra = f'新增 {len(added)} 行' if added else '无新增'
        print(f'    {mark} {table:12s} 基线 {len(base)} 行全在、不可变列 {len(shared)} 列'
              f'一致（{extra}）')
        for key in added[:20]:
            audit_new_config_row(live, table, key, problems)


def audit_new_config_row(live, table, key, problems):
    """打印一条新增配置行的归因；users 沿用「owner 必须可归因」判据。

    users 的 owner 归因刻意不要求 created_by 非空：自助注册（auth_service.register
    不传 created_by）与 root 初始化都会落 NULL，钉死非空会在任何一次公开注册后把
    发版门变红。可判定的是「有创建时间，且 created_by 若填了必须指向真实账号」。
    """
    cols = [c for c in ATTR_COLS[table] if c in columns(live, table)]
    row = live.execute(
        f'select {", ".join(f"{c}" for c in cols)} from "{table}" '
        f'where "{IMMUTABLE[table][0]}" = ?',
        (key,)).fetchone() if cols else None
    info = dict(zip(cols, row)) if row else {}
    print(f'        {key} ' + ' '.join(f'{c}={info.get(c)}' for c in cols))
    if table != 'users':
        return
    made_by = info.get('created_by')
    if made_by and live.execute('select 1 from users where id = ?',
                               (made_by,)).fetchone() is None:
        problems.append(f'users 新增行 {key} 的 created_by={made_by} 不存在 —— 无法归因')
    if not info.get('created_at'):
        problems.append(f'users 新增行 {key} 没有 created_at —— 无法归因')


live = connect(live_path)
from_db = connect(from_path) if from_path else None

counts, base_counts = {}, {}
print('  七张验收表（基线 → 生产）：')
for table in BASELINE:
    try:
        counts[table] = count(live, table)
    except sqlite3.Error as exc:
        counts[table] = None
        base_counts[table] = BASELINE[table]
        print(f'    x {table:12s} 生产库读不到（{exc}）')
        problems.append(f'表 {table} 读不到：{exc} —— 生产库结构异常')
        continue
    if from_db is None:
        base_counts[table] = BASELINE[table]
    else:
        try:
            base_counts[table] = count(from_db, table)
        except sqlite3.Error as exc:
            base_counts[table] = BASELINE[table]
            problems.append(f'基线库读不到 {table}（{exc}）—— 基线备份损坏')
    delta = counts[table] - base_counts[table]
    if delta < 0:
        print(f'    x {table:12s} 基线={base_counts[table]} 生产={counts[table]}'
              f'（{delta}）')
        problems.append(f'{table} 比基线少 {-delta} 行 —— 数据丢失')
    else:
        note = '' if delta == 0 else f'（+{delta}，基线之后新增）'
        print(f'    {"=" if delta == 0 else "+"} {table:12s} '
              f'基线={base_counts[table]} 生产={counts[table]}{note}')

if from_db is None:
    # 没有基线库时只能比对计数：七张表都不得低于基线（上面已逐表判过下降）。
    print('  注意：未提供发版前基线库（--db-audit-from=），本次是计数级审计，'
          '无法逐行比对不可变列。')
else:
    audit_config_tables(live, from_db, counts, problems)
    for table in ACTIVITY:
        if counts[table] is None:
            continue
        base_keys = set(r[0] for r in from_db.execute(
            f'select "{PK[table]}" from "{table}"'))
        live_keys = set(r[0] for r in live.execute(
            f'select "{PK[table]}" from "{table}"'))
        gone = base_keys - live_keys
        added = live_keys - base_keys
        if gone:
            sample = ', '.join(str(k) for k in sorted(gone, key=str)[:5])
            problems.append(f'{table} 少了基线里的 {len(gone)} 行：{sample}')
            continue
        if not added:
            print(f'    = {table:12s} 与基线逐行一致（{len(live_keys)} 行）')
            continue
        print(f'    + {table:12s} 基线之后新增 {len(added)} 行：')
        for key in sorted(added, key=str)[:20]:
            row = live.execute(
                f'select "{OWNER[table]}", "{WHEN[table]}" from "{table}" '
                f'where "{PK[table]}" = ?', (key,)).fetchone()
            owner = row[0] if row else None
            print(f'        {key} owner={owner} at={row[1] if row else "?"}')
            if not owner:
                problems.append(f'{table} 新增行 {key} 无 owner —— 无法归因')

chain_ok = True
for label, sql in INVARIANTS:
    try:
        bad = live.execute(sql).fetchone()[0]
    except sqlite3.Error as exc:
        bad, chain_ok = 1, False
        problems.append(f'引用链检查失败（{label}）：{exc}')
        continue
    if bad:
        chain_ok = False
        problems.append(f'引用链断链 {label}：{bad} 行找不到父记录')
if chain_ok:
    print('  引用链自洽：reports↔runs↔cost_ledger↔users 无孤儿 ✓')

if problems:
    print('  !! 基线审计不通过：')
    for problem in problems:
        print(f'     - {problem}')
    raise SystemExit(1)

if all(counts[t] == base_counts[t] for t in BASELINE):
    print('  ✓ 生产 DB 计数与基线逐表一致：'
          + ' '.join(f'{t}={counts[t]}' for t in BASELINE))
else:
    moved = ' '.join(f'{t} {base_counts[t]}→{counts[t]}' for t in BASELINE
                     if counts[t] != base_counts[t])
    print(f'  ✓ 生产 DB 与基线一致（无掉行、无孤儿、配置/账号表基线行与不可变列'
          f'一致）：{moved}')
    print('    新增行已逐行打印归因（用户/标的/后台运营的真实写入），不是发版脚本写入')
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

#: 基线审计的回归护栏：构造「基线库 + 生产库」两份真实 sqlite 文件，逐条断言
#: 放行：①逐行一致 ②活动表只增行且可归因 ③用户登录一次（写 last_login_at 等）
#: ④新增一条 instrument（symbols resolve）⑤管理员加精选 / 新增用户 / 改套餐名；
#: 拦住：⑥掉一行 ⑦users 身份授权列被改 ⑧instrument 名称被改 ⑨新增行无 owner
#: ⑩引用链断链。③④正是「整表 hash 全等」判据会把正常流量判红的两个写路径，
#: 钉在自检里防止下次回归。
self_test_db_audit() {
  local dir
  dir="$(mktemp -d)"
  "$PY" - "$dir" <<'PY'
import sqlite3
import sys

out = sys.argv[1]
SCHEMA = (
    'create table instruments (id text primary key, symbol text, name text, '
    'market text, currency text, created_at text, updated_at text)',
    'create table watchlist (instrument_id text primary key, sort_order integer, '
    'pinned integer, added_at text)',
    'create table users (id text primary key, username text, username_lc text, '
    'role text, status text, quota_daily_limit integer, quota_deep_daily_limit integer, '
    'invite_id text, created_by text, created_at text, display_name text, '
    'password_hash text, password_changed_at text, must_change_password integer, '
    'failed_logins integer, locked_until text, last_login_at text, last_login_ip text, '
    'updated_at text)',
    'create table plans (id text primary key, name text, updated_at text)',
    'create table runs (id text primary key, report_id text, created_by text, started_at text)',
    'create table reports (id text primary key, run_id text, created_by text, generated_at text)',
    'create table cost_ledger (id integer primary key, kind text, ref_id text, '
    'report_id text, user_id text, created_at text)',
)


def seed(path, reports, runs, costs, owner='u1'):
    c = sqlite3.connect(path)
    for ddl in SCHEMA:
        c.execute(ddl)
    c.execute("insert into instruments values ('US:NVDA','NVDA','NVIDIA','US','USD',"
              "'2026-11-01T00:00:00Z','2026-11-01T00:00:00Z')")
    c.execute("insert into watchlist values ('US:NVDA',1,0,'2026-11-01T00:00:00Z')")
    c.execute("insert into users values ('u1','xdrshjr','xdrshjr','root','active',"
              "-1,-1,null,null,'2026-11-01T00:00:00Z','老张','scrypt$x',"
              "'2026-11-01T00:00:00Z',0,0,null,'2026-11-02T00:00:00Z','10.0.0.1',"
              "'2026-11-02T00:00:00Z')")
    c.execute("insert into plans values ('free','免费版','2026-11-01T00:00:00Z')")
    for i in range(reports):
        c.execute('insert into runs values (?,?,?,?)',
                  (f'r{i}', f'p{i}', owner, f'2026-12-01T00:00:{i:02d}Z'))
        c.execute('insert into reports values (?,?,?,?)',
                  (f'p{i}', f'r{i}', owner, f'2026-12-01T01:00:{i:02d}Z'))
        c.execute('insert into cost_ledger (kind, ref_id, report_id, user_id, created_at) '
                  'values (?,?,?,?,?)',
                  ('run', f'r{i}', f'p{i}', owner, f'2026-12-01T02:00:{i:02d}Z'))
    for i in range(costs):
        c.execute("insert into cost_ledger (kind, ref_id, report_id, user_id, created_at) "
                  "values ('ask_deep', ?, null, ?, ?)",
                  (f'ask{i}', owner, f'2026-12-01T03:00:{i:02d}Z'))
    c.commit()
    c.close()


def apply(path, *statements):
    c = sqlite3.connect(path)
    for statement in statements:
        c.execute(statement)
    c.commit()
    c.close()


# 小规模真实 sqlite（审计的计数判据来自「基线库 vs 生产库」两份文件本身，
# 因此这套自检与生产行数无关，可重复、可离线）。
seed(f'{out}/base.db', reports=3, runs=3, costs=2)
seed(f'{out}/same.db', reports=3, runs=3, costs=2)
seed(f'{out}/grown.db', reports=4, runs=4, costs=3)
seed(f'{out}/shrunk.db', reports=2, runs=3, costs=2)

# ③ 用户登录一次：user_service.record_login_success 会写的全部列。
seed(f'{out}/login.db', reports=3, runs=3, costs=2)
apply(f'{out}/login.db',
      "update users set last_login_at='2026-12-25T00:26:32Z', "
      "last_login_ip='203.0.113.0/24', failed_logins=0, locked_until=null, "
      "updated_at='2026-12-25T00:26:32Z', display_name='老张2', "
      "password_hash='scrypt$y', password_changed_at='2026-12-24T00:00:00Z', "
      "must_change_password=1 where id='u1'")

# ④ 用户解析新标的：symbol_resolver 会 insert 一条 instrument。
seed(f'{out}/newinst.db', reports=3, runs=3, costs=2)
apply(f'{out}/newinst.db',
      "insert into instruments values ('US:SONY','SONY','Sony Group','US','USD',"
      "'2026-12-24T01:00:00Z','2026-12-24T01:00:00Z')")

# ⑤ 管理员加精选（watchlist insert）+ 新增账号 + 改套餐名（admin_billing PATCH）。
seed(f'{out}/adminops.db', reports=3, runs=3, costs=2)
apply(f'{out}/adminops.db',
      "insert into instruments values ('US:SONY','SONY','Sony Group','US','USD',"
      "'2026-12-24T01:00:00Z','2026-12-24T01:00:00Z')",
      "insert into watchlist values ('US:SONY',5,1,'2026-12-24T01:00:00Z')",
      "update watchlist set pinned=1, sort_order=9 where instrument_id='US:NVDA'",
      "update plans set name='免费版X', updated_at='2026-12-24T01:00:00Z' where id='free'",
      "insert into plans values ('pro','专业版','2026-12-24T01:00:00Z')",
      "insert into users values ('u2','lisi','lisi','user','active',5,1,null,'u1',"
      "'2026-12-24T01:00:00Z',null,'scrypt$z','2026-12-24T01:00:00Z',0,0,null,"
      "'2026-12-24T01:00:00Z','203.0.113.0/24','2026-12-24T01:00:00Z')")

# ⑦ users 的身份/授权列被改写 —— 仍然必须拦住。
seed(f'{out}/rolerow.db', reports=3, runs=3, costs=2)
apply(f'{out}/rolerow.db', "update users set role='user' where id='u1'")
# ⑧ instrument 的名称被改写 —— 仍然必须拦住。
seed(f'{out}/instmut.db', reports=3, runs=3, costs=2)
apply(f'{out}/instmut.db', "update instruments set name='NVIDIA Corp' where id='US:NVDA'")
# ⑨ 新增活动行无 owner / ⑩ 引用链断链。
seed(f'{out}/orphan.db', reports=4, runs=4, costs=3, owner='ghost')
seed(f'{out}/nofk.db', reports=3, runs=3, costs=2)
apply(f'{out}/nofk.db', "update reports set run_id='missing' where id='p2'")
PY
  local pair rc name rest expect label
  for pair in "same:0:逐行一致放行" "grown:0:只增行且可归因放行" \
              "login:0:用户登录一次后仍放行" "newinst:0:新增一条 instrument 后仍放行" \
              "adminops:0:加精选/新增账号/改套餐后仍放行" \
              "shrunk:1:掉一行拦住" "rolerow:1:users 授权列被改拦住" \
              "instmut:1:instrument 名称被改拦住" \
              "orphan:1:新增行无 owner 拦住" "nofk:1:引用链断链拦住"; do
    name="${pair%%:*}"; rest="${pair#*:}"
    expect="${rest%%:*}"; label="${rest#*:}"
    set +e
    db_baseline_audit "$dir/$name.db" "$dir/base.db" > "$dir/$name.out" 2>&1
    rc=$?
    set -e
    if [ "$rc" -ne "$expect" ]; then
      echo "  x 审计自检失败（$label）：rc=$rc 期望=$expect"
      sed -n '1,25p' "$dir/$name.out"
      rm -rf "$dir"
      exit 1
    fi
  done
  rm -rf "$dir"
  echo "  ✓ 基线审计自检通过：一致/增长/登录/新增标的/后台运营放行；" \
       "掉行/授权列被改/名称被改/无归属/断链拦住"
}

# ── 基线审计入口（`--db-audit`，只读；不重启、不落盘）──────────────────────────
#: 用法：bash ops/deploy.sh --db-audit [--db-audit-from=<基线app.db>]
#:                                 [--db-audit-db=<生产app.db>]
#: 缺省：生产库 $DIR/api/data/app.db；基线库取最近一份含 app.db 的
#: .deploy-backups/<ts>/app.db（即发版前热备，正是验收条款说的「基线」）。
run_db_audit() {
  local live="${DB_AUDIT_DB:-$DIR/api/data/app.db}" base="${DB_AUDIT_FROM:-}"
  [ -f "$live" ] || die "审计目标库不存在: $live"
  if [ -z "$base" ]; then
    base=$(ls -dt "$DIR"/.deploy-backups/*/app.db 2>/dev/null | while read -r f; do
      [ "$f" != "$live" ] && { echo "$f"; break; }
    done)
  fi
  log "数据基线审计 (--db-audit)：只读，不改数据、不重启服务"
  echo "  生产库: $live"
  echo "  基线库: ${base:-（无 —— 退化为计数级审计）}"
  db_baseline_audit "$live" "$base"
}

if [ "$DB_AUDIT" = "1" ]; then
  run_db_audit
  exit 0
fi

if [ "$SELF_TEST" = "1" ]; then
  log "数据基线自检 (--self-test)"
  self_test_db_baseline
  log "数据基线审计自检 (--self-test)"
  self_test_db_audit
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
# ★ 计数只是第一层：逐行审计（种子表内容全等、活动表逐行未丢、新增行可归因、
#   引用链无孤儿）。基线就是本次发版前的热备 $BK/app.db —— 这是「生产 DB 计数
#   与基线一致」这条验收的完整判据，掉一行或引用链断链即 die。
if [ -f "$BK/app.db" ] && [ -f "$DIR/api/data/app.db" ]; then
  log "数据基线审计（逐行，基线 $BK/app.db）"
  db_baseline_audit "$DIR/api/data/app.db" "$BK/app.db" \
    || die "生产数据基线审计不通过 —— 见上面逐行结论与 $BK/app.db 备份"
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
