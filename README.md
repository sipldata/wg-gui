# wg-gui

GUI for WireGuard on Linux. Ships as a single package with two frontends:

- **`wg-gui`** — GTK 4 desktop app (for Ubuntu/Fedora workstations)
- **`wg-gui-web`** — local Flask web UI on `127.0.0.1:51821` (for headless servers)

Both share the same core library and read/write the standard `/etc/wireguard/*.conf` files. The upstream `wireguard-tools` package is required as a runtime dependency — this project does not fork or modify it.

## Install

### Debian / Ubuntu
```bash
sudo dpkg -i wg-gui_*.deb
sudo apt -f install   # pulls missing deps
```

### RHEL / Rocky / Alma / Fedora
```bash
sudo dnf install ./wg-gui-*.rpm
```

## Usage

### Desktop
Launch from the application menu, or:
```bash
wg-gui
```

### Headless server
```bash
sudo systemctl enable --now wg-gui-web
# then open http://<server>:51821 from your workstation
```

## Build from source

```bash
./packaging/build.sh
# produces wg-gui_<version>_amd64.deb and wg-gui-<version>.x86_64.rpm
```

## License

MIT
