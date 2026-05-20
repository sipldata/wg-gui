#!/bin/sh
# Post-install hook for both .deb and .rpm.
set -e

# Reload polkit so the new policy file is picked up.
if command -v pkaction >/dev/null 2>&1; then
    pkaction --reload 2>/dev/null || true
fi

# Tell systemd about the new unit (don't enable by default — opt-in).
if [ -d /run/systemd/system ] && command -v systemctl >/dev/null 2>&1; then
    systemctl daemon-reload || true
fi

# Refresh desktop database so the .desktop entry shows up in menus.
if command -v update-desktop-database >/dev/null 2>&1; then
    update-desktop-database -q /usr/share/applications || true
fi

cat <<'EOF'

wg-gui installed.

  Desktop:   launch "wg-gui" from your application menu, or run `wg-gui`
  Web mode:  sudo systemctl enable --now wg-gui-web
             then browse http://127.0.0.1:51821

To expose the web UI on the network, edit /etc/default/wg-gui-web:
  WG_GUI_HOST=0.0.0.0
  WG_GUI_TOKEN=<a long random string>      # required when not localhost
and restart: sudo systemctl restart wg-gui-web

EOF
