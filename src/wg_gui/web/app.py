"""Flask web UI for wg-gui — runs on 127.0.0.1 by default."""
from __future__ import annotations

import io
import os
from datetime import datetime, timezone
from functools import wraps

from flask import (
    Flask,
    Response,
    abort,
    flash,
    redirect,
    render_template,
    request,
    send_file,
    url_for,
)

from wg_gui import __version__
from wg_gui.core import (
    WireGuardError,
    add_peer,
    create_tunnel,
    delete_tunnel,
    generate_keypair,
    get_server_pubkey,
    list_tunnels,
    peer_config_for_qr,
    remove_peer,
    tunnel_down,
    tunnel_status,
    tunnel_up,
)
from wg_gui.core.config import WG_DIR, WGConfig
from wg_gui.core.qr import png_bytes


def create_app() -> Flask:
    app = Flask(__name__)
    app.secret_key = os.environ.get("WG_GUI_SECRET", os.urandom(24).hex())

    token = os.environ.get("WG_GUI_TOKEN")

    def require_token(view):
        @wraps(view)
        def wrapped(*args, **kwargs):
            if not token:
                return view(*args, **kwargs)
            supplied = request.headers.get("X-Auth-Token") or request.args.get("token")
            if supplied != token:
                abort(401)
            return view(*args, **kwargs)
        return wrapped

    # ── routes ─────────────────────────────────────────────────────────────
    @app.route("/")
    @require_token
    def index():
        tunnels = list_tunnels()
        return render_template("index.html", tunnels=tunnels, version=__version__)

    @app.route("/tunnel/new", methods=["GET", "POST"])
    @require_token
    def tunnel_new():
        if request.method == "POST":
            name = request.form["name"].strip()
            address = request.form["address"].strip()
            listen_port = int(request.form.get("listen_port") or 51820)
            dns = request.form.get("dns", "").strip() or None
            try:
                create_tunnel(name, address=address, listen_port=listen_port, dns=dns)
                flash(f"Tunnel '{name}' created.", "success")
            except WireGuardError as e:
                flash(str(e), "error")
                return redirect(url_for("tunnel_new"))
            return redirect(url_for("tunnel_detail", name=name))
        return render_template("tunnel_new.html")

    @app.route("/tunnel/<name>")
    @require_token
    def tunnel_detail(name):
        path = WG_DIR / f"{name}.conf"
        if not path.exists():
            abort(404)
        cfg = WGConfig.load(path)
        active_peers = {p.public_key: p for p in tunnel_status(name)}
        peers = []
        for p in cfg.peers:
            pubkey = p.keys.get("PublicKey", "")
            label = ""
            if p.leading_comments:
                label = p.leading_comments[0].lstrip("#").strip()
            peers.append({
                "label": label,
                "public_key": pubkey,
                "allowed_ips": p.keys.get("AllowedIPs", ""),
                "live": active_peers.get(pubkey),
            })
        active = name in {t.name for t in list_tunnels() if t.active}
        return render_template(
            "tunnel.html",
            name=name,
            cfg=cfg,
            peers=peers,
            active=active,
            humanize_handshake=_humanize_handshake,
            humanize_bytes=_humanize_bytes,
        )

    @app.route("/tunnel/<name>/up", methods=["POST"])
    @require_token
    def tunnel_up_route(name):
        try:
            tunnel_up(name)
            flash(f"Tunnel '{name}' started.", "success")
        except WireGuardError as e:
            flash(str(e), "error")
        return redirect(url_for("tunnel_detail", name=name))

    @app.route("/tunnel/<name>/down", methods=["POST"])
    @require_token
    def tunnel_down_route(name):
        try:
            tunnel_down(name)
            flash(f"Tunnel '{name}' stopped.", "success")
        except WireGuardError as e:
            flash(str(e), "error")
        return redirect(url_for("tunnel_detail", name=name))

    @app.route("/tunnel/<name>/delete", methods=["POST"])
    @require_token
    def tunnel_delete(name):
        try:
            delete_tunnel(name)
            flash(f"Tunnel '{name}' deleted.", "success")
        except WireGuardError as e:
            flash(str(e), "error")
        return redirect(url_for("index"))

    @app.route("/tunnel/<name>/peer/add", methods=["GET", "POST"])
    @require_token
    def peer_add(name):
        if request.method == "POST":
            label = request.form["label"].strip()
            allowed_ips = request.form["allowed_ips"].strip()
            keepalive = request.form.get("keepalive")
            keepalive = int(keepalive) if keepalive else None

            server_pub = request.form.get("server_pubkey", "").strip()
            if not server_pub:
                server_pub = get_server_pubkey(name)
            endpoint = request.form["endpoint"].strip()
            client_addr = request.form["client_address"].strip()
            dns = request.form.get("dns", "").strip() or None

            try:
                result = add_peer(
                    name,
                    label,
                    allowed_ips,
                    persistent_keepalive=keepalive,
                )
            except WireGuardError as e:
                flash(str(e), "error")
                return redirect(url_for("peer_add", name=name))

            client_cfg = peer_config_for_qr(
                private_key=result["private_key"],
                address=client_addr,
                dns=dns,
                server_public_key=server_pub,
                server_endpoint=endpoint,
                preshared_key=result.get("preshared_key"),
                persistent_keepalive=keepalive or 25,
            )
            return render_template(
                "peer_created.html",
                name=name,
                label=label,
                client_cfg=client_cfg,
                public_key=result["public_key"],
            )
        return render_template("peer_add.html", name=name)

    @app.route("/tunnel/<name>/peer/<pubkey>/remove", methods=["POST"])
    @require_token
    def peer_remove_route(name, pubkey):
        try:
            remove_peer(name, pubkey)
            flash("Peer removed.", "success")
        except WireGuardError as e:
            flash(str(e), "error")
        return redirect(url_for("tunnel_detail", name=name))

    @app.route("/qr")
    @require_token
    def qr():
        data = request.args.get("data", "")
        if not data:
            abort(400)
        return Response(png_bytes(data), mimetype="image/png")

    @app.route("/download/peer.conf")
    @require_token
    def download_peer():
        data = request.args.get("data", "")
        if not data:
            abort(400)
        return send_file(
            io.BytesIO(data.encode()),
            mimetype="text/plain",
            as_attachment=True,
            download_name="wg-peer.conf",
        )

    @app.errorhandler(401)
    def unauthorized(_):
        return "Unauthorized — set X-Auth-Token header or ?token=", 401

    return app


# ── helpers ────────────────────────────────────────────────────────────────
def _humanize_handshake(ts: str) -> str:
    if not ts or ts == "0":
        return "never"
    try:
        ago = datetime.now(timezone.utc) - datetime.fromtimestamp(int(ts), timezone.utc)
        s = int(ago.total_seconds())
        if s < 60:
            return f"{s}s ago"
        if s < 3600:
            return f"{s // 60}m ago"
        if s < 86400:
            return f"{s // 3600}h ago"
        return f"{s // 86400}d ago"
    except (ValueError, OSError):
        return ts


def _humanize_bytes(n: int) -> str:
    for unit in ["B", "KiB", "MiB", "GiB", "TiB"]:
        if n < 1024:
            return f"{n:.1f} {unit}" if unit != "B" else f"{n} B"
        n /= 1024
    return f"{n:.1f} PiB"
