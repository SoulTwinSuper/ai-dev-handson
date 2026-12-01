"""アプリの、共有の部品（設定・DB・アダプタ・時計）。テストで、差し替えられる。"""
from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from sqlalchemy.orm import Session, sessionmaker

from app.adapters.ai import AiAdapter
from app.adapters.mail import MailAdapter
from app.config import Settings
from app.db import utcnow

MAX_FAILED_LOGINS = 5
LOCK_MINUTES = 15


class AttemptTracker:
    """存在しないメールアドレスの、ログイン失敗の回数を、メモリで数える（決定 0023）。

    存在する利用者は、DB（users.failed_login_count）。ここは、存在しないメールだけ。
    プロセスの再起動で、失われる（単一のプロセスの前提。見直す条件は、決定の記録）。
    """

    def __init__(self) -> None:
        self._state: dict[str, tuple[int, datetime | None]] = {}

    def locked_seconds(self, email: str, now: datetime) -> int:
        _, locked_until = self._state.get(email, (0, None))
        if locked_until and locked_until > now:
            return int((locked_until - now).total_seconds()) + 1
        return 0

    def record_failure(self, email: str, now: datetime) -> None:
        count, locked_until = self._state.get(email, (0, None))
        if locked_until and locked_until <= now:
            count, locked_until = 0, None
        count += 1
        if count >= MAX_FAILED_LOGINS:
            self._state[email] = (0, now + timedelta(minutes=LOCK_MINUTES))
        else:
            self._state[email] = (count, locked_until)

    def clear(self, email: str) -> None:
        self._state.pop(email, None)


@dataclass
class AppContext:
    settings: Settings
    session_factory: sessionmaker[Session]
    ai: AiAdapter
    mail: MailAdapter
    attempts: AttemptTracker = field(default_factory=AttemptTracker)
    now: Callable[[], datetime] = utcnow
    sleeper: Callable[[float], None] = time.sleep
