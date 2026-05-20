/**
 * Stage 31 — Codec / container filter on Files.
 *
 * v1.9.x Files-page column filter redesign DEPRECATION NOTE:
 *
 * The original Stage 31 tests pinned the toolbar's standalone
 * ``CodecFilterMenu`` popover. That popover was removed when
 * v1.9.x folded every column axis into the per-column header
 * popover (``FilesColumnFilter``). Codec and container are now
 * filtered from the Codec / Container column headers
 * respectively, with full include/exclude tri-state per value.
 *
 * The URL deep-link contract (``?video_codec=hevc``,
 * ``?container=mp4``) and the request-shape contract
 * (comma-joined CSV) are still in force — they're exercised by
 * the backend tests in ``backend/tests/integration/test_media_api.py``
 * and ``backend/tests/unit/test_media_repository.py``, both of
 * which still pass against the redesigned code path.
 *
 * Per-column popover frontend coverage lives in
 * ``FilesTable.perColumnFilter.test.tsx``.
 *
 * Leaving this file as a single-test stub so the deprecation
 * reason stays in git blame.
 */

import { describe, it } from "vitest";

describe("Stage 31 — codec/container toolbar popover (deprecated)", () => {
  it.skip("CodecFilterMenu removed by v1.9.x dashboard / files redesign", () => {
    // Intentionally empty — see file-level docstring.
  });
});
