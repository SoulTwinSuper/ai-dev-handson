"""設定。値は、環境変数から読む（コードに、認証情報を書かない。NFR-SEC-003）。

必須の設定がない時は、起動に失敗する（決定 0024）。一覧は docs/detail-design/設定とシークレット.md。
"""
import os
from collections.abc import Mapping
from dataclasses import dataclass

from app.weak_values import secret_key_weakness

APP_VERSION = "0.7.0"

MIN_SECRET_KEY_LENGTH = 32


class ConfigError(RuntimeError):
    """必須の設定が、ない・不正。メッセージには、設定の「名前」だけを書く（値は、書かない）。"""


@dataclass(frozen=True)
class Settings:
    database_url: str
    secret_key: str
    secret_key_previous: tuple[str, ...] = ()  # 鍵の更新の移行期間だけ。検証にだけ使う（署名には、使わない）
    api_docs_enabled: bool = False  # /docs・/openapi.json。開発だけ（決定 0045）
    token_ttl_seconds: int = 28800
    bcrypt_rounds: int = 12
    ai_mode: str = "mock"
    ai_api_url: str = ""
    ai_api_key: str = ""
    mail_mode: str = "log"
    smtp_host: str = ""
    smtp_port: int = 25
    smtp_from: str = "helpdesk@example.invalid"
    mail_retry_delays: tuple[int, ...] = (60, 300, 900)
    attachment_dir: str = "./data/attachments"
    log_level: str = "INFO"
    # --- データベースの接続（決定 0042）---
    auto_create_tables: bool = True  # 開発・テスト: 起動時に、表を作る。本番は、false（表は、マイグレーションが、作る）
    db_pool_size: int = 20
    db_max_overflow: int = 10
    db_pool_timeout_seconds: int = 10
    db_statement_timeout_ms: int = 30000  # 1 つの SQL の、実行時間の上限（PostgreSQL）
    db_lock_timeout_ms: int = 5000  # ロックの待ち時間の上限
    db_idle_in_transaction_timeout_ms: int = 60000  # 取引を開いたまま、放置された接続を、切る
    app_version: str = APP_VERSION


def _int(env: Mapping[str, str], name: str, default: int, problems: list[str]) -> int:
    raw = env.get(name)
    if raw is None or raw == "":
        return default
    try:
        return int(raw)
    except ValueError:
        problems.append(f"{name}（整数で、指定する）")
        return default


def load_settings(env: Mapping[str, str] | None = None) -> Settings:
    """環境変数から、設定を読む。足りない・不正な設定があれば、名前を挙げて、失敗する。"""
    env = os.environ if env is None else env
    problems: list[str] = []

    database_url = env.get("DATABASE_URL", "")
    if not database_url:
        problems.append("DATABASE_URL（必須）")
    secret_key = env.get("SECRET_KEY", "")
    if len(secret_key) < MIN_SECRET_KEY_LENGTH:
        problems.append(f"SECRET_KEY（必須。{MIN_SECRET_KEY_LENGTH} 文字以上）")
    elif reason := secret_key_weakness(secret_key):
        problems.append(f"SECRET_KEY（推測されやすい: {reason}。`openssl rand -hex 32` で作る）")
    previous = tuple(k.strip() for k in env.get("SECRET_KEY_PREVIOUS", "").split(",") if k.strip())
    for key in previous:
        if len(key) < MIN_SECRET_KEY_LENGTH or secret_key_weakness(key):
            problems.append("SECRET_KEY_PREVIOUS（それぞれ、32 文字以上で、推測されにくい値）")
            break
    if secret_key and secret_key in previous:
        problems.append("SECRET_KEY_PREVIOUS（現在の鍵を、含めない）")
    api_docs = env.get("API_DOCS_ENABLED", "false").lower()
    if api_docs not in ("true", "false"):
        problems.append("API_DOCS_ENABLED（true か false）")
    ai_mode = env.get("AI_MODE", "mock")
    if ai_mode not in ("mock", "http"):
        problems.append("AI_MODE（mock か http）")
    if ai_mode == "http":
        for name in ("AI_API_URL", "AI_API_KEY"):
            if not env.get(name):
                problems.append(f"{name}（AI_MODE=http の時は、必須）")
    mail_mode = env.get("MAIL_MODE", "log")
    if mail_mode not in ("log", "smtp"):
        problems.append("MAIL_MODE（log か smtp）")
    if mail_mode == "smtp" and not env.get("SMTP_HOST"):
        problems.append("SMTP_HOST（MAIL_MODE=smtp の時は、必須）")

    ttl = _int(env, "TOKEN_TTL_SECONDS", 28800, problems)
    rounds = _int(env, "BCRYPT_ROUNDS", 12, problems)
    smtp_port = _int(env, "SMTP_PORT", 25, problems)
    auto_create = env.get("AUTO_CREATE_TABLES", "true").lower()
    if auto_create not in ("true", "false"):
        problems.append("AUTO_CREATE_TABLES（true か false）")
    db = {
        name: _int(env, var, default, problems)
        for name, var, default in (
            ("db_pool_size", "DB_POOL_SIZE", 20),
            ("db_max_overflow", "DB_MAX_OVERFLOW", 10),
            ("db_pool_timeout_seconds", "DB_POOL_TIMEOUT_SECONDS", 10),
            ("db_statement_timeout_ms", "DB_STATEMENT_TIMEOUT_MS", 30000),
            ("db_lock_timeout_ms", "DB_LOCK_TIMEOUT_MS", 5000),
            ("db_idle_in_transaction_timeout_ms", "DB_IDLE_IN_TRANSACTION_TIMEOUT_MS", 60000),
        )
    }
    for name, value in db.items():
        if value < 1:
            problems.append(f"{name.upper()}（1 以上の整数）")
    if problems:
        raise ConfigError("設定が、足りない・不正: " + "、".join(problems))

    return Settings(
        database_url=database_url,
        secret_key=secret_key,
        secret_key_previous=previous,
        api_docs_enabled=api_docs == "true",
        token_ttl_seconds=ttl,
        bcrypt_rounds=rounds,
        ai_mode=ai_mode,
        ai_api_url=env.get("AI_API_URL", ""),
        ai_api_key=env.get("AI_API_KEY", ""),
        mail_mode=mail_mode,
        smtp_host=env.get("SMTP_HOST", ""),
        smtp_port=smtp_port,
        smtp_from=env.get("SMTP_FROM", "helpdesk@example.invalid"),
        attachment_dir=env.get("ATTACHMENT_DIR", "./data/attachments"),
        log_level=env.get("LOG_LEVEL", "INFO"),
        auto_create_tables=auto_create == "true",
        db_pool_size=db["db_pool_size"],
        db_max_overflow=db["db_max_overflow"],
        db_pool_timeout_seconds=db["db_pool_timeout_seconds"],
        db_statement_timeout_ms=db["db_statement_timeout_ms"],
        db_lock_timeout_ms=db["db_lock_timeout_ms"],
        db_idle_in_transaction_timeout_ms=db["db_idle_in_transaction_timeout_ms"],
    )
