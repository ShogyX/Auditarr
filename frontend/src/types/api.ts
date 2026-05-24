/** Shared types echoing backend schemas. */

export interface HealthStatus {
  name: string;
  healthy: boolean;
  detail?: string;
  duration_ms?: number;
}

export interface HealthResponse {
  status: "ok" | "degraded";
  version: string;
  checks: HealthStatus[];
}

export interface SystemInfo {
  name: string;
  version: string;
  env: string;
  python: string;
  platform: string;
  api_root: string;
  websocket_clients: number;
}

/**
 * Stage 5 (audit fix, Issue 11): payload of GET /system/version,
 * the lightweight probe purpose-built for the sidebar version
 * indicator. ``app_version`` is the image-stamped release version
 * — the one shown in release notes and the changelog — and is
 * what the sidebar should display. ``sdk_version`` is the
 * in-source schema version and only bumps on breaking releases.
 */
export interface SystemVersion {
  app_version: string;
  sdk_version: string;
  // Sweep follow-up — installed git commit identity. The sidebar
  // renders ``v1.9.0 (a1b2c3d)`` matching the format the Updates
  // panel already uses, so the displayed version is consistent
  // across the app. Both fields are ``null`` on source-tarball
  // installs where git metadata isn't available.
  app_commit_sha?: string | null;
  app_commit_date?: string | null;
}

export interface PluginSummary {
  id: string;
  name: string;
  version: string;
  type: string;
  capabilities: string[];
  routes: boolean;
}

export interface NavBadgeStats {
  issuesOpen?: number;
  rulesEnabled?: number;
  activeOptimizations?: number;
}
