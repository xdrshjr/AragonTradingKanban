"""ops 工作包测试的共用助手：定位 bash、跑脚本、检查行尾/BOM。

只做「把脚本跑起来并把结果交回给用例」这件事，断言留在各个测试文件里。
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
OPS = REPO / "deploy" / "ops"
DEPLOY_PS1 = REPO / "deploy" / "deploy.ps1"
README = OPS / "README.md"

#: 本次 WP ops 涉及的全部 shell 脚本（含既有的 deploy.sh / logs.sh，一行尾/语法错误
#: 也会让生产上的 cron 或运维命令直接失效）。
WINDOWS_BASH_CANDIDATES = (
    r"D:\Program Files\Git\usr\bin\bash.exe",
    r"C:\Program Files\Git\usr\bin\bash.exe",
    r"D:\Program Files\Git\bin\bash.exe",
    r"C:\Program Files\Git\bin\bash.exe",
)


def _works(path: str) -> bool:
    """真的能跑吗？── Windows 上 bash.exe 可能是 WSL2 的 stub（一跑就报 mount 错）。"""
    try:
        r = subprocess.run(
            [path, "-c", "printf BASH_OK"],
            capture_output=True,
            timeout=30,
        )
    except Exception:
        return False
    return r.returncode == 0 and b"BASH_OK" in r.stdout


def find_bash() -> str | None:
    """返回一个可执行的 POSIX bash 绝对路径；找不到返回 None。"""
    if os.name != "nt":
        found = shutil.which("bash")
        return found if found and _works(found) else None
    for candidate in WINDOWS_BASH_CANDIDATES:
        if Path(candidate).is_file() and _works(candidate):
            return candidate
    found = shutil.which("bash")
    if found and _works(found):
        return found
    return None


def to_posix(path: Path) -> str:
    """Git Bash 里的 /m/... 形式（Windows 盘符路径在脚本内部更好用）。"""
    text = str(path).replace("\\", "/")
    m = re.match(r"^([A-Za-z]):/(.*)$", text)
    return f"/{m.group(1).lower()}/{m.group(2)}" if m else text


def run_shell(
    bash: str,
    args: list[str],
    *,
    env: dict[str, str] | None = None,
    timeout: int = 180,
    cwd: Path | None = None,
) -> subprocess.CompletedProcess[str]:
    """跑一个 shell 命令，解码成 UTF-8 文本（脚本里全是中文提示）。

    Windows 的 bash 会输出 UTF-8，但 subprocess 的 text 模式默认走 GBK —— 直接
    ``text=True`` 会在中文行上抛 UnicodeDecodeError，所以这里自己解码。
    """
    full_env = dict(os.environ)
    if env:
        full_env.update(env)
    full_env.setdefault("LC_ALL", "C.UTF-8")
    full_env.setdefault("LANG", "C.UTF-8")

    proc = subprocess.run(
        [bash, *args],
        capture_output=True,
        env=full_env,
        timeout=timeout,
        cwd=str(cwd) if cwd else None,
    )
    decode = lambda b: b.decode("utf-8", errors="replace")
    return subprocess.CompletedProcess(proc.args, proc.returncode, decode(proc.stdout), decode(proc.stderr))


def run_script(
    bash: str,
    script: Path,
    args: list[str] | None = None,
    *,
    env: dict[str, str] | None = None,
    timeout: int = 180,
) -> subprocess.CompletedProcess[str]:
    return run_shell(bash, [to_posix(script), *(args or [])], env=env, timeout=timeout)


def shim_dir(tmp_path: Path, shims: dict[str, str]) -> Path:
    """造一个 PATH 前置目录，里面是给生产命令的替身（id / flock / systemctl ...）。"""
    bindir = tmp_path / "shim-bin"
    bindir.mkdir(parents=True, exist_ok=True)
    for name, body in shims.items():
        f = bindir / name
        f.write_text(body, encoding="utf-8", newline="\n")
        f.chmod(0o755)
    return bindir


def with_path(bindir: Path, env: dict[str, str] | None = None) -> dict[str, str]:
    """把 shim 目录前置到 PATH（Git Bash 用冒号分隔）。"""
    out = dict(env or {})
    out["PATH"] = f"{to_posix(bindir)}:{os.environ.get('PATH', '')}"
    return out


def text_of(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def line_ending_report(path: Path) -> dict[str, int | bool]:
    """CRLF / LF 行数与 BOM 的存在性 —— 判据全在原始字节上。"""
    raw = path.read_bytes()
    return {
        "crlf": raw.count(b"\r\n"),
        "lf": raw.count(b"\n") - raw.count(b"\r\n"),
        "bom": raw[:3] == b"\xef\xbb\xbf",
    }


def sqlite_fixture(path: Path, *, rows: int = 50) -> None:
    """在 path 造一个真实 SQLite 库（几张生产表的最小形状 + 数据）。"""
    import sqlite3

    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    try:
        conn.executescript(
            """
            create table if not exists instruments (id integer primary key, symbol text);
            create table if not exists watchlist (id integer primary key, instrument_id integer);
            create table if not exists reports (id integer primary key, title text);
            create table if not exists runs (id integer primary key, status text);
            create table if not exists cost_ledger (id integer primary key, usd_est real, usd real);
            create table if not exists users (
                id integer primary key, username text, role text, status text,
                password_is_default integer, must_change_password integer
            );
            create table if not exists payload (id integer primary key, body text);
            """
        )
        conn.executemany(
            "insert into payload (body) values (?)", [(f"row-{i}-" + "x" * 40,) for i in range(rows)]
        )
        conn.execute("insert into instruments (symbol) values ('AAPL')")
        conn.execute("insert into users (username, role, status, password_is_default, must_change_password)"
                     " values ('root', 'root', 'active', 0, 0)")
        conn.commit()
    finally:
        conn.close()


def corrupt_sqlite(path: Path) -> None:
    """把库的中段页写成噪声，制造 PRAGMA 会报出来的页级损坏。"""
    data = bytearray(path.read_bytes())
    start, end = 4096 * 2, min(4096 * 3, len(data))
    for off in range(start, end):
        data[off] = 0x5A
    path.write_bytes(bytes(data))


def find_powershell() -> str | None:
    if os.name != "nt":
        return None
    return shutil.which("powershell.exe") or shutil.which("powershell")


def run_deploy_ps1_envcheck(ps: str, env_file: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [
            ps,
            "-NoProfile",
            "-ExecutionPolicy",
            "Bypass",
            "-File",
            str(DEPLOY_PS1),
            "-EnvCheckFile",
            str(env_file),
        ],
        capture_output=True,
        timeout=120,
    )


def decode_ps(data: bytes) -> str:
    """PowerShell 5.1 的 stdout 在中文 Windows 上是 GBK（或 UTF-16），两种都兜。"""
    if data[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return data.decode("utf-16", errors="replace")
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        return data.decode("gbk", errors="replace")


def python_bin() -> str:
    """脚本里 `PY=` 用：不带空格路径的真解释器。"""
    return sys.executable
