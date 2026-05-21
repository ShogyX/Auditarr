---
id: getting-started/installation
title: Installation
category: getting-started
tags: [install, docker, setup, getting-started]
summary: Get Auditarr running on a Docker host in five minutes.
help_context: [getting-started.install]
related: [updater/overview, plugins/authoring]
---

# Installation

Auditarr ships as a Docker image (covered here) **and** as a
bare-metal installer for LXC containers and VMs. Pick the path that
matches your environment:

- **Docker** — recommended for most installs. The rest of this page.
- **Bare-metal (LXC / VM)** — for hosts where Docker isn't available
 or desired. See [getting-started/install-bare-metal](install-bare-metal).

The two paths use the same backend, worker, and frontend — they
differ only in how the runtime is packaged and supervised.

## Docker install

The recommended path is the unified `install.sh` wrapper at the repo
root: it prompts for the install type (Docker, bare-metal, or dev),
runs prerequisite checks, and delegates to the per-type installer
in `scripts/install/`. For the Docker path it walks you through
prerequisites, secrets, the first admin user, library mounts, and
starting the stack.

> **v1.10 layout.** `install.sh` is the single entry point. The
> per-type installers — `install-docker.sh`, `install-bare-metal.sh`,
> `install-dev.sh` — moved into `scripts/install/`. You can still
> invoke them directly if you want, but `install.sh --type docker`
> is the recommended call shape.

If you'd rather configure everything by hand, the **Manual setup**
section below describes what the installer is doing under the hood.

## Requirements

- Linux host with **Docker Engine ≥ 24** and the **`docker compose` v2
 plugin**. Docker Desktop on macOS or Windows also works for kicking
 the tires; for real deployments use a Linux host with persistent
 storage.
- 1 GB RAM free (Postgres + Redis + the app together use ~600 MB at
 rest, with headroom for scans).
- `openssl` and `python3` available on the host (the installer uses
 them for key generation and `.env` rewriting).
- Outbound network access for the initial image pull. After install,
 Auditarr only reaches out to the update feed and (optionally) the
 plugin gallery.

## Quick install

```bash
# Clone the repo (or extract the release tarball), then:
cd Auditarr
./install.sh --type docker
# or interactively, just:
#   ./install.sh
```

The script will:

1. Verify Docker and the compose plugin.
2. Generate a 32-byte hex `secret_key` via `openssl rand -hex 32`.
3. Prompt for the first admin username, email, and password
 (≥16 chars, confirmed twice).
4. Prompt for any host paths you want mounted as libraries (read-only).
5. Write `.env` (mode 600) from `.env.example`.
6. Optionally write a `docker-compose.override.yml` with your library
 mounts.
7. Run `docker compose pull && docker compose up -d`.
8. Optionally start the `worker` profile.

After it finishes, open `http://localhost:8000` and sign in.

The installer is idempotent. Re-running it detects an existing `.env`
and offers to back it up before rewriting — useful when you want to
rotate the secret key or change the admin credentials.

## Compose stack at a glance

```
┌──────────┐ ┌──────────┐ ┌──────────┐
│ app │───▶│ postgres │ │ redis │
│ (FastAPI)│ │ :5432 │ │ :6379 │
└────┬─────┘ └──────────┘ └────┬─────┘
 │ │
 │ │
 ▼ ▼
┌──────────┐ ┌──────────┐
│ worker │ │ worker │
│ (ARQ) │◀───────────────────│ schedules│
└──────────┘ └──────────┘
```

- **`app`** — FastAPI + the SPA, exposed on port 8000.
- **`postgres`** — primary data store. The default volume is
 `auditarr_pg_data`.
- **`redis`** — ARQ job queue + ephemeral cache.
- **`worker`** — the background worker profile. Start with
 `docker compose --profile worker up -d`. Optional but recommended:
 without it, scheduled jobs, optimization runs, and the housekeeping
 trim won't fire.

## Configuration reference

All configuration lives in `.env`. Keys not in this list are documented
in `.env.example`.

| Key | Purpose | Default |
|-----|---------|---------|
| `AUDITARR_SECRET_KEY` | Signing key for JWTs and AES-GCM. **Must be ≥16 chars.** Rotating this invalidates every refresh token. | (no default; required) |
| `AUDITARR_DATABASE_URL` | SQLAlchemy URL. The compose file points at the bundled Postgres. | `postgresql+asyncpg://...` |
| `AUDITARR_REDIS_URL` | ARQ queue + cache backend. | `redis://redis:6379/0` |
| `AUDITARR_BOOTSTRAP_ADMIN_USERNAME` | Username for the first admin user, created on initial boot. | unset |
| `AUDITARR_BOOTSTRAP_ADMIN_EMAIL` | Email for the first admin user. | `<username>@auditarr.local` |
| `AUDITARR_BOOTSTRAP_ADMIN_PASSWORD` | Password for the first admin user. | unset |
| `AUDITARR_UPDATE_FEED_URL` | Where the updater polls for new releases. | GitHub Releases |
| `AUDITARR_UPDATE_CHECK_INTERVAL_MINUTES` | How often the worker polls the feed. | `60` |
| `AUDITARR_PLUGIN_GALLERY_URL` | Manifest listing community plugins. Empty disables the UI. | GitHub raw |
| `AUDITARR_HOUSEKEEPING_DELIVERY_RETENTION_DAYS` | Trim window for `notification_deliveries`. `0` disables. | `30` |
| `AUDITARR_HOUSEKEEPING_UPDATE_CHECK_RETENTION_DAYS` | Trim window for `update_checks`. | `90` |
| `AUDITARR_HOUSEKEEPING_RULE_EVALUATION_RETENTION_DAYS` | Trim window for `rule_evaluations`. `0` = kept indefinitely. | `0` |
| `AUDITARR_HOUSEKEEPING_JOB_RUN_RETENTION_DAYS` | Trim window for `job_runs`. | `60` |
| `AUDITARR_AUTH_RATE_LIMIT_ATTEMPTS` | Max auth attempts per IP per window. `0` disables. | `10` |
| `AUDITARR_AUTH_RATE_LIMIT_WINDOW_SECONDS` | Sliding-window length for the rate limiter. | `300` |
| `AUDITARR_PLUGIN_DIR` | Where user plugins are loaded from. | `./plugins` |
| `AUDITARR_ENV` | `production`, `staging`, or `development`. Controls HSTS + dev features. | `production` |

The installer doesn't ask for every key — most are fine at their
defaults. Tweak `.env` directly if you need to.

## Library mounts

Auditarr reads your media library through a read-only bind mount.

If you ran the installer and added paths, they're already in
`docker-compose.override.yml`:

```yaml
services:
 app:
 volumes:
 - /srv/media/movies:/mnt/library-1:ro
 - /srv/media/tv:/mnt/library-2:ro
```

In the UI, **Settings → Libraries → Add** points each library at the
*container* path (e.g. `/mnt/library-1`), not the host path. Read-only
is recommended; Auditarr never needs to write to your library.

## Updates

Docker installs update by hand from the host — Auditarr can't
recreate its own container without mounting the Docker socket, and
that gives the container full control over the host's daemon. The
**Updates** panel in the UI shows the exact command set you need to
run, plus a Copy button; the in-container Apply flow is disabled
in Docker mode and `POST /api/v1/updater/apply` returns 409.

The canonical update sequence (the same string the API returns via
`manual_apply_command`):

```bash
# In the directory containing your docker-compose.yml:
cd /path/to/auditarr
git pull origin main          # or: git fetch && git checkout v<new-version>
docker compose pull
docker compose up -d --force-recreate
docker compose ps             # confirm app + worker are 'running'
```

If you originally cloned from a fork or non-default branch,
substitute the URL or branch accordingly. Database migrations run
automatically on container start; the migration chain is
forward-only, so back up your Postgres volume before upgrading
across major versions.

## Manual setup

If you'd rather not use `install.sh --type docker`:

```bash
# 1. Generate a secret key
openssl rand -hex 32

# 2. Copy and edit .env
cp .env.example .env
$EDITOR .env

# 3. Set bootstrap admin env vars in .env
# AUDITARR_BOOTSTRAP_ADMIN_USERNAME=admin
# AUDITARR_BOOTSTRAP_ADMIN_EMAIL=admin@yourdomain.example
# AUDITARR_BOOTSTRAP_ADMIN_PASSWORD=...

# 4. Add library mounts to docker-compose.override.yml if you want any

# 5. Bring it up
docker compose pull
docker compose up -d
docker compose --profile worker up -d
```

## Troubleshooting

**The first boot says "no users exist and bootstrap env vars are
unset".** Set `AUDITARR_BOOTSTRAP_ADMIN_USERNAME`, `_EMAIL`, and
`_PASSWORD` in `.env`, then restart: `docker compose restart app`.

**`secret_key must be at least 16 characters`.** Regenerate with
`openssl rand -hex 32` and replace the value in `.env`. Then restart.

**The worker isn't picking up jobs.** Make sure you started the
worker profile:

```bash
docker compose --profile worker ps
docker compose --profile worker up -d
```

Without the worker, schedules, optimization jobs, the update feed
check, and housekeeping all sit idle.

**Rate limiting locked me out.** The default is 10 attempts per
5-minute window per client IP. Wait it out or set
`AUDITARR_AUTH_RATE_LIMIT_ATTEMPTS=0` in `.env` temporarily.

**I rotated `AUDITARR_SECRET_KEY` and everyone got logged out.**
Expected. The key signs JWTs and encrypts integration secrets; rotating
it invalidates existing tokens and renders existing encrypted secrets
unreadable. Either avoid rotating, or rotate during a planned outage
and accept re-entering integration credentials.

## Upgrading

See the **Updates** section above. The full reference (rollback
flow, endpoint surface, mirror configuration) is in
[`docs/updater/overview.md`](../updater/overview.md).

## What's NOT in v1.0

- **TLS termination.** Put a reverse proxy (Caddy, nginx, Traefik) in
 front of port 8000.
- **Multi-tenant.** One Auditarr instance serves one operator team.
- **Native (non-Docker) packaging.** The compose stack is the only
 supported installation path.
- **High availability.** Single instance, single Postgres. Use volume
 backups; Auditarr is not designed for active-active.
