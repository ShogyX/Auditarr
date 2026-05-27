"""v1.11.1 — VT quota snapshot publish/read round-trip via Redis.

Pins the regression that left the Integrations page's VT card
showing all-zero counters on the live install:

  ``_redis_client_or_none`` reached for ``client._redis`` but the
  ``RedisClient`` wrapper exposes the underlying connection on
  ``_client`` (via the ``client`` property). Every call raised
  ``AttributeError``, the bare ``except`` swallowed it, and both
  publish and read of ``vt:quota:snapshot`` silently no-op'd.

The test mounts a fake-async-Redis stand-in into
``app.storage.cache.get_redis`` and verifies:

  1. After a successful ``_check_and_increment_quota`` the Redis
     key carries the cumulative counts in the documented shape.
  2. ``quota_snapshot()`` reads back the same values (the API's
     read path on a worker-incremented counter).
"""

from __future__ import annotations

import json
from typing import Any

import pytest


class _FakeRedis:
    """Minimal async-redis stub for the publish/read path. Only
    `get` and `set` are exercised here."""

    def __init__(self) -> None:
        self.store: dict[str, str] = {}

    async def set(self, key: str, value: str) -> None:
        self.store[key] = value

    async def get(self, key: str) -> str | None:
        return self.store.get(key)

    async def delete(self, *keys: str) -> int:
        n = 0
        for k in keys:
            if k in self.store:
                del self.store[k]
                n += 1
        return n


class _FakeWrapper:
    """Stand-in for :class:`app.storage.cache.RedisClient`."""

    def __init__(self) -> None:
        self._fake = _FakeRedis()

    async def connect(self) -> None:
        return None

    @property
    def client(self) -> _FakeRedis:
        return self._fake


@pytest.mark.asyncio
async def test_publish_uses_client_property_and_read_round_trips(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """End-to-end: an increment publishes a snapshot, and the
    status-endpoint read returns the same numbers.

    Pre-fix the resolver reached for ``client._redis`` (wrong
    attribute), every publish/read silently no-op'd, and the VT
    card on the Integrations page sat at all-zero counters.
    """
    from plugins.virustotal import backend as vt
    from plugins.virustotal.backend import (
        _check_and_increment_quota,
        quota_snapshot,
        reset_quota_for_tests,
    )

    fake = _FakeWrapper()
    monkeypatch.setattr(
        "app.storage.cache.get_redis", lambda: fake, raising=True
    )
    # Clear any rate-limit cached state from prior tests.
    reset_quota_for_tests()
    # Force the in-process rate-limit mirror to None so the
    # backoff gate doesn't short-circuit before our increment.
    monkeypatch.setattr(vt, "_rate_limit_until_inproc", None)

    # Two successful lookups → publish twice with cumulative counts.
    ok, _ = await _check_and_increment_quota(
        minute_cap=4, daily_cap=500, monthly_cap=15500
    )
    assert ok is True
    ok, _ = await _check_and_increment_quota(
        minute_cap=4, daily_cap=500, monthly_cap=15500
    )
    assert ok is True

    raw = fake._fake.store.get("vt:quota:snapshot")
    assert raw is not None, (
        "publish silently no-op'd — _redis_client_or_none probably "
        "reached for the wrong attribute again"
    )
    parsed = json.loads(raw)
    assert parsed["minute_used"] == 2
    assert parsed["day_used"] == 2
    assert parsed["month_used"] == 2

    # The status-endpoint read path should now see the worker's
    # cumulative count instead of falling through to a fresh
    # in-process all-zero state.
    snap = await quota_snapshot(
        minute_cap=4, daily_cap=500, monthly_cap=15500
    )
    assert snap["minute_used"] == 2
    assert snap["day_used"] == 2
    assert snap["month_used"] == 2


@pytest.mark.asyncio
async def test_read_returns_zero_when_no_snapshot_exists(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Fresh installs have no ``vt:quota:snapshot`` key yet. The
    read path falls back to the in-process counters (which start
    at zero), so the card renders without erroring. Also confirms
    the resolver gracefully degrades when Redis is genuinely
    empty (vs. when it returned None due to the buggy
    attribute lookup)."""
    from plugins.virustotal.backend import quota_snapshot, reset_quota_for_tests

    fake = _FakeWrapper()
    monkeypatch.setattr(
        "app.storage.cache.get_redis", lambda: fake, raising=True
    )
    reset_quota_for_tests()

    snap = await quota_snapshot(
        minute_cap=4, daily_cap=500, monthly_cap=15500
    )
    assert snap["minute_used"] == 0
    assert snap["minute_cap"] == 4
    assert snap["day_used"] == 0
    assert snap["day_cap"] == 500
    assert snap["month_used"] == 0
    assert snap["month_cap"] == 15500
