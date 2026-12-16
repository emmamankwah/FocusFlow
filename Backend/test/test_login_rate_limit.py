import sys
from pathlib import Path
from unittest import mock

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from main import app

from app.authentication.security.rate_limit import RateLimitUnavailable
from app.authentication.service.auth_service import service_users


class FakeLimiter:
    def __init__(self, limit: int):
        self.limit = limit
        self.hits: dict[str, int] = {}
        self.checks: list[str] = []

    def _wait_for(self, key: str) -> float:
        return 60 if self.hits.get(key, 0) >= self.limit else 0

    def retry_after(self, key: str) -> float:
        self.checks.append(key)
        return self._wait_for(key)

    def hit(self, key: str) -> float:
        wait = self.retry_after(key)
        if wait:
            return wait
        self.hits[key] = self.hits.get(key, 0) + 1
        return 0


class AlwaysLimitedLimiter:
    def __init__(self, retry_after: float = 60):
        self.retry_after_seconds = retry_after
        self.checks: list[str] = []

    def retry_after(self, key: str) -> float:
        self.checks.append(key)
        return self.retry_after_seconds

    def hit(self, key: str) -> float:
        self.checks.append(key)
        return self.retry_after_seconds


@pytest.fixture
def client():
    return TestClient(app)


def _login(client, email, password="Wrong!Pass123"):
    return client.post("/auth/login", json={"email": email, "password": password})


def _fake_user():
    return {"id": 7, "password": "hash", "token_version": 0}


def test_email_budget_blocks_repeated_failures(client):
    email_limiter = FakeLimiter(2)
    ip_limiter = FakeLimiter(100)
    with (
        mock.patch.object(
            service_users, "login_email_failure_limiter", email_limiter
        ),
        mock.patch.object(service_users, "login_ip_failure_limiter", ip_limiter),
        mock.patch.object(
            service_users, "get_user_by_email", return_value=_fake_user()
        ),
        mock.patch.object(service_users, "verify_password", return_value=False),
    ):
        for _ in range(2):
            assert _login(client, "nobody@example.com").status_code == 401
        blocked = _login(client, "nobody@example.com")

    assert blocked.status_code == 429
    assert "Too many failed login attempts" in blocked.json()["error"]
    assert blocked.headers.get("Retry-After") == "60"
    assert "retryAfter" not in blocked.json()
    assert sum(email_limiter.hits.values()) == 2


def test_ip_budget_blocks_spraying_across_emails(client):
    email_limiter = FakeLimiter(100)
    ip_limiter = FakeLimiter(2)
    with (
        mock.patch.object(
            service_users, "login_email_failure_limiter", email_limiter
        ),
        mock.patch.object(service_users, "login_ip_failure_limiter", ip_limiter),
        mock.patch.object(
            service_users, "get_user_by_email", return_value=_fake_user()
        ),
        mock.patch.object(service_users, "verify_password", return_value=False),
    ):
        for email in ("a@example.com", "b@example.com"):
            assert _login(client, email).status_code == 401
        blocked = _login(client, "c@example.com")

    assert blocked.status_code == 429
    assert sum(ip_limiter.hits.values()) == 2
    assert all(count == 1 for count in email_limiter.hits.values())


def test_successful_login_does_not_consume_budget(client):
    email_limiter = FakeLimiter(1)
    ip_limiter = FakeLimiter(100)
    with (
        mock.patch.object(
            service_users, "login_email_failure_limiter", email_limiter
        ),
        mock.patch.object(service_users, "login_ip_failure_limiter", ip_limiter),
        mock.patch.object(
            service_users, "get_user_by_email", return_value=_fake_user()
        ),
        mock.patch.object(service_users, "verify_password", return_value=True),
        mock.patch.object(
            service_users, "create_access_token", return_value="token"
        ),
        mock.patch.object(service_users, "create_auth_session", return_value=1),
    ):
        response = _login(client, "user@example.com", password="Correct!123")

    assert response.status_code == 200
    assert response.json()["access_token"] == "token"
    assert email_limiter.hits == {}
    assert ip_limiter.hits == {}


def test_rate_limiter_unavailable_returns_503(client):
    limited = mock.Mock()
    limited.retry_after.side_effect = RateLimitUnavailable(
        "Authentication rate limiting is unavailable."
    )
    ip_limiter = FakeLimiter(100)
    with (
        mock.patch.object(service_users, "login_email_failure_limiter", limited),
        mock.patch.object(service_users, "login_ip_failure_limiter", ip_limiter),
    ):
        response = _login(client, "user@example.com")

    assert response.status_code == 503


def test_reset_otp_responses_are_identical_when_rate_limited(client):
    known_email = "known@example.com"
    unknown_email = "unknown@example.com"
    verifier = AlwaysLimitedLimiter()
    with mock.patch.object(service_users, "otp_verify_limiter", verifier):
        known = client.post(
            "/auth/verify-reset-otp",
            json={"email": known_email, "otp": "000000"},
        )
        unknown = client.post(
            "/auth/verify-reset-otp",
            json={"email": unknown_email, "otp": "000000"},
        )
        known_reset = client.post(
            "/auth/reset-password",
            json={
                "email": known_email,
                "otp": "000000",
                "newPassword": "N3w!Passw0rd",
            },
        )
        unknown_reset = client.post(
            "/auth/reset-password",
            json={
                "email": unknown_email,
                "otp": "000000",
                "newPassword": "N3w!Passw0rd",
            },
        )

    assert known.status_code == unknown.status_code == 400
    assert known.json() == unknown.json()
    assert known_reset.status_code == unknown_reset.status_code == 400
    assert known_reset.json() == unknown_reset.json()
    assert known.json().get("error") == "Invalid or expired verification code."
    assert len(verifier.checks) == 4


def test_forgot_password_responses_are_identical_when_rate_limited(client):
    sender = AlwaysLimitedLimiter()
    with (
        mock.patch.object(service_users, "otp_send_limiter", sender),
        mock.patch.object(
            service_users, "get_user_by_email", return_value=_fake_user()
        ),
    ):
        known = client.post(
            "/auth/forgot-password", json={"email": "known@example.com"}
        )
        unknown = client.post(
            "/auth/forgot-password", json={"email": "unknown@example.com"}
        )

    assert known.status_code == unknown.status_code == 200
    assert known.json() == unknown.json()
    assert "verification code has been sent" in known.json()["message"]
    assert len(sender.checks) == 2


def test_forgot_password_consumes_budget_for_unknown_email(client):
    sender = FakeLimiter(1)
    with (
        mock.patch.object(service_users, "otp_send_limiter", sender),
        mock.patch.object(service_users, "get_user_by_email", return_value=None),
    ):
        first = client.post(
            "/auth/forgot-password", json={"email": "unknown@example.com"}
        )
        second = client.post(
            "/auth/forgot-password", json={"email": "unknown@example.com"}
        )

    assert first.status_code == second.status_code == 200
    assert first.json() == second.json()
    assert sum(sender.hits.values()) == 1
    assert sender.checks == ["unknown@example.com", "unknown@example.com"]
