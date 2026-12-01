"""メール（IF-001。連携仕様書）。アダプタの裏に置く。失敗しても、本体は、止めない。"""
from __future__ import annotations

import logging
import smtplib
import time
from collections.abc import Callable
from dataclasses import dataclass
from email.message import EmailMessage
from typing import Protocol

from app.logging_setup import log_event


@dataclass(frozen=True)
class MailMessage:
    to: str
    subject: str
    body: str


class MailError(Exception):
    pass


class MailAdapter(Protocol):
    def send(self, message: MailMessage) -> None: ...


class LogMailAdapter:
    """開発用。送らず、ログに出す（宛先・本文は、出さない）。"""

    def send(self, message: MailMessage) -> None:
        log_event(logging.INFO, "mail.logged", subject=message.subject)


class SmtpMailAdapter:
    def __init__(self, host: str, port: int, sender: str, timeout: int = 10):
        self.host, self.port, self.sender, self.timeout = host, port, sender, timeout

    def send(self, message: MailMessage) -> None:
        mail = EmailMessage()
        mail["From"], mail["To"], mail["Subject"] = self.sender, message.to, message.subject
        mail.set_content(message.body)
        try:
            with smtplib.SMTP(self.host, self.port, timeout=self.timeout) as smtp:
                smtp.send_message(mail)
        except (OSError, smtplib.SMTPException) as exc:
            raise MailError(type(exc).__name__) from exc


def send_with_retry(
    adapter: MailAdapter,
    message: MailMessage,
    delays: tuple[int, ...],
    sleeper: Callable[[float], None] = time.sleep,
) -> bool:
    """送る。失敗したら、間隔をあけて、再試行（回数は、delays の数。連携仕様書: 3 回）。

    戻り値: 送れたか。失敗は、連携ログに残す（本体は、成功のまま）。
    """
    attempts = 1 + len(delays)
    for attempt in range(1, attempts + 1):
        started = time.monotonic()
        try:
            adapter.send(message)
            log_event(
                logging.INFO, "integration.call", if_id="IF-001", result="ok",
                attempt=attempt, duration_ms=int((time.monotonic() - started) * 1000),
            )
            return True
        except Exception as exc:  # 外部の失敗は、種類だけを記録し、再試行する（握り潰さない）
            last = attempt == attempts
            log_event(
                logging.ERROR if last else logging.WARNING,
                "integration.call", if_id="IF-001", result="failed",
                attempt=attempt, exception=type(exc).__name__,
            )
            if last:
                return False
            sleeper(delays[attempt - 1])
    return False
