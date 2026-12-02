"""パスワードのハッシュと、トークン（NFR-SEC-001・NFR-SEC-004。決定 0011・0026・0046）。

パスワードは、SHA-256 を通して、固定長にしてから、bcrypt（bcrypt は、72 バイトを超える入力を、受け付けない）。
トークンは、署名つき（HS256）。有効期間は、設定（既定 8 時間）。期限（exp）・発行時刻（iat）・利用者（sub）が、
ないトークンは、受け付けない（期限のないトークンは、永久に使える）。
鍵の更新（決定 0046）: 署名は、現在の鍵だけ。検証は、ヘッダの鍵の目印（kid）で、現在の鍵か、前の鍵を選ぶ。
"""
from __future__ import annotations

import base64
import hashlib
from collections.abc import Sequence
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


def key_id(secret_key: str) -> str:
    """鍵の目印（鍵から、元の値は、分からない。署名したのが、どの鍵かを、選ぶためだけ）。"""
    return hashlib.sha256(b"kid:" + secret_key.encode("utf-8")).hexdigest()[:8]


def create_token(user_id: int, secret_key: str, ttl_seconds: int) -> str:
    now = utcnow()
    payload = {"sub": str(user_id), "iat": now, "exp": now + timedelta(seconds=ttl_seconds)}
    return jwt.encode(payload, secret_key, algorithm=ALGORITHM, headers={"kid": key_id(secret_key)})


def decode_token(token: str, keys: Sequence[str]) -> int:
    """トークンから、利用者の ID を取り出す。keys は、[現在の鍵, 前の鍵…]。

    期限切れ・改ざん・形式の誤り・必須の項目の欠落・知らない鍵は、全て、同じ 401。
    鍵の目印のない（更新の前に、発行された）トークンは、全ての鍵で、試す。
    """
    try:
        kid = jwt.get_unverified_header(token).get("kid")
        candidates = [k for k in keys if kid is None or key_id(k) == kid]
        if not candidates:
            raise Unauthorized()
        payload = None
        failure: jwt.PyJWTError | None = None
        for key in candidates:
            try:
                payload = jwt.decode(
                    token, key, algorithms=[ALGORITHM], options={"require": ["exp", "iat", "sub"]}
                )
                break
            except jwt.InvalidSignatureError as exc:
                failure = exc  # 別の鍵で、署名されたかもしれない。次の鍵で、試す
        if payload is None:
            raise Unauthorized() from failure
        subject = str(payload["sub"])
        if not subject.isascii() or not subject.isdigit():
            raise Unauthorized()
        return int(subject)
    except (jwt.PyJWTError, KeyError, ValueError) as exc:
        raise Unauthorized() from exc
