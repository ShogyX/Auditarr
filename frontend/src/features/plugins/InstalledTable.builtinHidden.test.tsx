/**
 * Stage 29 — built-in connectors NEVER surface in the Plugins
 * page. The previous Stage 04 toggle ("show built-in connectors")
 * was removed because operators wanting to manage Plex/Jellyfin/
 * etc go to /integrations, and seeing them on /plugins misled
 * them into thinking they could uninstall.
 *
 * The BUILTIN_PLUGIN_IDS set still drives the exclusion; this
 * test pins:
 *   * the canonical seven IDs stay in the set
 *   * the example-hello plugin is NOT in the set (it's the
 *     reference how-to-author plugin and operators can uninstall it)
 *   * the table renders only non-built-in plugins
 *   * a search that lands on only built-ins yields the standard
 *     "no plugins installed" empty state (no toggle)
 */
import { describe, expect, it } from "vitest";
import { render, screen } from "@testing-library/react";

import {
  InstalledTable,
  BUILTIN_PLUGIN_IDS,
} from "./InstalledTable";
import type { PluginSummary } from "@/hooks/usePlugins";

function makePlugin(over: Partial<PluginSummary> & { id: string }): PluginSummary {
  return {
    name: `Plugin ${over.id}`,
    description: "",
    author: "",
    version: "1.0.0",
    status: "loaded",
    last_error: null,
    capabilities: [],
    type: "integration",
    ...over,
  } as PluginSummary;
}

function makeQueryMock(plugins: PluginSummary[]) {
  return {
    isLoading: false,
    isError: false,
    data: plugins,
    error: undefined,
  };
}

describe("InstalledTable — Stage 29 built-in connectors are excluded", () => {
  const customPlugin = makePlugin({ id: "my-custom-plugin", name: "Custom" });
  const helloPlugin = makePlugin({ id: "example-hello", name: "Hello (example)" });
  const plexPlugin = makePlugin({ id: "plex", name: "Plex" });
  const tdarrPlugin = makePlugin({ id: "tdarr", name: "Tdarr" });

  const all = [customPlugin, helloPlugin, plexPlugin, tdarrPlugin];

  it("BUILTIN_PLUGIN_IDS contains the seven first-party connectors", () => {
    for (const id of [
      "plex",
      "jellyfin",
      "sonarr",
      "radarr",
      "bazarr",
      "tdarr",
      "virustotal",
    ]) {
      expect(BUILTIN_PLUGIN_IDS.has(id)).toBe(true);
    }
    // Hello stays uninstallable; the example plugin is NOT a built-in.
    expect(BUILTIN_PLUGIN_IDS.has("hello")).toBe(false);
    expect(BUILTIN_PLUGIN_IDS.has("example-hello")).toBe(false);
  });

  it("excludes built-in connectors unconditionally", () => {
    const noop = () => {};
    render(
      <InstalledTable
        plugins={makeQueryMock(all) as never}
        visiblePlugins={all}
        onConfigure={noop}
        onReload={noop}
        reloadingId={null}
        onUninstall={noop}
        uninstallingId={null}
      />,
    );
    // Custom + Hello surface; Plex/Tdarr do not.
    expect(screen.queryByText("Custom")).not.toBeNull();
    expect(screen.queryByText("Hello (example)")).not.toBeNull();
    expect(screen.queryByText("Plex")).toBeNull();
    expect(screen.queryByText("Tdarr")).toBeNull();
    // No toggle button — it's gone.
    expect(
      screen.queryByRole("button", { name: /built-in connectors/i }),
    ).toBeNull();
  });

  it("when only built-ins are in the visible set, falls back to the empty state", () => {
    const noop = () => {};
    render(
      <InstalledTable
        plugins={makeQueryMock(all) as never}
        visiblePlugins={[plexPlugin]}
        onConfigure={noop}
        onReload={noop}
        reloadingId={null}
        onUninstall={noop}
        uninstallingId={null}
      />,
    );
    // After filtering Plex out, the table is empty — show the
    // standard empty state rather than the old "show built-ins" hint.
    expect(screen.getByText(/no plugins installed/i)).not.toBeNull();
    expect(
      screen.queryByRole("button", { name: /built-in connectors/i }),
    ).toBeNull();
  });
});
