"""パスワードのハッシュと、トークン（NFR-SEC-001。決定 0011・0026）。

パスワードは、SHA-256 を通して、固定長にしてから、bcrypt（bcrypt は、72 バイトを超える入力を、受け付けない）。
トークンは、署名つき（HS256）。有効期間は、設定（既定 8 時間）。
"""
from __future__ import annotations

import base64
import hashlib
from datetime import timedelta

import bcrypt
import jwt

from app.db import utcnow
from app.errors import Unauthorized

PASSWORD_MIN_LENGTH = 12
PASSWORD_MAX_LENGTH = 128

ALGORITHM = "HS256"


def _prehash(password: str) -> bytes:
    digest = hashlib.sha256(password.encode("utf-8")).digest()
    return base64.b64encode(digest)  # 44 バイト（bcrypt の上限 72 バイトに、収まる）


def hash_password(password: str, rounds: int = 12) -> str:
    return bcrypt.hashpw(_prehash(password), bcrypt.gensalt(rounds=rounds)).decode("ascii")


def verify_password(password: str, password_hash: str) -> bool:
    try:
        return bcrypt.checkpw(_prehash(password), password_hash.encode("ascii"))
    except ValueError:
        return False


def create_token(user_id: int, secret_key: str, ttl_seconds: int) -> str:
    now = utcnow()
    payload = {"sub": str(user_id), "iat": now, "exp": now + timedelta(seconds=ttl_seconds)}
    return jwt.encode(payload, secret_key, algorithm=ALGORITHM)


def decode_token(token: str, secret_key: str) -> int:
    """トークンから、利用者の ID を取り出す。期限切れ・改ざん・形式の誤りは、全て、同じ 401。"""
    try:
        payload = jwt.decode(token, secret_key, algorithms=[ALGORITHM])
        return int(payload["sub"])
    except (jwt.PyJWTError, KeyError, ValueError) as exc:
        raise Unauthorized() from exc
