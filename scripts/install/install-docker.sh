#!/usr/bin/env bash
# Auditarr Docker installer.
#
# Use this script when you want Auditarr to run inside Docker.
# For bare-metal (LXC / VM / no Docker), use ./install-bare-metal.sh
# instead.
#
# Walks a new operator through:
#   1. Verifying docker + docker compose are installed
#   2. Generating a strong secret key
#   3. Prompting for first admin credentials
#   4. Prompting for library bind-mount paths
#   5. Writing .env from .env.example
#   6. Bringing up the stack
#
# Idempotent: re-running it detects an existing .env and offers to
# rewrite or keep it.

set -euo pipefail

# Resolve to the repo root — ``docker-compose.yml`` lives there.
# v1.10+ moved this script to ``scripts/install/install-docker.sh``
# under the unified ``install.sh`` wrapper, so we walk up two levels
# when the parent layout matches. Falls back to the script's own
# directory for legacy tarballs that still ship the installer at the
# root.
_THIS_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
if [[ -f "$_THIS_DIR/../../docker-compose.yml" ]]; then
    SCRIPT_DIR="$(cd "$_THIS_DIR/../.." && pwd)"
elif [[ -f "$_THIS_DIR/docker-compose.yml" ]]; then
    SCRIPT_DIR="$_THIS_DIR"
else
    printf "✗ ERROR: docker-compose.yml not found near %s.\n" "$_THIS_DIR" >&2
    printf "  Run install-docker.sh from the repo root (or via ./install.sh).\n" >&2
    exit 64
fi
cd "$SCRIPT_DIR"

# ── Pretty output helpers ─────────────────────────────────────
if [[ -t 1 ]]; then
    BOLD=$'\033[1m'
    DIM=$'\033[2m'
    GREEN=$'\033[32m'
    RED=$'\033[31m'
    RESET=$'\033[0m'
else
    BOLD=""; DIM=""; GREEN=""; RED=""; RESET=""
fi

step() { printf "${BOLD}==>${RESET} %s\n" "$1"; }
info() { printf "    %s\n" "$1"; }
note() { printf "    ${DIM}%s${RESET}\n" "$1"; }
ok()   { printf "    ${GREEN}✓${RESET} %s\n" "$1"; }
die()  { printf "${RED}✗${RESET} %s\n" "$1" >&2; exit 1; }

# ── Argument parsing ──────────────────────────────────────────
# v1.10+ — mirror the bare-metal installer's ``--auto`` /
# ``AUDITARR_NONINTERACTIVE=1`` knob so the unified wrapper can
# drive Docker installs unattended. In auto mode we auto-generate
# the admin password (printed at the end), default the username to
# ``admin``, and skip the library-mount prompt. Env-var overrides:
#   AUDITARR_ADMIN_USERNAME   defaults to ``admin``
#   AUDITARR_ADMIN_EMAIL      defaults to ``admin@example.invalid``
#   AUDITARR_ADMIN_PASSWORD   auto-generated when empty
AUTO=0
for arg in "$@"; do
    case "$arg" in
        --auto|-y|--fire-and-forget)
            AUTO=1
            ;;
        --help|-h)
            cat <<'EOF'
Auditarr Docker installer.

Usage:
  ./install-docker.sh [--auto | -y]
EOF
            exit 0
            ;;
    esac
done
if [[ "${AUDITARR_NONINTERACTIVE:-0}" == "1" ]]; then
    AUTO=1
fi

# ── Banner ────────────────────────────────────────────────────
cat <<'BANNER'

  ┌─────────────────────────────────┐
  │     Auditarr Docker setup       │
  └─────────────────────────────────┘

BANNER

# ── Prerequisites ─────────────────────────────────────────────
step "Checking prerequisites"

command -v docker >/dev/null 2>&1 || die "docker not found in PATH. Install Docker Engine first."
if ! docker compose version >/dev/null 2>&1; then
    die "docker compose plugin not found. Install the v2 plugin (docker-compose-plugin)."
fi
ok "docker $(docker --version | awk '{print $3}' | tr -d ,)"
ok "docker compose $(docker compose version --short)"

command -v openssl >/dev/null 2>&1 || die "openssl not found in PATH (needed for secret_key generation)."
ok "openssl"

if [[ ! -f docker-compose.yml ]]; then
    die "docker-compose.yml not found in $(pwd). Run this script from the Auditarr root directory."
fi
ok "docker-compose.yml found"

# ── Existing .env handling ────────────────────────────────────
SKIP_CONFIG=0
if [[ -f .env ]]; then
    step "An existing .env was detected"
    if [[ "$AUTO" -eq 1 ]]; then
        cp .env ".env.backup-$(date +%Y%m%d-%H%M%S)"
        ok "Backed up old .env (auto mode — overwriting)"
    else
        read -r -p "    Overwrite? [y/N] " reply
        if [[ "${reply,,}" != "y" ]]; then
            info "Keeping existing .env. Skipping config prompts."
            SKIP_CONFIG=1
        else
            cp .env ".env.backup-$(date +%Y%m%d-%H%M%S)"
            ok "Backed up old .env"
        fi
    fi
fi

# Auto-generated password (only used in auto mode; printed at the
# very end so the operator can copy it into a password manager).
GENERATED_PASSWORD=""

if [[ "$SKIP_CONFIG" -eq 0 ]]; then
    [[ -f .env.example ]] || die ".env.example missing — reinstall the Auditarr release."

    # ── Secret key ────────────────────────────────────────────
    step "Generating secret key"
    SECRET_KEY=$(openssl rand -hex 32)
    ok "32-byte secret_key generated"

    # ── Admin credentials ─────────────────────────────────────
    step "First admin user"
    note "These will be created on first boot. You can change them later in the UI."
    if [[ "$AUTO" -eq 1 ]]; then
        admin_user="${AUDITARR_ADMIN_USERNAME:-admin}"
        admin_email="${AUDITARR_ADMIN_EMAIL:-admin@example.invalid}"
        if [[ -n "${AUDITARR_ADMIN_PASSWORD:-}" ]]; then
            admin_pw="$AUDITARR_ADMIN_PASSWORD"
            note "Using AUDITARR_ADMIN_PASSWORD from env"
        else
            admin_pw="$(openssl rand -base64 30 | tr -d '\n=+/' | cut -c1-24)"
            GENERATED_PASSWORD="$admin_pw"
            note "Auto-generated a 24-char admin password (printed at the end)"
        fi
        ok "Admin user: $admin_user <$admin_email>"
    else
        read -r -p "    Username (default: admin): " admin_user
        admin_user="${admin_user:-admin}"
        while :; do
            read -r -p "    Email: " admin_email
            [[ "$admin_email" == *@*.* ]] && break
            info "  Need a valid email."
        done
        while :; do
            read -r -s -p "    Password (min 16 chars): " admin_pw; echo
            read -r -s -p "    Confirm password: " admin_pw_confirm; echo
            if [[ "$admin_pw" != "$admin_pw_confirm" ]]; then
                info "  Passwords don't match."
                continue
            fi
            if [[ ${#admin_pw} -lt 16 ]]; then
                info "  Too short (${#admin_pw} chars; need ≥16)."
                continue
            fi
            break
        done
        ok "Admin user: $admin_user <$admin_email>"
    fi

    # ── Library paths ─────────────────────────────────────────
    LIBRARY_PATHS=()
    if [[ "$AUTO" -eq 1 ]]; then
        step "Library bind mounts"
        note "Auto mode skips the library prompt. Edit docker-compose.override.yml after install."
    else
        step "Library bind mounts (optional)"
        note "These are host paths the Auditarr container will read from."
        note "You can add more later by editing docker-compose.override.yml."
        while :; do
            read -r -p "    Library path (blank to finish): " p
            [[ -z "$p" ]] && break
            if [[ ! -d "$p" ]]; then
                info "  Path $p doesn't exist on this host. Add anyway? [y/N]"
                read -r reply
                [[ "${reply,,}" != "y" ]] && continue
            fi
            LIBRARY_PATHS+=("$p")
            ok "Added $p"
        done
    fi

    # ── Write .env ────────────────────────────────────────────
    step "Writing .env"
    cp .env.example .env

    # Use Python instead of sed -i so paths with slashes/special chars
    # are safe and we don't depend on GNU sed.
    SECRET_KEY="$SECRET_KEY" \
    ADMIN_USER="$admin_user" \
    ADMIN_EMAIL="$admin_email" \
    ADMIN_PW="$admin_pw" \
    python3 <<'PYTHON'
import os
import re

env = open(".env").read()


def replace_key(text: str, key: str, value: str) -> str:
    pattern = re.compile(rf"^{re.escape(key)}=.*$", re.MULTILINE)
    if pattern.search(text):
        return pattern.sub(f"{key}={value}", text)
    return text + ("\n" if not text.endswith("\n") else "") + f"{key}={value}\n"


env = replace_key(env, "AUDITARR_SECRET_KEY", os.environ["SECRET_KEY"])
env = replace_key(env, "AUDITARR_BOOTSTRAP_ADMIN_USERNAME", os.environ["ADMIN_USER"])
env = replace_key(env, "AUDITARR_BOOTSTRAP_ADMIN_EMAIL", os.environ["ADMIN_EMAIL"])
env = replace_key(env, "AUDITARR_BOOTSTRAP_ADMIN_PASSWORD", os.environ["ADMIN_PW"])

with open(".env", "w") as f:
    f.write(env)
PYTHON
    chmod 600 .env
    ok ".env written (mode 600)"

    # ── docker-compose.override.yml for library mounts ────────
    if [[ ${#LIBRARY_PATHS[@]} -gt 0 ]]; then
        step "Generating docker-compose.override.yml for library mounts"
        {
            echo "# Auto-generated by install-docker.sh"
            echo "# Adjust freely; re-running install-docker.sh will offer to regenerate."
            echo "services:"
            echo "  app:"
            echo "    volumes:"
            i=1
            for p in "${LIBRARY_PATHS[@]}"; do
                echo "      - $p:/mnt/library-$i:ro"
                i=$((i + 1))
            done
        } > docker-compose.override.yml
        ok "${#LIBRARY_PATHS[@]} mount(s) configured (read-only)"
        note "In the UI, add these as libraries pointing at /mnt/library-1, /mnt/library-2, ..."
    fi
fi

# ── Bring up the stack ────────────────────────────────────────
step "Starting Auditarr"
note "This may take a few minutes on first run while images pull."
# Pull is best-effort: a fork that's set ``AUDITARR_IMAGE`` to a
# local-only tag (``docker compose build`` workflow) will see pull
# fail with "repository does not exist". That's not fatal — ``up``
# will run whatever's already loaded. The fallback is the
# ``compose up`` line below; if THAT can't find the image we let
# the failure propagate naturally.
docker compose pull 2>&1 | sed 's/^/    /' || \
    note "docker compose pull returned non-zero (local-only image?); continuing with what's loaded"
docker compose up -d 2>&1 | sed 's/^/    /'

# Optionally start the worker profile.
if [[ "$AUTO" -eq 1 ]]; then
    docker compose --profile worker up -d 2>&1 | sed 's/^/    /'
    ok "Worker started (auto mode — always-on)"
else
    read -r -p "    Start the background worker profile too? [Y/n] " reply
    if [[ "${reply,,}" != "n" ]]; then
        docker compose --profile worker up -d 2>&1 | sed 's/^/    /'
        ok "Worker started"
    fi
fi

# Auto-mode credential dump: print generated password (if any) so
# the operator can grab it before the terminal scrolls past.
if [[ -n "${GENERATED_PASSWORD:-}" ]]; then
    cat <<EOF

${BOLD}Generated admin credentials${RESET}
  Username: ${admin_user}
  Email:    ${admin_email}
  Password: ${GENERATED_PASSWORD}

Save these somewhere durable — they will not be printed again.
EOF
fi

# ── Done ──────────────────────────────────────────────────────
cat <<EOF

${GREEN}✓ Auditarr is up.${RESET}

  ${BOLD}Web UI:${RESET}      http://localhost:8000
  ${BOLD}Sign in as:${RESET}  ${admin_user:-(existing admin)}
  ${BOLD}Logs:${RESET}        docker compose logs -f app

Next steps:

  1. Open the UI and sign in.
  2. (Optional) Install the host updater helper:
       sudo cp docker/updater/auditarr-update.service /etc/systemd/system/
       sudo systemctl daemon-reload
       sudo systemctl enable --now auditarr-update
  3. See docs/getting-started/installation.md for the full operator
     reference, or open Help & updates in the UI.

EOF
