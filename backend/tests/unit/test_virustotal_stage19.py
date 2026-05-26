"""Stage 19 (audit follow-up) — VirusTotal client unit tests.

Pins:
  1. ``lookup_by_hash`` returns a parsed result dict on a 200.
  2. ``lookup_by_hash`` returns ``status="not_found"`` on a 404
     so the file drawer can render "Unknown to VT".
  3. ``lookup_by_hash`` returns ``None`` when the daily quota is
     exhausted (caller skips silently).
"""
from __future__ import annotations

import httpx
import pytest

from app.services.virustotal import lookup_by_hash, reset_quota_for_tests


def _mock_transport(status_code: int, json_body: dict | None = None):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(status_code, json=json_body or {})

    return httpx.MockTransport(handler)


@pytest.mark.asyncio
async def test_lookup_returns_parsed_result_on_200(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    reset_quota_for_tests()
    body = {
        "data": {
            "attributes": {
                "last_analysis_stats": {
                    "malicious": 1,
                    "suspicious": 0,
                    "harmless": 42,
                    "undetected": 7,
                },
            }
        }
    }
    real_init = httpx.AsyncClient.__init__

    def patched(self, *args, **kwargs):
        kwargs.setdefault("transport", _mock_transport(200, body))
        real_init(self, *args, **kwargs)

    monkeypatch.setattr(httpx.AsyncClient, "__init__", patched)

    result = await lookup_by_hash(
        api_key="key", sha256="a" * 64, daily_quota=100
    )
    assert result is not None
    assert result["status"] == "ok"
    assert result["malicious"] == 1
    assert result["harmless"] == 42
    assert "permalink" in result


@pytest.mark.asyncio
async def test_lookup_returns_not_found_status_on_404(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    reset_quota_for_tests()
    real_init = httpx.AsyncClient.__init__

    def patched(self, *args, **kwargs):
        kwargs.setdefault("transport", _mock_transport(404))
        real_init(self, *args, **kwargs)

    monkeypatch.setattr(httpx.AsyncClient, "__init__", patched)

    result = await lookup_by_hash(
        api_key="key", sha256="b" * 64, daily_quota=100
    )
    # Stage 10 (addendum B.4): the not_found result carries
    # ``vt_status="not_found"`` so the rule engine column
    # picks it up, plus ``permalink`` for the Files page UI.
    # Stage 19's stricter ``status="not_found"`` field is
    # preserved for backwards compat.
    assert result is not None
    assert result["status"] == "not_found"
    assert result["vt_status"] == "not_found"
    assert "checked_at" in result
    assert result["permalink"] == f"https://www.virustotal.com/gui/file/{'b' * 64}"


@pytest.mark.asyncio
async def test_lookup_returns_none_when_quota_exhausted() -> None:
    """If we've spent the daily cap, the client should bail before
    any network call (no transport needed — if quota check passed
    the request would crash because no client mock is in place)."""
    reset_quota_for_tests()
    # Burn the entire cap.
    from app.services.virustotal import _check_and_increment_quota

    for _ in range(3):
        ok = await _check_and_increment_quota(3)
        assert ok is True
    result = await lookup_by_hash(
        api_key="key", sha256="c" * 64, daily_quota=3
    )
    assert result is None


# ── v1.11 follow-up — 429 backoff + minute_cap plumbing ────────


@pytest.mark.asyncio
async def test_429_response_suspends_further_lookups_until_midnight(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """When VT returns 429, the rate-limit backoff key is set to
    next UTC midnight and every subsequent ``lookup_by_hash`` call
    short-circuits without hitting the network until the key
    expires."""
    from datetime import datetime, timedelta, UTC

    reset_quota_for_tests()

    # First call: VT returns 429. Plugin must set the backoff key
    # and return None.
    real_init = httpx.AsyncClient.__init__

    def patched_429(self, *args, **kwargs):
        kwargs.setdefault("transport", _mock_transport(429))
        real_init(self, *args, **kwargs)

    monkeypatch.setattr(httpx.AsyncClient, "__init__", patched_429)
    first = await lookup_by_hash(
        api_key="key", sha256="d" * 64, daily_quota=500
    )
    assert first is None

    # Now monkeypatch a 200 transport — if the backoff didn't fire
    # the second call would succeed; instead it must return None.
    body_200 = {
        "data": {
            "attributes": {
                "last_analysis_stats": {
                    "malicious": 0,
                    "suspicious": 0,
                    "harmless": 50,
                    "undetected": 5,
                }
            }
        }
    }

    def patched_200(self, *args, **kwargs):
        kwargs.setdefault("transport", _mock_transport(200, body_200))
        real_init(self, *args, **kwargs)

    monkeypatch.setattr(httpx.AsyncClient, "__init__", patched_200)
    second = await lookup_by_hash(
        api_key="key", sha256="e" * 64, daily_quota=500
    )
    # If 429-backoff worked, the 200 transport is never invoked
    # and we get None. If the backoff is broken this returns a
    # parsed result.
    assert second is None, (
        "lookup_by_hash should short-circuit after a 429; got "
        f"{second!r} instead — the backoff key is not in effect"
    )

    # Sanity: the quota_snapshot surfaces the backoff timestamp
    # so the UI can render an explicit badge.
    from app.services.virustotal import quota_snapshot

    snap = await quota_snapshot()
    assert snap.get("rate_limited_until") is not None
    parsed = datetime.fromisoformat(snap["rate_limited_until"])
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    # Backoff must end at next UTC midnight, never further out.
    assert parsed > datetime.now(UTC)
    assert parsed <= datetime.now(UTC) + timedelta(hours=24, minutes=1)


@pytest.mark.asyncio
async def test_minute_cap_plumbs_through_to_quota_check(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The operator's ``lookups_per_minute`` (passed through as
    ``minute_cap``) gates per-minute spend instead of the
    hardcoded free-tier 4/min ceiling. Set ``minute_cap=2`` and
    burn 2 calls; the 3rd must return None."""
    reset_quota_for_tests()

    body_200 = {
        "data": {
            "attributes": {
                "last_analysis_stats": {
                    "malicious": 0,
                    "suspicious": 0,
                    "harmless": 50,
                    "undetected": 5,
                }
            }
        }
    }
    real_init = httpx.AsyncClient.__init__

    def patched(self, *args, **kwargs):
        kwargs.setdefault("transport", _mock_transport(200, body_200))
        real_init(self, *args, **kwargs)

    monkeypatch.setattr(httpx.AsyncClient, "__init__", patched)

    first = await lookup_by_hash(
        api_key="key", sha256="f" * 64, daily_quota=500, minute_cap=2
    )
    second = await lookup_by_hash(
        api_key="key", sha256="0" * 64, daily_quota=500, minute_cap=2
    )
    third = await lookup_by_hash(
        api_key="key", sha256="1" * 64, daily_quota=500, minute_cap=2
    )
    assert first is not None
    assert second is not None
    # Per-minute window full at 2; third call exhausted.
    assert third is None
