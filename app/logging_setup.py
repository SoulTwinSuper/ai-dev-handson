"""ログ（NFR-OPS-001。ログ設計・決定 0019）: 構造化（1 行 1 件の JSON）、相関 ID、機密を出さない。"""
from __future__ import annotations

import contextvars
import json
import logging
import sys
import uuid
from datetime import UTC, datetime
from typing import Any

LOGGER_NAME = "helpdesk"

# 出さない情報（ログ設計の「出力しない情報」）。この名前の項目は、値を、伏せる
FORBIDDEN_FIELDS = frozenset(
    {
        "password",
        "token",
        "access_token",
        "secret",
        "secret_key",
        "api_key",
        "email",
        "phone",
        "body",
        "title",
        "draft_text",
        "final_text",
        "authorization",
    }
)

_correlation_id: contextvars.ContextVar[str] = contextvars.ContextVar("correlation_id", default="-")


def new_correlation_id() -> str:
    return uuid.uuid4().hex


def set_correlation_id(value: str) -> contextvars.Token:
    return _correlation_id.set(value)


def reset_correlation_id(token: contextvars.Token) -> None:
    _correlation_id.reset(token)


def current_correlation_id() -> str:
    return _correlation_id.get()


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        entry: dict[str, Any] = {
            "ts": datetime.fromtimestamp(record.created, UTC).strftime("%Y-%m-%dT%H:%M:%S.")
            + f"{int(record.msecs):03d}Z",
            "level": record.levelname,
            # 出す時点の値を、記録に入れておく（整形が、後で行われても、相関 ID を、失わない）
            "correlation_id": getattr(record, "correlation_id", None) or current_correlation_id(),
            "event": getattr(record, "event", record.getMessage()),
        }
        entry.update(getattr(record, "fields", {}))
        return json.dumps(entry, ensure_ascii=False, default=str)


def configure_logging(level: str = "INFO") -> None:
    """標準出力へ、JSON で出す。何度、呼んでも、ハンドラは、1 つ。"""
    logger = logging.getLogger(LOGGER_NAME)
    logger.setLevel(level.upper())
    logger.propagate = True
    if not any(getattr(h, "_helpdesk", False) for h in logger.handlers):
        handler = logging.StreamHandler(sys.stdout)
        handler.setFormatter(JsonFormatter())
        handler._helpdesk = True  # type: ignore[attr-defined]
        logger.addHandler(handler)


def scrub(fields: dict[str, Any]) -> dict[str, Any]:
    """出さない項目は、値を伏せる（うっかり、渡されても、出ない）。"""
    return {k: ("[removed]" if k.lower() in FORBIDDEN_FIELDS else v) for k, v in fields.items()}


def log_event(level: int, event: str, **fields: Any) -> None:
    logging.getLogger(LOGGER_NAME).log(
        level,
        event,
        extra={"event": event, "fields": scrub(fields), "correlation_id": current_correlation_id()},
    )
