"""Installer entry-point structural checks.

Originally Stage 01 tested an ``install.sh -> install-docker.sh``
rename shim that exited 64 with a deprecation notice. v1.10 turned
``install.sh`` from a shim into the canonical *wrapper*: it
dispatches to docker / bare-metal / dev installers under
``scripts/install/``. The structural assertions below were
refreshed for that layout — same purpose (we can't execute the
installers in CI, but we can prove their files exist, parse, and
keep their banner contracts).

What we still check:

1. Each per-type installer exists under ``scripts/install/`` and
   passes ``bash -n``.
2. The top-level wrapper ``install.sh`` exists and passes
   ``bash -n``.
3. The wrapper's no-args / no-tty path exits non-zero with a
   "use --type docker|bare-metal|dev" usage message rather than
   silently picking one — the muscle-memory protection the old
   shim was for, just delivered by the new wrapper instead.
4. The Docker installer keeps its "Docker setup" banner and the
   legacy "v1.0 setup" string stays gone.
"""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

# Resolve the repo root: tests/integration/<file>.py -> repo root is
# three parents up (this file -> integration -> tests -> backend -> repo).
REPO_ROOT = Path(__file__).resolve().parents[3]
SCRIPTS_INSTALL = REPO_ROOT / "scripts" / "install"


def _bash_available() -> bool:
    return shutil.which("bash") is not None


@pytest.mark.skipif(not _bash_available(), reason="bash not on PATH")
def test_install_docker_script_exists_and_parses() -> None:
    script = SCRIPTS_INSTALL / "install-docker.sh"
    assert script.is_file(), f"install-docker.sh missing at {script}"
    # Syntax-check only — does not execute.
    result = subprocess.run(
        ["bash", "-n", str(script)], capture_output=True, text=True
    )
    assert result.returncode == 0, (
        f"install-docker.sh failed bash -n:\nstdout={result.stdout}\n"
        f"stderr={result.stderr}"
    )


@pytest.mark.skipif(not _bash_available(), reason="bash not on PATH")
def test_install_wrapper_exists_and_parses() -> None:
    script = REPO_ROOT / "install.sh"
    assert script.is_file(), f"install.sh wrapper missing at {script}"
    result = subprocess.run(
        ["bash", "-n", str(script)], capture_output=True, text=True
    )
    assert result.returncode == 0, (
        f"install.sh wrapper failed bash -n:\nstdout={result.stdout}\n"
        f"stderr={result.stderr}"
    )


@pytest.mark.skipif(not _bash_available(), reason="bash not on PATH")
def test_install_wrapper_no_args_no_tty_refuses() -> None:
    """The wrapper must NOT silently default to one install type.

    Running ``./install.sh`` in a non-TTY context (CI, piped stdin)
    with no ``--type`` flag should exit non-zero and the output
    should mention every supported type so the operator picks
    explicitly. This is the muscle-memory protection the old v1.7
    rename shim provided; the v1.10 wrapper delivers the same
    outcome through its arg-parsing path.
    """
    script = REPO_ROOT / "install.sh"
    result = subprocess.run(
        ["bash", str(script)], capture_output=True, text=True
    )
    assert result.returncode != 0, (
        "install.sh with no --type in a non-TTY context must refuse "
        f"to default to any install type, got rc={result.returncode}"
    )
    combined = result.stdout + result.stderr
    assert "--type" in combined, (
        "wrapper must mention the --type flag when refusing. Output:\n"
        + combined
    )
    for kind in ("docker", "bare-metal", "dev"):
        assert kind in combined, (
            f"wrapper output should list the {kind!r} option. Output:\n"
            + combined
        )


@pytest.mark.skipif(not _bash_available(), reason="bash not on PATH")
def test_install_docker_banner_no_longer_says_v1_0() -> None:
    """The legacy banner said 'Auditarr v1.0 setup'. The rename came
    with a banner refresh — make sure the old string is gone."""
    text = (SCRIPTS_INSTALL / "install-docker.sh").read_text()
    assert "v1.0 setup" not in text, (
        "install-docker.sh still contains the legacy 'v1.0 setup' banner"
    )
    assert "Docker setup" in text, (
        "install-docker.sh banner should read 'Docker setup'"
    )


@pytest.mark.skipif(not _bash_available(), reason="bash not on PATH")
def test_install_bare_metal_still_parses() -> None:
    """Sanity: the bare-metal script syntax didn't drift after the
    move into ``scripts/install/``."""
    script = SCRIPTS_INSTALL / "install-bare-metal.sh"
    assert script.is_file(), f"install-bare-metal.sh missing at {script}"
    result = subprocess.run(
        ["bash", "-n", str(script)], capture_output=True, text=True
    )
    assert result.returncode == 0, (
        f"install-bare-metal.sh failed bash -n:\nstdout={result.stdout}\n"
        f"stderr={result.stderr}"
    )


@pytest.mark.skipif(not _bash_available(), reason="bash not on PATH")
def test_install_dev_exists_and_parses() -> None:
    """v1.10 introduced the dev-flavoured installer.

    Same structural checks as the other two — exists at the
    canonical path and ``bash -n`` clean.
    """
    script = SCRIPTS_INSTALL / "install-dev.sh"
    assert script.is_file(), f"install-dev.sh missing at {script}"
    result = subprocess.run(
        ["bash", "-n", str(script)], capture_output=True, text=True
    )
    assert result.returncode == 0, (
        f"install-dev.sh failed bash -n:\nstdout={result.stdout}\n"
        f"stderr={result.stderr}"
    )
