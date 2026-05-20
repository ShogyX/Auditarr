/**
 * Stage 6 (audit follow-up) — Dashboard granular hide.
 *
 * v1.9.x dashboard redesign — these tests pinned the dynamic
 * ``xl:grid-cols-1`` vs ``xl:grid-cols-2`` collapse behaviour of
 * the paired Libraries / Integrations row and the paired Recent
 * scans / Recent jobs row.
 *
 * The redesign collapses the whole dashboard into a single-screen
 * 3-col bento. The paired-collapse logic no longer exists: each
 * card is one tile in a fixed 3-col grid, and the per-card collapse
 * affordance was removed from the overview (it lives in the Drawer
 * drill-ins only when applicable).
 *
 * Leaving this file in place (rather than deleted) so the git
 * history records the deprecation reason for anyone tracking
 * down a removed test name. Nothing here runs.
 */

import { describe, it } from "vitest";

describe("Stage 6 — Granular hide layout (deprecated)", () => {
  it.skip("dynamic-col logic removed by the v1.9.x dashboard redesign", () => {
    // Intentionally empty — see file-level docstring.
  });
});
