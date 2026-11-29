import sys
import unittest
from pathlib import Path
from unittest import mock

from fastapi import HTTPException

backend_dir = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(backend_dir))

from app.ai import rate_limit


class AiRateLimitTests(unittest.TestCase):
    def test_allows_requests_within_budget(self):
        with mock.patch.object(rate_limit, "ai_request_limiter") as limiter:
            limiter.hit.return_value = 0.0
            self.assertEqual(rate_limit.ai_user_rate_limit(user_id=7), 7)

        limiter.hit.assert_called_once_with("user:7")

    def test_rejects_when_budget_is_exhausted(self):
        with mock.patch.object(rate_limit, "ai_request_limiter") as limiter:
            limiter.hit.return_value = 42.0
            with self.assertRaises(HTTPException) as raised:
                rate_limit.ai_user_rate_limit(user_id=7)

        self.assertEqual(raised.exception.status_code, 429)
        self.assertEqual(raised.exception.headers["Retry-After"], "42")
        self.assertIn("Too many AI requests", raised.exception.detail)

    def test_client_limit_keys_by_address(self):
        request = mock.Mock()
        request.client.host = "203.0.113.5"

        with mock.patch.object(rate_limit, "ai_request_limiter") as limiter:
            limiter.hit.return_value = 0.0
            rate_limit.ai_client_rate_limit(request)

        limiter.hit.assert_called_once_with("ip:203.0.113.5")


if __name__ == "__main__":
    unittest.main()
