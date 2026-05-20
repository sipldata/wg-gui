"""WireGuard .conf parser/writer.

The stdlib `configparser` doesn't handle WireGuard configs cleanly because they
allow multiple `[Peer]` sections with the same name. This is a small purpose-
built parser that preserves section order and supports multiple `[Peer]`
sections.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterator

WG_DIR = Path("/etc/wireguard")


@dataclass
class Section:
    name: str
    keys: dict[str, str] = field(default_factory=dict)
    # Free-form comment lines that appeared above this section's header
    leading_comments: list[str] = field(default_factory=list)


@dataclass
class WGConfig:
    """An in-memory representation of one /etc/wireguard/<name>.conf file."""

    name: str
    path: Path
    interface: Section = field(default_factory=lambda: Section("Interface"))
    peers: list[Section] = field(default_factory=list)
    trailing_comments: list[str] = field(default_factory=list)

    # ── parse ──────────────────────────────────────────────────────────────
    @classmethod
    def load(cls, path: Path | str) -> "WGConfig":
        path = Path(path)
        cfg = cls(name=path.stem, path=path)
        current: Section | None = None
        pending_comments: list[str] = []

        for raw in path.read_text().splitlines():
            line = raw.rstrip()
            stripped = line.strip()

            if not stripped:
                continue  # don't preserve blank lines; the dumper adds them
            if stripped.startswith("#") or stripped.startswith(";"):
                pending_comments.append(line)
                continue

            m = re.match(r"^\[(\w+)\]\s*$", stripped)
            if m:
                section_name = m.group(1)
                section = Section(name=section_name, leading_comments=pending_comments)
                pending_comments = []
                if section_name.lower() == "interface":
                    cfg.interface = section
                    current = section
                elif section_name.lower() == "peer":
                    cfg.peers.append(section)
                    current = section
                else:
                    # Unknown section — keep as a peer-like extra to avoid losing data
                    cfg.peers.append(section)
                    current = section
                continue

            if "=" in stripped and current is not None:
                key, _, value = stripped.partition("=")
                current.keys[key.strip()] = value.strip()

        cfg.trailing_comments = pending_comments
        return cfg

    # ── serialize ──────────────────────────────────────────────────────────
    def dumps(self) -> str:
        out: list[str] = []

        def emit(sec: Section) -> None:
            for c in sec.leading_comments:
                out.append(c)
            out.append(f"[{sec.name}]")
            for k, v in sec.keys.items():
                out.append(f"{k} = {v}")
            out.append("")

        emit(self.interface)
        for p in self.peers:
            emit(p)
        for c in self.trailing_comments:
            out.append(c)
        return "\n".join(out).rstrip() + "\n"

    def save(self) -> None:
        self.path.write_text(self.dumps())
        # WireGuard configs contain private keys — restrict perms
        self.path.chmod(0o600)

    # ── helpers ────────────────────────────────────────────────────────────
    def find_peer(self, public_key: str) -> Section | None:
        for p in self.peers:
            if p.keys.get("PublicKey") == public_key:
                return p
        return None

    def remove_peer(self, public_key: str) -> bool:
        before = len(self.peers)
        self.peers = [p for p in self.peers if p.keys.get("PublicKey") != public_key]
        return len(self.peers) < before


def list_config_files(directory: Path = WG_DIR) -> Iterator[Path]:
    if not directory.exists():
        return iter(())
    return iter(sorted(directory.glob("*.conf")))
