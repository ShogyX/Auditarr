"""evaluate_library SAVEPOINT + side-effect dispatch — follow-up to PR #125.

PR #125 moved the per-file eval-row + tag persist onto raw SQL but
left two gaps:

  1. A per-file failure called ``session.rollback()``, which under
     the raw-SQL path discards every other file's already-executed
     bulk DELETE/INSERT in the current transaction.
  2. The new path bypasses ``evaluate_file``, so the
     ``delete`` / ``notify`` / ``search_upstream`` /
     ``queue_optimizations`` rule actions never fired from
     ``evaluate_library``.

This module pins both fixes via integration tests that exercise
``evaluate_library`` end-to-end against a temp SQLite DB.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select, update

from app.events.bus import get_event_bus
from app.main import create_app
from app.models.library import Library
from app.models.media import MediaFile
from app.models.optimization import OptimizationItem
from app.models.optimization_profile import OptimizationProfile
from app.models.rule_evaluation import RuleEvaluation
from app.models.user import User
from app.storage.base import Base
from app.storage.cache import get_redis
from app.storage.database import get_database
from app.utils.datetime import utcnow

PASSWORD = "supersecret-password-1!"


@pytest_asyncio.fixture
async def client(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> AsyncIterator[AsyncClient]:
    db_path = tmp_path / "rules_followup.db"
    monkeypatch.setenv("AUDITARR_DATABASE_URL", f"sqlite+aiosqlite:///{db_path}")
    monkeypatch.setenv(
        "AUDITARR_SECRET_KEY", "test-key-must-be-at-least-sixteen-chars"
    )
    from app.core.settings import get_settings

    get_settings.cache_clear()

    db = get_database()
    db._engine = None  # noqa: SLF001
    db._sessionmaker = None  # noqa: SLF001
    bus = get_event_bus()
    bus.clear()

    await db.connect()
    async with db.engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
        await conn.run_sync(Base.metadata.create_all)

    app = create_app()
    transport = ASGITransport(app=app)
    try:
        async with AsyncClient(
            transport=transport, base_url="http://testserver"
        ) as c:
            yield c
    finally:
        async with db.engine.begin() as conn:
            await conn.run_sync(Base.metadata.drop_all)
        await db.disconnect()
        try:
            await get_redis().disconnect()
        except Exception:  # noqa: BLE001
            pass
        bus.clear()
        get_settings.cache_clear()


async def _admin_headers(client: AsyncClient) -> dict[str, str]:
    response = await client.post(
        "/api/v1/auth/register",
        json={
            "email": "a@example.com",
            "username": "admin",
            "password": PASSWORD,
        },
    )
    user = response.json()
    async with get_database().session() as sess:
        await sess.execute(
            update(User).where(User.id == user["id"]).values(role="admin")
        )
        await sess.commit()
    login = await client.post(
        "/api/v1/auth/login",
        json={"login": "admin", "password": PASSWORD},
    )
    return {"Authorization": f"Bearer {login.json()['access_token']}"}


def _media_kwargs(*, library_id: str, n: int) -> dict:
    """Common MediaFile shape — varied by ``n`` so each file
    has a distinct path/filename."""
    return dict(
        library_id=library_id,
        path=f"/data/movies/Title-{n}/movie.mkv",
        relative_path=f"Title-{n}/movie.mkv",
        filename=f"movie-{n}.mkv",
        extension="mkv",
        size_bytes=1_000_000_000 + n,
        mtime=utcnow(),
        category="media",
        severity="ok",
        severity_rank=10,
        container="matroska",
        video_codec="hevc",
        audio_codec="eac3",
        width=1920,
        height=1080,
        duration_seconds=5400.0,
        bitrate_kbps=18000,
        has_subtitles=True,
        seen_at=utcnow(),
        is_orphaned=False,
    )


async def _seed_library_with_files(file_count: int) -> tuple[str, list[str]]:
    """Insert one library + ``file_count`` MediaFiles. Returns
    ``(library_id, [media_id, ...])``."""
    async with get_database().session() as sess:
        lib = Library(name="Movies", root_path="/data/movies", kind="movies")
        sess.add(lib)
        await sess.flush()
        media_ids: list[str] = []
        for n in range(file_count):
            mf = MediaFile(**_media_kwargs(library_id=lib.id, n=n))
            sess.add(mf)
            await sess.flush()
            media_ids.append(mf.id)
        await sess.commit()
        return lib.id, media_ids


@pytest.mark.asyncio
async def test_per_file_failure_does_not_poison_sibling_writes(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """SAVEPOINT-per-file isolation — convergence guard.

    Inject a controlled exception for ONE file's evaluator pass.
    Pre-fix the surrounding ``session.rollback()`` discarded every
    sibling's bulk DELETE/INSERT in the same transaction. With the
    SAVEPOINT wrap, only the failing file's raw-SQL writes roll
    back; the rest of the page commits cleanly via the savepoint
    release.
    """
    headers = await _admin_headers(client)
    library_id, media_ids = await _seed_library_with_files(3)
    bad_id = media_ids[1]  # the middle one — surrounded by good neighbours
    good_ids = [media_ids[0], media_ids[2]]

    # Create a rule that matches every seeded file.
    create = await client.post(
        "/api/v1/rules",
        headers=headers,
        json={
            "name": "Match all HEVC",
            "definition": {
                "match": {
                    "all": [
                        {"field": "video_codec", "op": "eq", "value": "hevc"},
                    ]
                },
                "actions": [
                    {"type": "set_severity", "severity": "warn"},
                ],
            },
        },
    )
    assert create.status_code == 201, create.text

    # Patch evaluate() so the middle file raises mid-page. The
    # SAVEPOINT block should catch it and the loop should continue
    # with the other two.
    import app.services.rules_service as rs

    real_evaluate = rs.evaluate

    def _raising_evaluate(definition, eval_input):
        if eval_input.media_file_id == bad_id:
            raise RuntimeError("synthetic per-file failure")
        return real_evaluate(definition, eval_input)

    monkeypatch.setattr(rs, "evaluate", _raising_evaluate)

    evaluate_response = await client.post(
        f"/api/v1/rules/libraries/{library_id}/evaluate", headers=headers
    )
    assert evaluate_response.status_code == 200, evaluate_response.text
    # All 3 are still counted as "examined" — the failure doesn't
    # short-circuit the outer loop.
    assert evaluate_response.json()["files_evaluated"] == 3

    # Sibling files landed with the new severity AND their eval row.
    for fid in good_ids:
        body = (
            await client.get(f"/api/v1/media/{fid}", headers=headers)
        ).json()
        assert body["severity"] == "warn", (
            f"good sibling {fid!r} should be warn after evaluate_library; "
            f"got {body['severity']!r} — rollback poisoned the page"
        )

    # The failing file stayed at the seeded ``ok`` severity because
    # the SAVEPOINT rolled back its raw-SQL writes — and crucially,
    # it didn't take the siblings down with it.
    bad_body = (
        await client.get(f"/api/v1/media/{bad_id}", headers=headers)
    ).json()
    # The convergence sweep at the tail of evaluate_library writes
    # severity from surviving eval rows. The failing file has none
    # (savepoint rolled them back) so it converges back to ok.
    assert bad_body["severity"] == "ok"

    # Eval-row counts: good files have 1 row each, failing file has 0.
    async with get_database().session() as sess:
        for fid in good_ids:
            rows = (
                await sess.execute(
                    select(RuleEvaluation).where(
                        RuleEvaluation.media_file_id == fid
                    )
                )
            ).scalars().all()
            assert len(rows) == 1, (
                f"good sibling {fid!r} missing eval row — "
                f"savepoint commit didn't happen"
            )
        bad_rows = (
            await sess.execute(
                select(RuleEvaluation).where(
                    RuleEvaluation.media_file_id == bad_id
                )
            )
        ).scalars().all()
        assert len(bad_rows) == 0


@pytest.mark.asyncio
async def test_evaluate_library_fires_queue_optimizations(
    client: AsyncClient,
) -> None:
    """``queue_optimizations`` rule action must fire from
    ``evaluate_library`` — the raw-SQL fast path now dispatches
    service-level side-effects via ``_dispatch_rule_side_effects``.

    Seed a profile + rule with a ``queue_optimization`` action and
    assert an ``OptimizationItem`` row is created when
    evaluate_library matches the file.
    """
    headers = await _admin_headers(client)
    library_id, media_ids = await _seed_library_with_files(1)
    media_id = media_ids[0]

    # Insert an OptimizationProfile so the queue action has a
    # target. Empty settings is a valid ProfileDefinition (all
    # fields default).
    async with get_database().session() as sess:
        sess.add(
            OptimizationProfile(
                name="hevc-shrink",
                description="test",
                enabled=True,
                settings={},
            )
        )
        await sess.commit()

    # Rule that requests the optimization for HEVC files.
    create = await client.post(
        "/api/v1/rules",
        headers=headers,
        json={
            "name": "Queue HEVC for shrink",
            "definition": {
                "match": {
                    "all": [
                        {"field": "video_codec", "op": "eq", "value": "hevc"},
                    ]
                },
                "actions": [
                    {"type": "set_severity", "severity": "info"},
                    {
                        "type": "queue_optimization",
                        "profile": "hevc-shrink",
                    },
                ],
            },
        },
    )
    assert create.status_code == 201, create.text

    evaluate_response = await client.post(
        f"/api/v1/rules/libraries/{library_id}/evaluate", headers=headers
    )
    assert evaluate_response.status_code == 200, evaluate_response.text

    # The side-effect dispatcher should have enqueued the file.
    async with get_database().session() as sess:
        items = (
            await sess.execute(
                select(OptimizationItem).where(
                    OptimizationItem.media_file_id == media_id
                )
            )
        ).scalars().all()
    assert len(items) == 1, (
        "queue_optimization action did not fire from evaluate_library — "
        "side-effect dispatch broken"
    )
    assert items[0].profile == "hevc-shrink"
    assert items[0].status == "queued"


@pytest.mark.asyncio
async def test_evaluate_library_only_enqueues_vt_for_matching_rules(
    client: AsyncClient,
) -> None:
    """A rule whose action set contains neither ``vt_lookup`` nor
    any other side-effect must NOT enqueue the file for VT.

    Pre-follow-up, PR #125's broad side-effect loop iterated every
    file that triggered ANY side-effect and unconditionally
    enqueued each for VT — meaning a file matching a notify-only
    rule would get a VT lookup queued. The follow-up's per-result
    ``vt_lookup_requested`` gate fixes that.
    """
    headers = await _admin_headers(client)
    library_id, media_ids = await _seed_library_with_files(1)
    media_id = media_ids[0]

    # Insert a profile so the queue action has a target.
    async with get_database().session() as sess:
        sess.add(
            OptimizationProfile(
                name="hevc-shrink",
                description="test",
                enabled=True,
                settings={},
            )
        )
        await sess.commit()

    # Rule with a queue_optimization side-effect — triggers the
    # dispatcher but NOT vt_lookup.
    await client.post(
        "/api/v1/rules",
        headers=headers,
        json={
            "name": "Queue HEVC for shrink",
            "definition": {
                "match": {
                    "all": [
                        {"field": "video_codec", "op": "eq", "value": "hevc"},
                    ]
                },
                "actions": [
                    {"type": "set_severity", "severity": "info"},
                    {
                        "type": "queue_optimization",
                        "profile": "hevc-shrink",
                    },
                ],
            },
        },
    )

    await client.post(
        f"/api/v1/rules/libraries/{library_id}/evaluate", headers=headers
    )

    # No vt_queue row should exist for this file — the rule didn't
    # request a VT lookup. The follow-up's per-result gate is the
    # only thing standing between PR #125's broader side-effect
    # loop and a spurious enqueue here.
    async with get_database().session() as sess:
        from sqlalchemy import text

        result = await sess.execute(
            text(
                "SELECT COUNT(*) FROM vt_queue WHERE media_file_id = :mid"
            ),
            {"mid": media_id},
        )
        count = result.scalar() or 0
    assert count == 0, (
        f"vt_queue should be empty for media_file_id={media_id!r} — "
        f"a non-vt_lookup rule wrongly drove a VT enqueue"
    )
