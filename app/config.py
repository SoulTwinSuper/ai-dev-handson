"""設定。値は、環境変数から読む（コードに、認証情報を書かない）。"""
import os
from dataclasses import dataclass

APP_VERSION = "0.6.0"


@dataclass(frozen=True)
class Settings:
    app_version: str = APP_VERSION
    database_url: str = os.getenv(
        "DATABASE_URL", "postgresql://helpdesk:change-me@db:5432/helpdesk"
    )


settings = Settings()
