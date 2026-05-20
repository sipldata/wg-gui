#!/bin/sh
# Pre-removal hook.
set -e

if [ -d /run/systemd/system ] && command -v systemctl >/dev/null 2>&1; then
    systemctl stop wg-gui-web.service 2>/dev/null || true
    systemctl disable wg-gui-web.service 2>/dev/null || true
fi
