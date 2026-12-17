"""Redis-backed sliding-window rate limiting for authentication flows."""

from __future__ import annotations

import hashlib
import ipaddress
import os
import secrets
from typing import Iterable

import redis
from redis.exceptions import RedisError

_rate_limiters: list["RedisSlidingWindowLimiter"] = []


def _parse_trusted_proxies(raw: str | None) -> tuple[bool, tuple]:
    """Parse TRUSTED_PROXY_IPS into (trust_any_proxy, networks)."""
    if not raw:
        return False, ()
    entries = [part.strip() for part in raw.split(",") if part.strip()]
    if "*" in entries:
        return True, ()
    networks = []
    for entry in entries:
        try:
            networks.append(ipaddress.ip_network(entry, strict=False))
        except ValueError:
            continue
    return False, tuple(networks)


def _is_trusted_proxy(
    ip_text: str,
    trust_any: bool,
    networks: tuple,
) -> bool:
    if trust_any:
        return True
    if not networks:
        return False
    try:
        addr = ipaddress.ip_address(ip_text)
    except ValueError:
        return False
    return any(addr in net for net in networks)


def extract_client_ip(
    peer_host: str | None,
    forwarded_for: str | None = None,
    *,
    trusted_proxies_env: str | None = None,
) -> str:
    """Resolve the caller IP without letting untrusted clients spoof headers.

    ``X-Forwarded-For`` is only consulted when the direct peer is configured in
    ``TRUSTED_PROXY_IPS`` (comma-separated IPs/CIDRs, or ``*`` behind a single
    managed proxy). Walking from right to left returns the rightmost untrusted
    hop so client-injected leftmost entries cannot bypass IP rate limits.
    """
    peer = (peer_host or "").strip() or "unknown"
    raw_trusted = (
        os.getenv("TRUSTED_PROXY_IPS", "")
        if trusted_proxies_env is None
        else trusted_proxies_env
    )
    trust_any, networks = _parse_trusted_proxies(raw_trusted)
    if not forwarded_for or not _is_trusted_proxy(peer, trust_any, networks):
        return peer

    hops: list[str] = []
    for raw_hop in forwarded_for.split(","):
        candidate = raw_hop.strip()
        try:
            ipaddress.ip_address(candidate)
        except ValueError:
            continue
        hops.append(candidate)

    if not hops:
        return peer

    if trust_any:
        # Behind a single trusted reverse proxy, the proxy appends the real
        # client address as the rightmost hop.
        return hops[-1]

    for hop in reversed(hops):
        if not _is_trusted_proxy(hop, False, networks):
            return hop
    return hops[0]


class RateLimitUnavailable(RuntimeError):
    """Raised when Redis cannot enforce an authentication rate limit."""


# Evaluate checks and updates atomically so concurrent API workers share one
# budget. Redis server time keeps workers from disagreeing about timestamps.
_SLIDING_WINDOW_SCRIPT = """
local key = KEYS[1]
local operation = ARGV[1]
local member = ARGV[2]
local rule_count = tonumber(ARGV[3])

local time_parts = redis.call('TIME')
local now = tonumber(time_parts[1]) * 1000 + math.floor(tonumber(time_parts[2]) / 1000)
local longest_window = 0
for i = 1, rule_count do
    local window = tonumber(ARGV[4 + (i - 1) * 2 + 1])
    if window > longest_window then longest_window = window end
end

redis.call('ZREMRANGEBYSCORE', key, '-inf', string.format('%.0f', math.floor(now - longest_window)))
local retry_ms = 0
local blocked = false
for i = 1, rule_count do
    local limit = tonumber(ARGV[4 + (i - 1) * 2])
    local window = tonumber(ARGV[4 + (i - 1) * 2 + 1])
    local lower = math.floor(now - window)
    local lower_bound = string.format('(%.0f', lower)
    local count = redis.call('ZCOUNT', key, lower_bound, '+inf')
    if count >= limit then
        blocked = true
        local blocking = redis.call(
            'ZRANGEBYSCORE', key, lower_bound, '+inf',
            'WITHSCORES', 'LIMIT', count - limit, 1
        )
        local wait = 1
        if #blocking >= 2 then
            wait = math.max(1, math.ceil(tonumber(blocking[2]) + window - now))
        end
        if wait > retry_ms then retry_ms = wait end
    end
end

if not blocked and operation == 'hit' then
    redis.call('ZADD', key, string.format('%.0f', now), member)
    redis.call('PEXPIRE', key, longest_window + 1000)
end

if blocked then
    retry_ms = math.max(1, retry_ms)
end

return math.ceil(math.max(0, retry_ms))
"""


class RedisSlidingWindowLimiter:
    """Allow at most each configured number of hits in its time window."""

    def __init__(
        self,
        name: str,
        rules: Iterable[tuple[int, int]],
        *,
        redis_url: str | None = None,
    ) -> None:
        self.name = name
        self.rules = tuple(rules)
        if not self.rules:
            raise ValueError("At least one rate limit rule is required.")
        if any(limit < 1 or window <= 0 for limit, window in self.rules):
            raise ValueError("Rate limits must use positive limits and windows.")

        self.client = redis.Redis.from_url(
            redis_url or os.getenv("REDIS_URL", "redis://localhost:6379/0"),
            socket_connect_timeout=2,
            socket_timeout=2,
            health_check_interval=30,
            decode_responses=True,
        )
        _rate_limiters.append(self)

    def retry_after(self, key: str) -> float:
        """Return seconds until the key may act again; zero means allowed."""
        return self._run("check", key)

    def hit(self, key: str) -> float:
        """Record a hit, or return the remaining delay when already limited."""
        return self._run("hit", key)

    def _run(self, operation: str, identity: str) -> float:
        digest = hashlib.sha256(identity.encode("utf-8")).hexdigest()
        redis_key = f"focusflow:auth:rate-limit:{self.name}:{digest}"
        args: list[str | int] = [operation, secrets.token_hex(16), len(self.rules)]
        for limit, window_seconds in self.rules:
            args.extend((limit, window_seconds * 1000))

        try:
            retry_ms = self.client.eval(_SLIDING_WINDOW_SCRIPT, 1, redis_key, *args)
        except RedisError as exc:
            raise RateLimitUnavailable(
                "Authentication rate limiting is unavailable."
            ) from exc
        return float(retry_ms) / 1000

    def close(self) -> None:
        self.client.close()


def close_rate_limiters() -> None:
    for limiter in _rate_limiters:
        limiter.close()
