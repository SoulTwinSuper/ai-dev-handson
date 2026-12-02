"""設定（NFR-SEC-003。決定 0024）: 必須の設定がない時は、起動に失敗する。値は、メッセージに出さない。"""
import pytest

from app.config import ConfigError, load_settings
from app.main import create_app

VALID = {"DATABASE_URL": "sqlite://", "SECRET_KEY": "f3a9c1e07b5d42a8916c0de4b7a35f21e8d6c9b0"}


def test_valid_settings_load_with_defaults():
    s = load_settings(VALID)
    assert s.ai_mode == "mock" and s.mail_mode == "log" and s.token_ttl_seconds == 28800 and s.bcrypt_rounds == 12


def test_missing_secret_key_fails_and_names_it():
    with pytest.raises(ConfigError) as exc:
        load_settings({"DATABASE_URL": "sqlite://"})
    assert "SECRET_KEY" in str(exc.value)


def test_short_secret_key_fails():
    with pytest.raises(ConfigError) as exc:
        load_settings({**VALID, "SECRET_KEY": "k" * 31})
    assert "SECRET_KEY" in str(exc.value) and "k" * 31 not in str(exc.value)


def test_missing_database_url_fails():
    with pytest.raises(ConfigError) as exc:
        load_settings({"SECRET_KEY": "f3a9c1e07b5d42a8916c0de4b7a35f21e8d6c9b0"})
    assert "DATABASE_URL" in str(exc.value)


def test_all_problems_are_reported_at_once():
    with pytest.raises(ConfigError) as exc:
        load_settings({"AI_MODE": "http", "MAIL_MODE": "smtp", "TOKEN_TTL_SECONDS": "abc"})
    for name in ("DATABASE_URL", "SECRET_KEY", "AI_API_URL", "AI_API_KEY", "SMTP_HOST", "TOKEN_TTL_SECONDS"):
        assert name in str(exc.value)


def test_unknown_modes_fail():
    with pytest.raises(ConfigError):
        load_settings({**VALID, "AI_MODE": "magic"})
    with pytest.raises(ConfigError):
        load_settings({**VALID, "MAIL_MODE": "pigeon"})


def test_the_app_refuses_to_start_without_required_settings(monkeypatch):
    monkeypatch.delenv("SECRET_KEY", raising=False)
    monkeypatch.delenv("DATABASE_URL", raising=False)
    with pytest.raises(ConfigError):
        create_app()


def test_default_adapters_are_mock_and_log(monkeypatch):
    from app.adapters.ai import MockAiAdapter
    from app.adapters.mail import LogMailAdapter

    app = create_app(load_settings({**VALID, "BCRYPT_ROUNDS": "4"}))
    assert isinstance(app.state.ctx.ai, MockAiAdapter) and isinstance(app.state.ctx.mail, LogMailAdapter)
