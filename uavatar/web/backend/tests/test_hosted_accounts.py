from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from app import mail
from app.api.v1 import sessions
from app.core.config import get_settings
from app.core.errors import ApiError
from app.main import create_app


@pytest.fixture
def hosted(monkeypatch):
    values = {
        "ENV": "production",
        "RUNTIME_MODE": "accounts",
        "PUBLIC_BASE_URL": "https://accounts.example.com",
        "ALLOWED_ORIGINS": '["https://accounts.example.com"]',
        "DATABASE_URL": "postgresql+psycopg://test@localhost/test",
        "SMTP_HOST": "smtp.example.com",
        "SMTP_USERNAME": "account-mail",
        "SMTP_PASSWORD": "test-only",
        "SMTP_FROM": "UAvatar <accounts@example.com>",
    }
    for key, value in values.items():
        monkeypatch.setenv(f"UAVATAR_{key}", value)
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


def test_hosted_accounts_start_without_touching_nancy_workers(hosted):
    with patch.object(sessions, "reaper") as reaper, patch.object(sessions.pool, "shutdown") as shutdown:
        with TestClient(create_app()) as client:
            assert client.get("/api/v1/health/live").status_code == 200
        reaper.assert_not_called()
        shutdown.assert_not_called()


def test_hosted_live_session_fails_before_touching_database_or_workers(hosted):
    with pytest.raises(ApiError) as error:
        sessions.open_session(None, None)
    assert error.value.status == 503
    assert error.value.code == "LIVE_RUNTIME_UNAVAILABLE"


def test_production_email_uses_verified_tls_before_credentials(hosted):
    with patch("app.mail.smtplib.SMTP") as smtp:
        connection = smtp.return_value.__enter__.return_value
        mail.send("recipient@example.com", "Verify", "Example message")
    assert [call[0] for call in connection.method_calls] == ["starttls", "login", "send_message"]
    assert connection.send_message.call_args.args[0]["From"] == "UAvatar <accounts@example.com>"


def test_production_refuses_to_start_without_mail_configuration(hosted, monkeypatch):
    monkeypatch.delenv("UAVATAR_SMTP_PASSWORD")
    with pytest.raises(RuntimeError, match="SMTP"):
        create_app()
