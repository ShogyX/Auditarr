"""In-process rate limiter for auth endpoints.

A sliding-window counter keyed by ``(ip, route)`` lives in
``RateLimiter._buckets`` and gets pruned lazily. The limiter is
deliberately in-process and not Redis-backed: rate-limiting per-process
is enough to slow a brute forcer to a crawl against argon2id, and
multi-replica deployments are out of scope for the self-hosted target.

Configured via :attr:`Settings.auth_rate_limit_attempts` /
``auth_rate_limit_window_seconds``. Operators who want to disable rate
limiting entirely can set ``auth_rate_limit_attempts=0``.

Usage from a route::

    @router.post("/login")
    async def login(..., request: Request) -> ...:
        await get_rate_limiter().check(request, "login")
        ...

The ``check`` raises :class:`RateLimitedError` (a 429) when over the
limit and records the attempt otherwise.
"""

from __future__ import annotations

import time
from collections import defaultdict, deque
from typing import Final

from fastapi import Request

from app.core.exceptions import AuditarrError
from app.core.logging import get_logger
from app.core.settings import get_settings

log = get_logger("auditarr.security.ratelimit", category="security")


class RateLimitedError(AuditarrError):
    """Raised when a caller has exceeded the auth rate limit."""

    status_code: Final[int] = 429
    code: Final[str] = "rate_limited"


# When ``_buckets`` grows past this, the limiter does an eviction
# sweep that drops every bucket whose deque is empty after window
# expiry. The cap protects against an IP-rotating attacker who'd
# otherwise allocate one bucket per source IP per route forever.
_BUCKET_SOFT_CAP = 10_000


class RateLimiter:
    def __init__(self) -> None:
        # ``_buckets[(ip, route)]`` -> deque of monotonic timestamps.
        self._buckets: dict[tuple[str, str], deque[float]] = defaultdict(deque)

    def _client_ip(self, request: Request) -> str:
        """Resolve the caller's IP, honoring ``X-Forwarded-For``
        when the request transited a trusted proxy.

        Trust is rooted in :attr:`Settings.trusted_proxies` — only
        when the connection peer is in that allowlist do we read
        the leftmost XFF entry. The default installer ships nginx
        on ``127.0.0.1`` in front of gunicorn; without this the
        rate limiter sees every request as ``127.0.0.1`` and the
        per-IP throttle is effectively disabled.
        """
        if request.client is None:
            return "unknown"
        peer = request.client.host or "unknown"
        settings = get_settings()
        trusted = getattr(settings, "trusted_proxies", None) or []
        if peer in trusted:
            xff = request.headers.get("x-forwarded-for")
            if xff:
                # XFF is comma-separated, client-first. Use the
                # leftmost entry (the original client per RFC 7239).
                first = xff.split(",", 1)[0].strip()
                if first:
                    return first
        return peer

    def _maybe_evict(self, now: float, window: float) -> None:
        """Drop buckets that have no live entries. Bounded eviction
        so the limiter doesn't accumulate dead state forever from
        IP-rotating attackers."""
        if len(self._buckets) < _BUCKET_SOFT_CAP:
            return
        cutoff = now - window
        dead = [
            key
            for key, bucket in self._buckets.items()
            if not bucket or bucket[-1] < cutoff
        ]
        for key in dead:
            self._buckets.pop(key, None)

    async def check(self, request: Request, route: str) -> None:
        """Record an attempt and raise if the bucket is over the limit."""
        settings = get_settings()
        attempts = settings.auth_rate_limit_attempts
        window = settings.auth_rate_limit_window_seconds
        if attempts <= 0:
            return  # disabled

        ip = self._client_ip(request)
        key = (ip, route)
        now = time.monotonic()
        self._maybe_evict(now, window)
        bucket = self._buckets[key]

        # Evict timestamps that fell out of the window.
        cutoff = now - window
        while bucket and bucket[0] < cutoff:
            bucket.popleft()

        if len(bucket) >= attempts:
            # Compute the seconds until the oldest entry ages out, so the
            # caller can show a "try again in N seconds" message.
            retry_after = max(1, int(bucket[0] + window - now))
            log.warning(
                "security.rate_limited",
                ip=ip,
                route=route,
                attempts=len(bucket),
                retry_after=retry_after,
            )
            raise RateLimitedError(
                f"Too many attempts. Try again in {retry_after}s.",
                details={"retry_after": retry_after, "route": route},
            )

        bucket.append(now)

    def reset(self) -> None:
        """Test helper: clear all buckets."""
        self._buckets.clear()


_limiter: RateLimiter | None = None


def get_rate_limiter() -> RateLimiter:
    global _limiter
    if _limiter is None:
        _limiter = RateLimiter()
    return _limiter


def reset_rate_limiter() -> None:
    """Test helper: drop the singleton."""
    global _limiter
    _limiter = None


__all__ = [
    "RateLimitedError",
    "RateLimiter",
    "get_rate_limiter",
    "reset_rate_limiter",
]
