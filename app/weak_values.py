"""推測されやすい値の検査（パスワード・署名の鍵。NFR-SEC-005。決定 0044）。

構成の規則（大文字・記号を入れる）ではなく、「推測されやすいか」を調べる（NIST SP 800-63B の考え方）。
鍵・パスワードの値は、メッセージにも、ログにも、出さない。理由の「種類」だけを返す。
"""
from __future__ import annotations

import re

# 推測されやすい文字列（小文字）。よく使われるもの・サービス名・サンプルの値。完全な一覧ではなく、入口の検査
COMMON_PASSWORDS = frozenset(
    """
    password passw0rd letmein welcome admin administrator qwerty abc123 iloveyou monkey dragon
    master login princess sunshine football baseball shadow superman trustno1 changeme change-me
    helpdesk helpdesk123 secret secret123 test test123 guest root toor default
    パスワード
    """.split()
)
SEQUENCES = (
    "abcdefghijklmnopqrstuvwxyz",
    "qwertyuiopasdfghjklzxcvbnm",
    "1234567890",
    "0987654321",
)
PLACEHOLDER_WORDS = ("replace", "change-me", "changeme", "example", "your-", "your_", "xxxx", "placeholder", "dummy")
MIN_UNIQUE_CHARS_KEY = 10


def _is_repetition(text: str) -> bool:
    """短い単位の、繰り返し（aaaa・abcabc・passwordpassword）。端数があっても、繰り返しとみなす。"""
    n = len(text)
    return any(all(text[i] == text[i - p] for i in range(p, n)) for p in range(1, n // 2 + 1))


def password_weakness(password: str, email: str | None = None) -> str | None:
    """弱い理由（なければ None）。理由は、固定の文言（値を含めない）。"""
    lowered = password.lower()
    core = re.sub(r"[\d\W_]+", "", lowered)  # 数字・記号を除いた、文字の部分
    if lowered in COMMON_PASSWORDS or core in COMMON_PASSWORDS:
        return "よく使われる、推測されやすい文字列です"
    if _is_repetition(lowered):
        return "同じ文字や、短い並びの、繰り返しです"
    letters = re.sub(r"[^a-z]", "", lowered)
    # 数字や記号を、足しただけのもの（qwertyuiop12）も、同じ。並びの端は、折り返して、調べる
    for candidate in (lowered, letters if len(letters) >= 6 else ""):
        if candidate and any(candidate in seq * 2 or candidate in (seq * 2)[::-1] for seq in SEQUENCES):
            return "連続した文字（数字・キーボードの並び）です"
    if email:
        local = email.split("@", 1)[0].lower()
        if lowered == email.lower() or (len(local) >= 4 and local in lowered):
            return "メールアドレスを含んでいます"
    return None


def secret_key_weakness(value: str) -> str | None:
    """署名の鍵の、弱さ。サンプル・繰り返し・文字の種類が少ないものは、公開されているのと同じ。"""
    lowered = value.lower()
    if any(word in lowered for word in PLACEHOLDER_WORDS):
        return "サンプルの値のままです"
    if _is_repetition(value):
        return "繰り返しの文字列です"
    if len(set(value)) < MIN_UNIQUE_CHARS_KEY:
        return f"文字の種類が、{MIN_UNIQUE_CHARS_KEY} 未満です"
    if any(word in lowered for word in ("secret", "password")):
        return "推測されやすい単語を含んでいます"
    return None
