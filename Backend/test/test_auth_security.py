"""Security tests for JWT hardening, rate limiting, IP parsing, OTP safety, and headers."""

import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

import pytest
from fastapi.testclient import TestClient
from jose import jwt

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from main import app

from app.authentication.security import token as token_module
from app.authentication.security.current_user import get_current_user_id
from app.authentication.security.rate_limit import extract_client_ip
from app.authentication.service.auth_service import service_users


class FakeLimiter:
    def __init__(self, limit: int):
        self.limit = limit
        self.hits: dict[str, int] = {}
        self.checks: list[str] = []

    def retry_after(self, key: str) -> float:
        self.checks.append(key)
        return 60.0 if self.hits.get(key, 0) >= self.limit else 0.0

    def hit(self, key: str) -> float:
        wait = self.retry_after(key)
        if wait:
            return wait
        self.hits[key] = self.hits.get(key, 0) + 1
        return 0.0


@pytest.fixture
def client():
    return TestClient(app)


class TestJwtHardening:
    @pytest.mark.parametrize(
        "bad_secret",
        [
            "",
            "   ",
            "short-secret",
            "replace-with-a-long-random-secret",
        ],
    )
    def test_rejects_empty_short_or_placeholder_secret(self, bad_secret):
        with mock.patch.object(token_module, "JWT_SECRET", bad_secret):
            with pytest.raises(RuntimeError):
                token_module.create_access_token("1", 0)
            with pytest.raises(RuntimeError):
                token_module.decode_access_token("any.token.here")

    def test_rejects_bool_token_version(self):
        with pytest.raises(ValueError):
            token_module.create_access_token("1", True)  # type: ignore[arg-type]

    def test_rejects_token_missing_version_claim(self):
        strong = "a" * 48
        now = datetime.now(timezone.utc)
        raw = jwt.encode(
            {
                "sub": "1",
                "token_type": "access",
                "iat": now,
                "exp": now + timedelta(minutes=10),
            },
            strong,
            algorithm=token_module.JWT_ALGORITHM,
        )
        with mock.patch.object(token_module, "JWT_SECRET", strong):
            assert token_module.decode_access_token(raw) is None

    def test_rejects_token_with_bool_version_claim(self):
        strong = "b" * 48
        now = datetime.now(timezone.utc)
        raw = jwt.encode(
            {
                "sub": "1",
                "ver": True,
                "token_type": "access",
                "iat": now,
                "exp": now + timedelta(minutes=10),
            },
            strong,
            algorithm=token_module.JWT_ALGORITHM,
        )
        with mock.patch.object(token_module, "JWT_SECRET", strong):
            assert token_module.decode_access_token(raw) is None

    def test_tokens_include_unique_jti(self):
        strong = "c" * 48
        with mock.patch.object(token_module, "JWT_SECRET", strong):
            first = token_module.create_access_token("42", 0)
            second = token_module.create_access_token("42", 0)
            c1 = token_module.decode_access_token(first)
            c2 = token_module.decode_access_token(second)
            assert c1 is not None and c2 is not None
            assert c1["jti"] != c2["jti"]
            assert c1["ver"] == 0

    def test_rejects_non_positive_subject_id(self, client):
        strong = "d" * 48
        with mock.patch.object(token_module, "JWT_SECRET", strong):
            bad_tok = token_module.create_access_token("0", 0)
            res = client.get(
                "/auth/profile",
                headers={"Authorization": f"Bearer {bad_tok}"},
            )
        assert res.status_code == 401


class TestClientIpExtraction:
    def test_ignores_forwarded_header_when_proxy_not_trusted(self):
        assert (
            extract_client_ip(
                "203.0.113.5",
                "198.51.100.99",
                trusted_proxies_env="",
            )
            == "203.0.113.5"
        )

    def test_uses_rightmost_untrusted_hop_for_trusted_proxy_cidr(self):
        # Client spoofed 1.2.3.4 on the left; real client is 198.51.100.7 behind proxy 10.0.0.5
        assert (
            extract_client_ip(
                "10.0.0.5",
                "1.2.3.4, 198.51.100.7, 10.0.0.2",
                trusted_proxies_env="10.0.0.0/8",
            )
            == "198.51.100.7"
        )

    def test_wildcard_proxy_uses_rightmost_hop(self):
        assert (
            extract_client_ip(
                "10.0.0.5",
                "1.2.3.4, 198.51.100.8",
                trusted_proxies_env="*",
            )
            == "198.51.100.8"
        )


class TestTimingAndRateLimiting:
    def test_unknown_email_login_runs_dummy_password_verify(self, client):
        with (
            mock.patch.object(service_users, "get_user_by_email", return_value=None),
            mock.patch.object(
                service_users, "get_dummy_password_hash", return_value="dummy-hash"
            ),
            mock.patch.object(
                service_users, "verify_password", return_value=False
            ) as verify_mock,
        ):
            res = client.post(
                "/auth/login",
                json={"email": "ghost@example.com", "password": "Wrong!Pass1"},
            )

        assert res.status_code == 401
        verify_mock.assert_called_once_with("Wrong!Pass1", "dummy-hash")

    def test_case_variants_share_login_email_rate_limit(self, client):
        email_limiter = FakeLimiter(2)
        with (
            mock.patch.object(
                service_users, "login_email_failure_limiter", email_limiter
            ),
            mock.patch.object(service_users, "get_user_by_email", return_value=None),
            mock.patch.object(service_users, "verify_password", return_value=False),
        ):
            assert (
                client.post(
                    "/auth/login",
                    json={"email": "Alice@Example.com", "password": "Wrong!Pass1"},
                ).status_code
                == 401
            )
            assert (
                client.post(
                    "/auth/login",
                    json={"email": "ALICE@example.com", "password": "Wrong!Pass1"},
                ).status_code
                == 401
            )
            blocked = client.post(
                "/auth/login",
                json={"email": "alice@example.com", "password": "Wrong!Pass1"},
            )

        assert blocked.status_code == 429
        assert list(email_limiter.hits.keys()) == ["alice@example.com"]

    def test_register_is_ip_rate_limited(self, client):
        ip_limiter = FakeLimiter(1)
        payload = {
            "firstName": "Ada",
            "lastName": "Lovelace",
            "email": "ada@example.com",
            "username": "adalovelace",
            "password": "Str0ng!Passw0rd",
            "confirmPassword": "Str0ng!Passw0rd",
            "user_type": "student",
        }
        with (
            mock.patch.object(service_users, "auth_ip_limiter", ip_limiter),
            mock.patch.object(
                service_users, "get_user_by_email", return_value={"id": 1}
            ),
        ):
            first = client.post("/auth/register", json=payload)
            second = client.post("/auth/register", json=payload)

        assert first.status_code == 409
        assert second.status_code == 429
        assert second.headers.get("Retry-After") == "60"

    def test_change_password_rate_limits_wrong_current_password(self, client):
        pw_limiter = FakeLimiter(2)
        app.dependency_overrides[get_current_user_id] = lambda: 77
        try:
            with (
                mock.patch.object(service_users, "password_verify_limiter", pw_limiter),
                mock.patch.object(
                    service_users,
                    "get_user_by_id",
                    return_value={"id": 77, "password": "hash", "email": "u@example.com"},
                ),
                mock.patch.object(
                    service_users, "verify_password", return_value=False
                ),
            ):
                for _ in range(2):
                    r = client.post(
                        "/auth/change-password",
                        json={
                            "oldPassword": "Wrong!Pass1",
                            "newPassword": "N3w!Passw0rd",
                        },
                    )
                    assert r.status_code == 403
                blocked = client.post(
                    "/auth/change-password",
                    json={
                        "oldPassword": "Wrong!Pass1",
                        "newPassword": "N3w!Passw0rd",
                    },
                )
        finally:
            app.dependency_overrides.pop(get_current_user_id, None)

        assert blocked.status_code == 429
        assert blocked.headers.get("Retry-After") == "60"

    def test_send_verification_mail_saves_otp_before_emailing_and_rolls_back_on_error(self):
        order: list[str] = []

        def fake_save(**kwargs):
            order.append("save")

        def fake_send(**kwargs):
            order.append("send")
            raise RuntimeError("smtp down")

        def fake_clear(email):
            order.append("clear")

        with (
            mock.patch.object(service_users, "save_otp", side_effect=fake_save),
            mock.patch.object(
                service_users, "send_verification_email", side_effect=fake_send
            ),
            mock.patch.object(service_users, "clear_otp", side_effect=fake_clear),
        ):
            with pytest.raises(RuntimeError, match="smtp down"):
                service_users.send_verification_mail(
                    "user@example.com", enforce_rate_limit=False
                )

        assert order == ["save", "send", "clear"]


class TestSecurityHeaders:
    def test_auth_endpoints_set_no_store_and_security_headers(self, client):
        res = client.get("/auth/profile")
        assert res.status_code == 401
        assert res.headers.get("x-content-type-options") == "nosniff"
        assert res.headers.get("x-frame-options") == "DENY"
        assert res.headers.get("referrer-policy") == "no-referrer"
        assert res.headers.get("cache-control") == "no-store"
        assert res.headers.get("pragma") == "no-cache"

    def test_non_auth_endpoints_still_set_security_headers(self, client):
        res = client.get("/health")
        assert res.status_code == 200
        assert res.headers.get("x-content-type-options") == "nosniff"
        assert res.headers.get("x-frame-options") == "DENY"
        assert res.headers.get("referrer-policy") == "no-referrer"
