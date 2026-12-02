"""Structured key=value logging with a request-id contextvar (spec §6.2)."""

from __future__ import annotations

import contextvars
import logging
import re
import sys
import time
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

request_id_var: contextvars.ContextVar[str] = contextvars.ContextVar("request_id", default="-")

#: 请求 id 的形状：允许客户端沿用（端到端串联需要），但只接受安全字符与有界长度。
#: 它会原样进日志行、响应体 `requestId` 与 `X-Request-Id` 头 —— 超长（PG 报错）、
#: 含换行（日志注入 / 响应头注入）都是真实的坏输入，所以形状不合规就丢弃重生成，
#: 而不是"引用客户端给的字符串"。定义放在本模块，是因为 id 的**消费方**是这里的
#: 格式化器：形状与它放在一起，`main.py`（生产）与 `errors.py`（兜底）才不会各写一份。
REQUEST_ID_PATTERN = re.compile(r"^[A-Za-z0-9_-]{1,32}$")

_CONFIGURED = False


class KeyValueFormatter(logging.Formatter):
    """`ts=… level=info logger=… request_id=… msg="…" key=value …`

    ★本轮修正：`format()` 过去**从不**输出 `exc_info` —— `logger.exception(...)`
    与未捕获异常（`errors._unhandled_handler`）的栈帧全部被静默丢弃，生产上
    一次 500 只能看到 `unhandled error path=…` 一行，排障等于闭着眼睛
    （本轮就是这么被卡住的：`POST /actions {settle, force}` 500 而日志无栈）。
    栈帧是运维唯一可检索的第一现场，必须落下来。
    """

    def format(self, record: logging.LogRecord) -> str:
        base = (
            f"ts={time.strftime('%Y-%m-%dT%H:%M:%S', time.gmtime(record.created))}Z "
            f"level={record.levelname.lower()} logger={record.name} "
            f"request_id={request_id_var.get()}"
        )
        message = record.getMessage()
        extras = getattr(record, "kv", None)
        rendered = (
            f'{base} msg="{message}" ' + " ".join(f"{key}={value}" for key, value in extras.items())
            if extras
            else f'{base} msg="{message}"'
        )
        return rendered + self._exception(record)

    def _exception(self, record: logging.LogRecord) -> str:
        """把栈帧附在结构化行之后（多行，缩进 4 格，便于 grep `Traceback`）。"""
        if not record.exc_info:
            return ""
        text = self.formatException(record.exc_info)
        indented = "\n".join(f"    {line}" for line in text.splitlines())
        return f"\n{indented}"

    def formatException(self, ei: Any) -> str:  # noqa: N802 - stdlib signature
        return "\n" + super().formatException(ei)


#: ★v15（§24.3.5 / AC-163）：日志里**永不**出现明文密码、会话令牌、`Set-Cookie` 值、Bearer。
#: 这是第二道锁——代码本就不该把它们交给 logger；过滤器兜的是"某天有人 `logger.info(request.json())`"。
#: 打码的是**值**，键名保留，所以 `password=***` 仍能告诉排障的人"这里有一个密码字段"。
_REDACT_PATTERNS: tuple[re.Pattern[str], ...] = (
    # key=value / key: value / "key": "value"，值可带引号。
    re.compile(
        r"""(?ix)
        (\b(?:password|passwd|pwd|currentPassword|newPassword|aragon_sid|session[_-]?(?:token|id)?|
              token|secret|api[_-]?key|captchaAnswer|captcha_answer|recovery[_-]?key|
              zpay[_-]?key|zpay[_-]?pid|sign)\b["']?\s*[=:]\s*)
        ("[^"]*"|'[^']*'|[^\s,;&"'}]+)
        """
    ),
    # `Authorization: Bearer xxx` / `Bearer xxx` / `Set-Cookie: aragon_sid=xxx`
    re.compile(r"(?i)(\bBearer\s+)([A-Za-z0-9._~+/=-]+)"),
    # §28：Zpay 查单 URL 的参数名就是**裸** `key=`（`api.php?act=order&pid=&key=&out_trade_no=`）。
    # 上面那条模式只认 `api_key` / `zpay_key`，盖不住它 —— 漏这一条就等于把商户密钥打印出来。
    re.compile(r"(?i)([?&]key=)([^&\s\"'}]+)"),
)
REDACTED = "***"
#: A structured-log (`kv`) *key* that names a secret: its value is masked wholesale.
_SENSITIVE_KEY = re.compile(
    r"(?i)(password|passwd|pwd|currentPassword|newPassword|aragon_sid|session[_-]?(?:token|id)?|token|secret|"
    r"api[_-]?key|captchaAnswer|captcha_answer|recovery[_-]?key|authorization|cookie|"
    r"zpay[_-]?key|zpay[_-]?pid|sign)"
)


def redact(text: str) -> str:
    """Mask the value of every secret-looking `key=value` / `Bearer …` fragment in `text`."""
    for pattern in _REDACT_PATTERNS:
        text = pattern.sub(lambda match: f"{match.group(1)}{REDACTED}", text)
    return text


class RedactFilter(logging.Filter):
    """Rewrite a record's message (and `kv` extras) with secrets masked. Never drops a record."""

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            message = record.getMessage()
        except Exception:  # pragma: no cover - a malformed %-format must not kill logging
            return True
        redacted = redact(message)
        if redacted != message:
            record.msg = redacted
            record.args = ()
        extras = getattr(record, "kv", None)
        if isinstance(extras, dict):
            record.kv = {
                key: REDACTED
                if _SENSITIVE_KEY.fullmatch(str(key))
                else (redact(value) if isinstance(value, str) else value)
                for key, value in extras.items()
            }
        return True


def configure_logging(level: str = "INFO") -> None:
    global _CONFIGURED
    if _CONFIGURED:
        return
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(KeyValueFormatter())
    handler.addFilter(RedactFilter())
    root = logging.getLogger()
    root.handlers = [handler]
    root.setLevel(level.upper())
    # uvicorn keeps its own access log; route it through the same formatter.
    for name in ("uvicorn", "uvicorn.error", "uvicorn.access"):
        uvicorn_logger = logging.getLogger(name)
        uvicorn_logger.handlers = []
        uvicorn_logger.propagate = True
    _CONFIGURED = True


def get_logger(name: str) -> logging.Logger:
    return logging.getLogger(f"aragon.{name}")


@contextmanager
def keep_root_logging() -> Iterator[None]:
    """包住"会改写 root 日志配置"的调用（进程内 Alembic 迁移）。

    `logging.config.fileConfig()` 会把 root 的 **handler 整组换掉**、级别降到它自己
    ini 里写的值（这里是 WARNING）。`disable_existing_loggers=False` 只保住 logger
    本体，救不了 handler 与级别 —— 于是迁移之后整条日志通道静音（生产实测：9.5 小时
    460 行日志全停在迁移中途，`startup complete` 一条都没有）。

    这里选择**快照/恢复**而不是"迁移后再 configure 一次"：恢复不会误伤宿主注入的
    handler（journald、测试的 `caplog`、APM），而重新配置会把它们一起清掉。
    """
    root = logging.getLogger()
    handlers, level = list(root.handlers), root.level
    try:
        yield
    finally:
        root.handlers = handlers
        root.setLevel(level)


def log_kv(logger: logging.Logger, level: int, message: str, **kv: Any) -> None:
    """Emit a structured line; `None` values are dropped — but `0`/`False`/`""`
    are real measurements (pct=0, costKnown=False) and stay in the line."""
    cleaned = {key: value for key, value in kv.items() if value is not None}
    logger.log(level, message, extra={"kv": cleaned})
