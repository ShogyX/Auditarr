"""v1.10 — schedule executor gates on ``library.auto_scan_enabled``.

The pre-v1.10 ``_run_scan_library`` would scan whichever library
the schedule pointed at, every time the cron tick fired. v1.10
adds an explicit per-library opt-in flag. A schedule that points
at a library with ``auto_scan_enabled=False`` returns a "skipped"
status without touching the scanner — the gate is what kills the
"noise" the operator complained about.

Manual scans (``POST /scans/libraries/{id}``) bypass this gate
deliberately; they're tested elsewhere.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path

import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import AsyncSession

from app.automation.jobs import _run_scan_library
from app.events.bus import EventBus
from app.models.library import Library
from app.services.repositories import LibraryRepository
from app.storage.base import Base
from app.storage.database import get_database


@pytest_asyncio.fixture
async def session(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> AsyncIterator[AsyncSession]:
    db_path = tmp_path / "gate.db"
    monkeypatch.setenv(
        "AUDITARR_DATABASE_URL", f"sqlite+aiosqlite:///{db_path}"
    )
    monkeypatch.setenv(
        "AUDITARR_SECRET_KEY", "test-key-must-be-at-least-sixteen-chars"
    )
    from app.core.settings import get_settings

    get_settings.cache_clear()
    db = get_database()
    db._engine = None  # noqa: SLF001
    db._sessionmaker = None  # noqa: SLF001
    await db.connect()
    async with db.engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
        await conn.run_sync(Base.metadata.create_all)

    sess = db._sessionmaker()  # type: ignore[misc]
    try:
        yield sess
    finally:
        await sess.close()
        async with db.engine.begin() as conn:
            await conn.run_sync(Base.metadata.drop_all)
        await db.disconnect()
        get_settings.cache_clear()


@pytest.mark.asyncio
async def test_scheduler_skips_when_auto_scan_disabled(
    session: AsyncSession, tmp_path: Path
) -> None:
    """The default ``auto_scan_enabled=False`` must stop the
    schedule executor cold. No ``ScanRun`` row is created; the
    return payload says ``skipped`` so the cron tick logs the
    decision instead of pretending the scan ran."""
    library_root = tmp_path / "library"
    library_root.mkdir()
    library = Library(
        name="movies",
        root_path=str(library_root),
        kind="movies",
        # Explicit — this is the default, but pinning it for
        # documentation.
        auto_scan_enabled=False,
    )
    await LibraryRepository(session).add(library)
    await session.commit()

    bus = EventBus()
    result = await _run_scan_library(
        session,
        {"library_id": library.id},
        {"bus": bus},
    )

    assert result["status"] == "skipped"
    assert result["reason"] == "auto_scan_disabled"
    assert result["library_id"] == library.id
    # No ScanRun rows were created (the scanner was never invoked).
    from app.services.repositories import ScanRepository

    runs = await ScanRepository(session).list_recent(limit=10)
    assert runs == []


@pytest.mark.asyncio
async def test_scheduler_runs_when_auto_scan_enabled(
    session: AsyncSession, tmp_path: Path
) -> None:
    """Flipping ``auto_scan_enabled=True`` lets the scheduler reach
    the scanner. We use an empty library so the test runs in
    milliseconds — the assertion is "we actually got a run row",
    not "we indexed N files"."""
    library_root = tmp_path / "library"
    library_root.mkdir()
    library = Library(
        name="movies",
        root_path=str(library_root),
        kind="movies",
        auto_scan_enabled=True,
    )
    await LibraryRepository(session).add(library)
    await session.commit()

    bus = EventBus()

    # Stub ffprobe so the test doesn't need the binary on PATH.
    class _StubFfprobe:
        is_available = True

        async def probe(self, path: str):  # noqa: ARG002
            from app.services.media import FfprobeResult

            return FfprobeResult(ok=True)

    result = await _run_scan_library(
        session,
        {"library_id": library.id},
        {"bus": bus, "ffprobe": _StubFfprobe()},
    )

    # Scanner ran; the report shape matches the non-gated path.
    assert "run_id" in result
    assert result["status"] == "completed"
