#!/usr/bin/env bash
# Auditarr — local development installer.
#
# Sets up everything you need to hack on the codebase from a fresh
# clone:
#
#   * Python 3.12 venv at ``./.venv`` (or reuses an existing one)
#   * Backend installed in editable mode with the ``dev`` extra
#     (pytest, ruff, mypy)
#   * Frontend node_modules via ``npm install``
#   * A SQLite-backed ``.env.dev`` so you can run the API without
#     having postgres / redis on the host
#   * Frontend dist/ built once so ``app.main:app`` serves something
#     when you ``uvicorn`` it
#
# We deliberately do NOT install postgres / redis / ffmpeg on the
# host or configure systemd — that's the bare-metal installer's
# job. Dev mode targets the loop "git clone → install → uvicorn /
# npm run dev" and stops there.
#
# This script is invoked by ../install.sh (the unified entry
# point); it can also be run directly when you already know you
# want the dev path.
#
# Re-runnable: existing venv / node_modules / .env.dev are detected
# and reused.

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/../.." && pwd)"
cd "$REPO_ROOT"

# ── Pretty output ─────────────────────────────────────────────
if [[ -t 1 ]]; then
    BOLD=$'\033[1m'
    DIM=$'\033[2m'
    GREEN=$'\033[32m'
    YELLOW=$'\033[33m'
    RED=$'\033[31m'
    RESET=$'\033[0m'
else
    BOLD=""; DIM=""; GREEN=""; YELLOW=""; RED=""; RESET=""
fi

step()  { printf "${BOLD}==>${RESET} %s\n" "$1"; }
info()  { printf "    %s\n" "$1"; }
note()  { printf "    ${DIM}%s${RESET}\n" "$1"; }
ok()    { printf "    ${GREEN}✓${RESET} %s\n" "$1"; }
warn()  { printf "    ${YELLOW}!${RESET} %s\n" "$1"; }
die()   { printf "${RED}✗${RESET} %s\n" "$1" >&2; exit 1; }

cat <<'BANNER'

  ┌─────────────────────────────────┐
  │      Auditarr dev install       │
  └─────────────────────────────────┘

BANNER

# ── Resolve Python ────────────────────────────────────────────
# We need 3.12+. Prefer a pinned ``python3.12`` if present
# (apt / pyenv), then ``uv`` (which can bootstrap a portable
# 3.12), then a generic ``python3`` if it happens to be ≥3.12.
step "Resolving Python 3.12 toolchain"
PYTHON_BIN=""
for candidate in python3.12 python3.13; do
    if command -v "$candidate" >/dev/null 2>&1; then
        PYTHON_BIN="$(command -v "$candidate")"
        ok "Using $candidate at $PYTHON_BIN"
        break
    fi
done
if [[ -z "$PYTHON_BIN" ]]; then
    if command -v uv >/dev/null 2>&1; then
        info "Bootstrapping CPython 3.12 via uv (one-time download)…"
        uv python install 3.12 >/dev/null 2>&1 || true
        PYTHON_BIN="$(uv python find 3.12 2>/dev/null || true)"
        [[ -n "$PYTHON_BIN" && -x "$PYTHON_BIN" ]] || \
            die "uv couldn't provide a python3.12 binary; install one via apt / pyenv first."
        ok "uv-managed Python 3.12 at $PYTHON_BIN"
    else
        # Fall back to plain python3 only if it's 3.12+.
        if command -v python3 >/dev/null 2>&1 && \
           python3 -c "import sys; sys.exit(0 if sys.version_info >= (3, 12) else 1)" >/dev/null 2>&1; then
            PYTHON_BIN="$(command -v python3)"
            ok "Using $PYTHON_BIN ($($PYTHON_BIN --version 2>&1))"
        else
            die "Could not find Python 3.12+. Install python3.12 (apt: 'sudo apt install python3.12 python3.12-venv') or 'uv' (curl -LsSf https://astral.sh/uv/install.sh | sh) and re-run."
        fi
    fi
fi

# ── Backend venv ──────────────────────────────────────────────
step "Setting up backend venv"
if [[ -d .venv ]]; then
    note ".venv already exists — reusing it (delete the directory to rebuild)"
else
    "$PYTHON_BIN" -m venv .venv
    ok "Created .venv with $PYTHON_BIN"
fi

# pip in the venv we just made (or the existing one)
.venv/bin/python -m pip install --quiet --upgrade pip setuptools wheel
ok "pip / setuptools / wheel upgraded"

# Editable install with the dev extra. pyproject's ``[project.optional-dependencies].dev``
# carries pytest / ruff / mypy / etc.
.venv/bin/pip install --quiet -e "backend[dev]"
ok "backend installed in editable mode (with dev extras)"

# ── Frontend node_modules ─────────────────────────────────────
step "Setting up frontend"
if command -v npm >/dev/null 2>&1; then
    if [[ -d frontend/node_modules && -f frontend/node_modules/.package-lock.json ]]; then
        note "frontend/node_modules already present — skipping npm install"
    else
        ( cd frontend && npm install --no-audit --no-fund --silent )
        ok "frontend node_modules ready"
    fi
    # Build dist/ once so the FastAPI app can serve static assets
    # if the operator launches uvicorn before running vite dev.
    if [[ ! -d frontend/dist ]]; then
        ( cd frontend && npm run build --silent ) 2>&1 | sed 's/^/    /' || warn "frontend build returned non-zero; you can re-run via 'cd frontend && npm run build'."
        ok "frontend dist/ built"
    else
        note "frontend/dist already present — skipping build"
    fi
else
    warn "npm not found; frontend won't build. Install Node 22 to work on the UI."
fi

# ── .env.dev ──────────────────────────────────────────────────
step "Writing .env.dev"
if [[ -f .env.dev ]]; then
    note ".env.dev already exists — keeping (delete the file to regenerate)"
else
    SECRET_KEY="$(.venv/bin/python -c 'import secrets;print(secrets.token_urlsafe(48))')"
    cat > .env.dev <<EOF
# Auditarr development env. Sourced by your shell or by uvicorn:
#   set -a; . .env.dev; set +a; uvicorn app.main:app --reload
#
# SQLite + in-memory event bus mean no external services are
# required. Swap in postgres / redis URLs to develop against
# production-shaped infrastructure.

AUDITARR_ENV=development
AUDITARR_HOST=127.0.0.1
AUDITARR_PORT=8000
AUDITARR_LOG_LEVEL=debug

# Generated at install time. Rotate via 'python -c "import secrets;print(secrets.token_urlsafe(48))"'.
AUDITARR_SECRET_KEY=${SECRET_KEY}

# SQLite-backed dev DB. The file lives under the repo root and is
# .gitignore'd. Drop it to reset state.
AUDITARR_DATABASE_URL=sqlite+aiosqlite:///${REPO_ROOT}/dev.sqlite
AUDITARR_RUN_MIGRATIONS=1

# Redis is optional in dev — the in-memory bus + arq stub are
# enough for the inner loop. Set this to your local redis URL
# (e.g. redis://127.0.0.1:6379/0) when you need to test the
# real event bus.
AUDITARR_REDIS_URL=redis://127.0.0.1:6379/15

# WebSocket auth disabled for the dev console; re-enable when
# testing auth flows.
AUDITARR_WS_REQUIRE_AUTH=0

# Frontend dist directory built above. uvicorn serves these as
# static assets when AUDITARR_FRONTEND_DIST is set.
AUDITARR_FRONTEND_DIST=${REPO_ROOT}/frontend/dist
AUDITARR_BUILTIN_PLUGIN_DIR=${REPO_ROOT}/backend/plugins
AUDITARR_PLUGIN_DIR=${REPO_ROOT}/plugins
AUDITARR_DOCS_DIR=${REPO_ROOT}/docs
EOF
    chmod 600 .env.dev
    ok ".env.dev written (mode 600)"
fi

# ── What's next ───────────────────────────────────────────────
cat <<EOF

${GREEN}✓ Dev environment ready.${RESET}

Activate the venv:
  ${BOLD}source .venv/bin/activate${RESET}

Run the backend (auto-reload):
  ${BOLD}set -a; . .env.dev; set +a${RESET}
  ${BOLD}cd backend && uvicorn app.main:app --reload --host 127.0.0.1 --port 8000${RESET}

Run the frontend (vite hot-reload, hits the backend on :8000):
  ${BOLD}cd frontend && npm run dev${RESET}

Tests:
  ${BOLD}cd backend && .venv/bin/pytest -q${RESET}
  ${BOLD}cd frontend && npm test${RESET}

When you outgrow sqlite + the in-memory bus, edit .env.dev to
point at a real postgres + redis (the docker-compose.yml stack
will give you both in one ``docker compose up postgres redis``).

EOF
