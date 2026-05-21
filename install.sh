#!/usr/bin/env bash
# Auditarr — unified installer.
#
# One entry point for every supported deployment shape:
#
#   * docker      — production via docker compose against the
#                   published ghcr.io/shogyx/auditarr image.
#   * bare-metal  — LXC / VM / any host without docker. Installs
#                   python, postgres, redis, ffmpeg, and the app
#                   under systemd. Requires root.
#   * dev         — local development: python venv + frontend node
#                   modules + dev-flavoured config. Runs everything
#                   against sqlite + the host's redis (or skips
#                   redis at the operator's choice). No services
#                   are installed; you start uvicorn / npm dev
#                   manually.
#
# Usage:
#   ./install.sh                            # prompt for the type
#   ./install.sh --type docker              # non-interactive
#   ./install.sh --type bare-metal --auto   # bare-metal flags forwarded
#   ./install.sh --type dev
#   ./install.sh --help
#
# The per-type installers live in scripts/install/ — this wrapper
# decides which one to run, verifies prerequisites for that type,
# and forwards the rest of the command line. Anything after the
# wrapper's own flags is passed through verbatim, so the
# documented ``--auto`` / ``-y`` / ``--non-interactive`` / env-var
# knobs of the bare-metal and Docker installers still work
# (e.g. ``./install.sh --type bare-metal --auto AUDITARR_ADMIN_EMAIL=a@b``).

set -u

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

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

# ── Usage ─────────────────────────────────────────────────────
usage() {
    cat <<'EOF'
Auditarr installer

Usage:
  ./install.sh [--type TYPE] [--auto] [-h | --help] [--] [extra args...]

Options:
  --type TYPE      One of: docker | bare-metal | dev
                   Omit to be prompted interactively.
  --auto, -y       Run non-interactively where supported.
                   Forwarded to the underlying installer when it
                   has an --auto / fire-and-forget mode.
                   Forwarded but otherwise inert for `dev`.
  -h, --help       Print this help and exit.

Examples:
  ./install.sh                       # prompt for type, walk you through
  ./install.sh --type docker         # docker install, prompts for admin
  ./install.sh --type bare-metal --auto AUDITARR_ADMIN_EMAIL=a@b
  ./install.sh --type dev            # local dev environment

The per-type installers live in scripts/install/. Run them directly
if you prefer; this wrapper exists so a fresh clone has one obvious
entry point.
EOF
}

# ── Argument parsing ──────────────────────────────────────────
INSTALL_TYPE=""
AUTO=0
# Positional / pass-through args we hand off to the chosen installer.
PASSTHROUGH=()

while [[ $# -gt 0 ]]; do
    case "$1" in
        --type)
            shift
            [[ $# -gt 0 ]] || die "--type requires an argument (docker|bare-metal|dev)"
            INSTALL_TYPE="$1"
            shift
            ;;
        --type=*)
            INSTALL_TYPE="${1#--type=}"
            shift
            ;;
        --auto|-y|--fire-and-forget)
            AUTO=1
            PASSTHROUGH+=("$1")
            shift
            ;;
        -h|--help)
            usage
            exit 0
            ;;
        --)
            shift
            while [[ $# -gt 0 ]]; do
                PASSTHROUGH+=("$1")
                shift
            done
            ;;
        *)
            PASSTHROUGH+=("$1")
            shift
            ;;
    esac
done

# ── Banner ────────────────────────────────────────────────────
cat <<'BANNER'

  ┌─────────────────────────────────┐
  │       Auditarr installer        │
  └─────────────────────────────────┘

BANNER

# ── Choose the install type ───────────────────────────────────
if [[ -z "$INSTALL_TYPE" ]]; then
    if [[ "$AUTO" -eq 1 ]]; then
        die "--auto requires --type to be set. Pick one of: docker, bare-metal, dev."
    fi
    if [[ ! -t 0 ]]; then
        die "stdin is not a TTY and no --type was given. Use --type docker|bare-metal|dev."
    fi
    step "Pick an install type"
    info "  1) Docker        Recommended. Pulls ghcr.io/shogyx/auditarr,"
    info "                   provisions postgres + redis containers, brings"
    info "                   the stack up with docker compose."
    info "  2) Bare-metal    LXC / VM / no Docker. Installs python, postgres,"
    info "                   redis, ffmpeg directly on the host under"
    info "                   systemd. Requires root."
    info "  3) Dev           Local development. Creates a venv + node"
    info "                   modules, configures sqlite, prints next steps."
    info ""
    while :; do
        read -r -p "    Choose [1-3] (default: 1): " choice
        case "${choice:-1}" in
            1|docker)       INSTALL_TYPE="docker";     break ;;
            2|bare-metal)   INSTALL_TYPE="bare-metal"; break ;;
            3|dev)          INSTALL_TYPE="dev";        break ;;
            *) info "Type 1, 2, or 3 (or docker, bare-metal, dev)." ;;
        esac
    done
fi

# Normalize a couple of common spellings.
case "$INSTALL_TYPE" in
    docker|Docker|DOCKER)               INSTALL_TYPE="docker" ;;
    bare-metal|baremetal|bare_metal)    INSTALL_TYPE="bare-metal" ;;
    dev|development|local)              INSTALL_TYPE="dev" ;;
    *) die "Unknown --type '${INSTALL_TYPE}'. Pick one of: docker, bare-metal, dev." ;;
esac

ok "install type: ${INSTALL_TYPE}"

# ── Prerequisite preflight ────────────────────────────────────
#
# We deliberately check a SHORT list here and leave deep checks to
# the per-type installer. The goal of this preflight is to catch
# the cheap blockers (missing docker, wrong user, no source tree)
# before chaining into the heavier script — failing fast with a
# pointed message beats failing fast in the middle of an apt-get
# update.
step "Preflight checks"

# Confirm we're sitting on a checkout / extracted tarball with a
# layout the installer recognises. ``backend/`` is the load-bearing
# directory; without it nothing else works.
[[ -d "$SCRIPT_DIR/backend" ]] || die "Missing backend/ — run install.sh from the Auditarr repo root."

case "$INSTALL_TYPE" in
    docker)
        command -v docker >/dev/null 2>&1 || die \
            "docker not found. Install Docker Engine (https://docs.docker.com/engine/install/) and re-run."
        if ! docker compose version >/dev/null 2>&1; then
            die "docker compose plugin not found. Install the v2 plugin (docker-compose-plugin)."
        fi
        ok "docker $(docker --version | awk '{print $3}' | tr -d ',')"
        ok "docker compose $(docker compose version --short)"
        [[ -f "$SCRIPT_DIR/docker-compose.yml" ]] || die \
            "Missing docker-compose.yml — run install.sh from the Auditarr repo root."
        ;;
    bare-metal)
        if [[ "$(id -u)" -ne 0 ]]; then
            die "Bare-metal install needs root (sudo ./install.sh --type bare-metal)."
        fi
        if ! command -v systemctl >/dev/null 2>&1; then
            warn "systemctl not found — bare-metal install needs systemd-based service management."
            warn "If you're on a non-systemd distro, use the docker install type instead."
        fi
        ;;
    dev)
        command -v python3 >/dev/null 2>&1 || die "python3 not found in PATH (need 3.12+)."
        if ! python3 -c "import sys; sys.exit(0 if sys.version_info >= (3, 12) else 1)" >/dev/null 2>&1; then
            warn "python3 is older than 3.12 — the backend needs 3.12. Install uv or pyenv first."
        else
            # Use python's own ``--version`` to avoid double-quote
            # gymnastics inside the heredoc-style ``$(...)``.
            ok "$(python3 --version)"
        fi
        command -v node >/dev/null 2>&1 || warn \
            "node not found — frontend won't build. Install Node 22 (or use the docker type)."
        ;;
esac

# ── Delegate ──────────────────────────────────────────────────
case "$INSTALL_TYPE" in
    docker)
        DELEGATE="$SCRIPT_DIR/scripts/install/install-docker.sh"
        ;;
    bare-metal)
        DELEGATE="$SCRIPT_DIR/scripts/install/install-bare-metal.sh"
        ;;
    dev)
        DELEGATE="$SCRIPT_DIR/scripts/install/install-dev.sh"
        ;;
esac

[[ -x "$DELEGATE" ]] || chmod +x "$DELEGATE" 2>/dev/null || true
[[ -f "$DELEGATE" ]] || die "Missing $DELEGATE. Re-clone the repo (the install scripts moved to scripts/install/ in this version)."

step "Running ${INSTALL_TYPE} installer"
note "delegating to $(basename "$DELEGATE")"
exec "$DELEGATE" "${PASSTHROUGH[@]:-}"
