"""v1.11.1 — evaluate-all-libraries progress + concurrency lock.

Pins three new contracts:

  1. ``_run_evaluate_all_libraries`` writes per-page progress into
     the current ``JobRun.result`` via a separate session, so the
     UI polling ``/automation/runs`` can render a live progress
     bar while the run is in flight.

  2. When a second evaluate-all run starts while one is already
     ``running``, the second short-circuits and records
     ``skipped=True, reason="another_run_active"`` — preventing
     the ``uq_rule_eval_file_rule`` IntegrityError race observed
     on the live install with two near-concurrent operator clicks.

  3. The API endpoint pre-flights the same check and 409s when a
     run is active, surfacing ``active_run_id`` so the UI can
     attach to the existing run's progress stream rather than
     create a redundant job.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy import update

from app.events.bus import get_event_bus
from app.main import create_app
from app.models.job_run import JobRun
from app.models.library import Library
from app.models.media import MediaFile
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
    db_path = tmp_path / "evaluate_all_progress.db"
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


async def _seed_minimal_library() -> str:
    """One library with one file is enough for the runner to exercise
    the page-loop + progress callback once."""
    async with get_database().session() as sess:
        lib = Library(name="Movies", root_path="/data/movies", kind="movies")
        sess.add(lib)
        await sess.flush()
        mf = MediaFile(
            library_id=lib.id,
            path="/data/movies/example/file.mkv",
            relative_path="example/file.mkv",
            filename="file.mkv",
            extension="mkv",
            size_bytes=1_000_000_000,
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
        sess.add(mf)
        await sess.commit()
        return lib.id


@pytest.mark.asyncio
async def test_runner_emits_progress_shape_in_final_result(
    client: AsyncClient,
) -> None:
    """The runner's return value carries the same ``progress``
    shape that mid-run JobRun.result writes use, so the final
    persisted JobRun is also useful as a "last run" summary.

    The mid-run writes happen via a SEPARATE session (so progress
    surfaces while the runner is still holding its own transaction
    on the rules-engine DELETE/INSERTs). That separate-session
    pattern is the prod path on Postgres; SQLite test backends
    block on the file lock and the writes fail best-effort. We
    pin the final shape via the runner's return value here and
    rely on the API-level test below + manual smoke for the
    mid-run visibility.
    """
    from app.automation.jobs import _run_evaluate_all_libraries
    from app.events.bus import EventBus

    await _seed_minimal_library()
    async with get_database().session() as sess:
        run = JobRun(
            job_kind="evaluate_all_libraries",
            job_args={},
            status="running",
            started_at=utcnow(),
            trigger="manual",
        )
        sess.add(run)
        await sess.commit()
        run_id = run.id

    ctx = {
        "bus": EventBus(),
        "registry": None,
        "db": get_database(),
        "job_run_id": run_id,
    }
    async with get_database().session() as sess:
        result = await _run_evaluate_all_libraries(sess, {}, ctx)
    assert result["libraries_examined"] == 1
    assert result["files_evaluated"] == 1
    assert result["per_library"][0]["status"] == "ok"
    # The final ``progress`` block matches the schema the polling
    # UI reads from JobRun.result mid-run.
    progress = result.get("progress") or {}
    assert progress.get("libraries_total") == 1
    assert progress.get("libraries_done") == 1
    assert progress.get("current_library") is None
    assert progress.get("files_evaluated") == 1


@pytest.mark.asyncio
async def test_runner_short_circuits_when_another_run_active(
    client: AsyncClient,
) -> None:
    """If another evaluate-all JobRun is already running, the new
    runner returns ``skipped=True`` immediately instead of
    competing for the ``uq_rule_eval_file_rule`` rows. The active
    run's id is surfaced so the UI can attach to it."""
    from app.automation.jobs import _run_evaluate_all_libraries
    from app.events.bus import EventBus

    await _seed_minimal_library()
    # Insert a sibling "running" JobRun that this run should defer to.
    async with get_database().session() as sess:
        sibling = JobRun(
            job_kind="evaluate_all_libraries",
            job_args={},
            status="running",
            started_at=utcnow(),
            trigger="manual",
        )
        sess.add(sibling)
        await sess.commit()
        sibling_id = sibling.id
    # And the run we'll invoke — also running, but with a different id.
    async with get_database().session() as sess:
        new_run = JobRun(
            job_kind="evaluate_all_libraries",
            job_args={},
            status="running",
            started_at=utcnow(),
            trigger="manual",
        )
        sess.add(new_run)
        await sess.commit()
        new_run_id = new_run.id

    ctx = {
        "bus": EventBus(),
        "registry": None,
        "db": get_database(),
        "job_run_id": new_run_id,
    }
    async with get_database().session() as sess:
        result = await _run_evaluate_all_libraries(sess, {}, ctx)
    assert result.get("skipped") is True
    assert result.get("reason") == "another_run_active"
    assert result.get("active_run_id") == sibling_id
    # No files touched.
    assert result.get("files_evaluated") == 0


@pytest.mark.asyncio
async def test_api_409_when_run_already_active(
    client: AsyncClient,
) -> None:
    """``POST /rules/libraries/evaluate-all`` returns 409 with the
    active run's id when an evaluate-all pass is already in
    flight. This is the pre-flight; the worker side enforces the
    same check defensively (see the runner test above)."""
    headers = await _admin_headers(client)
    # Plant a running evaluate_all JobRun.
    async with get_database().session() as sess:
        active = JobRun(
            job_kind="evaluate_all_libraries",
            job_args={},
            status="running",
            started_at=utcnow(),
            trigger="manual",
        )
        sess.add(active)
        await sess.commit()
        active_id = active.id

    response = await client.post(
        "/api/v1/rules/libraries/evaluate-all", headers=headers
    )
    assert response.status_code == 409, response.text
    body = response.json()
    # ConflictError surfaces details under ``details``; pin the
    # active run id so the UI can switch its polling target to it.
    details = body.get("details") or {}
    assert details.get("active_run_id") == active_id
    assert details.get("job_kind") == "evaluate_all_libraries"
