"""v1.10 sweep — pins the *arr history-poll helper used by
``SonarrProvider.poll_file_changes`` / ``RadarrProvider.poll_file_changes``.

Three flows the helper has to get right:

* First poll (``last_history_id=None``) records the head id but applies
  ZERO changes — operators who plug in a new integration shouldn't
  re-import months of upstream history.
* Subsequent polls only return events with ``id > last_history_id``,
  oldest-first.
* The kind-specific event-type map decides what becomes
  ``imported`` / ``deleted`` / ``renamed``.
"""

from __future__ import annotations

from typing import Any

import httpx
import pytest

from plugins.sonarr.backend import _poll_arr_history


def _factory(pages: list[dict[str, Any]]):
    """Build an ``async with``-able httpx.AsyncClient whose GET calls
    return the supplied pages in order. Uses MockTransport so the
    resulting Response object is fully formed (carries a request) —
    bare ``httpx.Response(...)`` instances trip
    ``raise_for_status``'s "request not set" check."""
    state = {"calls": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        idx = state["calls"]
        state["calls"] += 1
        body = pages[idx] if idx < len(pages) else {"records": []}
        return httpx.Response(200, json=body)

    def make_client() -> httpx.AsyncClient:
        return httpx.AsyncClient(
            transport=httpx.MockTransport(handler),
            base_url="http://stub.local",
        )

    return make_client


@pytest.mark.asyncio
async def test_first_poll_records_head_without_applying_events() -> None:
    pages = [
        {
            "records": [
                {
                    "id": 42,
                    "eventType": "downloadFolderImported",
                    "data": {"importedPath": "/data/Show/S01E01.mkv"},
                },
                {
                    "id": 41,
                    "eventType": "episodeFileDeleted",
                    "data": {"path": "/data/Show/S01E02.mkv"},
                },
            ]
        }
    ]
    batch = await _poll_arr_history(
        client_factory=_factory(pages),
        last_history_id=None,
        kind="sonarr",
    )
    assert batch.changes == []
    assert batch.cursor == 42


@pytest.mark.asyncio
async def test_subsequent_poll_returns_only_newer_events_oldest_first() -> None:
    pages = [
        {
            "records": [
                {
                    "id": 100,
                    "eventType": "downloadFolderImported",
                    "data": {"importedPath": "/data/Show/S01E10.mkv"},
                },
                {
                    "id": 99,
                    "eventType": "episodeFileDeleted",
                    "data": {"path": "/data/Show/S01E09.mkv"},
                },
                {
                    "id": 98,
                    "eventType": "grabbed",
                    "data": {},
                },
                {
                    "id": 50,
                    "eventType": "downloadFolderImported",
                    "data": {"importedPath": "/old.mkv"},
                },
            ]
        }
    ]
    batch = await _poll_arr_history(
        client_factory=_factory(pages),
        last_history_id=98,
        kind="sonarr",
    )
    # Only id > 98 with relevant event types; oldest-first ordering.
    assert [c.upstream_id for c in batch.changes] == [99, 100]
    assert [c.kind for c in batch.changes] == ["deleted", "imported"]
    assert batch.changes[1].path == "/data/Show/S01E10.mkv"
    assert batch.cursor == 100


@pytest.mark.asyncio
async def test_radarr_event_map_diverges_from_sonarr() -> None:
    pages = [
        {
            "records": [
                {
                    "id": 5,
                    "eventType": "movieFileDeleted",
                    "data": {"path": "/movies/Foo.mkv"},
                },
                {
                    "id": 4,
                    "eventType": "downloadFolderImported",
                    "data": {"importedPath": "/movies/Foo.mkv"},
                },
            ]
        }
    ]
    batch = await _poll_arr_history(
        client_factory=_factory(pages),
        last_history_id=3,
        kind="radarr",
    )
    assert [c.kind for c in batch.changes] == ["imported", "deleted"]
    assert batch.cursor == 5


@pytest.mark.asyncio
async def test_already_seen_id_before_newer_id_same_page_not_skipped() -> None:
    """Regression: history is sorted by ``date`` but the cursor is an
    ``id``, so an already-applied (low-id) event with a recent date can
    sort *before* a newer-id event on the same page. The pre-fix ``break``
    stopped at the first ``id <= last_history_id`` and silently dropped
    every newer event after it. The poller must skip the seen event and
    keep scanning."""
    pages = [
        {
            "records": [
                {
                    "id": 105,
                    "eventType": "episodeFileDeleted",
                    "data": {"path": "/data/Show/new-delete.mkv"},
                },
                # Already-applied (<= last_history_id) but recent date →
                # sorts ahead of id=104. Must NOT truncate the scan.
                {
                    "id": 98,
                    "eventType": "downloadFolderImported",
                    "data": {"importedPath": "/data/Show/seen.mkv"},
                },
                {
                    "id": 104,
                    "eventType": "downloadFolderImported",
                    "data": {"importedPath": "/data/Show/new-import.mkv"},
                },
            ]
        }
    ]
    batch = await _poll_arr_history(
        client_factory=_factory(pages),
        last_history_id=100,
        kind="sonarr",
    )
    # 104 must survive (pre-fix it was dropped); 98 excluded; oldest-first.
    assert [c.upstream_id for c in batch.changes] == [104, 105]
    assert batch.cursor == 105


@pytest.mark.asyncio
async def test_old_id_midpage_does_not_truncate_remaining_new_events() -> None:
    """Same divergence at scale + across a page boundary: an old id at
    position 2 of a full page must not drop the other 98 new events on the
    page, and pagination must continue to pick up the rest."""
    page1 = [
        {
            "id": 300,
            "eventType": "downloadFolderImported",
            "data": {"importedPath": "/new/first.mkv"},
        },
        # Already-seen id with a recent date, early in the page.
        {
            "id": 50,
            "eventType": "downloadFolderImported",
            "data": {"importedPath": "/already/seen.mkv"},
        },
    ]
    for i in range(299, 201, -1):  # 299..202 -> 98 new imports
        page1.append(
            {
                "id": i,
                "eventType": "downloadFolderImported",
                "data": {"importedPath": f"/new/e{i}.mkv"},
            }
        )
    assert len(page1) == 100  # full page → poller must fetch page 2
    page2 = [
        {
            "id": 201,
            "eventType": "downloadFolderImported",
            "data": {"importedPath": "/new/last.mkv"},
        },
        {"id": 100, "eventType": "grabbed", "data": {}},  # == cursor, seen
        {
            "id": 99,
            "eventType": "downloadFolderImported",
            "data": {"importedPath": "/old.mkv"},
        },
    ]
    batch = await _poll_arr_history(
        client_factory=_factory([{"records": page1}, {"records": page2}]),
        last_history_id=100,
        kind="sonarr",
    )
    ids = [c.upstream_id for c in batch.changes]
    # Every id in 201..300 captured (100 events); seen ids excluded.
    assert ids == list(range(201, 301))  # oldest-first, none dropped
    assert 50 not in ids and 100 not in ids and 99 not in ids
    assert batch.cursor == 300


@pytest.mark.asyncio
async def test_unrecognised_event_types_are_skipped() -> None:
    pages = [
        {
            "records": [
                {"id": 9, "eventType": "grabbed", "data": {}},
                {"id": 8, "eventType": "downloadFailed", "data": {}},
                {
                    "id": 7,
                    "eventType": "downloadFolderImported",
                    "data": {"importedPath": "/a.mkv"},
                },
            ]
        }
    ]
    batch = await _poll_arr_history(
        client_factory=_factory(pages),
        last_history_id=6,
        kind="sonarr",
    )
    assert len(batch.changes) == 1
    assert batch.changes[0].upstream_id == 7
    # Cursor advances even though grabbed / downloadFailed were
    # skipped — we don't want to keep re-walking them.
    assert batch.cursor == 9
