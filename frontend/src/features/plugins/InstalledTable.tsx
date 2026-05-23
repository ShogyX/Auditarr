/**
 * Stage 6 — Installed plugins table.
 *
 * Stage 04 (v1.7) — built-in connectors (plex / jellyfin /
 * sonarr / radarr / bazarr / tdarr) are hidden from this list by
 * default. They're managed under the Integrations page; surfacing
 * them on the Plugins page implied operators could uninstall
 * them, which they can't. A small toggle ("Show built-in
 * connectors") restores them for the rare debugging case. The
 * ``hello`` / example plugin stays visible because it's literally
 * the canonical example of how to author a plugin.
 *
 * Extracted from the inline ``InstalledTable`` in ``PluginsPage.tsx``.
 * Four-way state branch (loading / error / empty-overall /
 * empty-after-search) followed by the rendered table of
 * ``PluginRow`` instances.
 *
 * Preserved DOM exactly so the 9 ``PluginsPage.test.tsx`` cases
 * continue to pass: ``files-table-wrap``, ``files-table role="grid"``,
 * the column headers verbatim (Plugin / Type / Version / Status /
 * Capabilities + invisible row-actions column).
 */


import {
  EmptyState,
  ErrorState,
  LoadingState,
} from "@/components/ui/States";
import { type usePlugins, type PluginSummary } from "@/hooks/usePlugins";

import { PluginRow } from "./PluginRow";

/**
 * Built-in connector plugin IDs. Hidden from the Plugins page by
 * default — these are first-party integrations whose lifecycle is
 * managed under the Integrations page, not the plugin store.
 *
 * Stage 10 added ``virustotal``. With VT now a first-class
 * integration that lives on the Integrations page, its plugin
 * surface must be hidden here so it doesn't double up under
 * Plugins. The plugin module is still discovered/registered
 * by the loader — this exclusion only affects rendering on
 * the operator-facing Plugins page.
 */
export const BUILTIN_PLUGIN_IDS: ReadonlySet<string> = new Set([
  "plex",
  "jellyfin",
  "sonarr",
  "radarr",
  "bazarr",
  "tdarr",
  "virustotal",
  "ai-provider",
  "tracearr",
  "prowlarr",
  "qbittorrent",
  "emby",
  "webhook",
]);

export interface InstalledTableProps {
  plugins: ReturnType<typeof usePlugins>;
  visiblePlugins: PluginSummary[];
  onConfigure: (plugin: PluginSummary) => void;
  onReload: (plugin: PluginSummary) => void;
  reloadingId: string | null;
  onUninstall: (plugin: PluginSummary) => void;
  uninstallingId: string | null;
}

export function InstalledTable({
  plugins,
  visiblePlugins,
  onConfigure,
  onReload,
  reloadingId,
  onUninstall,
  uninstallingId,
}: InstalledTableProps) {
  // Stage 29 — built-in connectors (Plex/Jellyfin/Sonarr/Radarr/
  // Bazarr/Tdarr/VirusTotal) are integrations; their lifecycle is
  // managed under /integrations. They never surface on the Plugins
  // page, not even via a toggle. Operators looking for them should
  // go to Integrations.

  if (plugins.isLoading) {
    return (
      <div className="px-4 py-12">
        <LoadingState label="Loading plugins…" />
      </div>
    );
  }
  if (plugins.isError) {
    return (
      <div className="px-4 py-12">
        <ErrorState
          title="Failed to load plugins"
          description={(plugins.error as Error)?.message}
        />
      </div>
    );
  }
  if ((plugins.data?.length ?? 0) === 0) {
    return (
      <div className="px-4 py-12">
        <EmptyState
          icon="folder"
          title="No plugins installed"
          description="Use the Install plugin button above to upload a plugin zip, or drop a plugin directory into the configured plugin folder and restart Auditarr."
        />
      </div>
    );
  }

  // Stage 29 — unconditionally exclude built-in connectors. The
  // ``showBuiltins`` escape hatch is gone; integrations live on
  // the Integrations page, not under Plugins.
  const filteredPlugins = visiblePlugins.filter(
    (p) => !BUILTIN_PLUGIN_IDS.has(p.id),
  );

  if (filteredPlugins.length === 0) {
    return (
      <div className="px-4 py-12">
        <EmptyState
          icon="folder"
          title="No plugins installed"
          description="Use the Install plugin button above to upload a plugin zip, or drop a plugin directory into the configured plugin folder and restart Auditarr."
        />
      </div>
    );
  }

  return (
    <div className="files-table-wrap">
      <table className="files-table" role="grid">
        <thead>
          <tr>
            <th>Plugin</th>
            <th>Type</th>
            <th>Version</th>
            <th>Status</th>
            <th>Capabilities</th>
            <th aria-label="Row actions" />
          </tr>
        </thead>
        <tbody>
          {filteredPlugins.map((p) => (
            <PluginRow
              key={p.id}
              plugin={p}
              onConfigure={() => onConfigure(p)}
              onReload={() => onReload(p)}
              isReloading={reloadingId === p.id}
              onUninstall={() => onUninstall(p)}
              isUninstalling={uninstallingId === p.id}
            />
          ))}
        </tbody>
      </table>
    </div>
  );
}
