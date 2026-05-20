"""Privilege-escalation bridge.

WireGuard configs and `wg-quick` need root. The desktop GUI runs as the
user (so it can talk to the user's Wayland/X11 display), and shells out to
`/usr/libexec/wg-gui/wg-gui-helper` via `pkexec` for the few operations that
need root. With `auth_admin_keep` in the polkit rule, one password prompt
covers a 5-minute window of operations.

Each public function in `wireguard.py` calls `dispatch_or_run_local()` at the
top:

    out = dispatch_or_run_local("tunnel-up", name)
    if out is not None:
        return out
    # ... do the work directly (we're root)

The web frontend runs as root via systemd, so it always falls through to the
direct path.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
from typing import Any

HELPER_PATH = "/usr/libexec/wg-gui/wg-gui-helper"


def is_root() -> bool:
    return os.geteuid() == 0


def dispatch_or_run_local(subcommand: str, *args: str, payload: Any = None) -> Any:
    """Either invoke the helper (non-root) or return `None` so caller runs locally.

    `payload`, if given, is JSON-encoded and passed on stdin.
    Returns the parsed JSON response (or stdout text) from the helper, or
    `None` to signal "caller, do it yourself."
    """
    if is_root():
        return None

    if not os.path.exists(HELPER_PATH):
        # Development mode: try the in-repo path before failing
        raise RuntimeError(
            f"helper not found at {HELPER_PATH} — is wg-gui installed?"
        )

    pkexec = shutil.which("pkexec")
    if not pkexec:
        raise RuntimeError("pkexec not found; install polkit/policykit-1")

    cmd = [pkexec, HELPER_PATH, subcommand, *args]
    stdin_text = json.dumps(payload) if payload is not None else None

    try:
        proc = subprocess.run(
            cmd,
            input=stdin_text,
            capture_output=True,
            text=True,
            check=True,
        )
    except subprocess.CalledProcessError as e:
        # pkexec exits 127 if the user cancels or fails auth; surface that
        # distinctly so frontends can show a friendlier message.
        stderr = (e.stderr or "").strip()
        if e.returncode == 126 or e.returncode == 127:
            raise PermissionError("Authentication failed or was cancelled.") from e
        raise RuntimeError(stderr or f"helper exited with code {e.returncode}") from e

    out = proc.stdout.strip()
    if not out:
        return ""
    try:
        return json.loads(out)
    except json.JSONDecodeError:
        return out
