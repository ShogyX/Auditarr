import type { FormEvent } from "react";
import { useMemo, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";

import { PageHeader } from "@/components/shell/PageHeader";
import { ErrorBoundary } from "@/components/shell/ErrorBoundary";
import { Button } from "@/components/ui/Button";
import { Card, CardBody, CardBodyFlush, CardHead } from "@/components/ui/Card";
import { Icon, type IconName } from "@/components/ui/Icon";
import { Pill } from "@/components/ui/Pill";
import { EmptyState, LoadingState } from "@/components/ui/States";
import { useHelpKey } from "@/hooks/useHelpKey";
import {
  useCreateLibrary,
  useDeleteLibrary,
  useLibraries,
  useTriggerScan,
  useUpdateLibrary,
  type Library,
} from "@/hooks/useMedia";
import { useSystemConfig, type SystemConfig } from "@/hooks/useSystem";
import { cn } from "@/lib/cn";
import { fmtNum } from "@/lib/format";

import { HousekeepingActionsCard } from "./HousekeepingActionsCard";
import { LibraryEditDialog } from "./LibraryEditDialog";
import { PathMappingsPanel } from "./PathMappingsPanel";
import { RuntimeSettingsPanel } from "./RuntimeSettingsPanel";
import { SecretsPanel } from "./SecretsPanel";
import { SystemMaintenanceCard } from "./SystemMaintenanceCard";
import { ProactivePanel } from "./ProactivePanel";
import { TagsPanel } from "./TagsPanel";

/**
 * v1.9 UI/UX Sprint 1 (3a) — flat settings IA.
 *
 * Pre-Sprint-1 Settings had THREE nested navigation levels:
 *   Settings → tabstrip (Workspace/System/Security)
 *           → System sub-tabstrip (Runtime/Secrets/Config/HK/Tags)
 *           → Runtime panel's own category rail
 *
 * Operators couldn't predict where any given setting lived. Sprint 1
 * collapses the top two levels into a single left rail. Sections are
 * URL-driven (``?section=runtime``) so deep-links are bookmarkable
 * and the browser back/forward arrows work as expected. Runtime's
 * internal category rail is unchanged — it's already a finer-grain
 * surface that the same operator wants while editing.
 *
 * Sections are grouped visually (Workspace / Server / Security) using
 * the same divider style as the sidebar nav groups, so the rail feels
 * familiar.
 */
type SettingsSectionKey =
  | "libraries"
  | "path-mappings"
  | "runtime"
  | "secrets"
  | "system-info"
  | "housekeeping"
  | "tags"
  | "account-security"
  | "audit-log"
  | "virustotal"
  | "proactive";

interface SettingsSection {
  key: SettingsSectionKey;
  label: string;
  group: "workspace" | "server" | "security";
  icon: IconName;
  /** When set, the rail item is a navigation link to another route
   *  rather than an in-page section switch. Audit log is the canonical
   *  case — it has its own /settings/audit route with its own page. */
  href?: string;
}

const SETTINGS_GROUP_LABELS: Record<SettingsSection["group"], string> = {
  workspace: "Workspace",
  server: "Server",
  security: "Security",
};

const SETTINGS_SECTIONS: readonly SettingsSection[] = [
  { key: "libraries", label: "Libraries", group: "workspace", icon: "folder" },
  { key: "path-mappings", label: "Path mappings", group: "workspace", icon: "files" },
  // v1.10 — operator-supplied context for the proactive engine
  // (uplink, transcoder hw, AI prompt, auto-approval policy).
  { key: "proactive", label: "Proactive engine", group: "workspace", icon: "rules" },
  { key: "runtime", label: "Runtime", group: "server", icon: "settings" },
  { key: "secrets", label: "Secrets", group: "server", icon: "lock" },
  { key: "system-info", label: "System info", group: "server", icon: "server" },
  { key: "housekeeping", label: "Housekeeping", group: "server", icon: "trash" },
  { key: "tags", label: "Tags", group: "server", icon: "rules" },
  { key: "account-security", label: "Account & sessions", group: "security", icon: "user" },
  {
    key: "audit-log",
    label: "Audit log",
    group: "security",
    icon: "clock",
    href: "/settings/audit",
  },
  { key: "virustotal", label: "VirusTotal", group: "security", icon: "alert" },
];

const DEFAULT_SECTION: SettingsSectionKey = "libraries";

export function SettingsPage() {
  useHelpKey("settings.admin");

  const [params, setParams] = useSearchParams();
  const rawSection = params.get("section") as SettingsSectionKey | null;
  const section: SettingsSectionKey = useMemo(() => {
    if (!rawSection) return DEFAULT_SECTION;
    return SETTINGS_SECTIONS.some((s) => s.key === rawSection)
      ? rawSection
      : DEFAULT_SECTION;
  }, [rawSection]);

  const [search, setSearch] = useState("");
  const filteredSections = useMemo(() => {
    if (!search.trim()) return SETTINGS_SECTIONS;
    const q = search.trim().toLowerCase();
    return SETTINGS_SECTIONS.filter(
      (s) =>
        s.label.toLowerCase().includes(q) ||
        s.group.toLowerCase().includes(q) ||
        SETTINGS_GROUP_LABELS[s.group].toLowerCase().includes(q),
    );
  }, [search]);

  function setSection(key: SettingsSectionKey) {
    const next = new URLSearchParams(params);
    if (key === DEFAULT_SECTION) next.delete("section");
    else next.set("section", key);
    setParams(next, { replace: false });
  }

  const activeSection = SETTINGS_SECTIONS.find((s) => s.key === section);

  return (
    <>
      <PageHeader
        title="Settings"
        sub={activeSection?.label ?? "Admin tools"}
        helpKey="settings.admin"
      />
      <div className="p-4 xl:p-6">
        <div className="settings-shell">
          {/* Left rail. Uses the same .runtime-rail vocabulary as
              RuntimeSettingsPanel so the visual rhythm is identical
              for operators flipping between Settings and Runtime
              category sub-navigation. */}
          <nav
            className="settings-rail"
            role="tablist"
            aria-label="Settings sections"
          >
            {/* v1.9 UI/UX Sprint 1 (3d): rail search box. Hidden on
                mobile where the rail collapses to a horizontal strip. */}
            <div className="settings-rail-search">
              <Icon
                name="search"
                size={12}
                className="text-muted-2 shrink-0"
              />
              <input
                type="search"
                value={search}
                onChange={(e) => setSearch(e.target.value)}
                placeholder="Search settings…"
                aria-label="Search settings"
                className="settings-rail-search-input"
              />
            </div>

            {(["workspace", "server", "security"] as const).map((group) => {
              const items = filteredSections.filter((s) => s.group === group);
              if (items.length === 0) return null;
              return (
                <div key={group} className="settings-rail-group">
                  <div className="settings-rail-heading">
                    {SETTINGS_GROUP_LABELS[group]}
                  </div>
                  {items.map((s) =>
                    s.href ? (
                      <Link
                        key={s.key}
                        to={s.href}
                        className="runtime-rail-item"
                      >
                        <Icon
                          name={s.icon}
                          size={12}
                          className="shrink-0 text-muted-2"
                        />
                        <span className="flex-1">{s.label}</span>
                        <Icon
                          name="arrow_up_right"
                          size={11}
                          className="opacity-50"
                        />
                      </Link>
                    ) : (
                      <button
                        key={s.key}
                        type="button"
                        role="tab"
                        aria-selected={section === s.key}
                        aria-controls="settings-section-panel"
                        className={cn(
                          "runtime-rail-item",
                          section === s.key && "is-active",
                        )}
                        onClick={() => setSection(s.key)}
                      >
                        <Icon
                          name={s.icon}
                          size={12}
                          className="shrink-0 text-muted-2"
                        />
                        <span className="flex-1">{s.label}</span>
                        <Icon
                          name="chev_right"
                          size={11}
                          className="opacity-50"
                        />
                      </button>
                    ),
                  )}
                </div>
              );
            })}

            {filteredSections.length === 0 ? (
              <div className="settings-rail-empty">
                No sections match
                <span className="opacity-60"> “{search}”</span>
              </div>
            ) : null}
          </nav>

          {/* Right pane. One section visible at a time. */}
          <div
            id="settings-section-panel"
            role="tabpanel"
            aria-label={activeSection?.label ?? "Settings section"}
            className="settings-content"
          >
            {section === "libraries" ? (
              <ErrorBoundary>
                <LibrariesCard />
              </ErrorBoundary>
            ) : null}
            {section === "path-mappings" ? <PathMappingsPanel /> : null}
            {section === "runtime" ? <RuntimeSettingsPanel /> : null}
            {section === "secrets" ? <SecretsPanel /> : null}
            {section === "system-info" ? <SystemConfigCards /> : null}
            {section === "housekeeping" ? (
              <div className="flex flex-col gap-6">
                <HousekeepingActionsCard />
                <SystemMaintenanceCard />
                <RuntimeSettingsPanel categoryFilter="housekeeping" />
              </div>
            ) : null}
            {section === "tags" ? <TagsPanel /> : null}
            {section === "account-security" ? (
              <AccountSecurityCard />
            ) : null}
            {section === "virustotal" ? <VirusTotalCard /> : null}
            {section === "proactive" ? <ProactivePanel /> : null}
          </div>
        </div>
      </div>
    </>
  );
}

// v1.9 UI/UX Sprint 1 (3b): Field / ChoiceRow / Choice helpers
// only powered the Appearance card. The card moved to AvatarMenu;
// these local primitives go with it.

// ── Libraries ────────────────────────────────────────────────
function LibrariesCard() {
  const libraries = useLibraries();
  const create = useCreateLibrary();
  const remove = useDeleteLibrary();
  const update = useUpdateLibrary();
  const scan = useTriggerScan();

  const [name, setName] = useState("");
  const [rootPath, setRootPath] = useState("");
  const [kind, setKind] = useState<"movies" | "tv" | "music" | "mixed">("movies");
  const [error, setError] = useState<string | null>(null);
  // Tracks which library row is currently being deleted, so the
  // delete button on every row disables while a delete is in flight.
  // Previously a rapid click on two delete buttons fired both DELETEs
  // in parallel via ``remove.mutate()``. The backend handled each one
  // fine on its own, but the API process serves scans synchronously
  // by default and any in-flight scan held the session — the second
  // DELETE could time out or interleave with the scan's transaction
  // in unexpected ways. Serializing on the client side makes the UX
  // predictable: each delete completes (including its broad query
  // invalidation) before the next can start.
  const [deletingId, setDeletingId] = useState<string | null>(null);
  // Stage 5 (audit follow-up): the row that's currently being
  // edited via LibraryEditDialog. ``null`` means "no dialog open".
  const [editing, setEditing] = useState<Library | null>(null);

  async function handleDelete(libId: string, libName: string) {
    if (deletingId !== null) return;
    if (!confirm(`Delete library "${libName}"?`)) return;
    setDeletingId(libId);
    setError(null);
    try {
      await remove.mutateAsync(libId);
    } catch (err) {
      setError(
        `Could not delete "${libName}": ${(err as Error).message}`,
      );
    } finally {
      setDeletingId(null);
    }
  }

  async function onAdd(e: FormEvent) {
    e.preventDefault();
    setError(null);
    try {
      await create.mutateAsync({ name, root_path: rootPath, kind });
      setName("");
      setRootPath("");
    } catch (err) {
      setError((err as Error).message);
    }
  }

  return (
    <Card>
      <CardHead title="Libraries" subtitle="Roots that Auditarr scans" />
      <CardBodyFlush>
        {libraries.isLoading ? (
          <div className="px-4 py-6">
            <LoadingState label="Loading libraries…" />
          </div>
        ) : libraries.data && libraries.data.length > 0 ? (
          <div>
            {libraries.data.map((lib) => (
              <div
                key={lib.id}
                className="px-4 py-3 border-b border-border last:border-b-0 flex items-center gap-3"
              >
                <div className="min-w-0 flex-1">
                  <div className="flex items-center gap-2">
                    <span className="text-[13px] font-medium truncate">{lib.name}</span>
                    <Pill>{lib.kind}</Pill>
                    {!lib.enabled ? <Pill>disabled</Pill> : null}
                  </div>
                  <div className="text-[11.5px] text-muted font-mono truncate">{lib.root_path}</div>
                  {lib.last_scan_at ? (
                    <div className="text-[11px] text-muted-2 mt-0.5">
                      Last scan {fmtNum(lib.last_scan_file_count ?? 0)} files ·{" "}
                      {lib.last_scan_status}
                    </div>
                  ) : null}
                </div>
                <Button
                  size="sm"
                  variant="ghost"
                  onClick={() => update.mutate({ id: lib.id, patch: { enabled: !lib.enabled } })}
                  title={lib.enabled ? "Disable" : "Enable"}
                >
                  <Icon name={lib.enabled ? "check" : "x"} size={12} />
                </Button>
                <Button
                  size="sm"
                  variant="ghost"
                  disabled={scan.isPending || !lib.enabled}
                  onClick={() => scan.mutate({ libraryId: lib.id })}
                  title="Run scan"
                >
                  <Icon name="play" size={12} />
                </Button>
                {/* Stage 5 (audit follow-up): Edit button opens
                    LibraryEditDialog. Pre-Stage-5 the only way to
                    change name/root_path/kind/interval was via the
                    API directly. */}
                <Button
                  size="sm"
                  variant="ghost"
                  onClick={() => setEditing(lib)}
                  title="Edit library"
                  aria-label={`Edit library ${lib.name}`}
                >
                  <Icon name="edit" size={12} />
                </Button>
                <Button
                  size="sm"
                  variant="ghost"
                  disabled={deletingId !== null}
                  onClick={() => handleDelete(lib.id, lib.name)}
                  title={
                    deletingId !== null && deletingId !== lib.id
                      ? "Wait for current delete to finish"
                      : "Delete"
                  }
                >
                  <Icon name="trash" size={12} />
                </Button>
              </div>
            ))}
          </div>
        ) : (
          <div className="px-4 py-6">
            <EmptyState
              icon="folder"
              title="No libraries yet"
              description="Add a library below. Auditarr will index it on the next scan."
            />
          </div>
        )}

        <form
          onSubmit={onAdd}
          className="px-4 py-3 border-t border-border flex flex-wrap items-end gap-3 bg-surface-sunk"
        >
          <label className="flex flex-col gap-1.5 flex-1 min-w-[160px]">
            <span className="text-[10.5px] uppercase tracking-[0.06em] text-muted-2 font-semibold">
              Name
            </span>
            <input
              required
              value={name}
              onChange={(e) => setName(e.target.value)}
              className="h-8 px-2 text-[13px] bg-surface border border-border rounded-md focus:outline-none focus:border-border-strong focus:ring-2 focus:ring-accent"
              placeholder="Movies"
            />
          </label>
          <label className="flex flex-col gap-1.5 flex-[2] min-w-[260px]">
            <span className="text-[10.5px] uppercase tracking-[0.06em] text-muted-2 font-semibold">
              Root path
            </span>
            <input
              required
              value={rootPath}
              onChange={(e) => setRootPath(e.target.value)}
              className="h-8 px-2 text-[13px] bg-surface border border-border rounded-md focus:outline-none focus:border-border-strong focus:ring-2 focus:ring-accent font-mono"
              placeholder="/data/media/movies"
            />
          </label>
          <label className="flex flex-col gap-1.5">
            <span className="text-[10.5px] uppercase tracking-[0.06em] text-muted-2 font-semibold">
              Kind
            </span>
            <select
              value={kind}
              onChange={(e) => setKind(e.target.value as "movies" | "tv" | "music" | "mixed")}
              className="h-8 px-2 text-[13px] bg-surface border border-border rounded-md focus:outline-none focus:border-border-strong focus:ring-2 focus:ring-accent"
            >
              <option value="movies">Movies</option>
              <option value="tv">TV</option>
              <option value="music">Music</option>
              <option value="mixed">Mixed</option>
            </select>
          </label>
          <Button type="submit" variant="primary" size="md" disabled={create.isPending}>
            <Icon name="plus" size={12} />
            <span className="ml-1">Add library</span>
          </Button>
          {error ? <div className="basis-full text-[12px] text-sev-error">{error}</div> : null}
        </form>
      </CardBodyFlush>
      {/* Stage 5 (audit follow-up): mounted unconditionally;
          renders nothing when ``editing`` is null. */}
      <LibraryEditDialog
        library={editing}
        onOpenChange={(open) => {
          if (!open) setEditing(null);
        }}
      />
    </Card>
  );
}

// ── Stage 20: read-only system config sections ──────────────
// Renders the structured response from GET /system/config as a
// stack of cards. Admin-only — non-admin users get 403, which we
// detect via the query being in an error state, and silently hide
// the entire group. This keeps the rest of the Settings page
// (libraries, appearance) usable for everyone.

function SystemConfigCards() {
  const cfg = useSystemConfig();

  if (cfg.isLoading) {
    return (
      <Card>
        <CardHead title="System configuration" />
        <CardBody>
          <LoadingState label="Loading system config…" />
        </CardBody>
      </Card>
    );
  }

  // Non-admin → 403. We don't render the section at all rather
  // than showing an error state, because for non-admins this is
  // the expected outcome, not a fault.
  if (cfg.isError || !cfg.data) {
    return null;
  }

  return (
    <>
      <ApiSettingsCard config={cfg.data.api} />
      <AuthSettingsCard config={cfg.data.auth} />
      <ScannerSettingsCard />
      <UpdaterSettingsCard config={cfg.data.updater} />
      <StoragePathsCard config={cfg.data.storage} />
      <PluginGalleryCard config={cfg.data.plugins} />
      <HousekeepingCard config={cfg.data.housekeeping} />
    </>
  );
}

// Small helper: a key/value row with monospace value and an optional
// "secret-redacted" hint. Used by every read-only config card so they
// all render with the same look.
function ConfigRow({
  label,
  value,
  mono = true,
  hint,
}: {
  label: string;
  value: string | number | boolean | null | string[];
  mono?: boolean;
  hint?: string;
}) {
  const displayValue =
    value === null
      ? "—"
      : Array.isArray(value)
        ? value.length === 0
          ? "(none)"
          : value.join(", ")
        : typeof value === "boolean"
          ? value
            ? "true"
            : "false"
          : String(value);
  return (
    <div className="flex items-baseline justify-between gap-4 py-1.5 border-b border-border last:border-b-0">
      <div className="text-[12.5px] text-text-2 shrink-0">{label}</div>
      <div className="min-w-0 flex-1 text-right">
        <div
          className={cn(
            "text-[12px] truncate",
            mono && "font-mono",
            value === null ? "text-muted-2" : "text-text",
          )}
          title={displayValue}
        >
          {displayValue}
        </div>
        {hint ? <div className="text-[10.5px] text-muted-2">{hint}</div> : null}
      </div>
    </div>
  );
}

// Banner the operator can't miss explaining that these settings
// require env-file edits + service restart. Shared by every
// read-only config card.
function ReadOnlyBanner({ envSection }: { envSection: string }) {
  return (
    <div className="text-[11.5px] text-muted-2 mb-2 leading-relaxed">
      Read-only. Edit <code className="font-mono text-text-2">{envSection}</code> in your env file (
      <code className="font-mono">.env</code> for Docker,{" "}
      <code className="font-mono">/etc/auditarr/auditarr.env</code> for bare-metal) and restart the
      service to change these.
    </div>
  );
}

// ── API ─────────────────────────────────────────────────────
function ApiSettingsCard({ config }: { config: SystemConfig["api"] }) {
  return (
    <Card>
      <CardHead title="API" subtitle="HTTP server + CORS + WebSocket" />
      <CardBody>
        <ReadOnlyBanner envSection="AUDITARR_HOST / AUDITARR_PORT / AUDITARR_ALLOWED_ORIGINS / ..." />
        <ConfigRow label="Bind host" value={config.host} />
        <ConfigRow label="Bind port" value={config.port} />
        <ConfigRow label="API prefix" value={config.api_prefix} />
        <ConfigRow label="API version" value={config.api_version} />
        <ConfigRow label="Environment" value={config.env} />
        <ConfigRow label="Log level" value={config.log_level} />
        <ConfigRow label="Log format" value={config.log_format} />
        <ConfigRow
          label="Allowed CORS origins"
          value={config.allowed_origins}
          hint={
            config.allowed_origins.length === 0
              ? "No browser frontend will be able to call the API cross-origin."
              : undefined
          }
        />
        <ConfigRow
          label="WebSocket auth required"
          value={config.ws_require_auth}
          hint={config.ws_require_auth ? undefined : "DEBUG ONLY — never disable in production."}
        />
      </CardBody>
    </Card>
  );
}

// ── Auth ────────────────────────────────────────────────────
function AuthSettingsCard({ config }: { config: SystemConfig["auth"] }) {
  return (
    <Card>
      <CardHead title="Auth" subtitle="Tokens + rate limits" />
      <CardBody>
        <ReadOnlyBanner envSection="AUDITARR_ACCESS_TOKEN_TTL_MINUTES / AUDITARR_AUTH_RATE_LIMIT_*" />
        <ConfigRow
          label="Access token TTL"
          value={`${config.access_token_ttl_minutes} min`}
          mono={false}
        />
        <ConfigRow
          label="Refresh token TTL"
          value={`${config.refresh_token_ttl_days} days`}
          mono={false}
        />
        <ConfigRow
          label="Login rate limit"
          value={`${config.rate_limit_attempts} attempts per ${config.rate_limit_window_seconds}s`}
          mono={false}
        />
      </CardBody>
    </Card>
  );
}

// ── Scanner ─────────────────────────────────────────────────
// Per-library scanner config lives in the Libraries card above
// (scan_interval_minutes per library). There aren't any global
// scanner-side env settings right now, so this card surfaces that
// fact explicitly rather than render an empty section.
function ScannerSettingsCard() {
  return (
    <Card>
      <CardHead title="Scanner" subtitle="ffprobe + file-tree walker" />
      <CardBody>
        <div className="text-[12.5px] text-text-2 leading-relaxed">
          Scanner configuration is <em>per-library</em> — set{" "}
          <code className="font-mono text-[11.5px]">scan_interval_minutes</code> on each library in
          the <strong>Libraries</strong> card above. The walker reuses the platform{" "}
          <code className="font-mono text-[11.5px]">ffprobe</code> binary; if it's missing or stale,
          install/upgrade it on the host. The scanner has no global tuning knobs at the
          environment-variable level — it adapts concurrency based on available CPUs at runtime.
        </div>
      </CardBody>
    </Card>
  );
}

// ── Updater ─────────────────────────────────────────────────
function UpdaterSettingsCard({ config }: { config: SystemConfig["updater"] }) {
  return (
    <Card>
      <CardHead title="Updater" subtitle="Release feed + install-mode-aware apply" />
      <CardBody>
        <ReadOnlyBanner envSection="AUDITARR_UPDATE_FEED_URL / AUDITARR_UPDATE_INSTALL_MODE / ..." />
        <ConfigRow label="Feed URL" value={config.feed_url} />
        <ConfigRow
          label="Check interval"
          value={`${config.check_interval_minutes} min`}
          mono={false}
        />
        <ConfigRow
          label="Install mode"
          value={config.install_mode}
          hint={
            config.install_mode === "unmanaged"
              ? "Auto-apply disabled — see Help & updates for the override."
              : config.install_mode === "auto"
                ? "Auto-detect on startup."
                : undefined
          }
        />
        <ConfigRow label="Apply sentinel" value={config.apply_sentinel} />
        <ConfigRow label="Apply status path" value={config.apply_status_path} />
      </CardBody>
    </Card>
  );
}

// ── Storage paths ───────────────────────────────────────────
function StoragePathsCard({ config }: { config: SystemConfig["storage"] }) {
  return (
    <Card>
      <CardHead title="Storage paths" subtitle="Database, Redis, on-disk directories" />
      <CardBody>
        <ReadOnlyBanner envSection="AUDITARR_DATABASE_URL / AUDITARR_REDIS_URL / AUDITARR_DATA_DIR / ..." />
        <ConfigRow label="Database URL" value={config.database_url} hint="Password redacted." />
        <ConfigRow
          label="Database pool size"
          value={`${config.database_pool_size} + ${config.database_max_overflow} overflow`}
          mono={false}
        />
        <ConfigRow label="Redis URL" value={config.redis_url} hint="Password redacted." />
        <ConfigRow label="Job queue name" value={config.queue_name} />
        <ConfigRow label="Data directory" value={config.data_dir} />
        <ConfigRow label="Plugin directory" value={config.plugin_dir} />
        <ConfigRow label="Built-in plugins" value={config.builtin_plugin_dir} />
        <ConfigRow label="Docs directory" value={config.docs_dir} />
        <ConfigRow
          label="Frontend dist"
          value={config.frontend_dist}
          hint={
            config.frontend_dist === null
              ? "Not set — the API doesn't serve the SPA. Run a separate frontend host or set AUDITARR_FRONTEND_DIST."
              : undefined
          }
        />
      </CardBody>
    </Card>
  );
}

// ── Plugin gallery ──────────────────────────────────────────
function PluginGalleryCard({ config }: { config: SystemConfig["plugins"] }) {
  return (
    <Card>
      <CardHead title="Plugin gallery" />
      <CardBody>
        <ReadOnlyBanner envSection="AUDITARR_PLUGIN_GALLERY_URL" />
        <ConfigRow
          label="Gallery URL"
          value={config.gallery_url}
          hint={
            config.gallery_url === ""
              ? "Gallery disabled — set the env var to point at a manifest URL."
              : undefined
          }
        />
      </CardBody>
    </Card>
  );
}

// ── Housekeeping ────────────────────────────────────────────
function HousekeepingCard({ config }: { config: SystemConfig["housekeeping"] }) {
  return (
    <Card>
      <CardHead title="Housekeeping" subtitle="Audit-table retention windows" />
      <CardBody>
        <ReadOnlyBanner envSection="AUDITARR_HOUSEKEEPING_*_RETENTION_DAYS" />
        <ConfigRow
          label="Notification deliveries"
          value={
            config.delivery_retention_days === 0
              ? "kept indefinitely"
              : `${config.delivery_retention_days} days`
          }
          mono={false}
        />
        <ConfigRow
          label="Update feed checks"
          value={
            config.update_check_retention_days === 0
              ? "kept indefinitely"
              : `${config.update_check_retention_days} days`
          }
          mono={false}
        />
        <ConfigRow
          label="Rule evaluations"
          value={
            config.rule_evaluation_retention_days === 0
              ? "kept indefinitely"
              : `${config.rule_evaluation_retention_days} days`
          }
          mono={false}
        />
        <ConfigRow
          label="Job runs"
          value={
            config.job_run_retention_days === 0
              ? "kept indefinitely"
              : `${config.job_run_retention_days} days`
          }
          mono={false}
        />
      </CardBody>
    </Card>
  );
}

// ── VirusTotal integration discovery card ───────────────────
// Doesn't ship a fully-wired VirusTotal scanner — that's a backend
// integration with quota management, scan caching, and rescan
// scheduling that deserves its own multi-stage build. What we ship
// here is the discovery surface: the operator sees that VirusTotal
// is available, knows where to configure it once we ship the
// plugin, and gets pointed at the docs in the meantime.
//
// When the VirusTotal plugin lands, this card will be replaced
// with a real plugin_settings-backed editor.
function VirusTotalCard() {
  return (
    <Card>
      <CardHead
        title="VirusTotal"
        subtitle="Hash-based threat lookups for downloaded media"
        actions={<Pill>preview</Pill>}
      />
      <CardBody>
        <div className="text-[12.5px] text-text-2 leading-relaxed">
          VirusTotal integration is in preview. When enabled, the scanner submits SHA256 hashes of
          new media files to VirusTotal's public API and surfaces non-clean verdicts as
          severity-error issues on the Files page.
        </div>
        <div className="text-[11.5px] text-muted-2 mt-3 leading-relaxed">
          Configuration will live under the <strong>Plugins</strong> card above once the{" "}
          <code className="font-mono">virustotal</code> plugin ships. Until then, hash submission is
          disabled and no data leaves your network.
        </div>
        <div className="mt-3 flex flex-wrap gap-2 text-[11.5px]">
          <Pill className="text-muted-2 border-border">
            <Icon name="alert" size={11} className="mr-1" /> Disabled
          </Pill>
          <Pill className="text-muted-2 border-border">
            <Icon name="settings" size={11} className="mr-1" /> API key not configured
          </Pill>
          <Pill className="text-muted-2 border-border">
            <Icon name="clock" size={11} className="mr-1" /> 0 hashes submitted
          </Pill>
        </div>
      </CardBody>
    </Card>
  );
}

// ── Stage 7: account security entry-point ──────────────────────
//
// A thin discoverability card. Pre-Stage-7 the only path to the
// account page was the avatar button in TopNav — operators who
// don't think to click their initials never found the password
// and sessions surfaces. This card lives in Settings → Security
// next to the VirusTotal stub so account security is grouped
// with the rest of the security surface.
//
// We deliberately don't duplicate the forms — they live in
// ``AccountPage`` and any change there benefits both surfaces.

function AccountSecurityCard() {
  return (
    <Card>
      <CardHead
        title="Account security"
        subtitle="Profile · password · active sessions"
      />
      <CardBody>
        <p className="text-[12.5px] text-muted-2 mb-3 max-w-xl">
          Your profile (display name, email), password change, and
          active-session controls live on the dedicated{" "}
          <a
            href="/account"
            className="text-accent hover:underline font-medium"
          >
            Account page
          </a>
          . The same surface is reachable any time from the avatar
          button in the top navigation.
        </p>
        <a
          href="/account"
          className={cn(
            "inline-flex items-center gap-1.5 px-2.5 py-1.5",
            "border border-border rounded-md text-[12.5px]",
            "hover:bg-[var(--hover)] transition-colors",
          )}
        >
          <Icon name="user" size={12} />
          Open account settings
        </a>
      </CardBody>
    </Card>
  );
}

// v1.9 UI/UX Sprint 1 (3a): PathMappingsSummaryCard is gone — path
// mappings has its own first-class section in the new Settings rail.
// The full editor (PathMappingsPanel) is mounted inline at
// /settings?section=path-mappings.
