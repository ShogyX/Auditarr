import { useMemo, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";

import { PageHeader } from "@/components/shell/PageHeader";
import { ErrorBoundary } from "@/components/shell/ErrorBoundary";
import { Card, CardBody, CardHead } from "@/components/ui/Card";
import { Icon, type IconName } from "@/components/ui/Icon";
import { LoadingState } from "@/components/ui/States";
import { useHelpKey } from "@/hooks/useHelpKey";
import { useSystemConfig, type SystemConfig } from "@/hooks/useSystem";
import { cn } from "@/lib/cn";

import { HousekeepingActionsCard } from "./HousekeepingActionsCard";
import { RuntimeSettingsPanel } from "./RuntimeSettingsPanel";
import { SystemMaintenanceCard } from "./SystemMaintenanceCard";
import { ProactivePanel } from "./ProactivePanel";
import { TagsPanel } from "./TagsPanel";
import { UpdaterPanel } from "@/features/help/UpdaterPanel";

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
// Stage 25 — sections trimmed:
//   * libraries → moved to /libraries (own top-level route)
//   * path-mappings → lives inside Integrations tiles only
//   * secrets, virustotal → removed (per-tile now / legacy)
//   * dashboard → promoted out of Runtime as its own Workspace section
//   * updates → added (the standalone Changelog page is being retired)
type SettingsSectionKey =
  | "dashboard"
  | "proactive"
  | "tags"
  | "runtime"
  | "system-info"
  | "housekeeping"
  | "updates"
  | "account-security"
  | "audit-log";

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
  { key: "dashboard", label: "Dashboard", group: "workspace", icon: "dashboard" },
  { key: "proactive", label: "Proactive engine", group: "workspace", icon: "rules" },
  { key: "tags", label: "Tags", group: "workspace", icon: "rules" },
  { key: "runtime", label: "Runtime", group: "server", icon: "settings" },
  { key: "system-info", label: "System info", group: "server", icon: "server" },
  { key: "housekeeping", label: "Housekeeping", group: "server", icon: "trash" },
  { key: "updates", label: "Updates", group: "server", icon: "download" },
  { key: "account-security", label: "Account & sessions", group: "security", icon: "user" },
  {
    key: "audit-log",
    label: "Audit log",
    group: "security",
    icon: "clock",
    href: "/settings/audit",
  },
];

const DEFAULT_SECTION: SettingsSectionKey = "dashboard";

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
            {section === "dashboard" ? (
              <RuntimeSettingsPanel categoryFilter="dashboard" />
            ) : null}
            {section === "runtime" ? (
              <RuntimeSettingsPanel
                // Stage 31 — ``scanner`` is library-relevant and now
                // lives on /libraries. Stage 25 already filtered out
                // ``integrations`` (per-tile) and ``dashboard``
                // (Workspace section).
                hideCategories={["integrations", "dashboard", "scanner"]}
              />
            ) : null}
            {section === "system-info" ? <SystemConfigCards /> : null}
            {section === "housekeeping" ? (
              <div className="settings-housekeeping flex flex-col gap-4">
                <HousekeepingActionsCard />
                <SystemMaintenanceCard />
                <RuntimeSettingsPanel categoryFilter="housekeeping" />
              </div>
            ) : null}
            {section === "tags" ? <TagsPanel /> : null}
            {section === "updates" ? (
              <ErrorBoundary>
                <UpdaterPanel />
              </ErrorBoundary>
            ) : null}
            {section === "account-security" ? (
              <AccountSecurityCard />
            ) : null}
            {section === "proactive" ? <ProactivePanel /> : null}
          </div>
        </div>
      </div>
    </>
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
