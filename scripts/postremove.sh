#!/bin/sh
# Post-removal hook.
set -e

if command -v pkaction >/dev/null 2>&1; then
    pkaction --reload 2>/dev/null || true
fi
if [ -d /run/systemd/system ] && command -v systemctl >/dev/null 2>&1; then
    systemctl daemon-reload || true
fi
if command -v update-desktop-database >/dev/null 2>&1; then
    update-desktop-database -q /usr/share/applications || true
fi
