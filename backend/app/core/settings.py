"""Application settings.

Configuration precedence (lowest -> highest):
  1. hardcoded defaults (this module)
  2. config files (none in stage 1)
  3. environment variables (prefix ``AUDITARR_``)
  4. database overrides (stage 2+)
  5. runtime overrides (stage 2+)
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Annotated, Literal

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict


def _default_app_version() -> str:
    """Read ``app.__version__`` at call time so the Settings default
    tracks the package version automatically. Falls back to
    ``"0.0.0-dev"`` if the import fails (e.g. settings imported from
    a context where ``app`` isn't on the path yet — shouldn't happen
    in production but is friendly to tests).
    """
    try:
        from app import __version__

        return __version__
    except ImportError:
        return "0.0.0-dev"


def _default_app_commit_sha() -> str:
    """Resolve at call time so the test suite can monkeypatch
    ``app.__commit__`` between cases. Returns ``"unknown"`` when the
    package is imported from a non-git source tree and no
    ``AUDITARR_COMMIT_SHA`` env var was set — the updater treats
    "unknown" the same way it treats the ``0.0.0-dev`` version
    sentinel: always surface as "update available"."""
    try:
        from app import __commit__

        return __commit__ or "unknown"
    except ImportError:
        return "unknown"


def _default_app_commit_date() -> str:
    """ISO-8601 timestamp of the installed commit, or empty string
    when unknown. Stored as a string in Settings so the env-var
    override path (``AUDITARR_APP_COMMIT_DATE``) doesn't need a
    custom parser."""
    try:
        from app import __commit_date__

        return __commit_date__.isoformat() if __commit_date__ else ""
    except ImportError:
        return ""


# Sentinel default for ``Settings.secret_key``. Production startup
# refuses to boot if the actual config still equals this — set
# ``AUDITARR_SECRET_KEY`` explicitly.
_DEFAULT_DEV_SECRET_KEY = "dev-insecure-change-me"  # noqa: S105


class Settings(BaseSettings):
    """Top-level Auditarr configuration."""

    model_config = SettingsConfigDict(
        env_prefix="AUDITARR_",
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # ── App ────────────────────────────────────────────────────
    env: Literal["development", "staging", "production", "test"] = "development"
    debug: bool = False
    host: str = "0.0.0.0"
    port: int = 8000
    api_prefix: str = "/api"
    api_version: str = "v1"

    # ── Logging ────────────────────────────────────────────────
    log_level: Literal["debug", "info", "warning", "error", "critical"] = "info"
    log_format: Literal["console", "json"] = "console"

    # ── Security ───────────────────────────────────────────────
    # The default below is used ONLY in dev / tests. Production
    # deploys MUST set ``AUDITARR_SECRET_KEY`` — the post-validation
    # check :meth:`_reject_default_secret_in_production` refuses to
    # boot with the default when ``env="production"``. This key
    # signs every JWT AND derives the AES-GCM key for integration
    # secrets, so an unchanged default is a full credential
    # compromise.
    secret_key: str = Field(
        default=_DEFAULT_DEV_SECRET_KEY,
        min_length=16,
    )
    jwt_algorithm: str = "HS256"
    access_token_ttl_minutes: int = 30
    refresh_token_ttl_days: int = 14
    allowed_origins: Annotated[list[str], NoDecode] = Field(
        default_factory=lambda: ["http://localhost:5173", "http://127.0.0.1:5173"]
    )

    # ── Database ───────────────────────────────────────────────
    database_url: str = "postgresql+asyncpg://auditarr:auditarr@localhost:5432/auditarr"
    database_pool_size: int = 10
    database_max_overflow: int = 20
    # Recycle pooled connections after this many seconds of inactivity.
    # (Stage 1 / L3) Without this, Postgres connections idle past the
    # server-side ``idle_in_transaction_session_timeout`` (or a TCP
    # keepalive ceiling on a NAT) come back stale and the next request
    # blows up with "connection has been closed". 30 minutes is the
    # SQLAlchemy-recommended default. Setting <=0 disables recycling.
    database_pool_recycle: int = 1800
    database_echo: bool = False

    # ── Redis / queue ──────────────────────────────────────────
    redis_url: str = "redis://localhost:6379/0"
    queue_name: str = "auditarr:queue"

    # ── Paths ──────────────────────────────────────────────────
    data_dir: Path = Path("./data")
    # v1.9.x — separate "state" directory for runtime state that
    # is shared between the API server and host-side helper scripts
    # (notably the bare-metal update watcher). On bare-metal installs
    # the installer sets ``AUDITARR_STATE_DIR=/var/lib/auditarr`` and
    # both sides agree. Defaults to the same value as ``data_dir`` for
    # back-compat with Docker installs that don't separate the two.
    state_dir: Path = Path("./data")
    plugin_dir: Path = Path("./plugins")
    builtin_plugin_dir: Path = Path("./plugins")
    docs_dir: Path = Path("./docs")
    frontend_dist: Path | None = None

    # ── Bootstrap admin (first-boot account) ───────────────────
    # When set AND no users exist yet, ``app.security.bootstrap``
    # creates an admin account during the API lifespan so operators
    # never get locked out of a fresh install. Read here (via the
    # Settings layer) so values in ``backend/.env`` work the same
    # as shell environment variables — previously these were only
    # read via ``os.environ`` which silently ignored ``.env``.
    bootstrap_admin_username: str = ""
    bootstrap_admin_password: str = ""
    bootstrap_admin_email: str = ""

    @field_validator("frontend_dist", mode="before")
    @classmethod
    def _coerce_blank_frontend_dist(cls, v: object) -> object:
        # ``AUDITARR_FRONTEND_DIST=`` in a .env file would otherwise
        # coerce to ``Path('.')`` (the cwd), which always ``.exists()``
        # — the SPA mount then swallows ``GET /`` and other routes the
        # backend would otherwise serve. Treat blank as "not set".
        if isinstance(v, str) and v.strip() == "":
            return None
        return v

    # ── Updater (Stage 11) ─────────────────────────────────────
    # The version this build identifies as. v1.8.1: defaults to the
    # ``app.__version__`` constant so we don't drift — pre-1.8.1 the
    # default was a hardcoded "1.6.0" that every release forgot to
    # bump, with the result that the updater always reported "update
    # available" for any newer feed value AND wrote a stale
    # ``from_version`` into the apply sentinel.
    #
    # Operators can still override via AUDITARR_APP_VERSION if their
    # deployment tooling needs a different value (e.g. ``rc-<git-sha>``
    # for staging environments).
    app_version: str = Field(default_factory=_default_app_version)
    # v1.9.x — the updater now tracks the latest commit on the
    # configured branch instead of the latest release tag, so
    # contributors and self-hosters notice fixes the moment they land
    # on ``main`` rather than waiting for the next tag. These two
    # fields identify the *installed* commit; the feed identifies the
    # *upstream* commit. They default to whatever
    # :mod:`app` resolved at import time (env vars first, then
    # ``git rev-parse HEAD``, then ``"unknown"``).
    app_commit_sha: str = Field(default_factory=_default_app_commit_sha)
    app_commit_date: str = Field(default_factory=_default_app_commit_date)
    # Where the updater pulls upstream metadata from. v1.9.x default
    # points at the GitHub *commits* API for the ``main`` branch (any
    # newer commit triggers "update available"). Operators who prefer
    # release-tag cadence can swap back to
    # ``.../releases/latest`` — the feed module accepts both shapes,
    # plus a generic ``{"version": "..."}`` shape for private mirrors.
    update_feed_url: str = (
        "https://api.github.com/repos/ShogyX/Auditarr/commits/main"
    )
    # Polling interval for the cron tick that checks the feed.
    update_check_interval_minutes: int = 60
    # Where the host-side helper (Docker: docker/updater/auditarr-update.sh;
    # bare-metal: updater/auditarr-update-bare-metal.sh) watches for the
    # apply request file the API writes when the operator clicks "Apply
    # update" in the UI. Defaults to ``None``; the after-validator below
    # derives ``<state_dir>/updater/apply.request`` (and the parallel
    # status path) so the API and the watcher agree without either side
    # needing to know the other's absolute path. Operators can still
    # override either path explicitly via the corresponding env var.
    #
    # The previous hard-coded ``./data/updater/apply.request`` default
    # produced silent breakage on bare-metal installs: the API server's
    # WorkingDirectory was ``/opt/auditarr/backend`` so the sentinel
    # landed at ``/opt/auditarr/backend/data/updater/apply.request``
    # while the watcher polled ``/var/lib/auditarr/updater/apply.request``.
    # Every apply hit the 15-minute reaper with "host helper never
    # reported back".
    update_apply_sentinel: Path | None = None
    update_apply_status_path: Path | None = None
    # Stage 19: which install environment we're running under, so the
    # backend can return appropriate copy and the appropriate helper
    # script knows it should respond to apply requests.
    #
    # Values:
    #   "auto"        — detect on every check (default)
    #   "docker"      — Docker / docker-compose; host-side helper is
    #                   docker/updater/auditarr-update.sh
    #   "bare-metal"  — systemd + native postgres + redis; host-side
    #                   helper is updater/auditarr-update-bare-metal.sh
    #   "unmanaged"   — apply is disabled. UI shows "check for updates"
    #                   only. For installs the operator wants to manage
    #                   by hand (e.g. running under ansible).
    update_install_mode: str = "auto"
    # v1.9 Stage 1.2 — how long an update apply may sit in
    # ``requested`` or ``running`` before the reaper considers it
    # stale and force-marks it ``failed``. The host helper writes
    # status transitions at the end of the apply, so a healthy run
    # is typically tens of seconds to a few minutes.
    #
    # v1.9.1 Stage 1.6 — dropped from 30 min to 15 min. The
    # installer-driven flow has its own ``AUDITARR_APPLY_DEADLINE_SECONDS``
    # hard ceiling (1800s) inside the watcher, and shaving the DB-side
    # reaper window means an operator who clicks Apply and watches the
    # UI doesn't wait 30 min to see a wedged apply get cleared.
    update_apply_timeout_seconds: int = 900

    # ── Plugin gallery (Stage 12) ──────────────────────────────
    # JSON manifest URL listing community plugins. Default points at
    # the project's gallery; operators on air-gapped networks set this
    # to an internal mirror. Setting to an empty string disables the
    # gallery UI.
    plugin_gallery_url: str = (
        "https://raw.githubusercontent.com/auditarr/plugins/main/gallery.json"
    )

    # ── Housekeeping (Stage 13) ────────────────────────────────
    # Retention windows for noisy audit tables. 0 disables the trim
    # (useful for development; in production a value <90 days is fine
    # for most home-lab volumes).
    housekeeping_delivery_retention_days: int = 30
    housekeeping_update_check_retention_days: int = 90
    housekeeping_rule_evaluation_retention_days: int = 0  # kept indefinitely
    housekeeping_job_run_retention_days: int = 60
    # v1.9.x — Updates panel's recent-applies list. The default is
    # the same 90 days as update_checks; pre-fix-chain failed applies
    # (e.g. the triple-printed URL bug) lingered visibly otherwise
    # because nothing aged them out.
    housekeeping_update_apply_retention_days: int = 90

    # ── Rate limiting (Stage 13) ───────────────────────────────
    # Sliding-window rate limit on auth endpoints. The default — 10
    # attempts per 5 minutes per IP — is permissive enough not to lock
    # out a fat-fingered operator but tight enough to slow a brute
    # forcer to ~3000 guesses/day, which is useless against argon2id.
    auth_rate_limit_attempts: int = 10
    auth_rate_limit_window_seconds: int = 300

    # IPs (or comma-separated string in env) of reverse proxies we
    # trust to set ``X-Forwarded-For``. Default contains the loopback
    # interface only — the bare-metal installer ships nginx on
    # 127.0.0.1 in front of gunicorn, so this default makes the
    # rate limiter see real client IPs out of the box. Behind any
    # OTHER proxy (Cloudflare, AWS ALB, etc.) the operator must add
    # the proxy IP to this list or the rate limiter will count every
    # request against the proxy's IP.
    trusted_proxies: Annotated[list[str], NoDecode] = Field(
        default_factory=lambda: ["127.0.0.1", "::1"]
    )

    # ── WebSocket auth (Stage 14) ─────────────────────────────
    # Require a valid access JWT in the ``?token=`` query parameter on
    # WebSocket upgrades. Default True. Tests that don't care about WS
    # auth can override to False.
    ws_require_auth: bool = True

    # ── Scanner tunables (Stage 21) ───────────────────────────
    # Per-file ffprobe timeout. ffprobe occasionally hangs on
    # malformed or DRM-tied containers; this is the hard ceiling.
    scanner_ffprobe_timeout_seconds: int = 30
    # Number of parallel files the scanner can process. Higher
    # values utilize more CPU + IO; values above 8 rarely pay off
    # on consumer storage and risk blowing the FD limit.
    scanner_worker_concurrency: int = 4
    # Skip files larger than this. Defaults to 50 GB which covers
    # remuxes; raise it for archival 8K masters.
    scanner_max_file_size_mb: int = 51200
    # v1.11 — extensions the background hash worker auto-hashes for
    # VT lookup. CSV, no leading dots. ``unknown``-category files are
    # always eligible regardless of this list.
    hash_auto_extensions: str = (
        "exe,dll,scr,com,msi,msu,msp,"
        "bat,cmd,ps1,psm1,vbs,vbe,wsf,wsh,hta,"
        "sh,bash,zsh,ksh,fish,csh,"
        "elf,bin,out,run,appimage,"
        "app,dmg,pkg,command,"
        "deb,rpm,snap,flatpak,"
        "jar,war,ear,apk,ipa,xpi,crx,"
        "py,pyc,pyw,pyo,pyz,rb,pl,lua,"
        "zip,rar,7z,tar,gz,bz2,xz,tgz,tbz2,tlz,"
        "iso,img,cab,"
        "docm,dotm,xlsm,xltm,pptm,potm,ppam,xlam,"
        "swf,jnlp,scf,url,lnk,reg"
    )
    # v1.11 — operator pause flag for the background hash worker.
    # When True the tick exits immediately. Pairs with the run-now
    # endpoint so operators can clear a backlog on demand without
    # leaving the worker enabled.
    hash_worker_paused: bool = False

    # ── Webhook notification tunables (Stage 21) ──────────────
    # Default HTTP timeout when delivering a webhook notification.
    # Per-channel overrides take precedence; this is the fallback.
    notifications_webhook_default_timeout_seconds: int = 10
    # How many times we retry a webhook before giving up. Each
    # retry waits with exponential backoff (1s, 2s, 4s, ...).
    notifications_webhook_max_retries: int = 3

    # ── Dashboard tunables (Stage 4) ──────────────────────────
    # Minimum severity that counts as an "open issue" on the
    # dashboard tile and sidebar badge. Default ``warn`` means
    # ``ok`` and ``info`` files do NOT inflate the issues-open
    # counter — operators reported that informational rows being
    # counted as issues drowned out the real signal. Threshold is
    # a label that maps to the standard severity rank scale
    # (ok=10, info=20, warn=40, high=60, error=80, crit=100);
    # the dashboard service compares ``severity_rank >= threshold_rank``.
    dashboard_issue_min_severity: str = "warn"

    # ── VirusTotal integration (Stage 21) ─────────────────────
    # Enable the VirusTotal integration. The API key is stored as
    # an encrypted secret (key="virustotal_api_key"), not here.
    # When this is False the integration is fully disabled regardless
    # of the API key state.
    virustotal_enabled: bool = False
    # Submit new files for scanning when they're first imported.
    # When False, files only get scanned if explicitly requested
    # via the API.
    virustotal_scan_on_import: bool = False
    # Rescan a file's hash if the last verdict is older than this.
    # 0 disables rescanning. Long values match VirusTotal's free
    # tier where verdicts are rarely revised.
    virustotal_rescan_interval_days: int = 30
    # Hard cap on daily submissions. VirusTotal's free tier is
    # 500/day; we default well below that so the operator can run
    # other tools against the same account.
    virustotal_daily_quota: int = 250

    # ── Optimization (Stage 07 v1.7) ──────────────────────────
    # Master switch for the in-process ffmpeg worker. When False,
    # the worker fails any item whose profile has
    # ``routing_target='in_process'`` with a clear error. Profiles
    # routed to plex/jellyfin/tdarr are unaffected. Override-able
    # at runtime via the runtime-settings API.
    optimization_in_process_runner_enabled: bool = True
    # Stage 08 (v1.7): operator-controlled dismissal of the
    # "no hardware acceleration detected" banner. False by default
    # (banner shows). The dashboard reads this; the startup probe
    # writes nothing to it.
    optimization_hwaccel_warning_acknowledged: bool = False
    # Stage 35 (v1.10): operator-controlled global pause for the
    # optimization worker. When True, ``OptimizationWorker.run_one``
    # returns ``idle`` without claiming an item, so queued work
    # stays queued and any scheduled run-next job becomes a noop.
    # Toggleable from the Optimization page header — the "Pause
    # worker" / "Resume worker" button writes this flag via the
    # runtime-settings API. Default False (worker runs normally).
    optimization_worker_paused: bool = False

    # ── Stage 9.5.7 (OP-8 / OP-9) — Language preferences ───────
    # Operator-configurable list of ISO language codes (3-letter
    # ISO 639-2 preferred — ``eng``, ``fra``, etc — matches what
    # ffprobe + most container metadata emits). Used by two
    # dashboard surfaces:
    #
    #   * Foreign audio without preferred subs: counts media files
    #     whose primary audio track's language is NOT in
    #     ``preferred_audio_languages`` AND that carry no subtitle
    #     track in any of ``preferred_subtitle_languages``.
    #
    #   * Anything in the rules engine can also key off these
    #     (operators can build their own "warn when not in
    #     preferred lang" rule).
    #
    # Empty list disables the check. Defaults match the
    # English-speaking majority of the operator base; non-English
    # operators override via the Settings → Workspace tab.
    preferred_audio_languages: Annotated[list[str], NoDecode] = Field(
        default_factory=lambda: ["eng"]
    )
    preferred_subtitle_languages: Annotated[list[str], NoDecode] = Field(
        default_factory=lambda: ["eng"]
    )

    # v1.10 sweep — which client(s) the rule engine targets when a
    # rule's severity depends on the playback client. Catalog rules
    # imported from the rules spreadsheet have separate Plex and
    # Jellyfin severities for some shapes (Opus, ASS subs, EAC3,
    # WebM, …); those ship as two scoped builtins and the rule
    # engine filters by this setting at load time. ``"both"`` keeps
    # every scoped rule active (operators running both servers see
    # the worst case); ``"plex"`` / ``"jellyfin"`` drop the
    # opposite scope.
    rules_client_target: Literal["plex", "jellyfin", "both"] = "both"

    @field_validator(
        "preferred_audio_languages",
        "preferred_subtitle_languages",
        mode="before",
    )
    @classmethod
    def _split_language_list(cls, v: object) -> object:
        if isinstance(v, str):
            return [s.strip().lower() for s in v.split(",") if s.strip()]
        if isinstance(v, list):
            return [str(s).strip().lower() for s in v if str(s).strip()]
        return v

    @field_validator("allowed_origins", mode="before")
    @classmethod
    def _split_origins(cls, v: object) -> object:
        if isinstance(v, str):
            return [origin.strip() for origin in v.split(",") if origin.strip()]
        return v

    @field_validator("trusted_proxies", mode="before")
    @classmethod
    def _split_trusted_proxies(cls, v: object) -> object:
        if isinstance(v, str):
            return [ip.strip() for ip in v.split(",") if ip.strip()]
        return v

    @field_validator("allowed_origins", mode="after")
    @classmethod
    def _reject_wildcard_origin_with_credentials(
        cls, v: list[str]
    ) -> list[str]:
        """Reject ``*`` in ``allowed_origins``. Auditarr's CORS
        middleware ships ``allow_credentials=True`` and the browser
        forbids credentialed requests against a wildcard origin —
        accepting ``*`` here would silently break the API for every
        cross-origin client AND leak the cookie-bearing surface to
        any caller that doesn't honor the spec. Operators who
        genuinely want open CORS should disable credentials in
        middleware first."""
        for entry in v:
            if "*" in entry:
                raise ValueError(
                    "AUDITARR_ALLOWED_ORIGINS cannot contain '*' — "
                    "CORS allow_credentials=True forbids wildcard "
                    "origins. List each origin explicitly."
                )
        return v

    # Consolidated audit follow-up: be lenient about case for the
    # Literal-typed string fields. pydantic_settings is strict about
    # Literals — a raw ``AUDITARR_LOG_LEVEL=INFO`` env var would be
    # rejected because the Literal only lists lowercase values. Most
    # operators (and the install script's first iteration) write
    # uppercase log levels by convention from the Python stdlib's
    # ``logging`` module; lowercasing here keeps both forms valid
    # without widening the Literal's accepted value set.
    @field_validator("log_level", "log_format", "env", mode="before")
    @classmethod
    def _lowercase_literal(cls, v: object) -> object:
        if isinstance(v, str):
            return v.lower()
        return v

    @field_validator(
        "data_dir",
        "state_dir",
        "plugin_dir",
        "builtin_plugin_dir",
        "docs_dir",
        "update_apply_sentinel",
        "update_apply_status_path",
        mode="after",
    )
    @classmethod
    def _resolve_path(cls, v: Path | None) -> Path | None:
        # ``update_apply_sentinel`` / ``update_apply_status_path`` default
        # to None and are filled in by the after-model-validator below
        # using ``state_dir`` — preserve None through the field-level
        # validator so the model-level validator can see it.
        if v is None:
            return None
        return v.expanduser().resolve()

    @model_validator(mode="after")
    def _reject_default_secret_in_production(self) -> "Settings":
        """Refuse to boot in production with the dev-default
        secret key.

        This key signs every JWT AND derives the AES-GCM key for
        integration secrets — leaving the placeholder in place is
        a full credential compromise. The check fires for
        ``env="production"``; ``staging`` is warned at startup but
        allowed (covered by the logging-config layer); dev/test
        keep the default to avoid forcing tests to mint a key.
        """
        if (
            self.env == "production"
            and self.secret_key == _DEFAULT_DEV_SECRET_KEY
        ):
            raise ValueError(
                "AUDITARR_SECRET_KEY is unset (the dev-default value "
                "is in use). Set a strong random value before booting "
                "in production — this key signs JWTs and derives the "
                "encryption key for integration secrets."
            )
        return self

    @model_validator(mode="after")
    def _derive_updater_sentinel_paths(self) -> "Settings":
        """Default the apply-request and apply-status sentinel paths
        to ``<state_dir>/updater/...`` when the operator hasn't set
        them explicitly.

        This is the bare-metal vs Docker reconciliation: the API and
        the host-side update helper agree on the sentinel location
        whenever they share ``state_dir`` (set via
        ``AUDITARR_STATE_DIR`` on bare-metal, defaults to ``./data``
        in Docker where both sides see the same in-container path).

        Operators who pinned ``AUDITARR_UPDATE_APPLY_SENTINEL`` /
        ``AUDITARR_UPDATE_APPLY_STATUS_PATH`` explicitly keep that
        value; the after-validator only fills the None slot.
        """
        if self.update_apply_sentinel is None:
            self.update_apply_sentinel = (
                (self.state_dir / "updater" / "apply.request")
                .expanduser()
                .resolve()
            )
        if self.update_apply_status_path is None:
            self.update_apply_status_path = (
                (self.state_dir / "updater" / "apply.status")
                .expanduser()
                .resolve()
            )
        return self

    @property
    def plugin_directories(self) -> list[Path]:
        """All directories the plugin loader should scan, deduped + ordered.

        Built-in plugins (shipped in the image) are scanned first so that
        user-supplied plugins on a mounted volume cannot accidentally shadow
        the canonical reference plugins by id collision.
        """
        seen: set[Path] = set()
        ordered: list[Path] = []
        for path in (self.builtin_plugin_dir, self.plugin_dir):
            if path in seen:
                continue
            seen.add(path)
            ordered.append(path)
        return ordered

    # ── Derived properties ─────────────────────────────────────
    @property
    def is_production(self) -> bool:
        return self.env == "production"

    @property
    def is_sqlite(self) -> bool:
        return self.database_url.startswith("sqlite")

    @property
    def api_root(self) -> str:
        return f"{self.api_prefix}/{self.api_version}"


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return the cached settings instance."""
    return Settings()
