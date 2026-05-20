"""High-level WireGuard operations.

This module shells out to the upstream `wg` and `wg-quick` binaries from the
`wireguard-tools` package; it never re-implements protocol logic. All write
operations target `/etc/wireguard/*.conf` and require root (handled by polkit
in the desktop frontend, or by running the web service as root via systemd).
"""
from __future__ import annotations

import ipaddress
import shutil
import subprocess
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Optional

from .config import WG_DIR, WGConfig, Section, list_config_files
from .helper import dispatch_or_run_local


class WireGuardError(RuntimeError):
    pass


def _require(binary: str) -> str:
    found = shutil.which(binary)
    if not found:
        raise WireGuardError(
            f"`{binary}` not found in PATH. Install the `wireguard-tools` package."
        )
    return found


def _run(cmd: list[str], *, check: bool = True, input_text: str | None = None) -> str:
    try:
        res = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            input=input_text,
            check=check,
        )
    except subprocess.CalledProcessError as e:
        raise WireGuardError(
            f"command failed: {' '.join(cmd)}\nstderr: {e.stderr.strip()}"
        ) from e
    return res.stdout


# ── tunnel discovery ──────────────────────────────────────────────────────
@dataclass
class TunnelSummary:
    name: str
    path: Path
    active: bool
    address: str = ""
    listen_port: str = ""
    peer_count: int = 0


def list_tunnels() -> list[TunnelSummary]:
    """List every tunnel defined under /etc/wireguard/."""
    result = dispatch_or_run_local("list-tunnels")
    if result is not None:
        return [
            TunnelSummary(
                name=r["name"],
                path=Path(r["path"]),
                active=r["active"],
                address=r.get("address", ""),
                listen_port=r.get("listen_port", ""),
                peer_count=r.get("peer_count", 0),
            )
            for r in result
        ]

    active = _active_interfaces()
    out: list[TunnelSummary] = []
    for path in list_config_files():
        try:
            cfg = WGConfig.load(path)
        except Exception:
            continue
        out.append(
            TunnelSummary(
                name=cfg.name,
                path=path,
                active=cfg.name in active,
                address=cfg.interface.keys.get("Address", ""),
                listen_port=cfg.interface.keys.get("ListenPort", ""),
                peer_count=len(cfg.peers),
            )
        )
    return out


def _active_interfaces() -> set[str]:
    wg = shutil.which("wg")
    if not wg:
        return set()
    try:
        res = subprocess.run([wg, "show", "interfaces"], capture_output=True, text=True)
    except FileNotFoundError:
        return set()
    if res.returncode != 0:
        return set()
    return set(res.stdout.split())


# ── tunnel up/down ────────────────────────────────────────────────────────
def tunnel_up(name: str) -> str:
    result = dispatch_or_run_local("tunnel-up", name)
    if result is not None:
        return result
    _require("wg-quick")
    return _run(["wg-quick", "up", name])


def tunnel_down(name: str) -> str:
    result = dispatch_or_run_local("tunnel-down", name)
    if result is not None:
        return result
    _require("wg-quick")
    return _run(["wg-quick", "down", name])


# ── live status ───────────────────────────────────────────────────────────
@dataclass
class PeerStatus:
    public_key: str
    endpoint: str = ""
    allowed_ips: str = ""
    latest_handshake: str = ""
    transfer_rx: int = 0
    transfer_tx: int = 0
    persistent_keepalive: str = ""


def tunnel_status(name: str) -> list[PeerStatus]:
    """Parse `wg show <name> dump` into structured peer status rows."""
    result = dispatch_or_run_local("tunnel-status", name)
    if result is not None:
        return [PeerStatus(**r) for r in result]

    _require("wg")
    if name not in _active_interfaces():
        return []
    raw = _run(["wg", "show", name, "dump"])
    lines = raw.splitlines()
    # First line = interface row, subsequent lines = peers
    peers: list[PeerStatus] = []
    for line in lines[1:]:
        parts = line.split("\t")
        if len(parts) < 8:
            continue
        peers.append(
            PeerStatus(
                public_key=parts[0],
                endpoint=parts[2] if parts[2] != "(none)" else "",
                allowed_ips=parts[3],
                latest_handshake=parts[4],
                transfer_rx=int(parts[5]) if parts[5].isdigit() else 0,
                transfer_tx=int(parts[6]) if parts[6].isdigit() else 0,
                persistent_keepalive=parts[7] if parts[7] != "off" else "",
            )
        )
    return peers


# ── keypair generation ────────────────────────────────────────────────────
@dataclass
class KeyPair:
    private: str
    public: str
    preshared: Optional[str] = None


def generate_keypair(with_psk: bool = False) -> KeyPair:
    _require("wg")
    private = _run(["wg", "genkey"]).strip()
    public = _run(["wg", "pubkey"], input_text=private).strip()
    psk = _run(["wg", "genpsk"]).strip() if with_psk else None
    return KeyPair(private=private, public=public, preshared=psk)


# ── peer management ───────────────────────────────────────────────────────
def add_peer(
    tunnel: str,
    name: str,
    allowed_ips: str,
    *,
    public_key: str | None = None,
    preshared_key: str | None = None,
    persistent_keepalive: int | None = None,
    reload: bool = True,
) -> dict:
    """Append a new [Peer] block.

    If `public_key` is None, a fresh keypair is generated and the private key
    is returned in the result dict so the caller can hand it to the client.
    """
    payload = {
        "tunnel": tunnel,
        "name": name,
        "allowed_ips": allowed_ips,
        "public_key": public_key,
        "preshared_key": preshared_key,
        "persistent_keepalive": persistent_keepalive,
        "reload": reload,
    }
    result = dispatch_or_run_local("add-peer", payload=payload)
    if result is not None:
        return result

    cfg_path = WG_DIR / f"{tunnel}.conf"
    if not cfg_path.exists():
        raise WireGuardError(f"tunnel '{tunnel}' not found at {cfg_path}")

    cfg = WGConfig.load(cfg_path)

    private_key = None
    if public_key is None:
        kp = generate_keypair(with_psk=preshared_key is None)
        public_key = kp.public
        private_key = kp.private
        if preshared_key is None and kp.preshared:
            preshared_key = kp.preshared

    if cfg.find_peer(public_key):
        raise WireGuardError("peer with that public key already exists")

    section = Section(
        name="Peer",
        leading_comments=[f"# {name}"] if name else [],
        keys={"PublicKey": public_key, "AllowedIPs": allowed_ips},
    )
    if preshared_key:
        section.keys["PresharedKey"] = preshared_key
    if persistent_keepalive:
        section.keys["PersistentKeepalive"] = str(persistent_keepalive)

    cfg.peers.append(section)
    cfg.save()

    if reload:
        _reload_tunnel(tunnel)

    return {
        "public_key": public_key,
        "private_key": private_key,
        "preshared_key": preshared_key,
        "allowed_ips": allowed_ips,
        "name": name,
    }


def remove_peer(tunnel: str, public_key: str, *, reload: bool = True) -> bool:
    result = dispatch_or_run_local("remove-peer", tunnel, public_key, str(int(reload)))
    if result is not None:
        return bool(result) if isinstance(result, bool) else result == "true" or result == "True"

    cfg_path = WG_DIR / f"{tunnel}.conf"
    cfg = WGConfig.load(cfg_path)
    removed = cfg.remove_peer(public_key)
    if removed:
        cfg.save()
        if reload:
            _reload_tunnel(tunnel)
    return removed


def _reload_tunnel(name: str) -> None:
    """Apply config changes to a running tunnel without dropping it.

    `wg syncconf <iface> <(wg-quick strip <name>)` is the canonical method.
    """
    if name not in _active_interfaces():
        return
    wg = _require("wg")
    wg_quick = _require("wg-quick")
    stripped = _run([wg_quick, "strip", name])
    # `wg syncconf` reads the stripped config from stdin via a tempfile
    import tempfile
    with tempfile.NamedTemporaryFile("w", suffix=".conf", delete=False) as f:
        f.write(stripped)
        tmp = f.name
    try:
        _run([wg, "syncconf", name, tmp])
    finally:
        Path(tmp).unlink(missing_ok=True)


# ── client config builder ─────────────────────────────────────────────────
def peer_config_for_qr(
    *,
    private_key: str,
    address: str,
    dns: str | None,
    server_public_key: str,
    server_endpoint: str,
    allowed_ips: str = "0.0.0.0/0, ::/0",
    preshared_key: str | None = None,
    persistent_keepalive: int | None = 25,
) -> str:
    """Return a full client `.conf` text ready to be encoded as a QR or saved."""
    iface = ["[Interface]", f"PrivateKey = {private_key}", f"Address = {address}"]
    if dns:
        iface.append(f"DNS = {dns}")
    peer = [
        "",
        "[Peer]",
        f"PublicKey = {server_public_key}",
        f"AllowedIPs = {allowed_ips}",
        f"Endpoint = {server_endpoint}",
    ]
    if preshared_key:
        peer.append(f"PresharedKey = {preshared_key}")
    if persistent_keepalive:
        peer.append(f"PersistentKeepalive = {persistent_keepalive}")
    return "\n".join(iface + peer) + "\n"


# ── tunnel creation ───────────────────────────────────────────────────────
def create_tunnel(
    name: str,
    *,
    address: str,
    listen_port: int = 51820,
    dns: str | None = None,
    private_key: str | None = None,
) -> Path:
    """Create a new /etc/wireguard/<name>.conf with an [Interface] block."""
    payload = {
        "name": name,
        "address": address,
        "listen_port": listen_port,
        "dns": dns,
        "private_key": private_key,
    }
    result = dispatch_or_run_local("create-tunnel", payload=payload)
    if result is not None:
        return Path(result if isinstance(result, str) else result.get("path", ""))

    cfg_path = WG_DIR / f"{name}.conf"
    if cfg_path.exists():
        raise WireGuardError(f"tunnel '{name}' already exists at {cfg_path}")
    WG_DIR.mkdir(parents=True, exist_ok=True)

    if private_key is None:
        private_key = generate_keypair().private

    # sanity-check the address
    ipaddress.ip_interface(address.split(",")[0].strip())

    iface = Section(name="Interface", keys={
        "PrivateKey": private_key,
        "Address": address,
        "ListenPort": str(listen_port),
    })
    if dns:
        iface.keys["DNS"] = dns

    cfg = WGConfig(name=name, path=cfg_path, interface=iface)
    cfg.save()
    return cfg_path


# ── config readers (privileged) ───────────────────────────────────────────
def get_tunnel_config(name: str) -> dict:
    """Return a tunnel's parsed config as a JSON-friendly dict.

    Reading /etc/wireguard requires root, so this dispatches through the helper
    when called from a non-root frontend.
    """
    result = dispatch_or_run_local("get-tunnel-config", name)
    if result is not None:
        return result

    cfg_path = WG_DIR / f"{name}.conf"
    cfg = WGConfig.load(cfg_path)
    return {
        "name": cfg.name,
        "path": str(cfg.path),
        "interface": dict(cfg.interface.keys),
        "peers": [
            {
                "label": (p.leading_comments[0].lstrip("#").strip() if p.leading_comments else ""),
                "keys": dict(p.keys),
            }
            for p in cfg.peers
        ],
    }


def get_server_pubkey(name: str) -> str:
    """Derive a tunnel's public key from its PrivateKey on disk."""
    result = dispatch_or_run_local("server-pubkey", name)
    if result is not None:
        return str(result)

    cfg = WGConfig.load(WG_DIR / f"{name}.conf")
    private = cfg.interface.keys.get("PrivateKey", "")
    if not private:
        return ""
    _require("wg")
    return _run(["wg", "pubkey"], input_text=private).strip()


def delete_tunnel(name: str) -> bool:
    """Bring tunnel down (if up) and delete its config file."""
    result = dispatch_or_run_local("delete-tunnel", name)
    if result is not None:
        return bool(result) if isinstance(result, bool) else result in ("true", "True", "1")

    if name in _active_interfaces():
        try:
            tunnel_down(name)
        except WireGuardError:
            pass
    cfg_path = WG_DIR / f"{name}.conf"
    if cfg_path.exists():
        cfg_path.unlink()
        return True
    return False
