"""ops 工作包（WP ops）的测试夹具。

在仓库根目录运行：``python -m pytest tests/ops -q``。

Windows 上裸 ``bash`` 会解析到 WSL2 的 stub，所以这里显式定位 Git for Windows 的
bash 并用 ``uname -o`` 验证它真的能执行；找不到就 skip —— 环境问题不应该伪装成
脚本缺陷。服务器侧（Linux）直接走 PATH 里的 bash。
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

from helpers import find_bash  # noqa: E402


@pytest.fixture(scope="session")
def bash() -> str:
    """可执行的 POSIX bash；找不到时跳过整个目录的用例。"""
    path = find_bash()
    if path is None:
        pytest.skip("没有可用的 POSIX bash（Windows 上需要 Git for Windows 的 bash.exe）")
    return path
